from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from app.api.deps import DB
from app.core.types import utcnow
from app.models import Folder, Settings, Task, TaskList
from app.schemas.catalog import ListCreate, ListMove, ListOut, ListPatch
from app.schemas.common import Result
from app.services import knowledge
from app.services.ordering import container, key_for
from app.services.reminders import recompute
from app.services.tasks import get

router = APIRouter(prefix="/lists", tags=["lists"])


def list_out(db, row):
    count = db.scalar(
        select(func.count())
        .select_from(Task)
        .where(
            Task.list_id == row.id,
            Task.deleted_at.is_(None),
            Task.status == "open",
            Task.parent_id.is_(None),
        )
    )
    return ListOut.model_validate(row).model_copy(update={"open_count": count})


@router.get("", response_model=list[ListOut])
def get_lists(db: DB, archived: bool = False):
    counts = dict(
        db.execute(
            select(Task.list_id, func.count())
            .where(Task.deleted_at.is_(None), Task.status == "open", Task.parent_id.is_(None))
            .group_by(Task.list_id)
        ).all()
    )
    rows = db.scalars(
        select(TaskList)
        .where(
            TaskList.deleted_at.is_(None),
            TaskList.archived_at.is_not(None) if archived else TaskList.archived_at.is_(None),
        )
        .order_by(TaskList.folder_id, TaskList.sort_key)
    ).all()
    return [
        ListOut.model_validate(row).model_copy(update={"open_count": counts.get(row.id, 0)})
        for row in rows
    ]


@router.post("", response_model=ListOut, status_code=201)
def create_list(body: ListCreate, db: DB):
    if body.folder_id is not None:
        get(db, Folder, body.folder_id)
    row = TaskList(
        **body.model_dump(),
        sort_key=key_for(db, TaskList, container(TaskList, folder_id=body.folder_id)),
    )
    db.add(row)
    db.commit()
    return list_out(db, row)


@router.patch("/{id}", response_model=ListOut)
def update_list(id: str, body: ListPatch, db: DB):
    row = get(db, TaskList, id)
    values = body.model_dump(exclude_unset=True)
    if "archived" in values:
        archived = values.pop("archived")
        if archived and row.is_inbox:
            raise HTTPException(400, "Inbox cannot be archived")
        row.archived_at = utcnow() if archived else None
    if "knowledge_scope" in values and values["knowledge_scope"] != row.knowledge_scope:
        knowledge.scope_changed(db, id)
    for key, value in values.items():
        setattr(row, key, value)
    db.commit()
    return list_out(db, row)


@router.delete("/{id}", response_model=Result)
def delete_list(id: str, db: DB):
    row = get(db, TaskList, id)
    if row.is_inbox:
        raise HTTPException(400, "Inbox cannot be deleted")
    row.deleted_at = utcnow()
    timezone = db.get(Settings, 1).timezone
    for task in db.scalars(select(Task).where(Task.list_id == id, Task.deleted_at.is_(None))):
        task.deleted_at = row.deleted_at
        recompute(task, timezone)
    db.commit()
    return Result()


@router.post("/{id}/move", response_model=ListOut)
def move_list(id: str, body: ListMove, db: DB):
    row = get(db, TaskList, id)
    if body.folder_id is not None:
        get(db, Folder, body.folder_id)
    row.sort_key = key_for(
        db, TaskList, container(TaskList, folder_id=body.folder_id), id, body.prev_id, body.next_id
    )
    row.folder_id = body.folder_id
    db.commit()
    return list_out(db, row)
