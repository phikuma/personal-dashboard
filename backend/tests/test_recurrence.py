from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.models import Task, TaskCompletion
from app.services import recurrence


@pytest.fixture(autouse=True)
def freeze_time(monkeypatch):
    now = datetime(2026, 9, 28, 2, tzinfo=UTC)
    monkeypatch.setattr("app.services.tasks.utcnow", lambda: now)
    monkeypatch.setattr("app.services.recurrence.utcnow", lambda: now)


def finish(api, task):
    return api.patch(f"/tasks/{task['id']}", status="done")


@pytest.mark.parametrize(
    ("day", "rule", "expected"),
    [
        ("2026-09-28", "rrule:freq=daily", "2026-09-29"),
        ("2026-09-25", "FREQ=DAILY", "2026-09-28"),
        ("2026-09-28", "FREQ=WEEKLY;BYDAY=MO,WE", "2026-09-30"),
        ("2026-10-31", "FREQ=MONTHLY;BYMONTHDAY=31", "2026-12-31"),
    ],
)
def test_due_recurrence(api, day, rule, expected):
    task = api.task(due_date=day, repeat_rule=rule)
    result = finish(api, task)
    assert result["due_date"] == expected
    assert result["status"] == "open"
    assert result["completed_at"] is None
    assert result["repeat_rule"] == rule.upper().removeprefix("RRULE:")


def test_completion_based_interval_and_start_fallback(api):
    task = api.task(
        start_date="2026-09-20", repeat_rule="FREQ=DAILY;INTERVAL=3", repeat_from="completion"
    )
    result = finish(api, task)
    assert result["start_date"] == "2026-10-01"
    assert result["due_date"] is None
    assert api.get(f"/tasks/{task['id']}/completions")[0]["occurrence"] == "2026-09-20"


@pytest.mark.parametrize("repeat_from", ["due", "completion"])
def test_timed_dst_keeps_both_wall_times(api, monkeypatch, repeat_from):
    now = datetime(2026, 3, 7, 17, tzinfo=UTC)
    monkeypatch.setattr("app.services.tasks.utcnow", lambda: now)
    task = api.task(
        is_all_day=False,
        start_at="2026-03-07T12:00:00Z",
        due_at="2026-03-07T13:00:00Z",
        timezone="America/New_York",
        repeat_rule="FREQ=DAILY",
        repeat_from=repeat_from,
    )
    result = finish(api, task)
    assert result["start_at"] == "2026-03-08T11:00:00Z"
    assert result["due_at"] == "2026-03-08T12:00:00Z"
    assert api.get(f"/tasks/{task['id']}/completions")[0]["occurrence"] == "2026-03-07"


def test_timed_completion_uses_completion_day_and_original_time(api):
    task = api.task(
        is_all_day=False,
        due_at="2026-09-20T00:00:00Z",
        timezone="Asia/Shanghai",
        repeat_rule="FREQ=DAILY;INTERVAL=3",
        repeat_from="completion",
    )
    assert finish(api, task)["due_at"] == "2026-10-01T00:00:00Z"


def test_timed_overdue_skips_today_when_time_has_passed(api):
    task = api.task(
        is_all_day=False,
        due_at="2026-09-25T02:00:00Z",
        repeat_rule="FREQ=DAILY",
    )
    assert finish(api, task)["due_at"] == "2026-09-29T02:00:00Z"


def test_start_due_span_and_history(api, factory):
    task = api.task(start_date="2026-09-27", due_date="2026-09-28", repeat_rule="FREQ=DAILY")
    result = finish(api, task)
    assert (result["start_date"], result["due_date"]) == ("2026-09-28", "2026-09-29")
    finish(api, task)
    history = api.get(f"/tasks/{task['id']}/completions")
    assert [row["occurrence"] for row in history] == ["2026-09-29", "2026-09-28"]
    assert history[0]["completed_at"] == "2026-09-28T02:00:00Z"
    with factory() as db:
        rows = list(db.scalars(select(TaskCompletion)))
        assert len(rows) == 2
        assert all(row.task_id == task["id"] for row in rows)
    api.delete(f"/tasks/{task['id']}")
    api.delete("/trash")
    with factory() as db:
        assert db.scalar(select(TaskCompletion)) is None


def test_count_exhaustion(api):
    task = api.task(due_date="2026-09-28", repeat_rule="FREQ=DAILY;COUNT=2")
    result = finish(api, task)
    assert result["repeat_rule"] == "FREQ=DAILY;COUNT=1"
    assert result["due_date"] == "2026-09-29"
    result = finish(api, task)
    assert result["status"] == "done"
    assert result["completed_at"] is not None
    assert len(api.get(f"/tasks/{task['id']}/completions")) == 1


