from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx

from app.models import Reminder
from app.services.scheduler import reminder_tick, start_scheduler


def test_reminder_anchors_and_timezone(api):
    day = api.task(
        start_date="2026-09-29", due_date="2026-10-01", reminders=[{"offset_minutes": 30}]
    )
    assert day["reminders"][0]["next_fire_at"] == "2026-09-29T00:30:00Z"
    due_only = api.task(due_date="2026-09-29", reminders=[{"offset_minutes": 0}])
    assert due_only["reminders"][0]["next_fire_at"] == "2026-09-29T01:00:00Z"
    timed = api.task(
        is_all_day=False,
        start_at="2026-09-29T08:00:00+08:00",
        due_at="2026-09-29T09:00:00+08:00",
        reminders=[{"offset_minutes": 15}],
    )
    assert timed["reminders"][0]["next_fire_at"] == "2026-09-28T23:45:00Z"
    no_date = api.task(reminders=[{"offset_minutes": 5}])
    assert no_date["reminders"][0]["next_fire_at"] is None
    absolute = api.task(due_date="2026-09-29", reminders=[{"fire_at": "2026-09-29T08:00:00+08:00"}])
    assert absolute["reminders"][0]["fire_at"] == "2026-09-29T00:00:00Z"
    assert absolute["reminders"][0]["next_fire_at"] == "2026-09-29T00:00:00Z"
    api.patch("/settings", timezone="America/New_York")
    assert api.get(f"/tasks/{day['id']}")["reminders"][0]["next_fire_at"] == "2026-09-29T12:30:00Z"
    assert (
        api.get(f"/tasks/{timed['id']}")["reminders"][0]["next_fire_at"] == "2026-09-28T23:45:00Z"
    )
    api.delete(f"/tasks/{day['id']}")
    assert api.get(f"/tasks/{day['id']}")["reminders"][0]["next_fire_at"] is None
    api.post(f"/tasks/{day['id']}/restore")
    assert api.get(f"/tasks/{day['id']}")["reminders"][0]["next_fire_at"] == "2026-09-29T12:30:00Z"


def test_tick_sends_once_and_deeplink(api, factory, config, monkeypatch):
    api.patch("/settings", bark_url="https://api.day.app/test")
    config.public_base_url = "https://todo.example/"
    task = api.task(
        "push title",
        content="body",
        due_date="2020-01-01",
        reminders=[{"fire_at": "2020-01-01T00:00:00Z"}],
    )
    post = Mock(
        return_value=httpx.Response(200, request=httpx.Request("POST", "https://api.day.app/test"))
    )
    monkeypatch.setattr("app.services.bark.httpx.post", post)
    reminder_tick(factory, config)
    post.assert_called_once_with(
        "https://api.day.app/test",
        json={
            "title": "push title",
            "body": "body",
            "url": f"https://todo.example/tasks/{task['id']}",
            "group": "reminder",
            "level": "timeSensitive",
        },
        timeout=10,
    )
    with factory() as db:
        reminder = db.get(Reminder, task["reminders"][0]["id"])
        assert reminder.last_sent_at is not None
        assert reminder.next_fire_at is None
    reminder_tick(factory, config)
    assert post.call_count == 1
    api.patch("/settings", timezone="UTC")
    api.patch(f"/tasks/{task['id']}", status="done")
    api.patch(f"/tasks/{task['id']}", status="open")
    assert api.get(f"/tasks/{task['id']}")["reminders"][0]["next_fire_at"] is None
    api.post("/settings/bark/test")
    assert post.call_count == 2


def test_tick_failure_continues_and_retries(api, factory, config, monkeypatch):
    api.patch("/settings", bark_url="https://api.day.app/test")
    one = api.task(due_date="2020-01-01", reminders=[{"fire_at": "2020-01-01T00:00:00Z"}])
    two = api.task(due_date="2020-01-01", reminders=[{"fire_at": "2020-01-01T00:00:00Z"}])
    post = Mock(
        side_effect=[
            httpx.ConnectError("offline"),
            httpx.Response(200, request=httpx.Request("POST", "https://api.day.app/test")),
        ]
    )
    monkeypatch.setattr("app.services.bark.httpx.post", post)
    reminder_tick(factory, config)
    assert post.call_count == 2
    results = [api.get(f"/tasks/{t['id']}")["reminders"][0]["next_fire_at"] for t in (one, two)]
    assert results.count(None) == 1


def test_scheduler_configuration(factory, config):
    scheduler = start_scheduler(factory, config)
    try:
        assert {job.func.__name__ for job in scheduler.get_jobs()} == {
            "reminder_tick",
            "agent_schedule_tick",
            "purge_trash",
            "drive_reconcile",
            "knowledge_tick",
        }
        assert all(job.max_instances == 1 for job in scheduler.get_jobs())
        assert all(job.coalesce for job in scheduler.get_jobs())
        scan = next(job for job in scheduler.get_jobs() if job.func.__name__ == "drive_reconcile")
        assert scan.trigger.interval == timedelta(minutes=10)
    finally:
        scheduler.shutdown()


def test_tick_skips_future_and_unconfigured(api, factory, config, monkeypatch):
    api.task(due_date="2020-01-01", reminders=[{"fire_at": "2020-01-01T00:00:00Z"}])
    post = Mock()
    monkeypatch.setattr("app.services.bark.httpx.post", post)
    reminder_tick(factory, config)
    assert not post.called
    api.delete("/trash")
    api.patch("/settings", bark_url="https://api.day.app/test")
    monkeypatch.setattr("app.services.scheduler.utcnow", lambda: datetime(2019, 1, 1, tzinfo=UTC))
    reminder_tick(factory, config)
    assert not post.called


def test_absolute_reminder_without_anchor_is_inactive(api):
    task = api.task(reminders=[{"fire_at": "2026-09-29T00:00:00Z"}])
    assert task["reminders"][0]["next_fire_at"] is None
    task = api.patch(f"/tasks/{task['id']}", due_date="2026-09-29")
    assert task["reminders"][0]["next_fire_at"] == "2026-09-29T00:00:00Z"
    task = api.patch(f"/tasks/{task['id']}", due_date=None)
    assert task["reminders"][0]["next_fire_at"] is None
