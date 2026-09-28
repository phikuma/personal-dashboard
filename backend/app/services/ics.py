from datetime import UTC, datetime, time, timedelta
from urllib.parse import urlsplit, urlunsplit

from icalendar import Calendar, Event, vRecur
from sqlalchemy import or_, select

from app.models import Settings, Tag, Task, TaskList
from app.schemas.ics import IcsFeedOut, IcsFilters
from app.services.recurrence import rule_body, rule_parts


def base_url(request):
    return (request.app.state.config.public_base_url or str(request.base_url)).rstrip("/")


def serialize(feed, base):
    url = f"{base}/ics/{feed.token}.ics"
    parsed = urlsplit(url)
    return IcsFeedOut(
        id=feed.id,
        created_at=feed.created_at,
        updated_at=feed.updated_at,
        name=feed.name,
        token=feed.token,
        filters=feed.filters,
        url=url,
        webcal_url=urlunsplit(parsed._replace(scheme="webcal")),
        last_accessed_at=feed.last_accessed_at,
    )


def render(db, feed, base):
    filters = IcsFilters.model_validate(feed.filters)
    query = (
        select(Task)
        .join(TaskList)
        .where(
            Task.deleted_at.is_(None),
            TaskList.deleted_at.is_(None),
            Task.status.in_(["open", "done"] if filters.include_done else ["open"]),
            or_(
                Task.start_date.is_not(None),
                Task.due_date.is_not(None),
                Task.start_at.is_not(None),
                Task.due_at.is_not(None),
            ),
        )
        .order_by(Task.sort_key, Task.id)
    )
    if filters.list_ids:
        query = query.where(Task.list_id.in_(filters.list_ids))
    if filters.tag_ids:
        query = query.where(Task.tags.any(Tag.id.in_(filters.tag_ids)))
    if filters.assignee:
        query = query.where(Task.assignee == filters.assignee)
    calendar = Calendar()
    calendar.add("version", "2.0")
    calendar.add("prodid", "-//Personal Dashboard//Tasks//EN")
    calendar.add("calscale", "GREGORIAN")
    calendar.add("x-wr-calname", feed.name)
    calendar.add("x-wr-timezone", db.get(Settings, 1).timezone)
    calendar.add("refresh-interval", timedelta(hours=1), parameters={"VALUE": "DURATION"})
    calendar.add("x-published-ttl", "PT1H")
    for task in db.scalars(query):
        event = Event()
        event.add("uid", f"{task.id}@{urlsplit(base).hostname}")
        event.add("dtstamp", task.updated_at)
        event.add("last-modified", task.updated_at)
        event.add("summary", ("✓ " if task.status == "done" else "") + task.title)
        if task.content:
            event.add("description", task.content)
        event.add("url", f"{base}/tasks/{task.id}")
        if task.is_all_day:
            start = task.start_date or task.due_date
            end = (task.due_date or task.start_date) + timedelta(days=1)
        else:
            start = task.start_at or task.due_at
            end = task.due_at if task.start_at and task.due_at else start + timedelta(minutes=30)
        event.add("dtstart", start)
        event.add("dtend", end)
        if task.repeat_rule and task.repeat_from == "due":
            parts = rule_parts(task.repeat_rule)
            until = parts.get("UNTIL", "")
            if not task.is_all_day and len(until) == 8:
                parts["UNTIL"] = datetime.combine(
                    datetime.strptime(until, "%Y%m%d").date(), time(23, 59, 59), UTC
                ).strftime("%Y%m%dT%H%M%SZ")
            event.add("rrule", vRecur.from_ical(rule_body(parts)))
        calendar.add_component(event)
    return calendar.to_ical()
