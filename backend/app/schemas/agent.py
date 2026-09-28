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


class ExecuteResult(Output):
    model_config = ConfigDict(extra="forbid")
    summary: str
    outcome: Literal["done", "partial", "blocked"]
    report: str
    files: list[str]
    questions: list[str]
    next_steps: list[str]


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


class AgentRunOut(EntityOut):
    task_id: str
    task_title: str
    kind: Literal["triage", "execute", "followup", "scheduled"]
    status: RunStatus
    prompt: str
    result: TriageResult | ExecuteResult | None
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
