from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import DB
from app.models import Tag
from app.schemas.catalog import TagCreate, TagOut, TagPatch
from app.schemas.common import Result
from app.services.ordering import key_for
from app.services.tasks import get

router = APIRouter(prefix="/tags", tags=["tags"])


def check_name(db, name, id=None):
    if db.scalar(select(Tag).where(Tag.name == name, Tag.id != id)):
        raise HTTPException(400, "Tag name already exists")


@router.get("", response_model=list[TagOut])
def get_tags(db: DB):
    return db.scalars(select(Tag).order_by(Tag.sort_key)).all()


@router.post("", response_model=TagOut, status_code=201)
def create_tag(body: TagCreate, db: DB):
    check_name(db, body.name)
    row = Tag(**body.model_dump(), sort_key=key_for(db, Tag, []))
    db.add(row)
    db.commit()
    return row


@router.patch("/{id}", response_model=TagOut)
def update_tag(id: str, body: TagPatch, db: DB):
    row = get(db, Tag, id)
    if body.name is not None:
        check_name(db, body.name, id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    db.commit()
    return row


@router.delete("/{id}", response_model=Result)
def delete_tag(id: str, db: DB):
    db.delete(get(db, Tag, id))
    db.commit()
    return Result()
