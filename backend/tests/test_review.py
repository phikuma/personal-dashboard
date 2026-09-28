from datetime import UTC, datetime

import pytest
from sqlalchemy import update

from app.models import AgentRun, FocusSession, Task

# Monday 2026-09-28, 10:00 in Shanghai.
NOW = datetime(2026, 9, 28, 2, tzinfo=UTC)


@pytest.fixture(autouse=True)
def freeze_time(monkeypatch):
    monkeypatch.setattr("app.services.tasks.utcnow", lambda: NOW)
    monkeypatch.setattr("app.services.recurrence.utcnow", lambda: NOW)


def stamp(factory, id, **fields):
    with factory() as db:
        task = db.get(Task, id)
        for key, value in fields.items():
            setattr(task, key, value)
        db.commit()


def week(api):
    return api.get("/review", start="2026-09-28", end="2026-10-05")


def test_review_groups_closed_tasks_by_local_day(api, factory):
    work = api.post("/lists", name="工作")
    done = api.task("写周报", list_id=work["id"])
    api.patch(f"/tasks/{done['id']}", status="done")
    dropped = api.task("不做了")
    api.patch(f"/tasks/{dropped['id']}", status="wont_do")
    parent = api.task("季报", list_id=work["id"])
    child = api.task("核对持仓", parent_id=parent["id"])
    api.patch(f"/tasks/{child['id']}", status="done")
    # 17:30 UTC is already Tuesday in Shanghai.
    late = api.task("深夜收尾", list_id=work["id"])
    api.patch(f"/tasks/{late['id']}", status="done")
    stamp(factory, late["id"], completed_at=datetime(2026, 9, 28, 17, 30, tzinfo=UTC))
    gone = api.task("删掉的")
    api.patch(f"/tasks/{gone['id']}", status="done")
    api.delete(f"/tasks/{gone['id']}")
    before = api.task("上周的")
    api.patch(f"/tasks/{before['id']}", status="done")
    stamp(factory, before["id"], completed_at=datetime(2026, 9, 27, 15, tzinfo=UTC))

    with factory() as db:
        db.execute(update(Task).values(created_at=NOW))
        db.commit()

    review = week(api)
    assert [day["date"] for day in review["days"]][::6] == ["2026-09-28", "2026-10-04"]
    monday, tuesday = review["days"][0], review["days"][1]
    assert [(i["kind"], i["title"]) for i in monday["items"]] == [
        ("done", "写周报"),
        ("wont_do", "不做了"),
        ("done", "核对持仓"),
    ]
    assert monday["items"][1]["list_name"] == "收集箱"
    assert monday["items"][2]["parent_title"] == "季报"
    assert [i["title"] for i in tuesday["items"]] == ["深夜收尾"]
    assert monday["created"] == 6
    assert review["totals"] | {"focus_seconds": 0} == {
        "done": 3,
        "wont_do": 1,
        "repeat": 0,
        "created": 6,
        "focus_seconds": 0,
        "pomos": 0,
        "runs": 0,
    }
    # Won't-do tasks don't count towards a list's share of the work.
    assert [(x["name"], x["count"]) for x in review["lists"]] == [("工作", 3)]
    assert api.get(f"/tasks/{dropped['id']}")["completed_at"] == "2026-09-28T02:00:00Z"


def test_review_counts_each_repeat_occurrence(api):
    habit = api.task("晨跑", due_date="2026-09-28", repeat_rule="FREQ=DAILY")
    api.patch(f"/tasks/{habit['id']}", status="done")
    assert api.get(f"/tasks/{habit['id']}")["status"] == "open"
    last = api.task("三次就好", due_date="2026-09-28", repeat_rule="FREQ=DAILY;COUNT=1")
    api.patch(f"/tasks/{last['id']}", status="done")

    items = week(api)["days"][0]["items"]
    assert [(i["kind"], i["title"]) for i in items] == [("repeat", "晨跑"), ("done", "三次就好")]
    assert week(api)["totals"]["repeat"] == 1


def test_review_focus_and_agent_runs(api, factory):
    task = api.task("季报")
    with factory() as db:
        for mode, seconds, status in (
            ("pomodoro", 1500, "completed"),
            ("pomodoro", 1500, "completed"),
            ("stopwatch", 600, "completed"),
            ("pomodoro", 700, "abandoned"),
        ):
            db.add(
                FocusSession(
                    task_id=task["id"] if mode == "pomodoro" else None,
                    mode=mode,
                    started_at=NOW,
                    ended_at=NOW,
                    focus_seconds=seconds,
                    status=status,
                )
            )
        for status, result in (
            ("succeeded", {"summary": "写好了初稿"}),
            ("failed", None),
            ("running", None),
        ):
            db.add(
                AgentRun(
                    task_id=task["id"],
                    kind="execute",
                    status=status,
                    result=result,
                    finished_at=NOW if status != "running" else None,
                )
            )
        db.commit()

    monday = week(api)["days"][0]
    assert (monday["focus_seconds"], monday["pomos"]) == (3600, 2)
    assert [(f["title"], f["seconds"], f["pomos"]) for f in monday["focus"]] == [
        ("季报", 3000, 2),
        (None, 600, 0),
    ]
    assert [(r["status"], r["summary"]) for r in monday["runs"]] == [
        ("succeeded", "写好了初稿"),
        ("failed", None),
    ]
    assert monday["runs"][0]["task_title"] == "季报"
    assert week(api)["totals"]["runs"] == 2


def test_review_rejects_bad_ranges(client):
    for start, end in (("2026-09-28", "2026-09-28"), ("2025-01-01", "2026-09-28")):
        response = client.get("/api/v1/review", params={"start": start, "end": end})
        assert response.status_code == 422
