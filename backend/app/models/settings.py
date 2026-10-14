from sqlalchemy import CheckConstraint, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.common import Timestamps


class Settings(Timestamps, Base):
    __tablename__ = "settings"
    __table_args__ = (CheckConstraint("id = 1"),)
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    timezone: Mapped[str] = mapped_column(default="Asia/Shanghai")
    bark_url: Mapped[str | None]
    pomo_focus_minutes: Mapped[int] = mapped_column(default=25)
    pomo_short_break_minutes: Mapped[int] = mapped_column(default=5)
    pomo_long_break_minutes: Mapped[int] = mapped_column(default=15)
    pomo_long_break_interval: Mapped[int] = mapped_column(default=4)
    pomo_auto_start_next: Mapped[bool] = mapped_column(default=False)
    report_template_personal: Mapped[str | None] = mapped_column(Text)
    report_template_work: Mapped[str | None] = mapped_column(Text)
    # Passport badge (§8.10); empty profile fields fall back to the badge's own defaults.
    badge_name: Mapped[str | None]
    badge_title: Mapped[str | None]
    badge_org: Mapped[str | None]
    badge_url: Mapped[str | None]
    badge_status: Mapped[str] = mapped_column(default="available")
