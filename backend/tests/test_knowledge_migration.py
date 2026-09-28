from datetime import date

import pytest
from alembic.config import Config as AlembicConfig
from sqlalchemy import MetaData, Table, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import config as app_config
from app.core.db import make_engine
from app.core.types import utcnow
from app.models import (
    AgentRun,
    KnowledgeEntity,
    Report,
    Task,
    TaskEntity,
    TaskList,
    TaskTopic,
    Topic,
    TopicEntity,
)


def test_knowledge_migration_preserves_rows_constraints_and_downgrade(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setattr(app_config, "database_url", url)
    migration = AlembicConfig("alembic.ini")
    command.upgrade(migration, "c71d92e4af08")
    engine = make_engine(url)
    try:
        metadata = MetaData()
        lists = Table("lists", metadata, autoload_with=engine)
        tasks = Table("tasks", metadata, autoload_with=engine)
        runs = Table("agent_runs", metadata, autoload_with=engine)
        now = utcnow().replace(tzinfo=None)
        with engine.begin() as connection:
            connection.execute(
                lists.insert(),
                dict(
                    id="inbox",
                    name="收集箱",
                    sort_key="a0",
                    is_inbox=True,
                    view_mode="list",
                    created_at=now,
                    updated_at=now,
                ),
            )
            connection.execute(
                tasks.insert(),
                dict(
                    id="task",
                    list_id="inbox",
                    title="旧任务",
                    content="",
                    status="open",
                    priority=0,
                    is_all_day=True,
                    repeat_from="due",
                    sort_key="a0",
                    assignee="me",
                    created_at=now,
                    updated_at=now,
                ),
            )
            connection.execute(
                runs.insert(),
                dict(
                    id="run",
                    task_id="task",
                    kind="triage",
                    status="succeeded",
                    prompt="保留",
                    cancel_requested=False,
                    created_at=now,
                    updated_at=now,
                ),
            )
        command.upgrade(migration, "head")
        with Session(engine) as db:
            assert db.get(TaskList, "inbox").knowledge_scope == "personal"
            assert db.get(Task, "task").title == "旧任务"
            assert db.get(AgentRun, "run").prompt == "保留"
            assert db.get(Task, "task").knowledge_at is None
            entity = KnowledgeEntity(name="实体", kind="project")
            topic = Topic(name="主题")
            db.add_all([entity, topic])
            db.flush()
            db.add_all(
                [
                    TaskEntity(task_id="task", entity_id=entity.id),
                    TopicEntity(topic_id=topic.id, entity_id=entity.id),
                    TaskTopic(task_id="task", topic_id=topic.id),
                ]
            )
            run = AgentRun(kind="knowledge", message="refresh")
            db.add(run)
            db.commit()
            db.add(AgentRun(kind="knowledge", message="incremental"))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
            db.add(Report(kind="work", start=date(2026, 9, 29), markdown="非法"))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
            db.delete(entity)
            db.commit()
            assert list(db.scalars(select(TaskEntity))) == []
            assert list(db.scalars(select(TopicEntity))) == []
            db.delete(topic)
            db.commit()
            assert list(db.scalars(select(TaskTopic))) == []
            db.add(Report(kind="work", start=date(2026, 9, 28), markdown="周报", run_id=run.id))
            db.commit()
            db.delete(run)
            db.commit()
            assert db.scalar(select(Report)).run_id is None
        command.downgrade(migration, "c71d92e4af08")
        assert "entities" not in inspect(engine).get_table_names()
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT title FROM tasks WHERE id = 'task'")) == "旧任务"
            assert (
                connection.scalar(text("SELECT prompt FROM agent_runs WHERE id = 'run'")) == "保留"
            )
            assert list(connection.execute(text("PRAGMA foreign_key_check"))) == []
        command.upgrade(migration, "head")
    finally:
        engine.dispose()
