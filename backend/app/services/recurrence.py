from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from dateutil.rrule import rrulestr

from app.core.types import utcnow
from app.models import Settings, TaskCompletion
from app.services.reminders import recompute

DATE_FIELDS = ("start_date", "due_date", "start_at", "due_at")


def normalize_rule(rule: str) -> str:
    """Validate and normalize one RRULE body, without DTSTART."""
    rule = rule.strip().upper().removeprefix("RRULE:")
    if not rule or any(char in rule for char in "\r\n:"):
        raise ValueError("Expected an RRULE body without DTSTART")
    try:
        parts = dict(part.split("=", 1) for part in rule.split(";"))
        if len(parts) != len(rule.split(";")):
            raise ValueError("Duplicate RRULE fields")
        for key in ("INTERVAL", "COUNT"):
            if key in parts and int(parts[key]) < 1:
                raise ValueError(f"{key} must be positive")
        anchor = datetime(2000, 1, 1, tzinfo=UTC if parts.get("UNTIL", "").endswith("Z") else None)
        rrulestr(rule, dtstart=anchor)
    except (TypeError, OverflowError) as exc:
        raise ValueError("Invalid RRULE") from exc
    return rule


def anchor(task, zone):
    if task.is_all_day:
        day = task.due_date or task.start_date
        return datetime.combine(day, time()) if day else None
    stamp = task.due_at or task.start_at
    return stamp.astimezone(zone) if stamp else None


def rule_parts(rule):
    return dict(part.split("=", 1) for part in rule.split(";"))


def rule_body(parts):
    return ";".join(f"{key}={value}" for key, value in parts.items())


def future(task, origin, zone):
    """COUNT includes the current occurrence; skipped occurrences consume it too."""
    parts = rule_parts(task.repeat_rule)
    count = int(parts.pop("COUNT")) if "COUNT" in parts else None
    if count is not None and count <= 1:
        return
    if "UNTIL" in parts:
        until = parts["UNTIL"]
        if len(until) == 8:
            bound = datetime.combine(datetime.strptime(until, "%Y%m%d").date(), time(23, 59, 59))
        else:
            bound = datetime.strptime(until, "%Y%m%dT%H%M%S" + ("Z" if until.endswith("Z") else ""))
            if until.endswith("Z"):
                bound = bound.replace(tzinfo=UTC).astimezone(zone)
        if origin.tzinfo is None:
            parts["UNTIL"] = bound.replace(tzinfo=None).strftime("%Y%m%dT%H%M%S")
        else:
            parts["UNTIL"] = (
                bound.replace(tzinfo=bound.tzinfo or zone)
                .astimezone(UTC)
                .strftime("%Y%m%dT%H%M%SZ")
            )
    rule = rrulestr(rule_body(parts), dtstart=origin)
    for index, occurrence in enumerate(rule.xafter(origin), 1):
        if count is not None and index >= count:
            break
        yield index, occurrence


def shifted(task, origin, occurrence, zone):
    delta = occurrence.replace(tzinfo=None) - origin.replace(tzinfo=None)
    values = dict.fromkeys(DATE_FIELDS)
    for field in DATE_FIELDS:
        value = getattr(task, field)
        if value is not None:
            if isinstance(value, datetime):
                local = value.astimezone(zone).replace(tzinfo=None) + delta
                values[field] = local.replace(tzinfo=zone).astimezone(UTC)
            else:
                values[field] = value + delta
    return values


def span(task, zone):
    """Inclusive local dates of a task's span."""
    if task.is_all_day:
        return task.start_date or task.due_date, task.due_date or task.start_date
    start, end = task.start_at or task.due_at, task.due_at or task.start_at
    return (
        start.astimezone(zone).date() if start else None,
        end.astimezone(zone).date() if end else None,
    )


def complete(db, task, completed_at: datetime | None = None) -> bool:
    """Advance a series; COUNT is remaining occurrences including the current one.

    Overdue occurrences skipped on advance also consume COUNT. Exhaustion leaves
    the task and history unchanged so the caller can complete it normally.
    """
    from app.services.tasks import descendants

    if not task.repeat_rule:
        return False
    now = completed_at or utcnow()
    settings_zone = ZoneInfo(db.get(Settings, 1).timezone)
    zone = ZoneInfo(task.timezone or str(settings_zone))
    current = anchor(task, zone)
    if current is None:
        return False
    origin = current
    if task.repeat_from == "completion":
        day = now.astimezone(settings_zone if task.is_all_day else zone).date()
        origin = datetime.combine(day, current.timetz())
    for index, occurrence in future(task, origin, zone):
        if task.repeat_from == "due":
            if task.is_all_day and occurrence.date() < now.astimezone(settings_zone).date():
                continue
            if not task.is_all_day and occurrence.astimezone(UTC) <= now:
                continue
        consumed = index
        break
    else:
        return False
    for field, value in shifted(task, current, occurrence, zone).items():
        setattr(task, field, value)
    parts = rule_parts(task.repeat_rule)
    if "COUNT" in parts:
        parts["COUNT"] = str(int(parts["COUNT"]) - consumed)
        task.repeat_rule = rule_body(parts)
    db.add(TaskCompletion(task_id=task.id, occurrence=current.date(), completed_at=now))
    task.status, task.completed_at = "open", None
    for row in [task, *descendants(db, task)]:
        if row.status == "done":
            row.status, row.completed_at = "open", None
        for reminder in row.reminders:
            reminder.last_sent_at = None
        recompute(row, str(settings_zone))
    return True


def projections(task, start: date, end: date, zone: ZoneInfo, limit: int = 60) -> list[dict]:
    """Project future due-based occurrences overlapping the local half-open range."""
    if not task.repeat_rule or task.repeat_from != "due" or limit <= 0:
        return []
    task_zone = ZoneInfo(task.timezone or str(zone))
    current = anchor(task, task_zone)
    if current is None:
        return []
    result = []
    for _, occurrence in future(task, current, task_zone):
        values = shifted(task, current, occurrence, task_zone)
        if task.is_all_day:
            first = values["start_date"] or values["due_date"]
            last = values["due_date"] or values["start_date"]
        else:
            first = (values["start_at"] or values["due_at"]).astimezone(zone).date()
            last = (values["due_at"] or values["start_at"]).astimezone(zone).date()
        if first >= end:
            break
        if last >= start:
            result.append(values)
            if len(result) >= limit:
                break
    return result
