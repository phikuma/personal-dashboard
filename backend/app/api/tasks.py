from typing import Literal

from fastapi import APIRouter, Query
from sqlalchemy import delete

from app.api.deps import DB
from app.models import Tag, Task, TaskList
from app.schemas.common import Result
from app.schemas.tasks import TaskCreate, TaskMove, TaskOut, TaskPatch
from app.services import tasks as service
from app.services.views import query_tasks

router = APIRouter(tags=["tasks"])


@router.get("/tasks", response_model=list[TaskOut])
def get_tasks(
    db: DB,
    list_id: str | None = None,
    view: Literal["inbox", "today", "tomorrow", "next7", "completed", "trash"] | None = None,
    tag_id: str | None = None,
    q: str | None = None,
    status: Literal["open", "done", "all"] = "open",
    limit: int | None = Query(None, ge=1),
):
    if list_id:
        service.get(db, TaskList, list_id)
    if tag_id:
        service.get(db, Tag, tag_id)
    return service.serialize(
        db,
        query_tasks(db, list_id=list_id, view=view, tag_id=tag_id, q=q, status=status, limit=limit),
    )


@router.get("/tasks/{id}", response_model=TaskOut)
def get_task(id: str, db: DB):
    return service.serialize(db, [service.get(db, Task, id, active=False)])[0]


@router.post("/tasks", response_model=TaskOut, status_code=201)
def create_task(body: TaskCreate, db: DB):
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
        list_id=service.inbox(db).id,
    )
    service.relocate(db, task, placement, top=placement.get("parent_id") is None)
    service.apply(db, task, values)
    db.add(task)
    db.commit()
    return service.serialize(db, [task])[0]


@router.patch("/tasks/{id}", response_model=TaskOut)
def update_task(id: str, body: TaskPatch, db: DB):
    task = service.get(db, Task, id)
    values = body.model_dump(exclude_unset=True)
    placement = {
        key: values.pop(key) for key in ("list_id", "section_id", "parent_id") if key in values
    }
    if placement:
        service.relocate(db, task, placement, top=True)
    service.apply(db, task, values)
    db.commit()
    return service.serialize(db, [task])[0]


@router.post("/tasks/{id}/move", response_model=TaskOut)
def move_task(id: str, body: TaskMove, db: DB):
    task = service.get(db, Task, id)
    service.relocate(db, task, body.model_dump(exclude_unset=True))
    db.commit()
    return service.serialize(db, [task])[0]


@router.delete("/tasks/{id}", response_model=Result)
def delete_task(id: str, db: DB):
    service.soft_delete(db, service.get(db, Task, id))
    db.commit()
    return Result()


@router.post("/tasks/{id}/restore", response_model=TaskOut)
def restore_task(id: str, db: DB):
    task = service.get(db, Task, id, active=False)
    service.restore(db, task)
    db.commit()
    return service.serialize(db, [task])[0]


@router.delete("/trash", response_model=Result)
def purge_trash(db: DB):
    db.execute(delete(Task).where(Task.deleted_at.is_not(None)))
    db.commit()
    return Result()
