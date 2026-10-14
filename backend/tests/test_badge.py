import json
from datetime import UTC, datetime

import pytest
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, inspect

from alembic import command
from app.core.config import config as app_config

NOW = datetime(2026, 10, 14, 4, 0, tzinfo=UTC)  # 12:00 in Shanghai


@pytest.fixture(autouse=True)
def frozen(monkeypatch):
    monkeypatch.setattr("app.services.badge.utcnow", lambda: NOW)
    monkeypatch.setattr("app.services.views.utcnow", lambda: NOW)


def snapshot(client, etag=None):
    headers = {"If-None-Match": f'"{etag}"'} if etag else {}
    response = client.get("/api/v1/badge/snapshot", headers=headers)
    return response


def body(client):
    response = snapshot(client)
    assert response.status_code == 200, response.text
    data = response.json()
    assert response.headers["etag"] == f'"{data["etag"]}"'
    return data


def ops(client, *items):
    response = client.post("/api/v1/badge/ops", json={"ops": list(items)})
    assert response.status_code == 200, response.text
    return response.json()["accepted"]


def done(op_id, task_id, value=True):
    return {"op_id": op_id, "type": "todo.done", "at": 0, "id": task_id, "done": value}


def test_snapshot_lists_today_by_priority(client, api):
    overdue = api.task("逾期的事", due_date="2026-10-13")
    high = api.task("今天要紧", due_date="2026-10-14", priority=5)
    low = api.task("today low", due_date="2026-10-14", priority=1)
    api.task("tomorrow", due_date="2026-10-15")
    api.task("no date")
    api.task("sub", parent_id=high["id"], due_date="2026-10-14")
    api.patch(f"/tasks/{api.task('closed', due_date='2026-10-14')['id']}", status="done")

    data = body(client)
    assert [t["id"] for t in data["todos"]] == [high["id"], low["id"], overdue["id"]]
    assert data["todos"][0] == {
        "id": high["id"],
        "title": "今天要紧",
        "done": False,
        "due": int(datetime(2026, 10, 14, tzinfo=UTC).timestamp()),
    }
    assert data["tz_min"] == 480
    assert data["status"] == {"key": "available", "text": "Available", "until": None}
    assert [s["key"] for s in data["statuses"]] == [
        "available",
        "focus",
        "meeting",
        "lunch",
        "away",
    ]
    assert data["profile"] == {"name": "", "title": "", "org": "", "url": ""}


def test_profile_from_settings_and_etag(client, api):
    first = body(client)
    assert snapshot(client, first["etag"]).status_code == 304

    api.patch(
        "/settings", badge_name="Gary He", badge_title="Ops Dept", badge_url="https://x.example/g"
    )
    second = body(client)
    assert second["etag"] != first["etag"]
    assert second["profile"]["name"] == "Gary He"
    assert second["profile"]["title"] == "Ops Dept"
    assert snapshot(client, first["etag"]).status_code == 200
    assert snapshot(client, second["etag"]).status_code == 304


def test_focus_overrides_status(client, api, monkeypatch):
    monkeypatch.setattr("app.api.focus.utcnow", lambda: NOW)
    monkeypatch.setattr("app.services.focus.utcnow", lambda: NOW)
    api.patch("/settings", badge_status="meeting")
    assert body(client)["status"]["key"] == "meeting"

    timer = api.post("/focus/start")
    status = body(client)["status"]
    assert status["key"] == "focus"
    assert status["until"] == int(datetime.fromisoformat(timer["ends_at"]).timestamp())

    api.post("/focus/pause")
    assert body(client)["status"]["key"] == "meeting"


def test_limits_fit_the_badge(client, api):
    for i in range(25):
        api.task(
            "很长的中文任务标题" * 5 + str(i), due_date="2026-10-14", priority=5 if i < 3 else 0
        )
    data = body(client)
    raw = snapshot(client).content
    assert len(raw) <= 4096
    assert 0 < len(data["todos"]) <= 20
    assert all(len(t["title"].encode()) <= 69 for t in data["todos"])
    assert json.loads(raw)["etag"] == data["etag"]


def test_ops_are_applied_once(client, api):
    task = api.task("write report", due_date="2026-10-14")
    assert ops(client, done("aaaaaaaaaaaaaaaa", task["id"])) == ["aaaaaaaaaaaaaaaa"]
    assert api.get(f"/tasks/{task['id']}")["status"] == "done"
    assert body(client)["todos"] == []

    # Reopened on the web; the same op arriving again (second phone, lost ack) is not re-applied.
    api.patch(f"/tasks/{task['id']}", status="open")
    assert ops(client, done("aaaaaaaaaaaaaaaa", task["id"])) == ["aaaaaaaaaaaaaaaa"]
    assert api.get(f"/tasks/{task['id']}")["status"] == "open"

    # Unticking on the badge reopens.
    ops(client, done("bbbbbbbbbbbbbbbb", task["id"]))
    ops(client, done("cccccccccccccccc", task["id"], value=False))
    assert api.get(f"/tasks/{task['id']}")["status"] == "open"


def test_repeating_task_advances(client, api):
    task = api.task("daily standup", due_date="2026-10-14", repeat_rule="FREQ=DAILY")
    ops(client, done("dddddddddddddddd", task["id"]))
    after = api.get(f"/tasks/{task['id']}")
    assert after["status"] == "open"
    assert after["due_date"] == "2026-10-15"


def test_status_and_unknown_ops_are_accepted(client, api):
    accepted = ops(
        client,
        {"op_id": "eeeeeeeeeeeeeeee", "type": "status.set", "at": 0, "key": "lunch"},
        {"op_id": "ffffffffffffffff", "type": "status.set", "at": 0, "key": "nap"},
        done("1111111111111111", "no-such-task"),
        {"op_id": "2222222222222222", "type": "future.thing"},
        {"type": "todo.done"},  # no op_id: nothing to acknowledge
    )
    assert accepted == [
        "eeeeeeeeeeeeeeee",
        "ffffffffffffffff",
        "1111111111111111",
        "2222222222222222",
    ]
    assert body(client)["status"]["key"] == "lunch"
    assert api.get("/settings")["badge_status"] == "lunch"


def test_badge_migration_round_trip(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setattr(app_config, "database_url", url)
    migration = AlembicConfig("alembic.ini")
    command.upgrade(migration, "a7c4e9d2b815")
    command.upgrade(migration, "b9d1e4c7a3f2")
    tables = inspect(create_engine(url))
    assert "badge_ops" in tables.get_table_names()
    assert {"badge_name", "badge_status"} <= {c["name"] for c in tables.get_columns("settings")}
    command.downgrade(migration, "a7c4e9d2b815")
    tables = inspect(create_engine(url))
    assert "badge_ops" not in tables.get_table_names()
    assert "badge_status" not in {c["name"] for c in tables.get_columns("settings")}
    assert any("id = 1" in c["sqltext"] for c in tables.get_check_constraints("settings"))
