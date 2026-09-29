from fastapi import HTTPException
from sqlalchemy import Integer, func, select

from app.core.types import utcnow
from app.models import DriveFile, Reminder, Section, Settings, Tag, Task, TaskAttachment, TaskList
from app.schemas.tasks import TaskOut
from app.services import recurrence
from app.services.ordering import container, key_for
from app.services.reminders import recompute


def get(db, model, id, active=True):
    row = db.get(model, id)
    if row is None or (active and getattr(row, "deleted_at", None)):
        raise HTTPException(404, f"{model.__name__} not found")
    return row


def inbox(db):
    return db.scalar(select(TaskList).where(TaskList.is_inbox.is_(True)))


def descendants(db, task):
    # Recursive CTE avoids one query per level and handles arbitrary tree depth.
    tree = select(Task.id).where(Task.parent_id == task.id).cte(recursive=True)
    tree = tree.union_all(select(Task.id).join(tree, Task.parent_id == tree.c.id))
    return list(db.scalars(select(Task).where(Task.id.in_(select(tree.c.id)))))


def relocate(db, task, data, *, top=False):
    children = descendants(db, task) if task.id else []
    parent_id = data.get("parent_id", task.parent_id)
    list_id = data.get("list_id", task.list_id)
    section_id = data.get("section_id", task.section_id)
    if "section_id" not in data and list_id != task.list_id:
        section_id = None
    if parent_id is not None:
        if parent_id == task.id or any(child.id == parent_id for child in children):
            raise HTTPException(400, "Task hierarchy cannot contain cycles")
        parent = get(db, Task, parent_id)
        if "list_id" in data and list_id != parent.list_id:
            raise HTTPException(400, "Subtask must belong to its parent's list")
        list_id = parent.list_id
        if data.get("section_id") is not None:
            raise HTTPException(400, "Subtasks cannot have sections")
        section_id = None
    get(db, TaskList, list_id)
    if section_id is not None:
        section = get(db, Section, section_id)
        if section.list_id != list_id:
            raise HTTPException(400, "Section belongs to another list")
    clauses = container(Task, list_id=list_id, parent_id=parent_id, section_id=section_id)
    key = key_for(db, Task, clauses, task.id, data.get("prev_id"), data.get("next_id"), top)
    task.list_id, task.parent_id, task.section_id, task.sort_key = (
        list_id,
        parent_id,
        section_id,
        key,
    )
    for child in children:
        child.list_id = list_id


def apply(db, task, data):
    data = dict(data)
    was_open = task.status == "open" and task.id is not None
    if data.get("repeat_rule") is not None:
        try:
            data["repeat_rule"] = recurrence.normalize_rule(data["repeat_rule"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    tags = data.pop("tag_ids", None)
    reminders = data.pop("reminders", None)
    if "is_all_day" in data and data["is_all_day"] != task.is_all_day:
        other = ("start_at", "due_at") if data["is_all_day"] else ("start_date", "due_date")
        for field in other:
            if data.get(field) is not None:
                raise HTTPException(422, "Mixed all-day and timed fields")
            setattr(task, field, None)
    for field, value in data.items():
        setattr(task, field, value)
    forbidden = (
        (task.start_at, task.due_at) if task.is_all_day else (task.start_date, task.due_date)
    )
    if any(value is not None for value in forbidden):
        raise HTTPException(422, "Mixed all-day and timed fields")
    if not task.is_all_day and not task.timezone:
        task.timezone = db.get(Settings, 1).timezone
    if not any((task.start_date, task.due_date, task.start_at, task.due_at)):
        task.repeat_rule = None
    if "status" in data:
        # Closing time for done and won't-do alike; the review page places both by it.
        task.completed_at = utcnow() if task.status in ("done", "wont_do") else None
    if tags is not None:
        task.tags = [get(db, Tag, id) for id in dict.fromkeys(tags)]
    if reminders is not None:
        task.reminders = [Reminder(**item) for item in reminders]
    if data.get("status") == "done" and was_open and task.repeat_rule:
        recurrence.complete(db, task, task.completed_at)
    recompute(task, db.get(Settings, 1).timezone)


def serialize(db, tasks):
    if not tasks:
        return []
    counts = {
        parent: (total, done)
        for parent, total, done in db.execute(
            select(
                Task.parent_id,
                func.count(),
                func.sum((Task.status == "done").cast(Integer)),
            )
            .where(Task.parent_id.in_([t.id for t in tasks]), Task.deleted_at.is_(None))
            .group_by(Task.parent_id)
        )
    }
    attachment_counts = dict(
        db.execute(
            select(TaskAttachment.task_id, func.count())
            .join(DriveFile, TaskAttachment.file_id == DriveFile.id)
            .where(
                TaskAttachment.task_id.in_([task.id for task in tasks]),
                DriveFile.deleted_at.is_(None),
            )
            .group_by(TaskAttachment.task_id)
        ).all()
    )
    result = []
    for task in tasks:
        data = {column.name: getattr(task, column.name) for column in Task.__table__.columns}
        total, done = counts.get(task.id, (0, 0))
        result.append(
            TaskOut(
                **data,
                tag_ids=[tag.id for tag in task.tags],
                reminders=task.reminders,
                subtask_total=total,
                subtask_done=done,
                attachment_count=attachment_counts.get(task.id, 0),
            )
        )
    return result


def soft_delete(db, task, stamp=None):
    stamp = stamp or utcnow()
    for row in [task, *descendants(db, task)]:
        if row.deleted_at is None:
            row.deleted_at = stamp
            recompute(row, db.get(Settings, 1).timezone)


def restore(db, task):
    stamp = task.deleted_at
    if stamp is None:
        return
    rows = [task, *[row for row in descendants(db, task) if row.deleted_at == stamp]]
    target = get(db, TaskList, task.list_id, active=False)
    parent = db.get(Task, task.parent_id) if task.parent_id else None
    if target.deleted_at:
        relocate(
            db, task, {"list_id": inbox(db).id, "parent_id": None, "section_id": None}, top=True
        )
    elif parent and parent.deleted_at:
        relocate(db, task, {"parent_id": None, "section_id": None}, top=True)
    for row in rows:
        row.deleted_at = None
        recompute(row, db.get(Settings, 1).timezone)


def build(db, body):
    """A new task added to the session but not committed."""
    values = body.model_dump(exclude_unset=True)
    placement = {
        key: values.pop(key) for key in ("list_id", "section_id", "parent_id") if key in values
    }
    task = Task(
        title=body.title,
        content="",
        status="open",
        priority=0,
        is_all_day=True,
        repeat_from="due",
        assignee="me",
        list_id=inbox(db).id,
    )
    relocate(db, task, placement, top=placement.get("parent_id") is None)
    apply(db, task, values)
    db.add(task)
    return task


def create(db, body):
    task = build(db, body)
    db.commit()
    return task


def update(db, id, body):
    task = get(db, Task, id)
    values = body.model_dump(exclude_unset=True)
    placement = {
        key: values.pop(key) for key in ("list_id", "section_id", "parent_id") if key in values
    }
    if placement:
        relocate(db, task, placement, top=True)
    apply(db, task, values)
    db.commit()
    return task
