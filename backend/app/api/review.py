from datetime import date

from fastapi import APIRouter

from app.api.deps import DB
from app.schemas.review import Review
from app.services import review as service

router = APIRouter(tags=["review"])


@router.get("/review", response_model=Review)
def get_review(start: date, end: date, db: DB):
    """Closed tasks, repeat occurrences, focus and agent runs in [start, end), by local day."""
    return service.build(db, start, end)
