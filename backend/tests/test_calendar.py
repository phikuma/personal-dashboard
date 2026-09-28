import pytest


def test_calendar_range_spans_status_and_scope(api):
    api.task("before", due_date="2026-09-27")
    api.task("first", due_date="2026-09-28")
    api.task("last", start_date="2026-09-30")
    api.task("after", due_date="2026-10-01")
    api.task("span", start_date="2026-09-26", due_date="2026-09-28")
    api.task("done", due_date="2026-09-29", status="done")
    api.task("cancelled", due_date="2026-09-29", status="wont_do")
    api.task("no date")
    parent = api.task("parent")
    api.task("subtask", parent_id=parent["id"], due_date="2026-09-29")
    archived = api.post("/lists", name="archive")
    api.task("archived", list_id=archived["id"], due_date="2026-09-29")
    api.patch(f"/lists/{archived['id']}", archived=True)
    deleted = api.task("deleted", due_date="2026-09-29")
    api.delete(f"/tasks/{deleted['id']}")
    deleted_list = api.post("/lists", name="deleted")
    api.task("deleted list", list_id=deleted_list["id"], due_date="2026-09-29")
    api.delete(f"/lists/{deleted_list['id']}")
    params = {"start": "2026-09-28", "end": "2026-10-01"}
    rows = api.get("/calendar", **params)
    assert {entry["task"]["title"] for entry in rows} == {
        "span",
        "first",
        "last",
        "done",
        "subtask",
    }
    assert all(not entry["projected"] for entry in rows)
    assert all(
        entry["task"]["status"] == "open"
        for entry in api.get("/calendar", **params, include_done=False)
    )


def test_local_timed_span_and_sort(api):
    api.task("timed", is_all_day=False, due_at="2026-09-27T16:00:00Z", priority=5)
    api.task("all day", due_date="2026-09-28")
    api.task("all day high", due_date="2026-09-28", priority=5)
    api.task(
        "timed span",
        is_all_day=False,
        start_at="2026-09-26T16:00:00Z",
        due_at="2026-09-28T00:00:00Z",
    )
    api.task("end excluded", is_all_day=False, due_at="2026-09-28T16:00:00Z")
    rows = api.get("/calendar", start="2026-09-28", end="2026-09-29")
    assert [row["task"]["title"] for row in rows] == [
        "timed span",
        "all day high",
        "all day",
        "timed",
    ]


@pytest.mark.parametrize("current", ["2026-09-21", "2026-09-28"])
def test_weekly_projections_from_current_and_before_range(api, current):
    task = api.task(due_date=current, repeat_rule="FREQ=WEEKLY;BYDAY=MO,WE", priority=3)
    rows = api.get("/calendar", start="2026-09-28", end="2026-10-08")
    assert [row["task"]["due_date"] for row in rows] == [
        "2026-09-28",
        "2026-09-30",
        "2026-10-05",
        "2026-10-07",
    ]
    assert sum(row["projected"] for row in rows) == (4 if current == "2026-09-21" else 3)
    assert all(row["task"]["id"] == task["id"] for row in rows)
    assert all(row["task"]["priority"] == 3 for row in rows)
    assert api.get(f"/tasks/{task['id']}")["due_date"] == current


def test_projection_span_and_exhaustion(api):
    api.task(
        "span", start_date="2026-09-20", due_date="2026-09-23", repeat_rule="FREQ=WEEKLY;COUNT=2"
    )
    rows = api.get("/calendar", start="2026-09-28", end="2026-10-15")
    assert len(rows) == 1
    assert rows[0]["projected"]
    assert rows[0]["task"]["start_date"] == "2026-09-27"
    assert rows[0]["task"]["due_date"] == "2026-09-30"


def test_no_completion_based_or_done_projections(api):
    api.task(
        "completion", due_date="2026-09-28", repeat_rule="FREQ=DAILY", repeat_from="completion"
    )
    api.task("done", due_date="2026-09-28", repeat_rule="FREQ=DAILY", status="done")
    rows = api.get("/calendar", start="2026-09-28", end="2026-10-05")
    assert len(rows) == 2
    assert all(not row["projected"] for row in rows)


@pytest.mark.parametrize("end", ["2026-09-28", "2026-09-27", "2027-01-07", "invalid"])
def test_calendar_invalid_range(client, end):
    assert (
        client.get("/api/v1/calendar", params={"start": "2026-09-28", "end": end}).status_code
        == 422
    )


def test_calendar_accepts_100_days(api):
    assert api.get("/calendar", start="2026-09-28", end="2027-01-06") == []
