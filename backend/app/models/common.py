from datetime import datetime

from sqlalchemy.orm import Mapped, mapped_column

from app.core.ids import new_id
from app.core.types import UTCDateTime, utcnow


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow)


class Entity(Timestamps):
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
