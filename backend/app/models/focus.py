from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.types import UTCDateTime, utcnow
from app.models.common import Entity, Timestamps


class FocusTimer(Timestamps, Base):
    __tablename__ = "focus_timer"
    __table_args__ = (
        CheckConstraint("id = 1"),
        CheckConstraint("mode IN ('pomodoro', 'stopwatch')"),
        CheckConstraint("phase IN ('idle', 'focus', 'short_break', 'long_break')"),
    )
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    mode: Mapped[str] = mapped_column(default="pomodoro")
    phase: Mapped[str] = mapped_column(default="idle")
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    paused_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    paused_seconds: Mapped[int] = mapped_column(default=0)
    cycle: Mapped[int] = mapped_column(default=0)


class FocusSession(Entity, Base):
    __tablename__ = "focus_sessions"
    __table_args__ = (
        CheckConstraint("mode IN ('pomodoro', 'stopwatch')"),
        CheckConstraint("status IN ('completed', 'abandoned')"),
    )
    task_id: Mapped[str | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), index=True
    )
    mode: Mapped[str]
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    ended_at: Mapped[datetime] = mapped_column(UTCDateTime())
    focus_seconds: Mapped[int]
    status: Mapped[str]
