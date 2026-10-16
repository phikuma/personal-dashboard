import asyncio

import pytest
from fastapi import HTTPException

from app.mcp import TodoTools, create_mcp


def test_todo_tools(api, factory):
    tools = TodoTools(factory)
    tag = api.post("/tags", name="work")
    task = api.task("Project", content="Unique Content", due_date="2026-10-01", tag_ids=[tag["id"]])
    api.task("Subtask", parent_id=task["id"])
    found = tools.get_task(task["id"])
    assert found["list"] == "收集箱" and found["due"] == "2026-10-01" and found["tags"] == ["work"]
    assert found["subtasks"][0]["title"] == "Subtask"
    assert tools.search_tasks("unique content")[0]["id"] == task["id"]
    assert len(tools.search_tasks(limit=1)) == 1
    assert len(tools.search_tasks()) == 2
    assert tools.search_tasks("%") == []
    api.patch(f"/tasks/{task['id']}", status="done")
    assert tools.search_tasks("project") == []
    assert tools.search_tasks("project", include_done=True)[0]["status"] == "done"
    api.delete(f"/tasks/{task['id']}")
    assert tools.search_tasks(include_done=True) == []
    with pytest.raises(HTTPException):
        tools.get_task(task["id"])


def test_tools(factory):
    listed = asyncio.run(create_mcp(factory).list_tools())
    assert {tool.name for tool in listed} == {
        "search_tasks",
        "get_task",
        "create_task",
        "update_task",
        "review",
        "list_topics",
        "get_topic",
    }


def test_write_tools(api, factory):
    tools = TodoTools(factory)
    work = api.post("/lists", name="工作")
    hidden = api.post("/lists", name="私事", knowledge_scope="excluded")
    created = tools.create_task(
        "写周报", list_name="工作", due_date="2026-10-20", priority=3, tag_names=["周报"]
    )
    assert (created["list"], created["due"], created["tags"]) == ("工作", "2026-10-20", ["周报"])
    child = tools.create_task("收集数据", parent_id=created["id"])
    assert child["list_id"] == work["id"] and child["parent_id"] == created["id"]
    timed = tools.create_task("开会", due_at="2026-10-20T15:00:00+08:00")
    assert timed["list"] == "收集箱"
    assert (timed["is_all_day"], timed["due_at"]) == (False, "2026-10-20T07:00:00Z")
    assert timed["timezone"] == api.get("/settings")["timezone"]
    for bad in (
        dict(list_name="私事"),
        dict(list_name="没有"),
        dict(due_at="2026-10-20T15:00:00"),
        dict(due_date="2026-10-20", due_at="2026-10-20T15:00:00+08:00"),
    ):
        with pytest.raises(ValueError):
            tools.create_task("x", **bad)
    secret = api.task("秘密", list_id=hidden["id"])
    with pytest.raises(HTTPException):
        tools.create_task("x", parent_id=secret["id"])
    with pytest.raises(HTTPException):
        tools.update_task(secret["id"], title="改")

    moved = tools.update_task(timed["id"], due_date="2026-10-21", title="周会")
    assert (moved["title"], moved["is_all_day"], moved["due_date"]) == ("周会", True, "2026-10-21")
    assert moved["due_at"] is None
    cleared = tools.update_task(timed["id"], clear_dates=True, tag_names=[])
    assert cleared["due_date"] is None and cleared["tags"] == []
    assert tools.update_task(timed["id"], status="done")["status"] == "done"
    assert tools.update_task(timed["id"], status="open")["status"] == "open"
    repeating = api.task("日报", due_date="2099-10-14", repeat_rule="FREQ=DAILY")
    after = tools.update_task(repeating["id"], status="done")
    assert (after["status"], after["due_date"]) == ("open", "2099-10-15")


def test_mcp_mount(client):
    response = client.post(
        "/mcp/",
        headers={"Accept": "application/json, text/event-stream", "Host": "127.0.0.1:8000"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        },
    )
    assert response.status_code == 200
    assert response.json()["result"]["serverInfo"]["name"] == "todo"


def test_knowledge_tools_and_search_filters(api, factory):
    from datetime import UTC, datetime

    from app.models import Task, TaskCompletion
    from tests.test_knowledge import topic

    tools = TodoTools(factory)
    work = api.post("/lists", name="工作")
    hidden = api.post("/lists", name="秘密", knowledge_scope="excluded")
    first = api.task("完成事项", list_id=work["id"])
    repeat = api.task("重复事项", list_id=work["id"])
    secret = api.task("秘密哨兵", list_id=hidden["id"])
    with factory() as db:
        at = datetime(2026, 9, 28, 18, tzinfo=UTC)  # Sept 29 local
        row = db.get(Task, first["id"])
        row.status, row.completed_at = "done", at
        db.add(TaskCompletion(task_id=repeat["id"], occurrence=at.date(), completed_at=at))
        tp = topic(db, "项目", [first["id"], secret["id"]])
        db.commit()
        tid = tp.id
    assert tools.search_tasks(status="done", list_name="工作")[0]["id"] == first["id"]
    assert tools.search_tasks(completed_start="2026-09-28", completed_end="2026-09-29") == []
    assert {
        t["id"]
        for t in tools.search_tasks(completed_start="2026-09-29", completed_end="2026-09-30")
    } == {first["id"], repeat["id"]}
    assert tools.list_topics()[0]["id"] == tid
    assert len(tools.get_topic(tid)["tasks"]) == 1
    assert "秘密哨兵" not in str(tools.review("2026-09-28", "2026-10-05"))
    assert "秘密哨兵" not in str(tools.search_tasks(include_done=True))
    with pytest.raises(HTTPException):
        tools.get_task(secret["id"])
