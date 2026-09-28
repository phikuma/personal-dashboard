from datetime import timedelta

from sqlalchemy import select

from app.core.types import utcnow
from app.models import Task, TaskList
from app.services.scheduler import purge_trash


def test_delete_restore_same_timestamp(api):
    root = api.task("root")
    child = api.task("child", parent_id=root["id"])
    grandchild = api.task("grandchild", parent_id=child["id"])
    old = api.task("old", parent_id=root["id"])
    api.delete(f"/tasks/{old['id']}")
    old_stamp = api.get(f"/tasks/{old['id']}")["deleted_at"]
    api.delete(f"/tasks/{root['id']}")
    stamp = api.get(f"/tasks/{root['id']}")["deleted_at"]
    assert stamp != old_stamp
    for task in (child, grandchild):
        assert api.get(f"/tasks/{task['id']}")["deleted_at"] == stamp
    assert [t["id"] for t in api.get("/tasks", view="trash")] == [root["id"]]
    api.post(f"/tasks/{root['id']}/restore")
    for task in (root, child, grandchild):
        assert api.get(f"/tasks/{task['id']}")["deleted_at"] is None
    assert api.get(f"/tasks/{old['id']}")["deleted_at"] == old_stamp


def test_deleted_list_restore_and_purge(api, client):
    inbox = api.get("/lists")[0]
    todo = api.post("/lists", name="To remove")
    section = api.post(f"/lists/{todo['id']}/sections", name="Doing")
    root = api.task(list_id=todo["id"], section_id=section["id"])
    child = api.task(parent_id=root["id"])
    api.delete(f"/lists/{todo['id']}")
    restored = api.post(f"/tasks/{root['id']}/restore")
    assert restored["list_id"] == inbox["id"]
    assert restored["section_id"] is None and restored["parent_id"] is None
    assert api.get(f"/tasks/{child['id']}")["list_id"] == inbox["id"]
    api.delete(f"/tasks/{root['id']}")
    # Restoring a subtask separately must detach it from its deleted parent.
    restored_child = api.post(f"/tasks/{child['id']}/restore")
    assert restored_child["parent_id"] is None
    api.delete("/trash")
    assert client.get(f"/api/v1/tasks/{root['id']}").status_code == 404
    assert api.get(f"/tasks/{child['id']}")["deleted_at"] is None


def test_daily_purge(api, factory):
    todo = api.post("/lists", name="Old")
    old = api.task(list_id=todo["id"])
    recent = api.task()
    api.delete(f"/lists/{todo['id']}")
    api.delete(f"/tasks/{recent['id']}")
    with factory() as db:
        db.get(Task, old["id"]).deleted_at = utcnow() - timedelta(days=31)
        db.get(TaskList, todo["id"]).deleted_at = utcnow() - timedelta(days=31)
        db.commit()
    purge_trash(factory)
    with factory() as db:
        assert db.get(Task, old["id"]) is None
        assert db.get(TaskList, todo["id"]) is None
        assert db.scalar(select(Task).where(Task.id == recent["id"])) is not None
