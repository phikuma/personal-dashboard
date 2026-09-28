from fastapi import APIRouter

from app.api.deps import DB
from app.schemas.tasks import Counts
from app.services.views import query_tasks

router = APIRouter(prefix="/views", tags=["views"])


def roots(tasks):
    """Tasks shown as top-level rows: those whose parent isn't in the same result."""
    ids = {task.id for task in tasks}
    return [task for task in tasks if task.parent_id not in ids]


@router.get("/counts", response_model=Counts)
def get_view_counts(db: DB):
    return Counts(
        agent=sum(
            task.agent_state == "awaiting_decision" for task in roots(query_tasks(db, view="agent"))
        ),
        **{
            view: len(roots(query_tasks(db, view=view)))
            for view in ("inbox", "today", "tomorrow", "next7")
        },
    )
