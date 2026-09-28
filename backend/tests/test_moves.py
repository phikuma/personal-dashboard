def test_neighbor_order_and_only_moved_row(api, client):
    a, b, c, d = [api.task(title) for title in ("a", "b", "c", "d")]
    list_id = a["list_id"]
    assert [t["title"] for t in api.get("/tasks", list_id=list_id)] == ["d", "c", "b", "a"]
    # Stale next_id is valid but prev_id takes precedence; server finds c as the next row.
    moved = api.post(f"/tasks/{a['id']}/move", prev_id=d["id"], next_id=b["id"])
    assert d["sort_key"] < moved["sort_key"] < c["sort_key"]
    for task in (b, c, d):
        current = api.get(f"/tasks/{task['id']}")
        assert current["sort_key"] == task["sort_key"]
        assert current["updated_at"] == task["updated_at"]
    api.post(f"/tasks/{b['id']}/move", next_id=d["id"])
    assert api.get("/tasks", list_id=list_id)[0]["id"] == b["id"]
    api.post(f"/tasks/{b['id']}/move")
    assert api.get("/tasks", list_id=list_id)[-1]["id"] == b["id"]
    assert (
        client.post(f"/api/v1/tasks/{b['id']}/move", json={"prev_id": b["id"]}).status_code == 400
    )


def test_sections_cross_list_parent_and_cycles(api, client):
    one = api.post("/lists", name="One")
    two = api.post("/lists", name="Two")
    section = api.post(f"/lists/{one['id']}/sections", name="Doing")
    other_section = api.post(f"/lists/{two['id']}/sections", name="Other")
    root = api.task(list_id=one["id"])
    child = api.task(parent_id=root["id"])
    grandchild = api.task(parent_id=child["id"])
    api.post(f"/tasks/{root['id']}/move", section_id=section["id"])
    assert api.get(f"/tasks/{root['id']}")["section_id"] == section["id"]
    assert (
        client.post(
            f"/api/v1/tasks/{root['id']}/move", json={"parent_id": grandchild["id"]}
        ).status_code
        == 400
    )
    assert (
        client.post(f"/api/v1/tasks/{root['id']}/move", json={"parent_id": root["id"]}).status_code
        == 400
    )
    api.post(f"/tasks/{root['id']}/move", list_id=two["id"], section_id=other_section["id"])
    for task in (root, child, grandchild):
        assert api.get(f"/tasks/{task['id']}")["list_id"] == two["id"]
    parent = api.task(list_id=one["id"])
    api.post(f"/tasks/{root['id']}/move", parent_id=parent["id"])
    assert api.get(f"/tasks/{root['id']}")["section_id"] is None
    assert api.get(f"/tasks/{grandchild['id']}")["list_id"] == one["id"]
    assert (
        client.post(
            f"/api/v1/tasks/{child['id']}/move", json={"section_id": section["id"]}
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/v1/tasks/{parent['id']}/move", json={"section_id": other_section["id"]}
        ).status_code
        == 400
    )
    foreign = api.task(list_id=two["id"])
    assert (
        client.post(
            f"/api/v1/tasks/{parent['id']}/move", json={"prev_id": foreign["id"]}
        ).status_code
        == 400
    )
    api.post(f"/tasks/{root['id']}/move", parent_id=None, section_id=None)
    top = api.patch(f"/tasks/{root['id']}", list_id=two["id"])
    assert top["sort_key"] < foreign["sort_key"]
    assert api.get(f"/tasks/{grandchild['id']}")["list_id"] == two["id"]


def test_move_with_equal_keys_after_section_delete(api):
    list_id = api.get("/lists")[0]["id"]
    section = api.post(f"/lists/{list_id}/sections", name="Section")
    a = api.task("a", section_id=section["id"])
    b = api.task("b")
    moving = api.task("moving")
    assert a["sort_key"] == b["sort_key"]
    api.delete(f"/sections/{section['id']}")
    after = api.post(f"/tasks/{moving['id']}/move", prev_id=a["id"])
    assert after["sort_key"] > a["sort_key"]
    before = api.post(f"/tasks/{moving['id']}/move", next_id=b["id"])
    assert before["sort_key"] < b["sort_key"]


def test_invalid_move_rolls_back(api, client):
    root = api.task("root")
    child = api.task("child", parent_id=root["id"])
    second = api.post("/lists", name="second")
    response = client.patch(
        f"/api/v1/tasks/{root['id']}",
        json={
            "list_id": second["id"],
            "due_at": "2026-09-28T00:00:00Z",
        },
    )
    assert response.status_code == 422
    assert api.get(f"/tasks/{root['id']}")["list_id"] == root["list_id"]
    assert api.get(f"/tasks/{child['id']}")["list_id"] == root["list_id"]


def test_new_subtasks_append_and_top_level_tasks_prepend(api):
    parent = api.task("parent")
    kids = [api.task(title, parent_id=parent["id"]) for title in ("first", "second", "third")]
    children = [t for t in api.get("/tasks", list_id=parent["list_id"]) if t["parent_id"]]
    assert [t["id"] for t in children] == [k["id"] for k in kids]


def test_changing_list_without_section_drops_old_section(api):
    one = api.post("/lists", name="One")
    two = api.post("/lists", name="Two")
    section = api.post(f"/lists/{one['id']}/sections", name="Doing")
    task = api.task(list_id=one["id"], section_id=section["id"])
    moved = api.post(f"/tasks/{task['id']}/move", list_id=two["id"])
    assert (moved["list_id"], moved["section_id"]) == (two["id"], None)
    patched = api.patch(f"/tasks/{task['id']}", list_id=one["id"])
    assert (patched["list_id"], patched["section_id"]) == (one["id"], None)
