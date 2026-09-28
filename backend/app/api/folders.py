from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import DB
from app.models import Folder
from app.schemas.catalog import FolderCreate, FolderOut, FolderPatch
from app.schemas.common import Move, Result
from app.services.ordering import key_for
from app.services.tasks import get

router = APIRouter(prefix="/folders", tags=["folders"])


@router.get("", response_model=list[FolderOut])
def get_folders(db: DB):
    return db.scalars(select(Folder).order_by(Folder.sort_key)).all()


@router.post("", response_model=FolderOut, status_code=201)
def create_folder(body: FolderCreate, db: DB):
    row = Folder(**body.model_dump(), sort_key=key_for(db, Folder, []))
    db.add(row)
    db.commit()
    return row


@router.patch("/{id}", response_model=FolderOut)
def update_folder(id: str, body: FolderPatch, db: DB):
    row = get(db, Folder, id)
    row.name = body.name
    db.commit()
    return row


@router.delete("/{id}", response_model=Result)
def delete_folder(id: str, db: DB):
    db.delete(get(db, Folder, id))
    db.commit()
    return Result()


@router.post("/{id}/move", response_model=FolderOut)
def move_folder(id: str, body: Move, db: DB):
    row = get(db, Folder, id)
    row.sort_key = key_for(db, Folder, [], id, body.prev_id, body.next_id)
    db.commit()
    return row
