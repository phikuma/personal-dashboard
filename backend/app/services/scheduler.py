import logging
from datetime import timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import HTTPException
from sqlalchemy import delete, select

from app.core.types import utcnow
from app.models import Reminder, Settings, Task, TaskList
from app.services import agent, bark, drive, knowledge

logger = logging.getLogger(__name__)


def reminder_tick(session_factory, config):
    with session_factory() as db:
        settings = db.get(Settings, 1)
        if not settings or not settings.bark_url:
            return
        now = utcnow()
        reminders = list(db.scalars(select(Reminder).where(Reminder.next_fire_at <= now)))
        for reminder in reminders:
            task = db.get(Task, reminder.task_id)
            if task.deleted_at or task.status != "open":
                reminder.next_fire_at = None
                db.commit()
                continue
            try:
                body = task.content.strip()[:200] or "任务提醒"
                bark.send(settings.bark_url, task.title, body, config.public_base_url, task.id)
            except Exception:
                logger.exception("Bark reminder failed: %s", reminder.id)
                continue
            reminder.last_sent_at = now
            reminder.next_fire_at = None
            db.commit()


def purge_trash(session_factory, config=None):
    with session_factory() as db:
        if config is not None:
            db.info["data_dir"] = config.data_dir
        cutoff = utcnow() - timedelta(days=30)
        db.execute(delete(Task).where(Task.deleted_at < cutoff))
        db.execute(delete(TaskList).where(TaskList.deleted_at < cutoff))
        db.commit()
        drive.cleanup(db)


def agent_schedule_tick(session_factory):
    with session_factory() as db:
        for task_id in agent.enqueue_scheduled(db):
            logger.info("Queued scheduled agent run for task %s", task_id)


def drive_reconcile(session_factory, config):
    try:
        with session_factory() as db:
            db.info["data_dir"] = config.data_dir
            drive.reconcile(db)
    except Exception:
        logger.exception("Drive reconciliation failed")


def start_scheduler(session_factory, config):
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        reminder_tick,
        "interval",
        seconds=60,
        args=[session_factory, config],
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        agent_schedule_tick,
        "interval",
        seconds=60,
        args=[session_factory],
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        purge_trash,
        "interval",
        days=1,
        args=[session_factory, config],
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        drive_reconcile,
        "interval",
        minutes=10,
        args=[session_factory, config],
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        knowledge_tick,
        "interval",
        seconds=60,
        args=[session_factory],
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    return scheduler


def knowledge_tick(session_factory, now=None):
    now = now or utcnow()
    with session_factory() as db:
        settings = db.get(Settings, 1)
        if settings is None:
            return
        local = now.astimezone(ZoneInfo(settings.timezone))
        if (local.hour, local.minute) != (3, 30):
            return
        if not db.scalar(select(knowledge.Topic.id)) or not knowledge.pending(db):
            return
        recent = db.scalar(
            select(knowledge.AgentRun.id).where(
                knowledge.AgentRun.kind == "knowledge",
                knowledge.AgentRun.created_at >= now - timedelta(minutes=1),
            )
        )
        if recent:
            return
        try:
            agent.enqueue_library(db, "knowledge", "incremental")
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
