import secrets

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import DB
from app.core.types import utcnow
from app.models import IcsFeed
from app.schemas.common import Result
from app.schemas.ics import IcsFeedCreate, IcsFeedOut, IcsFeedPatch
from app.services import ics as service
from app.services.tasks import get

router = APIRouter(prefix="/ics-feeds", tags=["ics-feeds"])
public_router = APIRouter(include_in_schema=False)


@router.get("", response_model=list[IcsFeedOut])
def get_ics_feeds(db: DB, request: Request):
    rows = db.scalars(select(IcsFeed).order_by(IcsFeed.created_at.desc(), IcsFeed.id.desc()))
    return [service.serialize(feed, service.base_url(request)) for feed in rows]


@router.post("", response_model=IcsFeedOut, status_code=201)
def create_ics_feed(body: IcsFeedCreate, db: DB, request: Request):
    feed = IcsFeed(**body.model_dump(), token=secrets.token_urlsafe(32))
    db.add(feed)
    db.commit()
    return service.serialize(feed, service.base_url(request))


@router.patch("/{id}", response_model=IcsFeedOut)
def update_ics_feed(id: str, body: IcsFeedPatch, db: DB, request: Request):
    feed = get(db, IcsFeed, id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(feed, key, value)
    db.commit()
    return service.serialize(feed, service.base_url(request))


@router.post("/{id}/rotate", response_model=IcsFeedOut)
def rotate_ics_feed(id: str, db: DB, request: Request):
    feed = get(db, IcsFeed, id)
    feed.token = secrets.token_urlsafe(32)
    db.commit()
    return service.serialize(feed, service.base_url(request))


@router.delete("/{id}", response_model=Result)
def delete_ics_feed(id: str, db: DB):
    db.delete(get(db, IcsFeed, id))
    db.commit()
    return Result()


@public_router.get("/ics/{token}.ics")
def get_ics_feed(token: str, db: DB, request: Request):
    feed = db.scalar(select(IcsFeed).where(IcsFeed.token == token))
    if feed is None:
        raise HTTPException(404, "Calendar feed not found")
    content = service.render(db, feed, service.base_url(request))
    try:
        feed.last_accessed_at = utcnow()
        db.commit()
    except SQLAlchemyError:
        db.rollback()
    return Response(
        content,
        media_type="text/calendar; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
