from sqlalchemy import Column, ForeignKey, Table
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.common import Entity

task_tags = Table(
    "task_tags",
    Base.metadata,
    Column("task_id", ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


class Tag(Entity, Base):
    __tablename__ = "tags"
    name: Mapped[str] = mapped_column(unique=True)
    color: Mapped[str | None]
    sort_key: Mapped[str]
