from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.types import UTCDateTime
from app.models.common import Entity


class TaskList(Entity, Base):
    __tablename__ = "lists"
    __table_args__ = (
        CheckConstraint("knowledge_scope IN ('work', 'personal', 'excluded')"),
        CheckConstraint("view_mode IN ('list', 'kanban')"),
        Index("uq_lists_inbox", "is_inbox", unique=True, sqlite_where=text("is_inbox = 1")),
        CheckConstraint("NOT is_inbox OR (deleted_at IS NULL AND archived_at IS NULL)"),
    )
    folder_id: Mapped[str | None] = mapped_column(
        ForeignKey("folders.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str]
    color: Mapped[str | None]
    is_inbox: Mapped[bool] = mapped_column(default=False)
    view_mode: Mapped[str] = mapped_column(default="list")
    knowledge_scope: Mapped[str] = mapped_column(default="work", server_default="work")
    sort_key: Mapped[str]
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
