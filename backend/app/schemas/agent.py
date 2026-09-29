from datetime import date, datetime
from typing import Literal

from pydantic import ConfigDict, field_validator

from app.schemas.common import EntityOut, Input, Output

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


class Handoff(Output):
    model_config = ConfigDict(extra="forbid")
    suggested: bool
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
    # Results from before M5 have no handoff advice.
    handoff: Handoff | None = None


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
    """A scheduled run's structured output (EXECUTE_SCHEMA), or a hand-over reply the runner
    summarised: those have no outcome unless they delivered something."""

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


class AgentExecuteIn(Input):
    message: str | None = None


class AgentFollowupIn(Input):
    message: str

    @field_validator("message")
    @classmethod
    def nonempty_message(cls, value):
        if not value.strip():
            raise ValueError("追问内容不能为空")
        return value.strip()


class DiffFile(Output):
    path: str
    old_path: str | None
    status: Literal["added", "modified", "deleted", "renamed"]
    additions: int
    deletions: int
    binary: bool


class RunDiff(Output):
    files: list[DiffFile]
    patch: str
    truncated: bool


class KnowledgeProgress(Output):
    stage: Literal["extract", "merge", "assign", "summarize"]
    done: int
    total: int


class AgentRunOut(EntityOut):
    # Library-wide runs (`knowledge`, `report`) have no task.
    task_id: str | None
    task_title: str | None
    kind: Literal[
        "refine", "triage", "execute", "followup", "scheduled", "deliver", "knowledge", "report"
    ]
    status: RunStatus
    prompt: str
    result: RefineResult | TriageResult | ExecuteResult | KnowledgeResult | ReportResult | None
    progress: KnowledgeProgress | None = None
    message: str | None
    occurrence: str | None
    thread_id: str | None
    error: str | None
    cancel_requested: bool
    commit_before: str | None
    commit_after: str | None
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
