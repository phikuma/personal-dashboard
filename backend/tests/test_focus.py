from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import FocusSession, FocusTimer
from app.services import focus


@pytest.fixture
def clock(monkeypatch):
    stamp = [datetime(2026, 9, 28, 12, tzinfo=UTC)]
    monkeypatch.setattr("app.api.focus.utcnow", lambda: stamp[0])
    monkeypatch.setattr("app.services.focus.utcnow", lambda: stamp[0])

    def move(seconds=0):
        stamp[0] += timedelta(seconds=seconds)
        return stamp[0]

    return move


def parsed(value):
    return datetime.fromisoformat(value)


def test_focus_break_chaining_and_idle(api, clock):
    start = api.post("/focus/start")
    assert start["phase"] == "focus"
    assert start["remaining_seconds"] == 1500
    clock(1510)
    timer = api.get("/focus/timer")
    assert timer["phase"] == "short_break"
    assert timer["started_at"] == start["ends_at"]
    assert timer["remaining_seconds"] == 290
    assert timer["cycle"] == 1
    session = api.get("/focus/sessions")[0]
    assert session["focus_seconds"] == 1500
    assert session["ended_at"] == start["ends_at"]
    assert session["status"] == "completed"
    clock(290)
    timer = api.get("/focus/timer")
    assert timer["phase"] == "idle"
    assert timer["cycle"] == 1
    assert timer["remaining_seconds"] is None
    assert api.post("/focus/start")["cycle"] == 0


def test_long_break_and_catch_up(api, factory, clock):
    api.patch(
        "/settings",
        pomo_focus_minutes=1,
        pomo_short_break_minutes=1,
        pomo_long_break_minutes=3,
        pomo_long_break_interval=2,
        pomo_auto_start_next=True,
    )
    start = clock()
    api.post("/focus/start")
    clock(190)
    with factory() as db:
        timer = db.get(FocusTimer, 1)
        notifications = focus.advance(db, timer, clock())
        assert notifications == ["专注完成，休息 1 分钟", "休息结束", "专注完成，休息 3 分钟"]
        assert timer.phase == "long_break"
        assert timer.started_at == start + timedelta(seconds=180)
        assert timer.ends_at == start + timedelta(seconds=360)
        assert timer.cycle == 2
        db.commit()
    clock(170)
    timer = api.get("/focus/timer")
    assert timer["phase"] == "focus"
    assert parsed(timer["started_at"]) == start + timedelta(seconds=360)
    clock(240)
    timer = api.get("/focus/timer")
    assert timer["phase"] == "long_break"
    assert timer["cycle"] == 4
    assert len(api.get("/focus/sessions")) == 4


def test_pause_resume_and_planned_duration(api, clock):
    start = api.post("/focus/start")
    clock(100)
    paused = api.post("/focus/pause")
    clock(2000)
    assert api.get("/focus/timer")["elapsed_seconds"] == 100
    assert api.get("/focus/timer")["ends_at"] == start["ends_at"]
    resumed = api.post("/focus/resume")
    assert resumed["paused_seconds"] == 2000
    assert parsed(resumed["ends_at"]) == parsed(start["ends_at"]) + timedelta(seconds=2000)
    assert resumed["remaining_seconds"] == paused["remaining_seconds"] == 1400
    api.patch("/settings", pomo_focus_minutes=7)
    clock(1400)
    assert api.get("/focus/timer")["phase"] == "short_break"
    assert api.get("/focus/sessions")[0]["focus_seconds"] == 1500


@pytest.mark.parametrize("mode,status", [("pomodoro", "abandoned"), ("stopwatch", "completed")])
@pytest.mark.parametrize("seconds", [59, 60])
def test_stop_threshold_and_paused_time(api, clock, mode, status, seconds):
    timer = api.post("/focus/start", mode=mode)
    if mode == "stopwatch":
        assert timer["ends_at"] is None
        assert timer["remaining_seconds"] is None
    clock(seconds)
    api.post("/focus/pause")
    clock(100)
    assert api.post("/focus/stop")["phase"] == "idle"
    sessions = api.get("/focus/sessions")
    assert len(sessions) == (1 if seconds == 60 else 0)
    if sessions:
        assert sessions[0]["status"] == status
        assert sessions[0]["focus_seconds"] == 60


