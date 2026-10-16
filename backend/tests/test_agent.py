import json
from datetime import timedelta

from app.core.types import utcnow
from app.models import AgentRun
from app.services.agent import runtime


def test_refine_queue_and_cancel(api, client, factory):
    task = api.task("完善这个")
    path = f"/tasks/{task['id']}/agent/refine"
    run = api.post(path)
    assert (run["status"], run["kind"], run["task_title"]) == ("queued", "refine", "完善这个")
    assert client.post("/api/v1" + path).status_code == 409
    assert api.get("/agent/runs", task_id=task["id"]) == [run]
    assert api.get(f"/agent/runs/{run['id']}") == run
    cancelled = api.post(f"/agent/runs/{run['id']}/cancel")
    assert cancelled["status"] == "cancelled" and cancelled["finished_at"]
    assert client.post(f"/api/v1/agent/runs/{run['id']}/cancel").status_code == 409
    running = api.post(path)
    with factory() as db:
        db.get(AgentRun, running["id"]).status = "running"
        db.commit()
    cancelled = api.post(f"/agent/runs/{running['id']}/cancel")
    assert cancelled["status"] == "running" and cancelled["cancel_requested"]
    assert api.get("/agent/runs", limit=1)[0]["id"] == running["id"]
    done = api.task(status="done")
    assert client.post(f"/api/v1/tasks/{done['id']}/agent/refine").status_code == 400
    api.delete(f"/tasks/{task['id']}")
    assert client.post("/api/v1" + path).status_code == 400
    assert client.post("/api/v1/tasks/missing/agent/refine").status_code == 404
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
    run = api.post(f"/tasks/{task['id']}/agent/refine")
    assert api.get("/agent/status")["queued"] == 1
    with factory() as db:
        db.get(AgentRun, run["id"]).status = "waiting_auth"
        runtime(db).heartbeat_at = utcnow() - timedelta(seconds=31)
        db.commit()
    assert not api.get("/agent/status")["runner_online"]
    assert api.post(f"/agent/runs/{run['id']}/cancel")["status"] == "cancelled"


def test_events_replay(api, client, factory, config):
    task = api.task()
    run = api.post(f"/tasks/{task['id']}/agent/refine")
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


def test_no_hand_over(api, client):
    task = api.task()
    for kind in ("execute", "followup"):
        response = client.post(f"/api/v1/tasks/{task['id']}/agent/{kind}", json={})
        assert response.status_code == 404
    assert client.get("/api/v1/tasks", params={"view": "agent"}).status_code == 422
    assert "agent" not in api.get("/views/counts")
    assert "assignee" not in api.get(f"/tasks/{task['id']}")


def test_result_union_openapi(client):
    from pydantic import TypeAdapter

    from app.schemas.agent import AgentRunOut, ExecuteResult, RefineResult, TriageResult
    from tests.test_runner import RESULT

    execution = {
        "summary": "已整理资料",
        "outcome": "done",
        "report": "# 报告",
        "files": ["report.md"],
        "questions": [],
        "next_steps": [],
        "delivered": [],
    }
    triage = {
        "summary": "旧的分析",
        "verdict": "actionable",
        "duplicates": [],
        "priority": 3,
        "suggested_due": None,
        "tags": [],
        "subtasks": [],
        "agent_can_do": [],
        "questions": [],
        "notes": "",
    }
    refined = {**RESULT, "applied": {}}
    result_type = TypeAdapter(AgentRunOut.model_fields["result"].annotation)
    assert isinstance(result_type.validate_python(refined), RefineResult)
    assert isinstance(result_type.validate_python(triage), TriageResult)
    assert isinstance(result_type.validate_python(execution), ExecuteResult)
    schema = client.get("/openapi.json").json()["components"]["schemas"]
    assert schema["AgentRunOut"]["properties"]["result"]["anyOf"] == [
        {"$ref": "#/components/schemas/RefineResult"},
        {"$ref": "#/components/schemas/TriageResult"},
        {"$ref": "#/components/schemas/ExecuteResult"},
        {"$ref": "#/components/schemas/KnowledgeResult"},
        {"$ref": "#/components/schemas/ReportResult"},
        {"$ref": "#/components/schemas/ChatResult"},
        {"type": "null"},
    ]
