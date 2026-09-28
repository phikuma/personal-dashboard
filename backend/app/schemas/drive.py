from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import Input, Output

DriveRoot = Literal["drive", "agent"]


class DriveEntry(Output):
    id: str | None
    root: DriveRoot
    name: str
    path: str
    is_dir: bool
    size: int | None
    mime: str | None
    mtime: datetime


class DriveListing(Output):
    root: DriveRoot
    path: str
    entries: list[DriveEntry]


class TrashItem(Output):
    id: str
    name: str
    path: str
    is_dir: bool
    size: int | None
    deleted_at: datetime


class UploadSession(Output):
    id: str
    dir: str
    name: str
    size: int
    chunk_size: int
    chunk_count: int
    received: list[int]
    expires_at: datetime


class PathInput(Input):
    path: str


class RenameInput(PathInput):
    name: str


class PathsInput(Input):
    paths: list[str]


class MoveInput(PathsInput):
    to: str


class ImportInput(PathInput):
    to: str = "Agent 产出"


class UploadInput(Input):
    dir: str
    name: str
    size: int = Field(ge=0)


class AttachmentInput(Input):
    file_id: str
