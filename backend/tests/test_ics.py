from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from icalendar import Calendar
from sqlalchemy.exc import OperationalError

from app.main import create_app
from app.models import IcsFeed


def read_feed(client, feed):
    response = client.get(urlsplit(feed["url"]).path)
    assert response.status_code == 200, response.text
    return response, Calendar.from_ical(response.content)


def test_calendar_headers_and_event_fields(api, client, factory):
    all_day = api.task(
        "all day", start_date="2026-09-28", due_date="2026-09-30", content="Hello, world\n你好"
    )
    timed = api.task(
        "timed",
        is_all_day=False,
        start_at="2026-09-28T08:00:00+08:00",
        due_at="2026-09-28T09:00:00+08:00",
    )
    due = api.task("only due", is_all_day=False, due_at="2026-09-29T10:00:00Z")
    start = api.task("only start", is_all_day=False, start_at="2026-09-30T10:00:00Z")
    done = api.task("done", due_date="2026-09-29", status="done")
    api.task("cancelled", due_date="2026-09-28", status="wont_do")
    api.task("no date")
    deleted = api.task("deleted", due_date="2026-09-28")
    api.delete(f"/tasks/{deleted['id']}")
    feed = api.post("/ics-feeds", name="日历", filters={"include_done": True})
    assert feed["last_accessed_at"] is None
    response, calendar = read_feed(client, feed)
    assert response.headers["content-type"] == "text/calendar; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"
    assert calendar["VERSION"] == "2.0"
    assert calendar["PRODID"]
    assert calendar["CALSCALE"] == "GREGORIAN"
    assert calendar["X-WR-CALNAME"] == "日历"
    assert calendar["X-WR-TIMEZONE"] == "Asia/Shanghai"
    assert calendar.decoded("REFRESH-INTERVAL") == timedelta(hours=1)
    assert calendar["REFRESH-INTERVAL"].params["VALUE"] == "DURATION"
    assert calendar["X-PUBLISHED-TTL"] == "PT1H"
    events = {str(event["UID"]).split("@")[0]: event for event in calendar.walk("VEVENT")}
    assert set(events) == {task["id"] for task in (all_day, timed, due, start, done)}
    event = events[all_day["id"]]
    assert str(event["UID"]) == f"{all_day['id']}@testserver"
    assert event["SUMMARY"] == "all day"
    assert event["DESCRIPTION"] == "Hello, world\n你好"
    assert event["URL"] == f"http://testserver/tasks/{all_day['id']}"
    assert event.decoded("DTSTART") == date(2026, 9, 28)
    assert event.decoded("DTEND") == date(2026, 10, 1)
    assert event["DTSTART"].params["VALUE"] == "DATE"
    stamp = datetime.fromisoformat(all_day["updated_at"]).replace(microsecond=0)
    assert event.decoded("DTSTAMP") == stamp
    assert event.decoded("LAST-MODIFIED") == stamp
    assert events[timed["id"]].decoded("DTSTART") == datetime(2026, 9, 28, tzinfo=UTC)
    assert events[timed["id"]].decoded("DTEND") == datetime(2026, 9, 28, 1, tzinfo=UTC)
    assert b"DTSTART:20260928T000000Z" in response.content
    for task in (due, start):
        event = events[task["id"]]
        assert event.decoded("DTEND") - event.decoded("DTSTART") == timedelta(minutes=30)
        assert "DESCRIPTION" not in event
    assert events[done["id"]]["SUMMARY"] == "✓ done"
    assert events[done["id"]].decoded("DTEND") == date(2026, 9, 30)
    assert not calendar.walk("VALARM")
    with factory() as db:
        assert db.get(IcsFeed, feed["id"]).last_accessed_at is not None


def test_rrule_export(api, client):
    api.task("due", due_date="2026-09-28", repeat_rule="FREQ=WEEKLY;BYDAY=MO,WE;COUNT=4")
    api.task(
        "completion", due_date="2026-09-28", repeat_rule="FREQ=DAILY", repeat_from="completion"
    )
    api.task(
        "until",
        is_all_day=False,
        due_at="2026-09-28T00:00:00Z",
        repeat_rule="FREQ=DAILY;UNTIL=20261001",
    )
    feed = api.post("/ics-feeds", name="repeats")
    _, calendar = read_feed(client, feed)
    events = {str(event["SUMMARY"]): event for event in calendar.walk("VEVENT")}
    assert events["due"]["RRULE"]["FREQ"] == ["WEEKLY"]
    assert events["due"]["RRULE"]["COUNT"] == [4]
    assert events["due"]["RRULE"]["BYDAY"] == ["MO", "WE"]
    assert "RRULE" not in events["completion"]
    assert events["until"]["RRULE"]["UNTIL"] == [datetime(2026, 10, 1, 23, 59, 59, tzinfo=UTC)]


