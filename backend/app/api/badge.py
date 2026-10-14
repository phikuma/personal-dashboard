from fastapi import APIRouter, Header, Response

from app.api.deps import DB
from app.schemas.badge import BadgeAccepted, BadgeOps, BadgeSnapshot
from app.services import badge as service

router = APIRouter(prefix="/badge", tags=["badge"])


@router.get(
    "/snapshot",
    response_model=BadgeSnapshot,
    responses={304: {"description": "The badge already has this etag"}},
)
def badge_snapshot(db: DB, if_none_match: str | None = Header(None)):
    etag, payload = service.snapshot(db)
    headers = {"ETag": f'"{etag}"', "Cache-Control": "no-store"}
    known = {tag.strip().removeprefix("W/").strip('"') for tag in (if_none_match or "").split(",")}
    if etag in known:
        return Response(status_code=304, headers=headers)
    return Response(payload, media_type="application/json", headers=headers)


@router.post("/ops", response_model=BadgeAccepted)
def badge_ops(body: BadgeOps, db: DB):
    return BadgeAccepted(accepted=service.apply_ops(db, body.ops))
