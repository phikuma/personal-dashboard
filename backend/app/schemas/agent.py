from datetime import date, datetime
from typing import Literal

from pydantic import ConfigDict

from app.schemas.common import EntityOut, Output

RunStatus = Literal["queued", "running", "waiting_auth", "succeeded", "failed", "cancelled"]
AuthState = Literal["unknown", "ok", "waiting_auth"]
LoginState = Literal["idle", "requested", "waiting_user", "succeeded", "failed"]


class Duplicate(Output):
    model_config = ConfigDict(extra="forbid")
    task_id: str
    title: str
    reason: str


class TriageResult(Output):
    """Result of the old `triage` runs, kept readable in run history."""

    model_config = ConfigDict(extra="forbid")
    summary: str
    verdict: Literal["actionable", "needs_decision", "needs_info", "merge_or_drop"]
    duplicates: list[Duplicate]
    priority: Literal[0, 1, 3, 5]
    suggested_due: date | None
    tags: list[str]
    subtasks: list[str]
    agent_can_do: list[str]
    questions: list[str]
    notes: str


Relation = Literal["duplicate", "before", "after", "related"]


class RelatedIn(Output):
    model_config = ConfigDict(extra="forbid")
    task_id: str
    relation: Relation
    reason: str


class RefineOutput(Output):
    """What Codex returns for a `refine` run (REFINE_SCHEMA)."""

    model_config = ConfigDict(extra="forbid")
    summary: str
    details: str
    related: list[RelatedIn]
    priority: Literal[0, 1, 3, 5]
    due: date | None
    tags: list[str]
    subtasks: list[str]
    questions: list[str]
    notes: str


class Related(RelatedIn):
    title: str


class RefineApplied(Output):
    """What the runner wrote to the task because the user had left it empty."""

    model_config = ConfigDict(extra="forbid")
    priority: Literal[1, 3, 5] | None = None
    due_date: date | None = None
    tag_ids: list[str] = []
    subtask_ids: list[str] = []
    content_block: str | None = None


class RefineResult(RefineOutput):
    related: list[Related]
    applied: RefineApplied


class ExecuteResult(Output):
    """Result of the old hand-over (`execute`, `followup`, `deliver`) and `scheduled` runs,
    kept readable in run history."""

    model_config = ConfigDict(extra="forbid")
    summary: str
    outcome: Literal["done", "partial", "blocked"] | None
    report: str
    # Paths in the agent's home.
    files: list[str]
    questions: list[str]
    next_steps: list[str]
    # Drive paths handed back with `deliver`.
    delivered: list[str] = []


class ChatAction(Output):
    """A task the chat created or changed through the todo MCP during one turn."""

    model_config = ConfigDict(extra="forbid")
    tool: Literal["create_task", "update_task"]
    task_id: str | None
    title: str | None
    error: str | None


class ChatResult(Output):
    """A chat reply (§9.12): plain Markdown, plus what it did to the tasks."""

    model_config = ConfigDict(extra="forbid")
    text: str
    actions: list[ChatAction]


class KnowledgeResult(Output):
    model_config = ConfigDict(extra="forbid")
    summary: str
    tasks_processed: int
    entities: int
    topics: int
    changed_topics: int


class ReportResult(Output):
    model_config = ConfigDict(extra="forbid")
    summary: str
    report_id: str


class KnowledgeProgress(Output):
    stage: Literal["extract", "merge", "assign", "summarize"]
    done: int
    total: int


class AgentRunOut(EntityOut):
    # Library-wide runs (`knowledge`, `report`) and chat runs have no task.
    task_id: str | None
    task_title: str | None
    conversation_id: str | None
    kind: Literal[
        "refine",
        "triage",
        "execute",
        "followup",
        "scheduled",
        "deliver",
        "knowledge",
        "report",
        "chat",
    ]
    status: RunStatus
    prompt: str
    result: (
        RefineResult
        | TriageResult
        | ExecuteResult
        | KnowledgeResult
        | ReportResult
        | ChatResult
        | None
    )
    progress: KnowledgeProgress | None = None
    message: str | None
    occurrence: str | None
    thread_id: str | None
    error: str | None
    cancel_requested: bool
    started_at: datetime | None
    finished_at: datetime | None


class AgentStatus(Output):
    runner_online: bool
    heartbeat_at: datetime | None
    auth_state: AuthState
    account_email: str | None
    login_state: LoginState
    login_url: str | None
    login_code: str | None
    login_error: str | None
    queued: int
    running: int