@pytest.mark.parametrize("auto", [False, True])
def test_skip_paused_break(api, clock, auto):
    api.patch("/settings", pomo_auto_start_next=auto)
    api.post("/focus/start")
    clock(1500)
    api.post("/focus/pause")
    clock(30)
    timer = api.post("/focus/skip")
    assert timer["phase"] == ("focus" if auto else "idle")
    assert parsed(timer["started_at"]) == clock()
    assert timer["paused_at"] is None
    assert len(api.get("/focus/sessions")) == 1


def test_start_during_break_and_stop_break(api, clock):
    api.post("/focus/start")
    clock(1500)
    assert api.post("/focus/start", mode="stopwatch")["cycle"] == 1
    api.post("/focus/stop")
    assert len(api.get("/focus/sessions")) == 1
    api.post("/focus/start")
    clock(1500)
    assert api.post("/focus/stop")["phase"] == "idle"
    assert len(api.get("/focus/sessions")) == 2


def test_invalid_actions_and_input(client, api, clock):
    for name in ("pause", "resume", "stop", "skip"):
        response = client.post(f"/api/v1/focus/{name}")
        assert response.status_code == 409
        assert response.json()["detail"]
    for body in ({"mode": None}, {"mode": "invalid"}, {"unknown": 1}):
        assert client.post("/api/v1/focus/start", json=body).status_code == 422
    assert client.post("/api/v1/focus/start", json={"task_id": "missing"}).status_code == 404
    api.post("/focus/start")
    for name in ("start", "resume", "skip"):
        assert client.post(f"/api/v1/focus/{name}", json={}).status_code == 409
    api.post("/focus/pause")
    assert client.post("/api/v1/focus/pause").status_code == 409
    api.post("/focus/resume")
    clock(1800)
    # A rejected action still commits the overdue transitions.
    assert client.post("/api/v1/focus/pause").status_code == 409
    assert len(api.get("/focus/sessions")) == 1
    assert api.get("/focus/timer")["phase"] == "idle"


def test_stats_local_midnight_and_filters(api, factory, clock):
    api.patch("/settings", timezone="Asia/Shanghai")
    task = api.task("focus task")
    other = api.task("other")
    clock(4 * 3600 + 120)  # September 29, 00:02 local, still September 28 UTC.
    with factory() as db:
        for minutes, mode, status, seconds, task_id in [
            (-1, "pomodoro", "completed", 1500, task["id"]),
            (0, "pomodoro", "completed", 1500, task["id"]),
            (1, "stopwatch", "completed", 60, task["id"]),
            (1, "pomodoro", "abandoned", 60, task["id"]),
            (1, "pomodoro", "completed", 60, other["id"]),
        ]:
            stamp = datetime(2026, 9, 28, 16, tzinfo=UTC) + timedelta(minutes=minutes)
            db.add(
                FocusSession(
                    task_id=task_id,
                    mode=mode,
                    started_at=stamp,
                    ended_at=stamp + timedelta(seconds=seconds),
                    focus_seconds=seconds,
                    status=status,
                )
            )
        db.commit()
    assert api.get("/focus/stats") == {
        "today_pomos": 2,
        "today_focus_seconds": 1620,
        "task_pomos": None,
        "task_focus_seconds": None,
    }
    stats = api.get("/focus/stats", task_id=task["id"])
    assert stats["task_pomos"] == 2
    assert stats["task_focus_seconds"] == 3060
    sessions = api.get("/focus/sessions", task_id=task["id"], limit=2)
    assert len(sessions) == 2
    assert all(row["task_title"] == "focus task" for row in sessions)
    assert sessions[0]["started_at"] >= sessions[1]["started_at"]


