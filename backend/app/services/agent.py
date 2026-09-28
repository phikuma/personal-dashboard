from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError

from app.core.types import utcnow
from app.models import AgentRun, AgentRuntime, Settings, Task, TaskList
from app.schemas.agent import AgentRunOut, AgentStatus
from app.services.reminders import anchor
from app.services.tasks import get

FINAL = ("succeeded", "failed", "cancelled")


def runtime(db):
    row = db.get(AgentRuntime, 1)
    if row is None:
        # Both processes can initialize the singleton concurrently.
        db.execute(insert(AgentRuntime).values(id=1).on_conflict_do_nothing())
        row = db.get(AgentRuntime, 1)
    return row


def serialize(db, run):
    return AgentRunOut(
        **{column.name: getattr(run, column.name) for column in AgentRun.__table__.columns},
        task_title=get(db, Task, run.task_id, active=False).title if run.task_id else None,
    )


def enqueue(db, task_id, kind="triage", message=None):
    task = get(db, Task, task_id, active=False)
    if task.deleted_at:
        raise HTTPException(400, "任务已删除")
    if kind != "triage" and task.status != "open":
        raise HTTPException(400, "只能执行未完成的任务")
    run = AgentRun(task_id=task.id, kind=kind, message=(message or "").strip() or None)
    db.add(run)
    task.assignee = "agent"
    task.agent_state = "triaging" if kind == "triage" else "executing"
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "任务已有正在进行的运行") from exc
    return serialize(db, run)


def cancel(db, id):
    get(db, AgentRun, id)
    # Conditional updates also handle a runner claiming the run during this request.
    changed = db.execute(
        update(AgentRun)
        .where(AgentRun.id == id, AgentRun.status.in_(("queued", "waiting_auth")))
        .values(status="cancelled", finished_at=utcnow(), cancel_requested=True)
    ).rowcount
    if changed:
        run = db.get(AgentRun, id)
        if run.task_id is None:
            db.commit()
            return serialize(db, run)
        state = None
        # A skipped scheduled occurrence just clears the state; the series stays where it is.
        if run.kind not in ("triage", "scheduled"):
            previous = db.scalar(
                select(AgentRun)
                .where(
                    AgentRun.task_id == run.task_id,
                    AgentRun.id != id,
                    AgentRun.status.in_(FINAL),
                    AgentRun.finished_at.is_not(None),
                )
                .order_by(AgentRun.finished_at.desc(), AgentRun.id.desc())
                .limit(1)
            )
            if previous:
                if previous.kind == "triage" and previous.status == "succeeded":
                    state = "awaiting_decision"
                elif previous.kind in ("execute", "followup", "scheduled"):
                    state = "awaiting_review"
        get(db, Task, run.task_id, active=False).agent_state = state
    elif not db.execute(
        update(AgentRun)
        .where(AgentRun.id == id, AgentRun.status == "running")
        .values(cancel_requested=True)
    ).rowcount:
        raise HTTPException(409, "此运行无法取消")
    db.commit()
    return serialize(db, get(db, AgentRun, id))


def enqueue_scheduled(db, now=None):
    """Queue one `scheduled` run per due occurrence of a repeating task assigned to the agent.

    Returns the ids of the tasks that got a run. The (task, occurrence) unique index and the
    one-active-run index keep this idempotent when ticks overlap.
    """
    now = now or utcnow()
    timezone = db.get(Settings, 1).timezone
    rows = db.scalars(
        select(Task)
        .join(TaskList)
        .where(
            Task.assignee == "agent",
            Task.repeat_rule.is_not(None),
            Task.status == "open",
            Task.deleted_at.is_(None),
            TaskList.deleted_at.is_(None),
            TaskList.archived_at.is_(None),
        )
    )
    queued = []
    for task in list(rows):
        at = anchor(task, timezone)
        if at is None or at > now:
            continue
        key = (task.start_date or task.due_date).isoformat() if task.is_all_day else at.isoformat()
        exists = db.scalar(
            select(AgentRun.id).where(AgentRun.task_id == task.id, AgentRun.occurrence == key)
        )
        if exists:
            continue
        db.add(AgentRun(task_id=task.id, kind="scheduled", occurrence=key))
        task.agent_state = "executing"
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        queued.append(task.id)
    return queued


def status(db):
    row = runtime(db)
    counts = dict(db.execute(select(AgentRun.status, func.count()).group_by(AgentRun.status)).all())
    db.commit()
    return AgentStatus(
        runner_online=row.heartbeat_at is not None
        and utcnow() - row.heartbeat_at < timedelta(seconds=30),
        **{
            key: getattr(row, key)
            for key in (
                "heartbeat_at",
                "auth_state",
                "account_email",
                "login_state",
                "login_url",
                "login_code",
                "login_error",
            )
        },
        queued=counts.get("queued", 0),
        running=counts.get("running", 0),
    )


def request_login(db):
    row = runtime(db)
    if row.auth_state == "ok":
        raise HTTPException(409, "Codex is already logged in")
    if row.login_state in ("requested", "waiting_user"):
        raise HTTPException(409, "Login is already in progress")
    row.login_state = "requested"
    row.login_url = row.login_code = row.login_error = None
    db.commit()
    return status(db)


def enqueue_library(db, kind, message="refresh", start=None):
    occurrence = None
    if kind == "report":
        occurrence = (start - timedelta(days=start.weekday())).isoformat()
    run = AgentRun(kind=kind, message=message, occurrence=occurrence)
    db.add(run)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        label = "知识层" if kind == "knowledge" else "本周同类周报"
        raise HTTPException(409, f"{label}已有正在进行的运行") from exc
    return serialize(db, run)
