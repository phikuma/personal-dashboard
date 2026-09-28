from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.types import UTCDateTime
from app.models.common import Entity


class DriveFile(Entity, Base):
    __tablename__ = "files"
    __table_args__ = (
        Index("uq_files_live_path", "path", unique=True, sqlite_where=text("deleted_at IS NULL")),
    )
    path: Mapped[str]
    is_dir: Mapped[bool]
    size: Mapped[int | None]
    mime: Mapped[str | None]
    mtime: Mapped[datetime] = mapped_column(UTCDateTime())
    inode: Mapped[int] = mapped_column(index=True)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    trash_key: Mapped[str | None] = mapped_column(index=True)


class TaskAttachment(Entity, Base):
    __tablename__ = "task_attachments"
    __table_args__ = (UniqueConstraint("task_id", "file_id"),)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[str] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), index=True)


class UploadSession(Entity, Base):
    __tablename__ = "upload_sessions"
    dir: Mapped[str]
    name: Mapped[str]
    size: Mapped[int]
    chunk_size: Mapped[int]
    received: Mapped[list[int]] = mapped_column(JSON, default=list)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
