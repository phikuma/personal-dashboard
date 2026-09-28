from datetime import datetime
from typing import Literal

from app.schemas.common import EntityOut, Input, Output

FocusMode = Literal["pomodoro", "stopwatch"]


class FocusStart(Input):
    mode: FocusMode = "pomodoro"
    task_id: str | None = None


class FocusTimerOut(Output):
    id: int
    mode: FocusMode
    phase: Literal["idle", "focus", "short_break", "long_break"]
    task_id: str | None
    started_at: datetime
    ends_at: datetime | None
    paused_at: datetime | None
    paused_seconds: int
    cycle: int
    created_at: datetime
    updated_at: datetime
    now: datetime
    elapsed_seconds: int
    remaining_seconds: int | None
    task_title: str | None


class FocusSessionOut(EntityOut):
    task_id: str | None
    mode: FocusMode
    started_at: datetime
    ended_at: datetime
    focus_seconds: int
    status: Literal["completed", "abandoned"]
    task_title: str | None


class FocusStats(Output):
    today_pomos: int
    today_focus_seconds: int
    task_pomos: int | None
    task_focus_seconds: int | None
