from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import Input, Output, Timezone

BadgeStatus = Literal["available", "focus", "meeting", "lunch", "away"]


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
    # Weekly report templates (§8.8); null restores the built-in default.
    report_template_personal: str | None = None
    report_template_work: str | None = None
    # Passport badge (§8.10).
    badge_name: str | None = None
    badge_title: str | None = None
    badge_org: str | None = None
    badge_url: str | None = None
    badge_status: BadgeStatus | None = Field(None, json_schema_extra={"nonnullable": True})


class SettingsOut(Output):
    id: int
    timezone: str
    bark_url: str | None
    pomo_focus_minutes: int
    pomo_short_break_minutes: int
    pomo_long_break_minutes: int
    pomo_long_break_interval: int
    pomo_auto_start_next: bool
    # Effective templates: the saved one, or the built-in default.
    report_template_personal: str = ""
    report_template_work: str = ""
    badge_name: str | None
    badge_title: str | None
    badge_org: str | None
    badge_url: str | None
    badge_status: str
    created_at: datetime
    updated_at: datetime
