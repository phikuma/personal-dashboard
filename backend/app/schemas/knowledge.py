"""Contract for the knowledge layer, overview and weekly reports (§9.11, §8.9, §8.8)."""

from datetime import date, datetime
from typing import Literal

from app.schemas.agent import AgentRunOut, KnowledgeResult, ReportResult
from app.schemas.common import Input, Output

__all__ = ["KnowledgeResult", "ReportResult"]

KnowledgeScope = Literal["work", "personal", "excluded"]
EntityKind = Literal["project", "system", "org", "person", "topic"]
ReportKind = Literal["personal", "work"]
OverviewWindow = Literal[14, 30, 90]


class EntityRef(Output):
    id: str
    name: str
    kind: EntityKind


class TopicRef(Output):
    id: str
    name: str


class OverviewTopic(Output):
    id: str
    name: str
    description: str
    status: str | None
    # The scope most of its tasks' lists have; decides the node colour.
    scope: Literal["work", "personal"]
    # Recency-weighted activity inside the window; 0 means nothing happened.
    activity: float
    # Activity per week for the last 12 weeks, oldest first (Monday-based, user timezone).
    weeks: list[int]
    task_count: int
    open_count: int
    last_active: date | None


class TopicEdge(Output):
    source: str
    target: str
    # Tasks active in the window that belong to both topics.
    weight: int


class KnowledgeStatus(Output):
    entities: int
    topics: int
    # Tasks in scope that were never processed or changed since.
    pending_tasks: int
    last_refresh_at: datetime | None
    # The queued or running `knowledge` run, if any; its `progress` shows how far it got.
    run: AgentRunOut | None


class Overview(Output):
    window: int
    knowledge: KnowledgeStatus
    # Sorted by activity, most active first.
    topics: list[OverviewTopic]
    edges: list[TopicEdge]


class TopicTask(Output):
    task_id: str
    title: str
    status: Literal["open", "done", "wont_do"]
    list_name: str
    created_at: datetime
    completed_at: datetime | None
    source: Literal["llm", "manual"]
    reason: str | None


class TopicNeighbor(Output):
    id: str
    name: str
    weight: int


class TopicDetail(Output):
    id: str
    name: str
    description: str
    summary: str
    status: str | None
    open_items: list[str]
    updated_at: datetime
    entities: list[EntityRef]
    # Oldest first. Manually removed tasks are not listed.
    tasks: list[TopicTask]
    neighbors: list[TopicNeighbor]


class TopicTaskIn(Input):
    task_id: str


class ReportOut(Output):
    id: str
    kind: ReportKind
    start: date
    markdown: str
    generated_at: datetime
    run_id: str | None


class ReportCreate(Input):
    kind: ReportKind
    # Any day of the week; normalised to its Monday.
    start: date


class WeekReports(Output):
    reports: list[ReportOut]
    # Queued or running `report` runs for this week.
    runs: list[AgentRunOut]
