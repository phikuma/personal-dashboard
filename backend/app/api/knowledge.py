from datetime import date
from typing import Annotated

from fastapi import APIRouter
from pydantic import BeforeValidator

from app.api.deps import DB
from app.models import Task
from app.schemas.agent import AgentRunOut
from app.schemas.common import Result
from app.schemas.knowledge import (
    KnowledgeStatus,
    Overview,
    OverviewWindow,
    ReportCreate,
    TopicDetail,
    TopicRef,
    TopicTaskIn,
    WeekReports,
)
from app.services import agent, knowledge

router = APIRouter(tags=["knowledge"])


@router.get("/overview", response_model=Overview)
def get_overview(db: DB, window: Annotated[OverviewWindow, BeforeValidator(int)] = 30):
    """Topics ranked by recent activity, with the edges between them (§8.9)."""
    return knowledge.overview(db, window)


@router.get("/topics/{id}", response_model=TopicDetail)
def get_topic(id: str, db: DB):
    return knowledge.detail(db, id)


@router.post("/topics/{id}/tasks", response_model=Result)
def add_topic_task(id: str, body: TopicTaskIn, db: DB):
    """Pin a task to a topic by hand."""
    knowledge.manual(db, id, body.task_id)
    return Result()


@router.delete("/topics/{id}/tasks/{task_id}", response_model=Result)
def remove_topic_task(id: str, task_id: str, db: DB):
    """Take a task out of a topic; later refreshes won't put it back."""
    knowledge.manual(db, id, task_id, rejected=True)
    return Result()


@router.get("/tasks/{id}/topics", response_model=list[TopicRef])
def get_task_topics(id: str, db: DB):
    """Empty for tasks outside the knowledge scope, so task detail can always ask."""
    if db.scalar(knowledge.scoped_tasks().where(Task.id == id)) is None:
        return []
    return knowledge.topic_refs(db, id)


@router.get("/knowledge", response_model=KnowledgeStatus)
def get_knowledge(db: DB):
    return knowledge.status(db)


@router.post("/knowledge/refresh", response_model=AgentRunOut, status_code=201)
def refresh_knowledge(db: DB):
    """Queue a full refresh (pending tasks, merge, assignment, stories). 409 if one is active."""
    return agent.enqueue_library(db, "knowledge")


@router.get("/reports", response_model=WeekReports)
def get_reports(start: date, db: DB):
    return knowledge.reports(db, start)


@router.post("/reports", response_model=AgentRunOut, status_code=201)
def create_report(body: ReportCreate, db: DB):
    """Queue a weekly report run. 409 if that kind for that week is already queued/running."""
    return agent.enqueue_library(db, "report", body.kind, body.start)
