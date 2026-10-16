from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.types import UTCDateTime
from app.models.common import Entity, Timestamps


class AgentRun(Entity, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        Index(
            "uq_agent_runs_active_knowledge",
            "kind",
            unique=True,
            sqlite_where=text(
                "kind = 'knowledge' AND status IN ('queued','running','waiting_auth')"
            ),
        ),
        Index(
            "uq_agent_runs_active_report",
            "message",
            "occurrence",
            unique=True,
            sqlite_where=text("kind = 'report' AND status IN ('queued','running','waiting_auth')"),
        ),
        Index(
            "uq_agent_runs_active_conversation",
            "conversation_id",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running', 'waiting_auth')"),
        ),
        CheckConstraint(
            "kind IN ('refine', 'triage', 'execute', 'followup', 'scheduled', 'deliver', "
            "'knowledge', 'report', 'chat')"
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'waiting_auth', 'succeeded', 'failed', 'cancelled')"
        ),
        Index("ix_agent_runs_status_created_at", "status", "created_at"),
        Index(
            "uq_agent_runs_task_occurrence",
            "task_id",
            "occurrence",
            unique=True,
            sqlite_where=text("occurrence IS NOT NULL"),
        ),
        Index(
            "uq_agent_runs_active_task",
            "task_id",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running', 'waiting_auth')"),
        ),
    )
    task_id: Mapped[str | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(default="refine")
    status: Mapped[str] = mapped_column(default="queued")
    prompt: Mapped[str] = mapped_column(Text, default="")
    message: Mapped[str | None] = mapped_column(Text)
    occurrence: Mapped[str | None]
    progress: Mapped[dict | None] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON)
    thread_id: Mapped[str | None]
    error: Mapped[str | None] = mapped_column(Text)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Conversation(Entity, Base):
    """A chat on the web page; each message is a `chat` run on its Codex thread (§9.12)."""

    __tablename__ = "conversations"
    title: Mapped[str]
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"))
    thread_id: Mapped[str | None]


class AgentRuntime(Timestamps, Base):
    __tablename__ = "agent_runtime"
    __table_args__ = (
        CheckConstraint("id = 1"),
        CheckConstraint("auth_state IN ('unknown', 'ok', 'waiting_auth')"),
        CheckConstraint(
            "login_state IN ('idle', 'requested', 'waiting_user', 'succeeded', 'failed')"
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    auth_state: Mapped[str] = mapped_column(default="unknown")
    account_email: Mapped[str | None]
    login_state: Mapped[str] = mapped_column(default="idle")
    login_url: Mapped[str | None]
    login_code: Mapped[str | None]
    login_error: Mapped[str | None]
    auth_alerted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
