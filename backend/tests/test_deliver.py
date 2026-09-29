import pytest
from fastapi import HTTPException

from app.mcp import TodoTools
from app.models import AgentRun


def home(config, task):
    folder = config.data_dir / "agent" / "tasks" / task["id"]
    folder.mkdir(parents=True)
    (folder / "report.md").write_text("报告")
    (folder / "out").mkdir()
    (folder / "out" / "table.csv").write_text("a,b")
    (config.data_dir / "agent" / "memory").mkdir()
    (config.data_dir / "agent" / "memory" / "note.md").write_text("笔记")
    return folder


def test_deliver_copies_attaches_and_awaits_review(api, config, factory, monkeypatch):
    api.patch("/settings", bark_url="https://bark.example/key")
    pushes = []
    monkeypatch.setattr("app.services.bark.send", lambda *a, **kw: pushes.append((a, kw)))
    task = api.task("季度/报告")
    folder = home(config, task)
    tools = TodoTools(factory, config)
    result = tools.deliver(
        task["id"], ["report.md", "memory/note.md", str(folder / "out"), "report.md"], "写完了"
    )
    base = "Agent 产出/季度_报告"
    assert result == {
        "task_id": task["id"],
        "delivered": [f"{base}/report.md", f"{base}/note.md", f"{base}/out"],
    }
    drive = config.data_dir / "drive" / base
    assert (drive / "report.md").read_text() == "报告"
    assert (drive / "out" / "table.csv").read_text() == "a,b"
    attached = api.get(f"/tasks/{task['id']}/attachments")
    assert [a["path"] for a in attached] == result["delivered"]
    current = api.get(f"/tasks/{task['id']}")
    assert (current["assignee"], current["agent_state"]) == ("agent", "awaiting_review")
    run = api.get("/agent/runs", task_id=task["id"])[0]
    assert (run["kind"], run["status"]) == ("deliver", "succeeded")
    assert run["result"]["summary"] == "写完了" and run["result"]["files"] == []
    assert run["result"]["delivered"] == result["delivered"]
    assert pushes[0][0][1:3] == ("交付：季度/报告", "写完了")
    assert pushes[0][1] == {"group": "agent", "path": f"/tasks/{task['id']}"}
    # Delivering again keeps both copies.
    tools.deliver(task["id"], ["report.md"], "改了一版")
    assert (drive / "report (1).md").exists()


def test_deliver_during_a_run_leaves_the_record_to_the_run(api, config, factory):
    task = api.task()
    home(config, task)
    run = api.post(f"/tasks/{task['id']}/agent/execute")
    with factory() as db:
        db.get(AgentRun, run["id"]).status = "running"
        db.commit()
    TodoTools(factory, config).deliver(task["id"], ["report.md"], "好了")
    assert [r["kind"] for r in api.get("/agent/runs", task_id=task["id"])] == ["execute"]
    assert api.get(f"/tasks/{task['id']}")["agent_state"] == "awaiting_review"


@pytest.mark.parametrize(
    "files,status",
    [
        ([], 400),
        (["missing.md"], 400),
        (["../../app.db"], 400),
        (["/etc/hosts"], 400),
        ([".."], 400),
        (["tasks"], 400),
        ([""], 400),
    ],
)
def test_deliver_rejects(api, config, factory, files, status):
    task = api.task()
    home(config, task)
    (config.data_dir / "app.db").touch()
    with pytest.raises(HTTPException) as error:
        TodoTools(factory, config).deliver(task["id"], files, "x")
    assert error.value.status_code == status


def test_deliver_needs_an_open_task(api, config, factory):
    task = api.task(status="done")
    home(config, task)
    with pytest.raises(HTTPException) as error:
        TodoTools(factory, config).deliver(task["id"], ["report.md"], "x")
    assert error.value.status_code == 400
    deleted = api.task()
    api.delete(f"/tasks/{deleted['id']}")
    with pytest.raises(HTTPException) as error:
        TodoTools(factory, config).deliver(deleted["id"], ["report.md"], "x")
    assert error.value.status_code == 404


def test_deliver_over_mcp(api, client, config):
    import json

    task = api.task()
    home(config, task)
    response = client.post(
        "/mcp/",
        headers={"Accept": "application/json, text/event-stream", "Host": "127.0.0.1:8000"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "deliver",
                "arguments": {"task_id": task["id"], "files": ["report.md"], "summary": "好了"},
            },
        },
    )
    result = response.json()["result"]
    assert not result.get("isError"), result
    assert json.loads(result["content"][0]["text"])["delivered"] == ["Agent 产出/task/report.md"]
