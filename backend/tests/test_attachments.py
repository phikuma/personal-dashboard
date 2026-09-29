import json

import pytest
from sqlalchemy import event, select

from app.mcp import TodoTools
from app.models import AgentRun, TaskAttachment
from app.runner.main import Runner
from app.services import drive


def indexed(api, config, name, *, directory=False):
    path = config.data_dir / "drive" / name
    if directory:
        path.mkdir()
    else:
        path.write_text(name)
    return next(row for row in api.get("/drive/list")["entries"] if row["name"] == name)


def test_attachment_crud_counts_trash_restore_and_cascade(api, client, config, factory):
    task = api.task()
    other = api.task("other")
    empty = api.task("empty")
    url = f"/tasks/{task['id']}/attachments"
    assert task["attachment_count"] == 0 and api.get(url) == []
    file = indexed(api, config, "a.md")
    folder = indexed(api, config, "folder", directory=True)
    assert api.post(url, file_id=folder["id"]) == [folder]
    assert api.post(url, file_id=file["id"]) == [folder, file]
    assert api.post(url, file_id=folder["id"]) == [folder, file]
    api.post(f"/tasks/{other['id']}/attachments", file_id=file["id"])
    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        if "task_attachments" in statement and "GROUP BY" in statement:
            statements.append(statement)

    engine = factory.kw["bind"]
    event.listen(engine, "before_cursor_execute", record)
    try:
        counts = {row["id"]: row["attachment_count"] for row in api.get("/tasks", view="inbox")}
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert counts == {task["id"]: 2, other["id"]: 1, empty["id"]: 0}
    assert len(statements) == 1
    assert api.get(f"/tasks/{task['id']}")["attachment_count"] == 2
    api.post("/drive/delete", paths=["a.md"])
    assert api.get(url) == [folder]
    assert api.get(f"/tasks/{task['id']}")["attachment_count"] == 1
    assert client.post("/api/v1" + url, json={"file_id": file["id"]}).status_code == 404
    assert client.post("/api/v1" + url, json={"file_id": "missing"}).status_code == 404
    api.post(f"/drive/trash/{file['id']}/restore")
    assert api.get(url) == [folder, file]
    assert api.get(f"/tasks/{task['id']}")["attachment_count"] == 2
    assert api.delete(url + f"/{folder['id']}") == [file]
    assert api.delete(url + f"/{folder['id']}") == [file]
    assert (config.data_dir / "drive/folder").is_dir()
    api.post("/drive/delete", paths=["a.md"])
    api.delete(f"/drive/trash/{file['id']}")
    with factory() as db:
        assert list(db.scalars(select(TaskAttachment))) == []
    api.post(url, file_id=folder["id"])
    api.delete(f"/tasks/{task['id']}")
    for method, suffix, body in (
        ("get", "", None),
        ("post", "", {"file_id": folder["id"]}),
        ("delete", f"/{folder['id']}", None),
    ):
        assert client.request(method, "/api/v1" + url + suffix, json=body).status_code == 404
        assert (
            client.request(
                method, "/api/v1/tasks/missing/attachments" + suffix, json=body
            ).status_code
            == 404
        )
    api.delete("/trash")
    with factory() as db:
        assert list(db.scalars(select(TaskAttachment))) == []


@pytest.mark.parametrize("kind", ["refine", "execute", "scheduled"])
def test_runner_prompts_have_live_absolute_attachment_paths(api, config, factory, kind):
    task = api.task("任务标题", content="任务正文")
    file = indexed(api, config, "报告.md")
    folder = indexed(api, config, "资料", directory=True)
    hidden = indexed(api, config, "hidden")
    url = f"/tasks/{task['id']}/attachments"
    for row in (file, folder, hidden):
        api.post(url, file_id=row["id"])
    api.post("/drive/delete", paths=["hidden"])
    with factory() as db:
        run = AgentRun(task_id=task["id"], kind=kind, occurrence="2026-09-28")
        db.add(run)
        db.commit()
        run_id = run.id
    runner = Runner(factory, config, adapter=object())
    _, prompt, returned_kind, _, _ = runner.prepare(run_id)
    root = (config.data_dir / "drive").resolve()
    assert returned_kind == kind
    assert f"云盘在 {root}，你可以直接读取里面的文件（只读）。" in prompt
    assert f"- 附件：\n  - {root / '报告.md'}\n  - {root / '资料'}" in prompt
    assert "hidden" not in prompt
    assert "任务标题" in prompt and "任务正文" in prompt and "收集箱" in prompt
    with factory() as db:
        assert db.get(AgentRun, run_id).prompt == prompt
    api.delete(url + f"/{file['id']}")
    api.delete(url + f"/{folder['id']}")
    prompt = runner.prepare(run_id)[1]
    assert "- 附件：" not in prompt and f"云盘在 {root}" in prompt


def test_mcp_get_task_attachment_paths_follow_moves_and_hide_unsafe_files(
    api, client, config, factory
):
    task = api.task()
    file = indexed(api, config, "file.md")
    api.post(f"/tasks/{task['id']}/attachments", file_id=file["id"])
    tools = TodoTools(factory, config)
    root = (config.data_dir / "drive").resolve()
    assert tools.get_task(task["id"])["attachments"] == [str(root / "file.md")]
    response = client.post(
        "/mcp/",
        headers={"Accept": "application/json, text/event-stream", "Host": "127.0.0.1:8000"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "get_task", "arguments": {"task_id": task["id"]}},
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert not result.get("isError")
    content = json.loads(result["content"][0]["text"])
    assert content["attachments"] == [str(root / "file.md")]
    (root / "file.md").rename(root / "renamed.md")
    with factory() as db:
        drive.reconcile(db)
    assert tools.get_task(task["id"])["attachments"] == [str(root / "renamed.md")]
    api.post("/drive/delete", paths=["renamed.md"])
    assert tools.get_task(task["id"])["attachments"] == []
    api.post(f"/drive/trash/{file['id']}/restore")
    assert tools.get_task(task["id"])["attachments"] == [str(root / "renamed.md")]
    (root / "renamed.md").unlink()
    assert tools.get_task(task["id"])["attachments"] == []
    (root / "renamed.md").symlink_to(config.data_dir / "app.db")
    assert tools.get_task(task["id"])["attachments"] == []