def test_bark_transitions_failure_and_task_title(api, clock, monkeypatch, config):
    send = Mock(side_effect=[RuntimeError("offline"), None])
    monkeypatch.setattr("app.services.bark.send", send)
    api.patch("/settings", bark_url="https://api.day.app/test")
    task = api.task("write tests")
    api.post("/focus/start", task_id=task["id"])
    clock(1800)
    assert api.get("/focus/timer")["phase"] == "idle"
    assert send.call_count == 2
    send.assert_called_with(
        "https://api.day.app/test",
        "write tests",
        "休息结束",
        config.public_base_url,
        group="focus",
        path="/focus",
    )
    api.get("/focus/timer")
    assert send.call_count == 2
    api.post("/focus/start")
    clock(1500)
    api.get("/focus/timer")
    assert send.call_args.args[1] == "番茄专注"


def test_bark_unconfigured_and_payload(api, clock, monkeypatch):
    post = Mock(
        return_value=httpx.Response(200, request=httpx.Request("POST", "https://api.day.app/test"))
    )
    monkeypatch.setattr("app.services.bark.httpx.post", post)
    api.post("/focus/start")
    clock(1500)
    api.get("/focus/timer")
    post.assert_not_called()
    api.patch("/settings", bark_url="https://api.day.app/test")
    api.post("/focus/skip")
    assert post.call_args.kwargs["json"] == {
        "title": "番茄专注",
        "body": "休息结束",
        "group": "focus",
        "level": "timeSensitive",
    }


def test_task_purge_sets_null(api, clock):
    task = api.task("deleted")
    api.post("/focus/start", task_id=task["id"])
    clock(1500)
    assert api.get("/focus/timer")["task_title"] == "deleted"
    api.delete(f"/tasks/{task['id']}")
    api.delete("/trash")
    assert api.get("/focus/timer")["task_id"] is None
    session = api.get("/focus/sessions")[0]
    assert session["task_id"] is None
    assert session["task_title"] is None


def test_scheduler_rearms_and_removes(api, client, factory, config, clock):
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.start(paused=True)
    client.app.state.scheduler = scheduler
    try:
        timer = api.post("/focus/start")
        assert scheduler.get_job("focus-transition").next_run_time == parsed(timer["ends_at"])
        api.post("/focus/pause")
        assert scheduler.get_job("focus-transition") is None
        clock(30)
        timer = api.post("/focus/resume")
        assert scheduler.get_job("focus-transition").next_run_time == parsed(timer["ends_at"])
        clock(1500)
        focus.tick(factory, config, scheduler, clock())
        timer = api.get("/focus/timer")
        assert timer["phase"] == "short_break"
        assert scheduler.get_job("focus-transition").next_run_time == parsed(timer["ends_at"])
        clock(300)
        focus.tick(factory, config, scheduler, clock())
        assert scheduler.get_job("focus-transition") is None
        api.post("/focus/start", mode="stopwatch")
        assert scheduler.get_job("focus-transition") is None
    finally:
        client.app.state.scheduler = None
        scheduler.shutdown()


def test_restart_catches_up_and_rearms(api, factory, config, clock, monkeypatch):
    api.post("/focus/start")
    clock(1500)
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.start(paused=True)
    monkeypatch.setattr("app.main.start_scheduler", lambda *_: scheduler)
    config.scheduler_enabled = True
    with TestClient(create_app(config, factory)) as restarted:
        assert restarted.app.state.scheduler is scheduler
        with factory() as db:
            timer = db.get(FocusTimer, 1)
            assert timer.phase == "short_break"
            assert scheduler.get_job("focus-transition").next_run_time == timer.ends_at
        assert len(restarted.get("/api/v1/focus/sessions").json()) == 1
