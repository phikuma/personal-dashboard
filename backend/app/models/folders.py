from sqlalchemy.orm import Mapped

from app.core.db import Base
from app.models.common import Entity


class Folder(Entity, Base):
    __tablename__ = "folders"
    name: Mapped[str]
    sort_key: Mapped[str]
