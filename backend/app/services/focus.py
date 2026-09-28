import logging
from contextlib import suppress
from datetime import UTC, datetime, time, timedelta
from threading import RLock
from zoneinfo import ZoneInfo

from apscheduler.jobstores.base import JobLookupError
from fastapi import HTTPException
from sqlalchemy import Integer, func, select

from app.core.types import utcnow
from app.models import FocusSession, FocusTimer, Settings, Task
from app.schemas.focus import FocusSessionOut, FocusStats, FocusTimerOut
from app.services import bark
from app.services.tasks import get

logger = logging.getLogger(__name__)
# The app runs in one process; serialize API requests and the scheduler's timer job.
lock = RLock()


def get_timer(db, now):
    timer = db.get(FocusTimer, 1)
    if timer is None:
        timer = FocusTimer(id=1, started_at=now)
        db.add(timer)
        db.flush()
    return timer


def elapsed(timer, now):
    return max(
        0, int(((timer.paused_at or now) - timer.started_at).total_seconds()) - timer.paused_seconds
    )


def phase(timer, name, now, minutes=None):
    timer.phase = name
    timer.started_at = now
    timer.ends_at = now + timedelta(minutes=minutes) if minutes is not None else None
    timer.paused_at = None
    timer.paused_seconds = 0


def record(db, timer, now, status):
    db.add(
        FocusSession(
            task_id=timer.task_id,
            mode=timer.mode,
            started_at=timer.started_at,
            ended_at=now,
            focus_seconds=elapsed(timer, now),
            status=status,
        )
    )


def end_break(timer, settings, now):
    if settings.pomo_auto_start_next:
        phase(timer, "focus", now, settings.pomo_focus_minutes)
    else:
        phase(timer, "idle", now)


def advance(db, timer, now):
    notifications = []
    settings = db.get(Settings, 1)
    while timer.paused_at is None and timer.ends_at is not None and timer.ends_at <= now:
        stamp = timer.ends_at
        if timer.phase == "focus":
            record(db, timer, stamp, "completed")
            timer.cycle += 1
            long = timer.cycle % settings.pomo_long_break_interval == 0
            minutes = (
                settings.pomo_long_break_minutes if long else settings.pomo_short_break_minutes
            )
            phase(timer, "long_break" if long else "short_break", stamp, minutes)
            notifications.append(f"专注完成，休息 {minutes} 分钟")
        else:
            end_break(timer, settings, stamp)
            notifications.append("休息结束")
    return notifications


def action(db, timer, name, now, body=None):
    if name == "start":
        if timer.phase == "focus":
            raise HTTPException(409, "Stop the current focus before starting another")
        if body.task_id is not None:
            get(db, Task, body.task_id)
        if timer.phase == "idle":
            timer.cycle = 0
        timer.mode, timer.task_id = body.mode, body.task_id
        minutes = db.get(Settings, 1).pomo_focus_minutes if body.mode == "pomodoro" else None
        phase(timer, "focus", now, minutes)
    elif name == "pause":
        if timer.phase == "idle" or timer.paused_at is not None:
            raise HTTPException(409, "Only a running timer can be paused")
        timer.paused_at = now
    elif name == "resume":
        if timer.paused_at is None:
            raise HTTPException(409, "Only a paused timer can be resumed")
        pause = int((now - timer.paused_at).total_seconds())
        timer.paused_seconds += pause
        if timer.ends_at is not None:
            timer.ends_at += timedelta(seconds=pause)
        timer.paused_at = None
    elif name == "stop":
        if timer.phase == "idle":
            raise HTTPException(409, "There is no active timer to stop")
        if timer.phase == "focus" and elapsed(timer, now) >= 60:
            record(db, timer, now, "completed" if timer.mode == "stopwatch" else "abandoned")
        phase(timer, "idle", now)
    elif name == "skip":
        if timer.phase not in ("short_break", "long_break"):
            raise HTTPException(409, "Only a break can be skipped")
        end_break(timer, db.get(Settings, 1), now)
        return ["休息结束"]
    return []


def serialize(db, timer, now):
    data = {column.name: getattr(timer, column.name) for column in FocusTimer.__table__.columns}
    title = db.scalar(select(Task.title).where(Task.id == timer.task_id))
    return FocusTimerOut(
        **data,
        now=now,
        task_title=title,
        elapsed_seconds=elapsed(timer, now) if timer.phase != "idle" else 0,
        remaining_seconds=(
            max(0, int((timer.ends_at - (timer.paused_at or now)).total_seconds()))
            if timer.ends_at is not None
            else None
        ),
    )


def sessions(db, limit, task_id):
    query = select(FocusSession, Task.title).outerjoin(Task, Task.id == FocusSession.task_id)
    if task_id is not None:
        query = query.where(FocusSession.task_id == task_id)
    rows = db.execute(
        query.order_by(FocusSession.started_at.desc(), FocusSession.id.desc()).limit(limit)
    )
    return [
        FocusSessionOut(
            **{column.name: getattr(row, column.name) for column in FocusSession.__table__.columns},
            task_title=title,
        )
        for row, title in rows
    ]


def stats(db, now, task_id):
    zone = ZoneInfo(db.get(Settings, 1).timezone)
    today = now.astimezone(zone).date()
    start = datetime.combine(today, time(), zone).astimezone(UTC)
    end = datetime.combine(today + timedelta(days=1), time(), zone).astimezone(UTC)

    def totals(*clauses):
        return db.execute(
            select(
                func.coalesce(func.sum((FocusSession.mode == "pomodoro").cast(Integer)), 0),
                func.coalesce(func.sum(FocusSession.focus_seconds), 0),
            ).where(FocusSession.status == "completed", *clauses)
        ).one()

    pomos, seconds = totals(FocusSession.started_at >= start, FocusSession.started_at < end)
    task_pomos, task_seconds = (
        totals(FocusSession.task_id == task_id) if task_id is not None else (None, None)
    )
    return FocusStats(
        today_pomos=pomos,
        today_focus_seconds=seconds,
        task_pomos=task_pomos,
        task_focus_seconds=task_seconds,
    )


def reschedule(scheduler, session_factory, config, timer):
    if scheduler is None:
        return
    if timer.phase != "idle" and timer.paused_at is None and timer.ends_at is not None:
        scheduler.add_job(
            tick,
            "date",
            run_date=timer.ends_at,
            id="focus-transition",
            replace_existing=True,
            args=[session_factory, config, scheduler],
            misfire_grace_time=None,
        )
    else:
        with suppress(JobLookupError):
            scheduler.remove_job("focus-transition")


def finish(db, timer, notifications, session_factory, config, scheduler):
    db.commit()
    reschedule(scheduler, session_factory, config, timer)
    settings = db.get(Settings, 1)
    if not settings.bark_url or not notifications:
        return
    title = db.scalar(select(Task.title).where(Task.id == timer.task_id)) or "番茄专注"
    for body in notifications:
        try:
            bark.send(
                settings.bark_url, title, body, config.public_base_url, group="focus", path="/focus"
            )
        except Exception:
            logger.exception("Bark focus notification failed")


def tick(session_factory, config, scheduler, now=None):
    with lock, session_factory() as db:
        now = now or utcnow()
        timer = get_timer(db, now)
        notifications = advance(db, timer, now)
        finish(db, timer, notifications, session_factory, config, scheduler)
