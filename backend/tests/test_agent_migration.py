import pytest
from alembic.config import Config as AlembicConfig
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import config as app_config
from app.core.db import make_engine
from app.models import AgentRun, Task, TaskList


def test_execution_migration_and_occurrence_index(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setattr(app_config, "database_url", url)
    migration = AlembicConfig("alembic.ini")
    command.upgrade(migration, "1f3411aa1eb2")
    command.upgrade(migration, "head")
    engine = make_engine(url)
    try:
        columns = {column["name"]: column for column in inspect(engine).get_columns("agent_runs")}
        assert columns["message"]["nullable"] and columns["occurrence"]["nullable"]
        indexes = {index["name"]: index for index in inspect(engine).get_indexes("agent_runs")}
        assert indexes["uq_agent_runs_task_occurrence"]["unique"]
        assert (
            str(indexes["uq_agent_runs_task_occurrence"]["dialect_options"]["sqlite_where"])
            == "occurrence IS NOT NULL"
        )
        assert "uq_agent_runs_active_task" in indexes
        with Session(engine) as db:
            task_list = TaskList(name="收集箱", sort_key="a0")
            db.add(task_list)
            db.flush()
            task = Task(list_id=task_list.id, title="执行", sort_key="a0")
            db.add(task)
            db.flush()
            task_id = task.id
            for occurrence in (None, None, "2026-09-28", "2026-09-29"):
                db.add(
                    AgentRun(
                        task_id=task_id, kind="scheduled", status="succeeded", occurrence=occurrence
                    )
                )
            db.commit()
            db.add(
                AgentRun(
                    task_id=task_id, kind="scheduled", status="failed", occurrence="2026-09-28"
                )
            )
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
            db.add(AgentRun(task_id=task_id, kind="execute", status="queued"))
            db.commit()
            db.add(AgentRun(task_id=task_id, kind="followup", status="queued"))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
        command.downgrade(migration, "1f3411aa1eb2")
        columns = {column["name"] for column in inspect(engine).get_columns("agent_runs")}
        assert "message" not in columns and "occurrence" not in columns
        command.upgrade(migration, "head")
    finally:
        engine.dispose()
