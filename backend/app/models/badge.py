from datetime import datetime

from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.types import UTCDateTime, utcnow


class BadgeOp(Base):
    """Offline operations already applied from the badge, keyed by op_id (§8.10)."""

    __tablename__ = "badge_ops"
    op_id: Mapped[str] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
