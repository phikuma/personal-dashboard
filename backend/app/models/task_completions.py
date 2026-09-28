from datetime import date, datetime

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.types import UTCDateTime
from app.models.common import Entity


class TaskCompletion(Entity, Base):
    __tablename__ = "task_completions"
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    occurrence: Mapped[date]
    completed_at: Mapped[datetime] = mapped_column(UTCDateTime())
