from datetime import time
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import or_, select

from app.models import Settings, Task, TaskList
from app.schemas.calendar import CalendarEntry
from app.services import recurrence, tasks


def entries(db, start, end, include_done=True):
    if end <= start or (end - start).days > 100:
        raise HTTPException(422, "Calendar range must be between 1 and 100 days")
    zone = ZoneInfo(db.get(Settings, 1).timezone)
    rows = db.scalars(
        select(Task)
        .join(TaskList)
        .where(
            Task.deleted_at.is_(None),
            TaskList.deleted_at.is_(None),
            TaskList.archived_at.is_(None),
            Task.status.in_(["open", "done"] if include_done else ["open"]),
            or_(
                Task.start_date.is_not(None),
                Task.due_date.is_not(None),
                Task.start_at.is_not(None),
                Task.due_at.is_not(None),
            ),
        )
    )
    selected, occurrences = [], []
    for task in rows:
        first, last = recurrence.span(task, zone)
        real = first < end and last >= start
        future = (
            recurrence.projections(task, start, end, zone)
            if task.status == "open" and first < end
            else []
        )
        if real or future:
            selected.append(task)
            occurrences.append((real, future))
    result = []
    for task, (real, future) in zip(tasks.serialize(db, selected), occurrences, strict=True):
        if real:
            result.append(CalendarEntry(task=task, projected=False))
        for dates in future:
            result.append(
                CalendarEntry(
                    task=task.model_copy(update={**dates, "status": "open"}), projected=True
                )
            )

    def order(entry):
        task = entry.task
        local = None if task.is_all_day else (task.start_at or task.due_at).astimezone(zone)
        day = (task.start_date or task.due_date) if task.is_all_day else local.date()
        return (
            day,
            not task.is_all_day,
            local.time() if local else time(),
            -task.priority,
            task.sort_key,
            task.id,
        )

    return sorted(result, key=order)
