import json
from datetime import timedelta

from app.core.types import utcnow
from app.models import AgentRun
from app.services.agent import runtime


def test_triage_queue_and_cancel(api, client, factory):
    task = api.task("分析这个")
    path = f"/tasks/{task['id']}/agent/triage"
    run = api.post(path)
    assert (run["status"], run["kind"], run["task_title"]) == ("queued", "triage", "分析这个")
    current = api.get(f"/tasks/{task['id']}")
    assert (current["assignee"], current["agent_state"]) == ("agent", "triaging")
    assert client.post("/api/v1" + path).status_code == 409
    assert api.get("/agent/runs", task_id=task["id"]) == [run]
    assert api.get(f"/agent/runs/{run['id']}") == run
    cancelled = api.post(f"/agent/runs/{run['id']}/cancel")
    assert cancelled["status"] == "cancelled" and cancelled["finished_at"]
    assert api.get(f"/tasks/{task['id']}")["agent_state"] is None
    assert client.post(f"/api/v1/agent/runs/{run['id']}/cancel").status_code == 409
    running = api.post(path)
    with factory() as db:
        db.get(AgentRun, running["id"]).status = "running"
        db.commit()
    cancelled = api.post(f"/agent/runs/{running['id']}/cancel")
    assert cancelled["status"] == "running" and cancelled["cancel_requested"]
    assert api.get(f"/tasks/{task['id']}")["agent_state"] == "triaging"
    assert api.get("/agent/runs", limit=1)[0]["id"] == running["id"]
    api.delete(f"/tasks/{task['id']}")
    assert client.post("/api/v1" + path).status_code == 400
    assert client.post("/api/v1/tasks/missing/agent/triage").status_code == 404
    assert client.get("/api/v1/agent/runs/missing/events").status_code == 404


def test_waiting_cancel_status_login(api, client, factory):
    status = api.get("/agent/status")
    assert not status["runner_online"] and status["auth_state"] == "unknown"
    assert status["queued"] == status["running"] == 0
    assert api.post("/agent/login")["login_state"] == "requested"
    assert client.post("/api/v1/agent/login").status_code == 409
    with factory() as db:
        row = runtime(db)
        row.heartbeat_at, row.auth_state, row.account_email = utcnow(), "ok", "user@example.com"
        db.commit()
    status = api.get("/agent/status")
    assert status["runner_online"] and status["account_email"] == "user@example.com"
    assert client.post("/api/v1/agent/login").status_code == 409
    task = api.task()
    run = api.post(f"/tasks/{task['id']}/agent/triage")
    assert api.get("/agent/status")["queued"] == 1
    with factory() as db:
        db.get(AgentRun, run["id"]).status = "waiting_auth"
        runtime(db).heartbeat_at = utcnow() - timedelta(seconds=31)
        db.commit()
    assert not api.get("/agent/status")["runner_online"]
    assert api.post(f"/agent/runs/{run['id']}/cancel")["status"] == "cancelled"


def test_events_replay(api, client, factory, config):
    task = api.task()
    run = api.post(f"/tasks/{task['id']}/agent/triage")
    records = [json.dumps({"method": method}) for method in ("turn/started", "turn/completed")]
    (config.data_dir / "runs").mkdir()
    (config.data_dir / "runs" / f"{run['id']}.jsonl").write_text("\n".join(records) + "\n")
    with factory() as db:
        db.get(AgentRun, run["id"]).status = "succeeded"
        db.commit()
    with client.stream("GET", f"/api/v1/agent/runs/{run['id']}/events") as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        lines = list(response.iter_lines())
    assert lines == [
        f"data: {records[0]}",
        "",
        f"data: {records[1]}",
        "",
        "event: end",
        "data: {}",
        "",
    ]


def test_agent_view(api):
    api.task("ordinary")
    first = api.task("assigned", assignee="agent")
    second = api.task("awaiting", agent_state="awaiting_decision")
    api.task("done", assignee="agent", agent_state="awaiting_decision", status="done")
    deleted = api.task("deleted", assignee="agent", agent_state="awaiting_decision")
    api.delete(f"/tasks/{deleted['id']}")
    assert [t["id"] for t in api.get("/tasks", view="agent")] == [second["id"], first["id"]]
    assert api.get("/views/counts")["agent"] == 1
    api.patch(f"/tasks/{first['id']}", title="updated")
    assert api.get("/tasks", view="agent")[0]["id"] == first["id"]
