import pytest


def test_dates_status_and_replacements(api, client):
    task = api.task(title="write", due_date="2026-09-28")
    id = task["id"]
    assert task["is_all_day"] and task["due_at"] is None
    assert task["created_at"].endswith("Z")
    timed = api.patch(
        f"/tasks/{id}",
        is_all_day=False,
        start_at="2026-09-28T12:00:00+08:00",
        due_at="2026-09-28T13:00:00+08:00",
    )
    assert timed["due_date"] is None and timed["timezone"] == "Asia/Shanghai"
    assert timed["due_at"] == "2026-09-28T05:00:00Z"
    assert client.patch(f"/api/v1/tasks/{id}", json={"due_date": "2026-09-28"}).status_code == 422
    assert (
        client.patch(f"/api/v1/tasks/{id}", json={"due_at": "2026-09-28T00:00:00"}).status_code
        == 422
    )
    day = api.patch(f"/tasks/{id}", is_all_day=True, start_date="2026-09-29")
    assert day["start_at"] is None and day["due_at"] is None
    tags = [api.post("/tags", name=name) for name in ("a", "b")]
    updated = api.patch(
        f"/tasks/{id}", tag_ids=[tags[0]["id"], tags[0]["id"]], reminders=[{"offset_minutes": 10}]
    )
    assert updated["tag_ids"] == [tags[0]["id"]]
    reminder_id = updated["reminders"][0]["id"]
    replaced = api.patch(
        f"/tasks/{id}", tag_ids=[tags[1]["id"]], reminders=[{"fire_at": "2026-10-01T00:00:00Z"}]
    )
    assert replaced["tag_ids"] == [tags[1]["id"]]
    assert replaced["reminders"][0]["id"] != reminder_id
    done = api.patch(f"/tasks/{id}", status="done")
    assert done["completed_at"] and done["reminders"][0]["next_fire_at"] is None
    opened = api.patch(f"/tasks/{id}", status="open")
    assert opened["completed_at"] is None
    cleared = api.patch(f"/tasks/{id}", tag_ids=[], reminders=[])
    assert cleared["tag_ids"] == cleared["reminders"] == []


@pytest.mark.parametrize(
    "payload",
    [
        {"is_all_day": True, "due_at": "2026-09-28T00:00:00Z"},
        {"is_all_day": False, "due_date": "2026-09-28"},
        {"priority": 2},
        {"title": None},
        {"timezone": "No/Such"},
        {"reminders": [{}]},
        {"reminders": [{"offset_minutes": 10, "fire_at": "2026-09-28T00:00:00Z"}]},
        {"estimated_pomos": -1},
        {"content": None},
    ],
)
def test_invalid_create(client, payload):
    response = client.post("/api/v1/tasks", json={"title": "x", **payload})
    assert response.status_code == 422, response.text


def test_subtasks_and_filters(api, client):
    parent = api.task("parent", content="searchable")
    child = api.task("child", parent_id=parent["id"])
    assert child["list_id"] == parent["list_id"] and child["section_id"] is None
    api.patch(f"/tasks/{parent['id']}", status="done")
    assert api.get(f"/tasks/{child['id']}")["status"] == "open"
    assert api.get(f"/tasks/{parent['id']}")["subtask_total"] == 1
    api.patch(f"/tasks/{child['id']}", status="done")
    assert api.get(f"/tasks/{parent['id']}")["subtask_done"] == 1
    assert len(api.get("/tasks", list_id=parent["list_id"], status="all")) == 2
    assert len(api.get("/tasks", q="searchable", status="all")) == 1
    assert client.get("/api/v1/tasks").status_code == 422
    assert (
        client.get(
            "/api/v1/tasks", params={"list_id": parent["list_id"], "view": "today"}
        ).status_code
        == 422
    )
    tag = api.post("/tags", name="work")
    api.patch(f"/tasks/{child['id']}", tag_ids=[tag["id"]])
    assert len(api.get("/tasks", tag_id=tag["id"], q="child", status="done")) == 1
