from datetime import datetime

from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.types import UTCDateTime
from app.models.common import Entity


class IcsFeed(Entity, Base):
    __tablename__ = "ics_feeds"
    name: Mapped[str]
    token: Mapped[str] = mapped_column(unique=True, index=True)
    filters: Mapped[dict] = mapped_column(JSON)
    last_accessed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
