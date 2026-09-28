from datetime import UTC, datetime


def test_views_local_midnight_and_counts(api, monkeypatch):
    # UTC is still Sep 28, but Shanghai has crossed midnight into Sep 29.
    now = datetime(2026, 9, 28, 16, 5, tzinfo=UTC)
    monkeypatch.setattr("app.services.views.utcnow", lambda: now)
    api.task("overdue", due_date="2026-09-27")
    api.task("today", due_date="2026-09-29", priority=1)
    api.task("today high", due_date="2026-09-29", priority=5)
    api.task("start fallback", start_date="2026-09-29")
    api.task("tomorrow", due_date="2026-09-30")
    api.task("last included", due_date="2026-10-05")
    api.task("excluded", due_date="2026-10-06")
    api.task("timed today", is_all_day=False, due_at="2026-09-29T15:59:59Z")
    api.task("timed tomorrow", is_all_day=False, due_at="2026-09-29T16:00:00Z")
    api.task("timed start", is_all_day=False, start_at="2026-09-29T16:01:00Z")
    api.task("no date")
    deleted = api.task("deleted", due_date="2026-09-29")
    api.delete(f"/tasks/{deleted['id']}")
    archived = api.post("/lists", name="Archived")
    api.task("archived", list_id=archived["id"], due_date="2026-09-29")
    api.patch(f"/lists/{archived['id']}", archived=True)
    completed = api.task("done", due_date="2026-09-29")
    api.patch(f"/tasks/{completed['id']}", status="done")
    api.task("wont do", status="wont_do", due_date="2026-09-29")
    today = api.get("/tasks", view="today", status="all")
    assert [t["title"] for t in today] == [
        "overdue",
        "today high",
        "today",
        "start fallback",
        "timed today",
    ]
    tomorrow = api.get("/tasks", view="tomorrow")
    assert [t["title"] for t in tomorrow] == ["timed tomorrow", "tomorrow", "timed start"]
    next7 = api.get("/tasks", view="next7")
    assert len(next7) == 9
    assert api.get("/views/counts") == {
        "inbox": 11,
        "today": 5,
        "tomorrow": 3,
        "next7": 9,
        "agent": 0,
    }
    assert len(api.get("/tasks", view="today", q="timed")) == 1
    assert len(api.get("/tasks", view="next7", limit=2)) == 2


def test_completed_ordering_and_limit(api, monkeypatch):
    first = api.task("first")
    second = api.task("second")
    api.patch(f"/tasks/{second['id']}", status="done")
    api.patch(f"/tasks/{first['id']}", status="done")
    assert [t["id"] for t in api.get("/tasks", view="completed")] == [first["id"], second["id"]]
    assert len(api.get("/tasks", view="completed", limit=1)) == 1
    api.patch(f"/tasks/{first['id']}", status="open")
    assert [t["id"] for t in api.get("/tasks", view="completed")] == [second["id"]]


def test_dst_day_boundary(api, monkeypatch):
    api.patch("/settings", timezone="America/New_York")
    monkeypatch.setattr("app.services.views.utcnow", lambda: datetime(2026, 3, 8, 5, 5, tzinfo=UTC))
    # The spring-forward local day is only 23 hours long.
    api.task("today", is_all_day=False, due_at="2026-03-09T03:59:59Z")
    api.task("tomorrow", is_all_day=False, due_at="2026-03-09T04:00:00Z")
    assert [t["title"] for t in api.get("/tasks", view="today")] == ["today"]
    assert [t["title"] for t in api.get("/tasks", view="tomorrow")] == ["tomorrow"]


def test_counts_skip_subtasks_shown_under_their_parent(api):
    parent = api.task("parent")
    for title in ("a", "b"):
        api.task(title, parent_id=parent["id"])
    assert api.get("/views/counts")["inbox"] == 1
    inbox = next(item for item in api.get("/lists") if item["is_inbox"])
    assert inbox["open_count"] == 1
