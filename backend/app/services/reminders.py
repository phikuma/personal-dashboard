from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.models import Settings, Task


def recompute(task, timezone):
    anchor = task.start_at or task.due_at
    if task.is_all_day:
        day = task.start_date or task.due_date
        anchor = datetime.combine(day, time(9), ZoneInfo(timezone)).astimezone(UTC) if day else None
    for reminder in task.reminders:
        reminder.next_fire_at = None
        if task.status != "open" or task.deleted_at or reminder.last_sent_at or anchor is None:
            continue
        if reminder.fire_at is not None:
            reminder.next_fire_at = reminder.fire_at
        elif anchor is not None:
            reminder.next_fire_at = anchor - timedelta(minutes=reminder.offset_minutes)


def recompute_all(db):
    timezone = db.get(Settings, 1).timezone
    for task in db.scalars(select(Task)):
        recompute(task, timezone)
