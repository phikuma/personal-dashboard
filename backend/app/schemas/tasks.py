from datetime import UTC, date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, Field, model_validator

from app.schemas.common import EntityOut, Input, Move, Name, Output, Timezone

AgentState = Literal["triaging", "awaiting_decision", "executing", "awaiting_review"]
UTCInput = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]


class ReminderInput(Input):
    offset_minutes: int | None = None
    fire_at: UTCInput | None = None

    @model_validator(mode="after")
    def exactly_one(self):
        if (self.offset_minutes is None) == (self.fire_at is None):
            raise ValueError("Set exactly one of offset_minutes and fire_at")
        return self


class ReminderOut(Output):
    id: str
    offset_minutes: int | None
    fire_at: datetime | None
    next_fire_at: datetime | None


class TaskPatch(Input):
    title: Name | None = Field(None, json_schema_extra={"nonnullable": True})
    list_id: str | None = Field(None, json_schema_extra={"nonnullable": True})
    section_id: str | None = None
    parent_id: str | None = None
    content: str | None = Field(None, json_schema_extra={"nonnullable": True})
    priority: Literal[0, 1, 3, 5] | None = Field(None, json_schema_extra={"nonnullable": True})
    is_all_day: bool | None = Field(None, json_schema_extra={"nonnullable": True})
    start_date: date | None = None
    due_date: date | None = None
    start_at: UTCInput | None = None
    due_at: UTCInput | None = None
    timezone: Timezone | None = None
    tag_ids: list[str] | None = Field(None, json_schema_extra={"nonnullable": True})
    reminders: list[ReminderInput] | None = Field(None, json_schema_extra={"nonnullable": True})
    estimated_pomos: int | None = Field(None, ge=0)
    status: Literal["open", "done", "wont_do"] | None = Field(
        None, json_schema_extra={"nonnullable": True}
    )
    repeat_rule: str | None = None
    repeat_from: Literal["due", "completion"] | None = Field(
        None, json_schema_extra={"nonnullable": True}
    )
    assignee: Literal["me", "agent"] | None = Field(None, json_schema_extra={"nonnullable": True})
    agent_state: AgentState | None = None
    codex_thread_id: str | None = None


class TaskCreate(TaskPatch):
    title: Name
    content: str = ""
    priority: Literal[0, 1, 3, 5] = 0
    is_all_day: bool = True
    status: Literal["open", "done", "wont_do"] = "open"
    repeat_from: Literal["due", "completion"] = "due"
    assignee: Literal["me", "agent"] = "me"


class TaskMove(Move):
    list_id: str | None = Field(None, json_schema_extra={"nonnullable": True})
    section_id: str | None = None
    parent_id: str | None = None


class TaskOut(EntityOut):
    list_id: str
    section_id: str | None
    parent_id: str | None
    title: str
    content: str
    status: Literal["open", "done", "wont_do"]
    priority: Literal[0, 1, 3, 5]
    is_all_day: bool
    start_date: date | None
    due_date: date | None
    start_at: datetime | None
    due_at: datetime | None
    timezone: str | None
    repeat_rule: str | None
    repeat_from: Literal["due", "completion"]
    sort_key: str
    completed_at: datetime | None
    assignee: Literal["me", "agent"]
    agent_state: AgentState | None
    codex_thread_id: str | None
    estimated_pomos: int | None
    deleted_at: datetime | None
    tag_ids: list[str]
    reminders: list[ReminderOut]
    subtask_total: int
    subtask_done: int
    attachment_count: int


class Counts(Output):
    inbox: int
    today: int
    tomorrow: int
    next7: int
    agent: int


class TaskCompletionOut(Output):
    id: str
    occurrence: date
    completed_at: datetime
