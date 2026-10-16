from datetime import date, datetime

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.core.types import UTCDateTime
from app.models.common import Entity
from app.models.reminders import Reminder
from app.models.tags import Tag, task_tags


class Task(Entity, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'done', 'wont_do')"),
        CheckConstraint("priority IN (0, 1, 3, 5)"),
        CheckConstraint("repeat_from IN ('due', 'completion')"),
        CheckConstraint("assignee IN ('me', 'agent')"),
        CheckConstraint("parent_id IS NULL OR section_id IS NULL"),
        CheckConstraint(
            "(is_all_day AND start_at IS NULL AND due_at IS NULL) OR "
            "(NOT is_all_day AND start_date IS NULL AND due_date IS NULL)"
        ),
    )
    list_id: Mapped[str] = mapped_column(ForeignKey("lists.id", ondelete="CASCADE"), index=True)
    section_id: Mapped[str | None] = mapped_column(
        ForeignKey("sections.id", ondelete="SET NULL"), index=True
    )
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str]
    content: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default="open", index=True)
    priority: Mapped[int] = mapped_column(default=0)
    is_all_day: Mapped[bool] = mapped_column(default=True)
    start_date: Mapped[date | None]
    due_date: Mapped[date | None] = mapped_column(index=True)
    start_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    timezone: Mapped[str | None]
    repeat_rule: Mapped[str | None]
    repeat_from: Mapped[str] = mapped_column(default="due")
    sort_key: Mapped[str]
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # Unused since the agent stopped taking tasks over; dropping it means rebuilding `tasks`,
    # which cascades deletes into its children under SQLite's foreign keys.
    assignee: Mapped[str] = mapped_column(default="me")
    knowledge_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    estimated_pomos: Mapped[int | None]
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    tags: Mapped[list[Tag]] = relationship(secondary=task_tags, lazy="selectin")
    reminders: Mapped[list[Reminder]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", passive_deletes=True
    )
