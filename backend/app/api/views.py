from fastapi import APIRouter

from app.api.deps import DB
from app.schemas.tasks import Counts
from app.services.views import query_tasks

router = APIRouter(prefix="/views", tags=["views"])


@router.get("/counts", response_model=Counts)
def get_view_counts(db: DB):
    return Counts(
        **{
            view: len(query_tasks(db, view=view))
            for view in ("inbox", "today", "tomorrow", "next7")
        }
    )
