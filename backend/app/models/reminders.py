from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.types import UTCDateTime
from app.models.common import Entity


class Reminder(Entity, Base):
    __tablename__ = "reminders"
    __table_args__ = (CheckConstraint("(offset_minutes IS NULL) != (fire_at IS NULL)"),)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    offset_minutes: Mapped[int | None]
    fire_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    next_fire_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
