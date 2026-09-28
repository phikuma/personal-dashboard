def test_catalog_crud_and_inbox(api, client):
    inbox = api.get("/lists")[0]
    assert inbox["is_inbox"] and inbox["open_count"] == 0
    assert client.delete(f"/api/v1/lists/{inbox['id']}").status_code == 400
    assert client.patch(f"/api/v1/lists/{inbox['id']}", json={"archived": True}).status_code == 400
    folder = api.post("/folders", name="Work")
    folder2 = api.post("/folders", name="Home")
    assert folder["sort_key"] < folder2["sort_key"]
    api.patch(f"/folders/{folder['id']}", name="Office")
    api.post(f"/folders/{folder2['id']}/move", next_id=folder["id"])
    assert api.get("/folders")[0]["id"] == folder2["id"]
    todo = api.post("/lists", name="Todo", folder_id=folder["id"], color="#fff", view_mode="kanban")
    api.patch(f"/lists/{todo['id']}", name="Projects", archived=True)
    assert api.get("/lists", archived=True)[0]["id"] == todo["id"]
    api.patch(f"/lists/{todo['id']}", archived=False, color=None, view_mode="list")
    api.post(f"/lists/{todo['id']}/move", folder_id=None, next_id=inbox["id"])
    assert api.get("/lists")[0]["id"] == todo["id"]
    api.post(f"/lists/{todo['id']}/move", folder_id=folder["id"])
    section = api.post(f"/lists/{todo['id']}/sections", name="Doing")
    second = api.post(f"/lists/{todo['id']}/sections", name="Next")
    api.patch(f"/sections/{section['id']}", name="Active")
    api.post(f"/sections/{second['id']}/move", next_id=section["id"])
    assert api.get(f"/lists/{todo['id']}/sections")[0]["id"] == second["id"]
    tag = api.post("/tags", name="urgent", color="red")
    api.patch(f"/tags/{tag['id']}", name="important", color=None)
    task = api.task(list_id=todo["id"], section_id=section["id"], tag_ids=[tag["id"]])
    assert api.get("/lists")[1]["open_count"] == 1
    assert api.get("/tags")[0]["name"] == "important"
    assert client.post("/api/v1/tags", json={"name": "important"}).status_code == 400
    api.delete(f"/sections/{section['id']}")
    api.delete(f"/tags/{tag['id']}")
    api.delete(f"/folders/{folder['id']}")
    assert api.get(f"/tasks/{task['id']}")["section_id"] is None
    assert api.get(f"/tasks/{task['id']}")["tag_ids"] == []
    assert all(row["folder_id"] is None for row in api.get("/lists"))
    api.delete(f"/lists/{todo['id']}")
    assert len(api.get("/lists")) == 1
    assert api.get("/tasks", view="trash")[0]["id"] == task["id"]


def test_settings_and_missing(api, client):
    defaults = api.get("/settings")
    assert defaults["timezone"] == "Asia/Shanghai"
    assert defaults["pomo_focus_minutes"] == 25
    updated = api.patch(
        "/settings", timezone="America/New_York", pomo_focus_minutes=40, pomo_auto_start_next=True
    )
    assert updated["pomo_focus_minutes"] == 40
    assert updated["pomo_auto_start_next"]
    assert client.patch("/api/v1/settings", json={"timezone": "Invalid"}).status_code == 422
    assert client.patch("/api/v1/settings", json={"pomo_focus_minutes": 0}).status_code == 422
    assert client.post("/api/v1/settings/bark/test").status_code == 400
    for path in ("tasks", "folders", "lists", "sections", "tags"):
        assert client.delete(f"/api/v1/{path}/missing").status_code == 404
    assert client.get("/api/v1/tasks/missing").status_code == 404


def test_openapi(client):
    schema = client.get("/openapi.json").json()
    ids = [
        operation["operationId"] for path in schema["paths"].values() for operation in path.values()
    ]
    assert len(ids) == len(set(ids))
    for path in schema["paths"].values():
        for operation in path.values():
            successful = next(
                response
                for code, response in operation["responses"].items()
                if code.startswith("2")
            )
            content = successful["content"]
            assert content
            assert all(media["schema"] for media in content.values())
