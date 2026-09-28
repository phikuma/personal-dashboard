import pytest
from alembic.config import Config as AlembicConfig
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import config as app_config
from app.core.db import make_engine
from app.core.types import utcnow
from app.models import DriveFile, Task, TaskAttachment, TaskList, UploadSession


def test_drive_migration_constraints_and_downgrade(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setattr(app_config, "database_url", url)
    migration = AlembicConfig("alembic.ini")
    command.upgrade(migration, "b23c5a8fece6")
    command.upgrade(migration, "c71d92e4af08")
    command.upgrade(migration, "head")
    engine = make_engine(url)
    try:
        indexes = {index["name"]: index for index in inspect(engine).get_indexes("files")}
        assert indexes["uq_files_live_path"]["unique"]
        assert str(indexes["uq_files_live_path"]["dialect_options"]["sqlite_where"]) == (
            "deleted_at IS NULL"
        )
        assert {"ix_files_deleted_at", "ix_files_trash_key"} <= indexes.keys()
        with Session(engine) as db:
            task_list = TaskList(name="test", sort_key="a0")
            db.add(task_list)
            db.flush()
            task = Task(list_id=task_list.id, title="task", sort_key="a0")
            values = dict(path="file", is_dir=False, size=0, mtime=utcnow(), inode=1)
            live = DriveFile(**values)
            trashed = DriveFile(**values, deleted_at=utcnow(), trash_key="old")
            upload = UploadSession(
                dir="", name="file", size=0, chunk_size=10, received=[], expires_at=utcnow()
            )
            db.add_all([task, live, trashed, upload])
            db.commit()
            db.add(DriveFile(**values))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
            attachment = dict(task_id=task.id, file_id=live.id)
            db.add(TaskAttachment(**attachment))
            db.commit()
            db.add(TaskAttachment(**attachment))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
            db.delete(live)
            db.commit()
            assert list(db.scalars(select(TaskAttachment))) == []
            db.add(TaskAttachment(task_id=task.id, file_id=trashed.id))
            db.commit()
            db.delete(task)
            db.commit()
            assert list(db.scalars(select(TaskAttachment))) == []
        command.downgrade(migration, "b23c5a8fece6")
        assert not {"files", "task_attachments", "upload_sessions"} & set(
            inspect(engine).get_table_names()
        )
        command.upgrade(migration, "head")
        assert {"files", "task_attachments", "upload_sessions"} <= set(
            inspect(engine).get_table_names()
        )
    finally:
        engine.dispose()
