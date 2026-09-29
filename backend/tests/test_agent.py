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
    current = api.get(f"/tasks/{task['id']}")
    assert (current["assignee"], current["agent_state"]) == ("me", None)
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
    assert api.get(f"/tasks/{task['id']}")["agent_state"] is None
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


def test_agent_view(api):
    api.task("ordinary")
    first = api.task("assigned", assignee="agent")
    second = api.task("awaiting", agent_state="awaiting_review")
    api.task("done", assignee="agent", agent_state="awaiting_review", status="done")
    deleted = api.task("deleted", assignee="agent", agent_state="awaiting_review")
    api.delete(f"/tasks/{deleted['id']}")
    assert [t["id"] for t in api.get("/tasks", view="agent")] == [second["id"], first["id"]]
    assert api.get("/views/counts")["agent"] == 1
    api.patch(f"/tasks/{first['id']}", title="updated")
    assert api.get("/tasks", view="agent")[0]["id"] == first["id"]


def test_execution_endpoints(api, client, factory):
    for kind in ("execute", "followup"):
        task = api.task()
        path = f"/api/v1/tasks/{task['id']}/agent/{kind}"
        response = client.post(path, json={"message": "  补充要求  "})
        assert response.status_code == 200
        run = response.json()
        assert run["kind"] == kind and run["message"] == "补充要求"
        assert run["occurrence"] is None
        current = api.get(f"/tasks/{task['id']}")
        assert (current["assignee"], current["agent_state"]) == ("agent", "executing")
        assert client.post(path, json={"message": "第二次"}).status_code == 409
        api.post(f"/agent/runs/{run['id']}/cancel")
        for status in ("done", "wont_do"):
            api.patch(f"/tasks/{task['id']}", status=status)
            assert client.post(path, json={"message": "执行"}).status_code == 400
        api.patch(f"/tasks/{task['id']}", status="open")
        api.delete(f"/tasks/{task['id']}")
        assert client.post(path, json={"message": "执行"}).status_code == 400
    task = api.task()
    for body in ({}, {"message": ""}, {"message": " \n\t"}, {"message": None}):
        assert (
            client.post(f"/api/v1/tasks/{task['id']}/agent/followup", json=body).status_code == 422
        )
    run = api.post(f"/tasks/{task['id']}/agent/execute", message="  ")
    assert run["message"] is None
    assert client.get("/api/v1/agent/runs/missing/diff").status_code == 404
    assert client.get(f"/api/v1/agent/runs/{run['id']}/diff").status_code == 409
    with factory() as db:
        db.get(AgentRun, run["id"]).commit_before = "a" * 40
        db.commit()
    assert client.get(f"/api/v1/agent/runs/{run['id']}/diff").status_code == 409


def test_queued_execution_cancel_restores_previous_state(api, factory):
    from app.models import Task

    for kind in ("execute", "followup"):
        for previous_kind, status, state in (
            (None, None, None),
            ("refine", "succeeded", None),
            ("triage", "succeeded", None),
            ("execute", "failed", "awaiting_review"),
            ("followup", "succeeded", "awaiting_review"),
            ("scheduled", "cancelled", "awaiting_review"),
        ):
            for queued_status in ("queued", "waiting_auth"):
                task = api.task()
                with factory() as db:
                    if previous_kind:
                        db.add(
                            AgentRun(
                                task_id=task["id"],
                                kind=previous_kind,
                                status=status,
                                finished_at=utcnow() - timedelta(minutes=1),
                            )
                        )
                    db.get(Task, task["id"]).agent_state = state
                    db.commit()
                run = api.post(f"/tasks/{task['id']}/agent/{kind}", message="继续")
                with factory() as db:
                    db.get(AgentRun, run["id"]).status = queued_status
                    db.commit()
                api.post(f"/agent/runs/{run['id']}/cancel")
                assert api.get(f"/tasks/{task['id']}")["agent_state"] == state


def test_result_union_openapi(client):
    from pydantic import TypeAdapter

    from app.schemas.agent import AgentRunOut, ExecuteResult, RefineResult, TriageResult
    from tests.test_runner import EXECUTION, RESULT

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
    assert isinstance(result_type.validate_python(EXECUTION), ExecuteResult)
    schema = client.get("/openapi.json").json()["components"]["schemas"]
    assert schema["AgentRunOut"]["properties"]["result"]["anyOf"] == [
        {"$ref": "#/components/schemas/RefineResult"},
        {"$ref": "#/components/schemas/TriageResult"},
        {"$ref": "#/components/schemas/ExecuteResult"},
        {"$ref": "#/components/schemas/KnowledgeResult"},
        {"$ref": "#/components/schemas/ReportResult"},
        {"type": "null"},
    ]
