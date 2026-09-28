from datetime import date

from fastapi import APIRouter

from app.api.deps import DB
from app.schemas.calendar import CalendarEntry
from app.services.calendar import entries

router = APIRouter(tags=["calendar"])


@router.get("/calendar", response_model=list[CalendarEntry])
def get_calendar(db: DB, start: date, end: date, include_done: bool = True):
    return entries(db, start, end, include_done)
