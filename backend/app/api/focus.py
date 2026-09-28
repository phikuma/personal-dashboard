from fastapi import APIRouter, Query, Request

from app.api.deps import DB
from app.core.types import utcnow
from app.schemas.focus import FocusSessionOut, FocusStart, FocusStats, FocusTimerOut
from app.services import focus as service

router = APIRouter(prefix="/focus", tags=["focus"])


def settle(db, request, now):
    timer = service.get_timer(db, now)
    notifications = service.advance(db, timer, now)
    finish(db, request, timer, notifications)
    return timer


def finish(db, request, timer, notifications):
    state = request.app.state
    service.finish(db, timer, notifications, state.session_factory, state.config, state.scheduler)


def act(db, request, name, body=None):
    with service.lock:
        now = utcnow()
        timer = settle(db, request, now)
        notifications = service.action(db, timer, name, now, body)
        finish(db, request, timer, notifications)
        return service.serialize(db, timer, now)


@router.get("/timer", response_model=FocusTimerOut)
def focus_timer(db: DB, request: Request):
    with service.lock:
        now = utcnow()
        return service.serialize(db, settle(db, request, now), now)


@router.post("/start", response_model=FocusTimerOut)
def focus_start(body: FocusStart, db: DB, request: Request):
    return act(db, request, "start", body)


@router.post("/pause", response_model=FocusTimerOut)
def focus_pause(db: DB, request: Request):
    return act(db, request, "pause")


@router.post("/resume", response_model=FocusTimerOut)
def focus_resume(db: DB, request: Request):
    return act(db, request, "resume")


@router.post("/stop", response_model=FocusTimerOut)
def focus_stop(db: DB, request: Request):
    return act(db, request, "stop")


@router.post("/skip", response_model=FocusTimerOut)
def focus_skip(db: DB, request: Request):
    return act(db, request, "skip")


@router.get("/sessions", response_model=list[FocusSessionOut])
def focus_sessions(
    db: DB, request: Request, limit: int = Query(50, ge=1), task_id: str | None = None
):
    with service.lock:
        settle(db, request, utcnow())
        return service.sessions(db, limit, task_id)


@router.get("/stats", response_model=FocusStats)
def focus_stats(db: DB, request: Request, task_id: str | None = None):
    with service.lock:
        now = utcnow()
        settle(db, request, now)
        return service.stats(db, now, task_id)
