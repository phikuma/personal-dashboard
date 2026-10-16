import json

from alembic.config import Config as AlembicConfig
from sqlalchemy import MetaData, Table, inspect, text

from alembic import command
from app.core.config import config as app_config
from app.core.db import make_engine
from app.core.types import utcnow


def test_hand_over_state_goes_and_children_survive(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setattr(app_config, "database_url", url)
    migration = AlembicConfig("alembic.ini")
    command.upgrade(migration, "b9d1e4c7a3f2")
    engine = make_engine(url)
    try:
        metadata = MetaData()
        lists, tasks, runs, reminders, feeds = (
            Table(name, metadata, autoload_with=engine)
            for name in ("lists", "tasks", "agent_runs", "reminders", "ics_feeds")
        )
        now = utcnow().replace(tzinfo=None)
        stamps = dict(created_at=now, updated_at=now)
        with engine.begin() as connection:
            connection.execute(
                lists.insert(),
                dict(
                    id="inbox",
                    name="收集箱",
                    sort_key="a0",
                    is_inbox=True,
                    view_mode="list",
                    knowledge_scope="personal",
                    **stamps,
                ),
            )
            for id, state, rule in (
                ("handed", "awaiting_review", None),
                ("scheduled", None, "FREQ=DAILY"),
            ):
                connection.execute(
                    tasks.insert(),
                    dict(
                        id=id,
                        list_id="inbox",
                        title=id,
                        content="",
                        status="open",
                        priority=0,
                        is_all_day=True,
                        due_date=now.date(),
                        repeat_rule=rule,
                        repeat_from="due",
                        sort_key="a0",
                        assignee="agent",
                        agent_state=state,
                        codex_thread_id="thread",
                        **stamps,
                    ),
                )
            connection.execute(
                reminders.insert(),
                dict(id="rem", task_id="handed", offset_minutes=0, **stamps),
            )
            refined = {"summary": "s", "handoff": {"suggested": True, "reason": "r"}}
            for id, task, kind, status, result in (
                ("done", "handed", "execute", "succeeded", {"summary": "旧的接力"}),
                ("queued", "scheduled", "scheduled", "queued", None),
                ("refined", "handed", "refine", "succeeded", refined),
            ):
                connection.execute(
                    runs.insert(),
                    dict(
                        id=id,
                        task_id=task,
                        kind=kind,
                        status=status,
                        prompt="",
                        result=result,
                        cancel_requested=False,
                        commit_before="abc",
                        **stamps,
                    ),
                )
            connection.execute(
                feeds.insert(),
                dict(
                    id="feed",
                    name="日历",
                    token="t",
                    filters={"list_ids": [], "assignee": "agent", "include_done": False},
                    **stamps,
                ),
            )
        command.upgrade(migration, "head")
        columns = {c["name"] for c in inspect(engine).get_columns("tasks")}
        assert not {"agent_state", "codex_thread_id"} & columns
        columns = {c["name"] for c in inspect(engine).get_columns("agent_runs")}
        assert not {"commit_before", "commit_after"} & columns
        with engine.connect() as connection:
            assert set(connection.execute(text("SELECT assignee FROM tasks")).scalars()) == {"me"}
            assert connection.scalar(text("SELECT count(*) FROM reminders")) == 1
            statuses = dict(connection.execute(text("SELECT id, status FROM agent_runs")).all())
            assert statuses == {"done": "succeeded", "queued": "cancelled", "refined": "succeeded"}
            result = connection.scalar(text("SELECT result FROM agent_runs WHERE id = 'refined'"))
            assert json.loads(result) == {"summary": "s"}
            filters = connection.scalar(text("SELECT filters FROM ics_feeds"))
            assert json.loads(filters) == {"list_ids": [], "include_done": False}
        command.downgrade(migration, "b9d1e4c7a3f2")
        columns = {c["name"] for c in inspect(engine).get_columns("tasks")}
        assert {"agent_state", "codex_thread_id"} <= columns
    finally:
        engine.dispose()
