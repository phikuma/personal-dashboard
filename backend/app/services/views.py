from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import exists, or_, select
from sqlalchemy.orm import aliased, selectinload

from app.core.types import utcnow
from app.models import Settings, Task, TaskList


def query_tasks(
    db, *, list_id=None, view=None, tag_id=None, q=None, status="open", limit=None, now=None
):
    if sum(value is not None for value in (list_id, view, tag_id)) > 1 or not any(
        (list_id, view, tag_id, q)
    ):
        raise HTTPException(422, "Choose exactly one primary filter: list_id, view, tag_id or q")
    query = (
        select(Task).join(TaskList).options(selectinload(Task.tags), selectinload(Task.reminders))
    )
    if view == "trash":
        parent = aliased(Task)
        query = query.where(
            Task.deleted_at.is_not(None),
            ~exists(
                select(parent.id).where(parent.id == Task.parent_id, parent.deleted_at.is_not(None))
            ),
        )
    else:
        query = query.where(Task.deleted_at.is_(None), TaskList.deleted_at.is_(None))
        if view and view != "agent":
            query = query.where(TaskList.archived_at.is_(None))
        if view == "completed":
            query = query.where(Task.status == "done")
        elif status != "all" or view:
            query = query.where(Task.status == ("open" if view else status))
    if list_id:
        query = query.where(Task.list_id == list_id)
    if tag_id:
        query = query.where(Task.tags.any(id=tag_id))
    if q:
        query = query.where(
            or_(Task.title.contains(q, autoescape=True), Task.content.contains(q, autoescape=True))
        )
    if view == "inbox":
        query = query.where(TaskList.is_inbox.is_(True))
    if view == "agent":
        query = query.where(or_(Task.agent_state.is_not(None), Task.assignee == "agent"))
    rows = list(db.scalars(query))
    zone = ZoneInfo(db.get(Settings, 1).timezone)
    today = (now or utcnow()).astimezone(zone).date()

    def due(task):
        if task.is_all_day:
            day = task.due_date or task.start_date
            return datetime.combine(day, time(), zone).astimezone(UTC) if day else None
        return task.due_at or task.start_at

    if view in ("today", "tomorrow", "next7"):
        start = datetime.combine(today + timedelta(days=1), time(), zone).astimezone(UTC)
        end = datetime.combine(
            today + timedelta(days={"today": 1, "tomorrow": 2, "next7": 7}[view]), time(), zone
        ).astimezone(UTC)
        rows = [
            row
            for row in rows
            if due(row) is not None and due(row) < end and (view != "tomorrow" or due(row) >= start)
        ]
        rows.sort(key=lambda row: (due(row), -row.priority, row.sort_key, row.id))
    elif view == "agent":
        rows.sort(key=lambda row: (row.updated_at, row.id), reverse=True)
    elif view == "completed":
        rows.sort(
            key=lambda row: (row.completed_at or datetime.min.replace(tzinfo=UTC), row.id),
            reverse=True,
        )
    else:
        rows.sort(
            key=lambda row: (
                row.list_id,
                row.parent_id or "",
                row.section_id or "",
                row.sort_key,
                row.id,
            )
        )
    return rows[: limit if limit is not None else (50 if view == "completed" else len(rows))]