def test_filters_combine_and_match_any(api, client):
    lists = [api.post("/lists", name=name) for name in ("A", "B", "C")]
    tags = [api.post("/tags", name=name) for name in ("X", "Y", "Z")]
    for index, task_list in enumerate(lists):
        for assignee in ("me", "agent"):
            api.task(
                f"{index} {assignee}",
                list_id=task_list["id"],
                tag_ids=[tags[index]["id"]],
                assignee=assignee,
                due_date="2026-09-28",
            )
    api.task(
        "wrong tag",
        list_id=lists[0]["id"],
        tag_ids=[tags[2]["id"]],
        assignee="agent",
        due_date="2026-09-28",
    )
    api.task(
        "wrong list",
        list_id=lists[2]["id"],
        tag_ids=[tags[0]["id"]],
        assignee="agent",
        due_date="2026-09-28",
    )
    api.task(
        "done",
        list_id=lists[0]["id"],
        tag_ids=[tags[0]["id"]],
        assignee="agent",
        due_date="2026-09-28",
        status="done",
    )
    filters = {
        "list_ids": [row["id"] for row in lists[:2]],
        "tag_ids": [row["id"] for row in tags[:2]],
        "assignee": "agent",
    }
    feed = api.post("/ics-feeds", name="filtered", filters=filters)
    _, calendar = read_feed(client, feed)
    assert {str(event["SUMMARY"]) for event in calendar.walk("VEVENT")} == {"0 agent", "1 agent"}
    feed = api.patch(f"/ics-feeds/{feed['id']}", filters={**filters, "include_done": True})
    _, calendar = read_feed(client, feed)
    assert {str(event["SUMMARY"]) for event in calendar.walk("VEVENT")} == {
        "0 agent",
        "1 agent",
        "✓ done",
    }
    feed = api.patch(f"/ics-feeds/{feed['id']}", filters={"assignee": "me"})
    _, calendar = read_feed(client, feed)
    assert len(calendar.walk("VEVENT")) == 3
    feed = api.patch(f"/ics-feeds/{feed['id']}", filters={})
    _, calendar = read_feed(client, feed)
    assert len(calendar.walk("VEVENT")) == 8


def test_feed_management_urls_rotation_and_delete(api, client, config):
    config.public_base_url = "https://todo.example:8443/dashboard/"
    first = api.post("/ics-feeds", name="first")
    feed = api.post("/ics-feeds", name="second")
    assert len(feed["token"]) >= 43
    assert feed["url"] == f"https://todo.example:8443/dashboard/ics/{feed['token']}.ics"
    assert feed["webcal_url"] == f"webcal://todo.example:8443/dashboard/ics/{feed['token']}.ics"
    assert [row["id"] for row in api.get("/ics-feeds")] == [feed["id"], first["id"]]
    assert api.patch(f"/ics-feeds/{feed['id']}", name="changed")["name"] == "changed"
    api.task(due_date="2026-09-28")
    response = client.get(f"/ics/{feed['token']}.ics")
    event = Calendar.from_ical(response.content).walk("VEVENT")[0]
    assert str(event["UID"]).endswith("@todo.example")
    assert str(event["URL"]).startswith("https://todo.example:8443/dashboard/tasks/")
    rotated = api.post(f"/ics-feeds/{feed['id']}/rotate")
    assert rotated["token"] != feed["token"]
    assert client.get(f"/ics/{feed['token']}.ics").status_code == 404
    assert client.get(f"/ics/{rotated['token']}.ics").status_code == 200
    assert api.delete(f"/ics-feeds/{feed['id']}") == {"ok": True}
    assert client.get(f"/ics/{rotated['token']}.ics").status_code == 404
    assert client.get("/ics/unknown.ics").status_code == 404
    assert client.patch("/api/v1/ics-feeds/unknown", json={"name": "x"}).status_code == 404
    assert client.post("/api/v1/ics-feeds/unknown/rotate").status_code == 404
    assert client.delete("/api/v1/ics-feeds/unknown").status_code == 404


def test_public_feed_before_spa_and_hidden_from_schema(config, factory):
    config.frontend_dist.mkdir()
    (config.frontend_dist / "index.html").write_text("SPA")
    with TestClient(create_app(config, factory)) as client:
        feed = client.post("/api/v1/ics-feeds", json={"name": "feed"}).json()
        _, calendar = read_feed(client, feed)
        assert calendar.name == "VCALENDAR"
        assert client.get("/ics/unknown.ics").status_code == 404
        assert "/ics/{token}.ics" not in client.get("/openapi.json").json()["paths"]
        assert client.get("/some-page").text == "SPA"


def test_access_timestamp_write_failure_is_ignored(api, client, factory, monkeypatch):
    feed = api.post("/ics-feeds", name="feed")

    def fail_commit(self):
        raise OperationalError("update", {}, Exception("read only"))

    monkeypatch.setattr(factory.class_, "commit", fail_commit)
    _, calendar = read_feed(client, feed)
    assert calendar.name == "VCALENDAR"
