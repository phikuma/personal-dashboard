from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import EntityOut, Input, Move, Name


class FolderCreate(Input):
    name: Name


class FolderPatch(FolderCreate):
    pass


class FolderOut(EntityOut):
    name: str
    sort_key: str


class ListCreate(FolderCreate):
    color: str | None = None
    folder_id: str | None = None
    view_mode: Literal["list", "kanban"] = "list"
    knowledge_scope: Literal["work", "personal", "excluded"] = "work"


class ListPatch(Input):
    name: Name | None = Field(None, json_schema_extra={"nonnullable": True})
    color: str | None = None
    view_mode: Literal["list", "kanban"] | None = Field(
        None, json_schema_extra={"nonnullable": True}
    )
    archived: bool | None = Field(None, json_schema_extra={"nonnullable": True})
    knowledge_scope: Literal["work", "personal", "excluded"] | None = Field(
        None, json_schema_extra={"nonnullable": True}
    )


class ListMove(Move):
    folder_id: str | None


class ListOut(FolderOut):
    folder_id: str | None
    color: str | None
    is_inbox: bool
    view_mode: Literal["list", "kanban"]
    # What the library-wide agent may read (§9.11); the inbox defaults to personal.
    knowledge_scope: Literal["work", "personal", "excluded"] = "work"
    archived_at: datetime | None
    deleted_at: datetime | None
    open_count: int = 0


class SectionOut(FolderOut):
    list_id: str


class TagCreate(FolderCreate):
    color: str | None = None


class TagPatch(Input):
    name: Name | None = Field(None, json_schema_extra={"nonnullable": True})
    color: str | None = None


class TagOut(FolderOut):
    color: str | None