@pytest.mark.parametrize(
    "count, status, day", [(3, "done", "2026-09-25"), (4, "open", "2026-09-28")]
)
def test_overdue_count_consumes_skipped_occurrences(api, count, status, day):
    task = api.task(due_date="2026-09-25", repeat_rule=f"FREQ=DAILY;COUNT={count}")
    result = finish(api, task)
    assert result["status"] == status
    assert result["due_date"] == day
    if status == "open":
        assert result["repeat_rule"].endswith("COUNT=1")


@pytest.mark.parametrize("until", ["20260928", "20260928T155959Z"])
def test_until_exhaustion_changes_nothing_in_complete(api, factory, until):
    task = api.task(due_date="2026-09-28", repeat_rule=f"FREQ=DAILY;UNTIL={until}")
    with factory() as db:
        row = db.get(Task, task["id"])
        assert not recurrence.complete(db, row)
        assert not db.dirty and not db.new
        assert row.status == "open"
        assert row.due_date == date(2026, 9, 28)
    assert finish(api, task)["status"] == "done"
    assert api.get(f"/tasks/{task['id']}/completions") == []


def test_timed_until_date_inclusive(api):
    task = api.task(
        is_all_day=False,
        due_at="2026-09-28T00:00:00Z",
        repeat_rule="FREQ=DAILY;UNTIL=20260929",
    )
    assert finish(api, task)["due_at"] == "2026-09-29T00:00:00Z"
    assert finish(api, task)["status"] == "done"


def test_descendants_and_reminders_reset(api, factory):
    task = api.task(
        due_date="2026-09-28",
        repeat_rule="FREQ=DAILY",
        reminders=[{"offset_minutes": 30}],
    )
    child = api.task(parent_id=task["id"], status="done")
    grandchild = api.task(parent_id=child["id"], status="done")
    cancelled = api.task(parent_id=child["id"], status="wont_do")
    with factory() as db:
        row = db.get(Task, task["id"])
        row.reminders[0].last_sent_at = datetime(2026, 9, 28, 0, 30, tzinfo=UTC)
        row.reminders[0].next_fire_at = None
        db.commit()
    result = finish(api, task)
    assert result["reminders"][0]["next_fire_at"] == "2026-09-29T00:30:00Z"
    with factory() as db:
        assert db.get(Task, task["id"]).reminders[0].last_sent_at is None
    for row in (child, grandchild):
        result = api.get(f"/tasks/{row['id']}")
        assert result["status"] == "open"
        assert result["completed_at"] is None
    assert api.get(f"/tasks/{cancelled['id']}")["status"] == "wont_do"


@pytest.mark.parametrize(
    "rule",
    ["nonsense", "FREQ=BOGUS", "DTSTART:20260928\nRRULE:FREQ=DAILY", "FREQ=DAILY;INTERVAL=0", ""],
)
def test_invalid_rule(api, client, rule):
    task = api.task(due_date="2026-09-28")
    response = client.patch(f"/api/v1/tasks/{task['id']}", json={"repeat_rule": rule})
    assert response.status_code == 422
    assert api.get(f"/tasks/{task['id']}")["repeat_rule"] is None


def test_clear_dates_and_wont_do(api):
    task = api.task(due_date="2026-09-28", repeat_rule="FREQ=DAILY")
    result = api.patch(f"/tasks/{task['id']}", status="wont_do")
    assert result["status"] == "wont_do"
    assert result["due_date"] == "2026-09-28"
    assert api.get(f"/tasks/{task['id']}/completions") == []
    result = api.patch(f"/tasks/{task['id']}", due_date=None)
    assert result["repeat_rule"] is None
    assert api.task(repeat_rule="FREQ=DAILY")["repeat_rule"] is None


def test_complete_explicit_timestamp_and_timezone_fallback(api, factory):
    api.patch("/settings", timezone="America/New_York")
    task = api.task(is_all_day=False, start_at="2026-03-07T13:00:00Z", repeat_rule="FREQ=DAILY")
    with factory() as db:
        row = db.get(Task, task["id"])
        row.timezone = None
        stamp = datetime(2026, 3, 7, 14, tzinfo=UTC)
        assert recurrence.complete(db, row, stamp)
        assert row.start_at == datetime(2026, 3, 8, 12, tzinfo=UTC)
        db.commit()
    assert api.get(f"/tasks/{task['id']}/completions")[0][
        "completed_at"
    ] == stamp.isoformat().replace("+00:00", "Z")


def test_projections_limit_and_dst(api, factory):
    task = api.task(
        is_all_day=False,
        due_at="2026-03-07T13:00:00Z",
        timezone="America/New_York",
        repeat_rule="FREQ=DAILY",
    )
    with factory() as db:
        dates = recurrence.projections(
            db.get(Task, task["id"]), date(2026, 3, 7), date(2026, 6, 1), ZoneInfo("UTC")
        )
    assert len(dates) == 60
    assert dates[0]["due_at"] == datetime(2026, 3, 8, 12, tzinfo=UTC)
