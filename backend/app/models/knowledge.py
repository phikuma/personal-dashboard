from datetime import date, datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.types import UTCDateTime
from app.models.common import Entity


class KnowledgeEntity(Entity, Base):
    __tablename__ = "entities"
    __table_args__ = (CheckConstraint("kind IN ('project','system','org','person','topic')"),)
    name: Mapped[str] = mapped_column(unique=True)
    kind: Mapped[str]
    aliases: Mapped[list] = mapped_column(JSON, default=list)


class TaskEntity(Base):
    __tablename__ = "task_entities"
    __table_args__ = (CheckConstraint("source IN ('llm','manual')"),)
    task_id: Mapped[str] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    entity_id: Mapped[str] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(default="llm")


class Topic(Entity, Base):
    __tablename__ = "topics"
    name: Mapped[str]
    description: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str | None]
    open_items: Mapped[list] = mapped_column(JSON, default=list)
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    summarized_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    membership_changed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class TopicEntity(Base):
    __tablename__ = "topic_entities"
    topic_id: Mapped[str] = mapped_column(
        ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True
    )
    entity_id: Mapped[str] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True
    )


class TaskTopic(Base):
    __tablename__ = "task_topics"
    __table_args__ = (CheckConstraint("source IN ('llm','manual')"),)
    task_id: Mapped[str] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    topic_id: Mapped[str] = mapped_column(
        ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(default="llm")
    rejected: Mapped[bool] = mapped_column(default=False)
    reason: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Report(Entity, Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint("kind IN ('personal','work')"),
        CheckConstraint("strftime('%w', start) = '1'"),
    )
    kind: Mapped[str]
    start: Mapped[date] = mapped_column(index=True)
    markdown: Mapped[str] = mapped_column(Text)
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), unique=True
    )
