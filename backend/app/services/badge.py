"""Passport badge sync (§8.10): the snapshot the badge shows and the ops it sends back."""

import hashlib
import json
import logging
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.core.types import utcnow
from app.models import BadgeOp, FocusTimer, Settings, Task
from app.services import tasks as task_service
from app.services.views import query_tasks

logger = logging.getLogger(__name__)

STATUSES = {
    "available": "Available",
    "focus": "Focusing",
    "meeting": "In a meeting",
    "lunch": "At lunch",
    "away": "Away",
}
MAX_TODOS = 20
MAX_BYTES = 4096
# Badge buffers are fixed-size C strings; keep one byte for the terminator.
TITLE_BYTES = 69
TEXT_BYTES = {"badge_name": 47, "badge_title": 47, "badge_org": 47, "badge_url": 127}


def clip(text, limit):
    """Cut to at most `limit` UTF-8 bytes without splitting a character."""
    data = (text or "").encode()
    if len(data) <= limit:
        return text or ""
    return data[:limit].decode(errors="ignore")


def timestamp(value):
    return int(value.timestamp()) if value else None


def focus_status(db, now):
    timer = db.get(FocusTimer, 1)
    if timer is None or timer.phase != "focus" or timer.paused_at is not None:
        return None
    if timer.ends_at is not None and timer.ends_at <= now:
        return None  # Stale until the scheduler advances it.
    return {"key": "focus", "text": STATUSES["focus"], "until": timestamp(timer.ends_at)}


def todos(db, now):
    rows = [task for task in query_tasks(db, view="today", now=now) if task.parent_id is None]
    # query_tasks orders by due time first; the badge wants the important ones on top.
    rows.sort(key=lambda task: -task.priority)
    items = []
    for task in rows[:MAX_TODOS]:
        due = (
            datetime.combine(task.due_date, datetime.min.time(), UTC)
            if task.due_date
            else task.due_at
        )
        items.append(
            {
                "id": task.id,
                "title": clip(task.title, TITLE_BYTES),
                "done": False,
                "due": timestamp(due),
            }
        )
    return items


def encode(body):
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"))


def snapshot(db, now=None):
    now = now or utcnow()
    settings = db.get(Settings, 1)
    status = focus_status(db, now) or {
        "key": settings.badge_status,
        "text": STATUSES.get(settings.badge_status, settings.badge_status),
        "until": None,
    }
    offset = datetime.now(ZoneInfo(settings.timezone)).utcoffset()
    body = {
        "profile": {
            key.removeprefix("badge_"): clip(getattr(settings, key), limit)
            for key, limit in TEXT_BYTES.items()
        },
        "status": status,
        "statuses": [{"key": key, "text": text} for key, text in STATUSES.items()],
        "todos": todos(db, now),
        "tz_min": int(offset.total_seconds() // 60) if offset else 0,
    }
    # Hash before the etag goes in; drop todos from the end until the badge can hold it.
    while True:
        etag = hashlib.sha256(encode(body).encode()).hexdigest()[:16]
        payload = encode({"etag": etag, **body})
        if len(payload.encode()) <= MAX_BYTES or not body["todos"]:
            return etag, payload
        body["todos"].pop()


def apply_op(db, op):
    kind = op.get("type")
    if kind == "todo.done":
        task = db.get(Task, str(op.get("id", "")))
        if task is None or task.deleted_at is not None:
            return
        done = bool(op.get("done"))
        if done and task.status == "open":
            task_service.apply(db, task, {"status": "done"})
        elif not done and task.status == "done":
            task_service.apply(db, task, {"status": "open"})
    elif kind == "status.set":
        key = op.get("key")
        if key in STATUSES:
            db.get(Settings, 1).badge_status = key
    else:
        logger.info("Ignoring unknown badge op type %r", kind)


def apply_ops(db, ops):
    """Apply each new op once; every op is accepted so none gets stuck on the badge."""
    accepted = []
    for op in ops:
        op_id = op.get("op_id")
        if not isinstance(op_id, str) or not op_id:
            continue
        if db.get(BadgeOp, op_id) is None:
            apply_op(db, op)
            db.add(BadgeOp(op_id=op_id))
            db.flush()
        accepted.append(op_id)
    db.commit()
    return accepted
