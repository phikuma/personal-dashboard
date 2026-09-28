"""A date range by local day: closed tasks, repeat occurrences, focus and agent runs."""

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import aliased

from app.models import AgentRun, FocusSession, Settings, Task, TaskCompletion, TaskList
from app.schemas.review import (
    Review,
    ReviewDay,
    ReviewFocus,
    ReviewItem,
    ReviewList,
    ReviewRun,
    ReviewTotals,
)

MAX_DAYS = 366
FINISHED = ("succeeded", "failed", "cancelled")


def build(db, start: date, end: date, scopes=None) -> Review:
    """`end` is exclusive, like the calendar."""
    if end <= start or (end - start).days > MAX_DAYS:
        raise HTTPException(422, "日期范围无效")
    zone = ZoneInfo(db.get(Settings, 1).timezone)
    lo = datetime.combine(start, time(), zone).astimezone(UTC)
    hi = datetime.combine(end, time(), zone).astimezone(UTC)

    def day(at):
        return at.astimezone(zone).date()

    allowed = (
        select(Task.id)
        .join(TaskList)
        .where(Task.deleted_at.is_(None), TaskList.deleted_at.is_(None))
    )
    if scopes is not None:
        allowed = allowed.where(TaskList.knowledge_scope.in_(scopes))
    parent = aliased(Task)
    tasks = (
        select(Task, TaskList.name, TaskList.is_inbox, parent.title)
        .join(TaskList, Task.list_id == TaskList.id)
        .outerjoin(parent, Task.parent_id == parent.id)
        .where(Task.deleted_at.is_(None), *([Task.id.in_(allowed)] if scopes is not None else []))
    )

    def item(kind, task, list_name, is_inbox, parent_title, at):
        return ReviewItem(
            kind=kind,
            task_id=task.id,
            title=task.title,
            list_id=task.list_id,
            list_name="收集箱" if is_inbox else list_name,
            parent_title=parent_title
            if scopes is None
            or task.parent_id is None
            or db.scalar(allowed.where(Task.id == task.parent_id))
            else None,
            at=at,
        )

    items = [
        item(task.status, task, *rest, task.completed_at)
        for task, *rest in db.execute(
            tasks.where(
                Task.status.in_(("done", "wont_do")),
                Task.completed_at >= lo,
                Task.completed_at < hi,
            )
        )
    ]
    # A series that moved on leaves the task open; each occurrence is a completion row.
    items += [
        item("repeat", task, list_name, is_inbox, parent_title, at)
        for task, list_name, is_inbox, parent_title, at in db.execute(
            tasks.add_columns(TaskCompletion.completed_at)
            .join(TaskCompletion, TaskCompletion.task_id == Task.id)
            .where(TaskCompletion.completed_at >= lo, TaskCompletion.completed_at < hi)
        )
    ]
    items.sort(key=lambda row: (row.at, row.task_id))

    created = Counter(
        day(at)
        for at in db.scalars(
            select(Task.created_at).where(
                Task.deleted_at.is_(None),
                Task.created_at >= lo,
                Task.created_at < hi,
                *([Task.id.in_(allowed)] if scopes is not None else []),
            )
        )
    )

    focus = defaultdict(lambda: defaultdict(lambda: [None, 0, 0]))  # day → task → [title, s, n]
    for session, title in db.execute(
        select(FocusSession, Task.title)
        .outerjoin(Task, FocusSession.task_id == Task.id)
        .where(
            FocusSession.status == "completed",
            *([FocusSession.task_id.in_(allowed)] if scopes is not None else []),
            FocusSession.started_at >= lo,
            FocusSession.started_at < hi,
        )
    ):
        entry = focus[day(session.started_at)][session.task_id]
        entry[0] = title
        entry[1] += session.focus_seconds
        entry[2] += session.mode == "pomodoro"

    runs = defaultdict(list)
    for run, title in db.execute(
        select(AgentRun, Task.title)
        .join(Task, AgentRun.task_id == Task.id)
        .where(
            AgentRun.status.in_(FINISHED),
            *([AgentRun.task_id.in_(allowed)] if scopes is not None else []),
            AgentRun.finished_at >= lo,
            AgentRun.finished_at < hi,
        )
        .order_by(AgentRun.finished_at, AgentRun.id)
    ):
        summary = run.result.get("summary") if isinstance(run.result, dict) else None
        runs[day(run.finished_at)].append(
            ReviewRun(
                id=run.id,
                task_id=run.task_id,
                task_title=title,
                kind=run.kind,
                status=run.status,
                summary=summary,
                finished_at=run.finished_at,
            )
        )

    by_day = defaultdict(list)
    for row in items:
        by_day[day(row.at)].append(row)
    days = []
    for offset in range((end - start).days):
        current = start + timedelta(days=offset)
        breakdown = sorted(
            (
                ReviewFocus(task_id=task_id, title=title, seconds=seconds, pomos=pomos)
                for task_id, (title, seconds, pomos) in focus[current].items()
            ),
            key=lambda row: -row.seconds,
        )
        days.append(
            ReviewDay(
                date=current,
                items=by_day[current],
                created=created[current],
                focus_seconds=sum(row.seconds for row in breakdown),
                pomos=sum(row.pomos for row in breakdown),
                focus=breakdown,
                runs=runs[current],
            )
        )

    kinds = Counter(row.kind for row in items)
    per_list = Counter((row.list_id, row.list_name) for row in items if row.kind != "wont_do")
    return Review(
        start=start,
        end=end,
        totals=ReviewTotals(
            done=kinds["done"],
            wont_do=kinds["wont_do"],
            repeat=kinds["repeat"],
            created=sum(created.values()),
            focus_seconds=sum(row.focus_seconds for row in days),
            pomos=sum(row.pomos for row in days),
            runs=sum(len(row.runs) for row in days),
        ),
        lists=[
            ReviewList(list_id=list_id, name=name, count=count)
            for (list_id, name), count in per_list.most_common()
        ],
        days=days,
    )
