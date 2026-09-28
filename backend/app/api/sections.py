from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import DB
from app.models import Section, TaskList
from app.schemas.catalog import FolderCreate, FolderPatch, SectionOut
from app.schemas.common import Move, Result
from app.services.ordering import container, key_for
from app.services.tasks import get

router = APIRouter(tags=["sections"])


@router.get("/lists/{list_id}/sections", response_model=list[SectionOut])
def get_sections(list_id: str, db: DB):
    get(db, TaskList, list_id)
    return db.scalars(
        select(Section).where(Section.list_id == list_id).order_by(Section.sort_key)
    ).all()


@router.post("/lists/{list_id}/sections", response_model=SectionOut, status_code=201)
def create_section(list_id: str, body: FolderCreate, db: DB):
    get(db, TaskList, list_id)
    row = Section(
        name=body.name,
        list_id=list_id,
        sort_key=key_for(db, Section, container(Section, list_id=list_id)),
    )
    db.add(row)
    db.commit()
    return row


@router.patch("/sections/{id}", response_model=SectionOut)
def update_section(id: str, body: FolderPatch, db: DB):
    row = get(db, Section, id)
    row.name = body.name
    db.commit()
    return row


@router.delete("/sections/{id}", response_model=Result)
def delete_section(id: str, db: DB):
    db.delete(get(db, Section, id))
    db.commit()
    return Result()


@router.post("/sections/{id}/move", response_model=SectionOut)
def move_section(id: str, body: Move, db: DB):
    row = get(db, Section, id)
    row.sort_key = key_for(
        db, Section, container(Section, list_id=row.list_id), id, body.prev_id, body.next_id
    )
    db.commit()
    return row
