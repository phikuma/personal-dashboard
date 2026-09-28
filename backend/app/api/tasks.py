from typing import Literal

from fastapi import APIRouter, Query
from sqlalchemy import delete, select

from app.api.deps import DB
from app.models import Tag, Task, TaskCompletion, TaskList
from app.schemas.common import Result
from app.schemas.tasks import TaskCompletionOut, TaskCreate, TaskMove, TaskOut, TaskPatch
from app.services import tasks as service
from app.services.views import query_tasks

router = APIRouter(tags=["tasks"])


@router.get("/tasks", response_model=list[TaskOut])
def get_tasks(
    db: DB,
    list_id: str | None = None,
    view: Literal["inbox", "today", "tomorrow", "next7", "completed", "trash", "agent"]
    | None = None,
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
    return service.serialize(db, [service.create(db, body)])[0]


@router.patch("/tasks/{id}", response_model=TaskOut)
def update_task(id: str, body: TaskPatch, db: DB):
    return service.serialize(db, [service.update(db, id, body)])[0]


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


@router.get("/tasks/{id}/completions", response_model=list[TaskCompletionOut])
def get_task_completions(id: str, db: DB):
    service.get(db, Task, id, active=False)
    return list(
        db.scalars(
            select(TaskCompletion)
            .where(TaskCompletion.task_id == id)
            .order_by(TaskCompletion.completed_at.desc(), TaskCompletion.id.desc())
        )
    )
