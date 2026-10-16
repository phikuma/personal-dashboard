from alembic.config import Config as AlembicConfig
from sqlalchemy import MetaData, Table, text

from alembic import command
from app.core.config import config as app_config
from app.core.db import make_engine
from app.core.types import utcnow


def test_analysed_tasks_go_back_to_the_user(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setattr(app_config, "database_url", url)
    migration = AlembicConfig("alembic.ini")
    command.upgrade(migration, "e6a10b3c942f")
    engine = make_engine(url)
    try:
        metadata = MetaData()
        lists = Table("lists", metadata, autoload_with=engine)
        tasks = Table("tasks", metadata, autoload_with=engine)
        runs = Table("agent_runs", metadata, autoload_with=engine)
        now = utcnow().replace(tzinfo=None)
        stamps = dict(created_at=now, updated_at=now)
        base = dict(
            list_id="inbox",
            content="",
            status="open",
            priority=0,
            is_all_day=True,
            repeat_from="due",
            sort_key="a0",
            **stamps,
        )
        with engine.begin() as connection:
            connection.execute(
                lists.insert(),
                dict(
                    id="inbox",
                    name="收集箱",
                    sort_key="a0",
                    is_inbox=True,
                    view_mode="list",
                    **stamps,
                ),
            )
            for id, assignee, state, rule in (
                ("analysed", "agent", "awaiting_decision", None),
                ("analysing", "agent", "triaging", None),
                ("cancelled", "agent", None, None),
                ("executed", "agent", "awaiting_review", None),
                ("reviewed", "agent", None, None),
                ("scheduled", "agent", None, "FREQ=DAILY"),
            ):
                due = {"due_date": now.date()} if rule else {}
                connection.execute(
                    tasks.insert(),
                    dict(
                        id=id,
                        title=id,
                        assignee=assignee,
                        agent_state=state,
                        repeat_rule=rule,
                        **due,
                        **base,
                    ),
                )
            for id, task, kind, status in (
                ("r1", "analysed", "triage", "succeeded"),
                ("r2", "analysing", "triage", "queued"),
                ("r3", "executed", "execute", "succeeded"),
                ("r4", "reviewed", "triage", "succeeded"),
                ("r5", "reviewed", "execute", "succeeded"),
            ):
                connection.execute(
                    runs.insert(),
                    dict(
                        id=id,
                        task_id=task,
                        kind=kind,
                        status=status,
                        prompt="",
                        cancel_requested=False,
                        **stamps,
                    ),
                )
        # Up to the last revision that still has the hand-over columns.
        command.upgrade(migration, "b9d1e4c7a3f2")
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT id, assignee, agent_state FROM tasks"))
            assert {id: (assignee, state) for id, assignee, state in rows} == {
                "analysed": ("me", None),
                "analysing": ("me", None),
                "cancelled": ("me", None),
                "executed": ("agent", "awaiting_review"),
                "reviewed": ("agent", None),
                "scheduled": ("agent", None),
            }
            queued = connection.execute(
                text("SELECT status, finished_at FROM agent_runs WHERE id = 'r2'")
            )
            status, finished = queued.one()
            assert status == "cancelled" and finished is not None
        with engine.begin() as connection:
            connection.execute(
                runs.insert(),
                dict(
                    id="r6",
                    task_id="analysed",
                    kind="refine",
                    status="queued",
                    prompt="",
                    cancel_requested=False,
                    **stamps,
                ),
            )
        with engine.begin() as connection:
            connection.execute(
                runs.insert(),
                dict(
                    id="r7",
                    task_id="executed",
                    kind="deliver",
                    status="succeeded",
                    prompt="",
                    cancel_requested=False,
                    **stamps,
                ),
            )
        command.downgrade(migration, "e6a10b3c942f")
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM agent_runs")) == 5
    finally:
        engine.dispose()
