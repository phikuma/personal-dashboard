import re
from datetime import timedelta
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError

from app.core.types import utcnow
from app.models import AgentRun, AgentRuntime, Settings, Tag, Task, TaskList
from app.schemas.agent import (
    AgentRunOut,
    AgentStatus,
    ExecuteResult,
    RefineApplied,
    RefineResult,
    Related,
)
from app.schemas.tasks import TaskCreate
from app.services import drive, tasks
from app.services.reminders import anchor
from app.services.tasks import get

FINAL = ("succeeded", "failed", "cancelled")
ACTIVE = ("queued", "running", "waiting_auth")
# Same folder the web app's "收进云盘" uses for agent output.
DELIVERY_DIR = "Agent 产出"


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


def enqueue(db, task_id, kind="refine", message=None):
    task = get(db, Task, task_id, active=False)
    if task.deleted_at:
        raise HTTPException(400, "任务已删除")
    if task.status != "open":
        raise HTTPException(400, "只能处理未完成的任务")
    run = AgentRun(task_id=task.id, kind=kind, message=(message or "").strip() or None)
    db.add(run)
    # Refining leaves the task with the user; only execution hands it to the agent.
    if kind != "refine":
        task.assignee = "agent"
        task.agent_state = "executing"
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
        # A skipped scheduled occurrence just clears the state; the series stays where it is.
        if run.kind in ("execute", "followup", "scheduled"):
            state = None
            if run.kind != "scheduled":
                previous = db.scalar(
                    select(AgentRun)
                    .where(
                        AgentRun.task_id == run.task_id,
                        AgentRun.id != id,
                        AgentRun.kind.in_(("execute", "followup", "scheduled")),
                        AgentRun.status.in_(FINAL),
                        AgentRun.finished_at.is_not(None),
                    )
                    .order_by(AgentRun.finished_at.desc(), AgentRun.id.desc())
                    .limit(1)
                )
                if previous:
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


RELATIONS = {"duplicate": "重复", "before": "前置", "after": "后续", "related": "相关"}


def refine_block(details, related, day):
    """The text a refine run appends to the task description; None when there is nothing."""
    if not details.strip() and not related:
        return None
    lines = [f"—— Agent 补充 {day.month}/{day.day} ——"]
    if details.strip():
        lines.append(details.strip())
    if related:
        lines.append("相关任务：")
        lines += [f"- {r.title}（{RELATIONS[r.relation]}）：{r.reason}" for r in related]
    return "\n".join(lines)


def apply_refine(db, task, output, previous_block, day):
    """Fill in what the user left empty; fields they already set stay suggestions (§9.2).

    The description and subtasks are only ever added to. A re-run replaces the block the
    previous run added, as long as the user hasn't edited it.
    """
    related = {}
    for item in output.related:
        other = db.get(Task, item.task_id)
        if other and not other.deleted_at and other.id != task.id:
            related.setdefault(other.id, Related(**item.model_dump(), title=other.title))
    related = list(related.values())
    applied = RefineApplied()
    fields = output.model_dump(exclude={"related"})
    if task.deleted_at:
        return RefineResult(**fields, related=related, applied=applied)
    values = {}
    if task.priority == 0 and output.priority:
        values["priority"] = applied.priority = output.priority
    if output.due and not any((task.start_date, task.due_date, task.start_at, task.due_at)):
        values.update(is_all_day=True, due_date=output.due)
        applied.due_date = output.due
    if not task.tags and output.tags:
        known = dict(db.execute(select(Tag.name, Tag.id).where(Tag.name.in_(output.tags))).all())
        applied.tag_ids = [known[name] for name in dict.fromkeys(output.tags) if name in known]
        if applied.tag_ids:
            values["tag_ids"] = applied.tag_ids
    block = refine_block(output.details, related, day)
    content = task.content
    start = content.find(previous_block) if previous_block else -1
    end = start + len(previous_block or "")
    # Only the untouched block: the user may have typed right after it.
    if start >= 0 and content[end : end + 1] in ("", "\n"):
        content = (content[:start] + (block or "") + content[end:]).rstrip()
    elif block:
        content = f"{content.rstrip()}\n\n{block}" if content.strip() else block
    if content != task.content:
        values["content"] = content
    if block and block in content:
        applied.content_block = block
    tasks.apply(db, task, values)
    existing = set(
        db.scalars(select(Task.title).where(Task.parent_id == task.id, Task.deleted_at.is_(None)))
    )
    for title in dict.fromkeys(t.strip() for t in output.subtasks):
        if title and title not in existing:
            child = tasks.build(db, TaskCreate(title=title, parent_id=task.id))
            db.flush()
            applied.subtask_ids.append(child.id)
    return RefineResult(**fields, related=related, applied=applied)


def deliverable(home, task_id, name):
    """A file the agent names, as a path relative to its home: absolute, relative to the task's
    folder (its working directory) or relative to the home."""
    path = Path(name)
    candidates = [path] if path.is_absolute() else [home / "tasks" / task_id / path, home / path]
    for candidate in candidates if name.strip() and ".." not in path.parts else []:
        candidate = candidate.resolve()
        if (
            candidate not in (home, home / "tasks")
            and candidate.is_relative_to(home)
            and candidate.exists()
        ):
            return candidate.relative_to(home).as_posix()
    raise HTTPException(400, f"找不到文件（只能交付 agent 家里的文件）：{name}")


def deliver(db, task_id, files, summary):
    """Hand a task's deliverables back: copy them into the drive, attach them to the task and
    put it up for review (§9.10). Runs outside the runner are recorded as a `deliver` run."""
    task = get(db, Task, task_id)
    if task.status != "open":
        raise HTTPException(400, "只能交付未完成的任务")
    if not files:
        raise HTTPException(400, "没有要交付的文件")
    home = (drive.data_dir(db) / "agent").resolve()
    paths = [deliverable(home, task.id, name) for name in dict.fromkeys(files)]
    folder = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", task.title).strip(" .")[:80] or "任务"
    entries = [drive.import_agent(db, path, f"{DELIVERY_DIR}/{folder}") for path in paths]
    for entry in entries:
        drive.attach(db, task.id, entry.id)
    task = get(db, Task, task_id)
    task.assignee, task.agent_state = "agent", "awaiting_review"
    active = db.scalar(
        select(AgentRun.id).where(AgentRun.task_id == task.id, AgentRun.status.in_(ACTIVE))
    )
    if active is None:
        now = utcnow()
        result = ExecuteResult(
            summary=summary,
            outcome="done",
            report=summary,
            files=[],
            questions=[],
            next_steps=[],
            delivered=[entry.path for entry in entries],
        )
        db.add(
            AgentRun(
                task_id=task.id,
                kind="deliver",
                status="succeeded",
                result=result.model_dump(mode="json"),
                started_at=now,
                finished_at=now,
            )
        )
    db.commit()
    return entries
