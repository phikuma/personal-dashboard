import inspect

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.mcp import TodoTools


def test_todo_tools(api, factory):
    tools = TodoTools(factory)
    task = tools.create_task("Project", content="Unique Content", priority=3, due_date="2026-10-01")
    assert task["assignee"] == "me" and task["list"] == "收集箱"
    assert task["due"] == "2026-10-01"
    child = tools.create_task("Subtask", parent_id=task["id"])
    assert child["list_id"] == task["list_id"]
    assert tools.get_task(task["id"])["subtasks"][0]["title"] == "Subtask"
    updated = tools.update_task(task["id"], title="Revised", tag_names=["new", "new", "work"])
    assert updated["title"] == "Revised" and updated["tags"] == ["new", "work"]
    assert len(api.get("/tags")) == 2
    tools.update_task(child["id"], tag_names=["new"])
    assert len(api.get("/tags")) == 2
    assert tools.search_tasks("unique content")[0]["id"] == task["id"]
    assert len(tools.search_tasks(limit=1)) == 1
    assert len(tools.search_tasks()) == 2
    assert tools.search_tasks("%") == []
    api.patch(f"/tasks/{task['id']}", status="done")
    assert tools.search_tasks("revised") == []
    assert tools.search_tasks("revised", include_done=True)[0]["status"] == "done"
    assert tools.update_task(task["id"], tag_names=[])["status"] == "done"
    assert tools.get_task(task["id"])["tags"] == []
    assert "status" not in inspect.signature(tools.update_task).parameters
    with pytest.raises(TypeError):
        tools.update_task(task["id"], status="open")
    with pytest.raises(ValidationError):
        tools.update_task(task["id"], priority=2)
    api.delete(f"/tasks/{task['id']}")
    assert tools.search_tasks(include_done=True) == []
    with pytest.raises(HTTPException):
        tools.get_task(task["id"])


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
