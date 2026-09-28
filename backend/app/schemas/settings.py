from datetime import datetime

from pydantic import Field

from app.schemas.common import Input, Output, Timezone


class SettingsPatch(Input):
    timezone: Timezone | None = Field(None, json_schema_extra={"nonnullable": True})
    bark_url: str | None = None
    pomo_focus_minutes: int | None = Field(None, gt=0, json_schema_extra={"nonnullable": True})
    pomo_short_break_minutes: int | None = Field(
        None, gt=0, json_schema_extra={"nonnullable": True}
    )
    pomo_long_break_minutes: int | None = Field(None, gt=0, json_schema_extra={"nonnullable": True})
    pomo_long_break_interval: int | None = Field(
        None, gt=0, json_schema_extra={"nonnullable": True}
    )
    pomo_auto_start_next: bool | None = Field(None, json_schema_extra={"nonnullable": True})


class SettingsOut(Output):
    id: int
    timezone: str
    bark_url: str | None
    pomo_focus_minutes: int
    pomo_short_break_minutes: int
    pomo_long_break_minutes: int
    pomo_long_break_interval: int
    pomo_auto_start_next: bool
    created_at: datetime
    updated_at: datetime
