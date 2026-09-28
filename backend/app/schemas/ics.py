from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import EntityOut, Input, Name


class IcsFilters(Input):
    list_ids: list[str] = []
    tag_ids: list[str] = []
    assignee: Literal["me", "agent"] | None = None
    include_done: bool = False


class IcsFeedCreate(Input):
    name: Name
    filters: IcsFilters = IcsFilters()


class IcsFeedPatch(Input):
    name: Name | None = Field(None, json_schema_extra={"nonnullable": True})
    filters: IcsFilters | None = Field(None, json_schema_extra={"nonnullable": True})


class IcsFeedOut(EntityOut):
    name: str
    token: str
    filters: IcsFilters
    url: str
    webcal_url: str
    last_accessed_at: datetime | None
