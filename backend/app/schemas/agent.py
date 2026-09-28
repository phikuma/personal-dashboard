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


class AgentRunOut(EntityOut):
    task_id: str
    task_title: str
    kind: Literal["triage", "execute", "followup", "scheduled"]
    status: RunStatus
    prompt: str
    result: TriageResult | None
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
