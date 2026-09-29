import asyncio
import json
import runpy
from types import SimpleNamespace

import pytest
from openai_codex import Sandbox

from app.core.types import utcnow
from app.models import AgentRun, Task
from app.runner.codex_adapter import TurnOutcome
from app.runner.main import Runner
from app.runner.prompts import (
    EXECUTE_SCHEMA,
    HANDOFF_INSTRUCTIONS,
    REFINE_INSTRUCTIONS,
    REFINE_SCHEMA,
    SCHEDULED_INSTRUCTIONS,
)
from app.runner.workspace import ensure_home, git
from app.schemas.agent import ExecuteResult, RefineOutput
from app.services.agent import runtime

RESULT = {
    "summary": "整理计划",
    "details": "上季度已有草稿",
    "related": [],
    "priority": 3,
    "due": None,
    "tags": [],
    "subtasks": [],
    "questions": [],
    "notes": "信息充足",
    "handoff": {"suggested": False, "reason": "一步就能做完"},
}


class FakeAdapter:
    def __init__(self, outcome=None):
        self.outcome = outcome or TurnOutcome("thread-1", "completed", json.dumps(RESULT))
        self.state = "ok"
        self.started = self.closed = self.interrupted = False
        self.login_started = asyncio.Event()
        self.login_continue = asyncio.Event()
        self.wait_cancel = False
        self.calls = []
        self.write_files = False

    async def start(self):
        self.started = True

    async def close(self):
        self.closed = True

    async def account(self):
        return self.state, "user@example.com" if self.state == "ok" else None

    async def ensure_project(self, task_id, name, root):
        self.projects = getattr(self, "projects", []) + [(task_id, name, root)]
        return f"project-{task_id}"

    async def start_device_login(self):
        async def wait():
            self.login_started.set()
            await self.login_continue.wait()
            self.state = "ok"
            return SimpleNamespace(success=True, error=None)

        async def cancel():
            pass

        return SimpleNamespace(
            verification_url="https://login.example", user_code="1234", wait=wait, cancel=cancel
        )

    async def run_turn(self, **kwargs):
        self.calls.append(kwargs)
        if self.write_files:
            (kwargs["cwd"] / "report.md").write_text("执行产出\n")
        kwargs["on_event"]({"ts": "now", "method": "turn/started", "payload": {}})
        if self.wait_cancel:
            while not kwargs["should_cancel"]():
                await asyncio.sleep(0.01)
            self.interrupted = True
            return TurnOutcome("thread-1", "interrupted")
        return self.outcome


def enqueue(api):
    task = api.task("测试分析", content="任务内容")
    return task, api.post(f"/tasks/{task['id']}/agent/refine")


def test_completed(api, factory, config, monkeypatch):
    task, run = enqueue(api)
    api.patch("/settings", bark_url="https://bark.example/key")
    calls = []
    monkeypatch.setattr("app.services.bark.send", lambda *a, **kw: calls.append((a, kw)))
    adapter = FakeAdapter()

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        await runner.tick()
        assert list(runner.active) == [run["id"]]
        await asyncio.gather(*runner.active.values())
        await runner.close()

    asyncio.run(scenario())
    assert adapter.started and adapter.closed
    call = adapter.calls[0]
    assert call["thread_id"] is None and call["sandbox"] == Sandbox.read_only
    assert call["effort"] == "medium" and call["schema"] == REFINE_SCHEMA
    assert call["instructions"] == REFINE_INSTRUCTIONS
    assert set(REFINE_SCHEMA["required"]) == set(RefineOutput.model_fields)
    saved = api.get(f"/agent/runs/{run['id']}")
    assert saved["status"] == "succeeded"
    assert saved["result"]["applied"]["priority"] == 3
    assert saved["thread_id"] == "thread-1" and saved["started_at"] and saved["finished_at"]
    assert "收集箱" in saved["prompt"] and "任务内容" in saved["prompt"]
    current = api.get(f"/tasks/{task['id']}")
    assert (current["assignee"], current["agent_state"], current["priority"]) == ("me", None, 3)
    assert current["codex_thread_id"] == "thread-1"
    assert current["content"].startswith("任务内容\n\n—— Agent 补充")
    assert (
        json.loads((config.data_dir / "runs" / f"{run['id']}.jsonl").read_text())["method"]
        == "turn/started"
    )
    assert calls == []


@pytest.mark.parametrize("text", ["not json", "{}", json.dumps({**RESULT, "priority": 2})])
def test_invalid_result(api, factory, config, text):
    task, run = enqueue(api)

    async def scenario():
        runner = Runner(factory, config, FakeAdapter(TurnOutcome("thread", "completed", text)))
        await runner.start()
        await runner.execute(runner.claim())
        await runner.close()

    asyncio.run(scenario())
    saved = api.get(f"/agent/runs/{run['id']}")
    assert saved["status"] == "failed" and saved["error"] == "输出格式不符合要求"
    assert api.get(f"/tasks/{task['id']}")["agent_state"] is None


def test_unauthorized_login_requeues(api, factory, config, monkeypatch):
    task, run = enqueue(api)
    _, second = enqueue(api)
    api.patch("/settings", bark_url="https://bark.example/key")
    calls = []
    monkeypatch.setattr("app.services.bark.send", lambda *a, **kw: calls.append((a, kw)))
    adapter = FakeAdapter(TurnOutcome("thread", "unauthorized", error="expired"))

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        assert runner.claim() == run["id"]
        await runner.execute(run["id"])
        assert runner.claim() is None
        await runner.set_auth("waiting_auth")
        with factory() as db:
            assert db.get(AgentRun, second["id"]).status == "waiting_auth"
            assert db.get(Task, task["id"]).agent_state is None
            assert runtime(db).auth_alerted_at is not None
            runtime(db).login_state = "requested"
            db.commit()
        adapter.state = "waiting_auth"
        await runner.tick()
        await asyncio.wait_for(adapter.login_started.wait(), 1)
        with factory() as db:
            row = runtime(db)
            assert (row.login_state, row.login_code) == ("waiting_user", "1234")
        await runner.tick()
        assert not runner.active
        adapter.login_continue.set()
        await runner.login
        with factory() as db:
            row = runtime(db)
            assert (row.auth_state, row.login_state) == ("ok", "succeeded")
            assert row.auth_alerted_at is None and row.login_code is None
            assert db.get(AgentRun, run["id"]).status == "queued"
            assert db.get(AgentRun, second["id"]).status == "queued"
        assert runner.claim() == run["id"]
        await runner.close()

    asyncio.run(scenario())
    assert len(calls) == 1 and calls[0][0][1:3] == ("Codex 登录失效", "打开设置重新登录")


def test_cancel_running(api, factory, config):
    task, run = enqueue(api)
    adapter = FakeAdapter()
    adapter.wait_cancel = True

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        await runner.tick()
        with factory() as db:
            db.get(AgentRun, run["id"]).cancel_requested = True
            db.commit()
        await asyncio.gather(*runner.active.values())
        await runner.close()

    asyncio.run(scenario())
    assert adapter.interrupted
    assert api.get(f"/agent/runs/{run['id']}")["status"] == "cancelled"
    assert api.get(f"/tasks/{task['id']}")["agent_state"] is None


def test_stale_running_and_claim_once(api, factory, config):
    task, run = enqueue(api)
    with factory() as db:
        db.get(AgentRun, run["id"]).status = "running"
        db.commit()

    async def scenario():
        runner = Runner(factory, config, FakeAdapter())
        await runner.start()
        with factory() as db:
            saved = db.get(AgentRun, run["id"])
            assert (saved.status, saved.error) == ("failed", "runner 重启")
            assert saved.finished_at and db.get(Task, task["id"]).agent_state is None
        _, queued = enqueue(api)
        assert runner.claim() == queued["id"]
        assert Runner(factory, config, FakeAdapter()).claim() is None
        await runner.close()

    asyncio.run(scenario())


def test_workspace(tmp_path):
    repo = tmp_path / "repo"
    source = repo / "deploy/agent-home"
    source.mkdir(parents=True)
    (source / "AGENTS.md").write_text("instructions")
    (source / ".gitignore").write_text("repos/")
    home = ensure_home(tmp_path / "data", repo)
    assert (home / ".git").is_dir() and (home / "tasks").is_dir()
    assert (home / "AGENTS.md").read_text() == "instructions"
    assert (home / ".gitignore").read_text() == "repos/"
    (home / "AGENTS.md").write_text("customized")
    ensure_home(tmp_path / "data", repo)
    assert (home / "AGENTS.md").read_text() == "customized"


def test_module_entry(monkeypatch):
    called = []

    async def main():
        called.append(True)

    monkeypatch.setattr("app.runner.main.main", main)
    runpy.run_module("app.runner", run_name="__main__")
    assert called == [True]


def test_timeout_and_exception(api, factory, config):
    config.agent_turn_timeout = 1
    task, run = enqueue(api)

    class SlowAdapter(FakeAdapter):
        async def run_turn(self, **kwargs):
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                self.interrupted = True
                raise

    adapter = SlowAdapter()

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        await runner.execute(runner.claim())
        assert adapter.interrupted
        with factory() as db:
            saved = db.get(AgentRun, run["id"])
            assert (saved.status, saved.error) == ("failed", "超时")
            assert db.get(Task, task["id"]).agent_state is None
        _, second = enqueue(api)

        async def broken(**kwargs):
            raise RuntimeError("connection failed")

        adapter.run_turn = broken
        await runner.execute(runner.claim())
        with factory() as db:
            saved = db.get(AgentRun, second["id"])
            assert (saved.status, saved.error) == ("failed", "connection failed")
        await runner.close()

    asyncio.run(scenario())


def test_logged_out_start_and_failed_login(api, factory, config):
    _, run = enqueue(api)
    adapter = FakeAdapter()
    adapter.state = "waiting_auth"
    cancelled = []

    async def failed_login():
        async def wait():
            return SimpleNamespace(success=False, error="code expired")

        async def cancel():
            cancelled.append(True)

        return SimpleNamespace(
            verification_url="https://login.example", user_code="1234", wait=wait, cancel=cancel
        )

    adapter.start_device_login = failed_login

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        with factory() as db:
            assert db.get(AgentRun, run["id"]).status == "waiting_auth"
        assert runner.claim() is None
        await runner.device_login()
        with factory() as db:
            row = runtime(db)
            assert (row.login_state, row.login_error) == ("failed", "code expired")
            assert row.auth_state == "waiting_auth" and row.login_code is None
        await runner.close()

    asyncio.run(scenario())
    assert cancelled == [True]


def test_main_startup_with_injected_adapter(api, factory, config, monkeypatch):
    from app.runner import main as entry

    adapter = FakeAdapter()
    monkeypatch.setattr(entry, "config", config)
    monkeypatch.setattr(entry, "CodexAdapter", lambda config: adapter)

    async def scenario():
        task = asyncio.create_task(entry.main())
        while not adapter.started:
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert adapter.closed


def test_shutdown_during_notification_preserves_result(api, factory, config):
    run = api.post(f"/tasks/{api.task()['id']}/agent/execute")

    async def scenario():
        outcome = TurnOutcome("thread-1", "completed", REPLY)
        runner = Runner(factory, config, FakeAdapter(outcome))
        await runner.start()
        notifying = asyncio.Event()

        async def notify(*args):
            notifying.set()
            await asyncio.sleep(30)

        runner.notify = notify
        await runner.tick()
        await asyncio.wait_for(notifying.wait(), 1)
        await runner.close()
        with factory() as db:
            saved = db.get(AgentRun, run["id"])
            assert saved.status == "succeeded" and saved.result["report"] == REPLY

    asyncio.run(scenario())


EXECUTION = {
    "summary": "已整理资料",
    "outcome": "done",
    "report": "# 报告\n执行完成",
    "files": ["report.md"],
    "questions": [],
    "next_steps": [],
}

REPLY = "**已整理资料**，报告在 report.md。\n\n## 做了什么\n- 查了三个来源"


@pytest.mark.parametrize("kind", ["execute", "followup", "scheduled"])
def test_execution_result_and_snapshots(api, factory, config, monkeypatch, kind):
    task, refine = enqueue(api)
    with factory() as db:
        previous = db.get(AgentRun, refine["id"])
        previous.status, previous.finished_at = "succeeded", utcnow()
        db.get(Task, task["id"]).codex_thread_id = "refine-thread"
        db.commit()
    if kind == "scheduled":
        with factory() as db:
            run = AgentRun(task_id=task["id"], kind=kind, occurrence="2026-09-28")
            db.add(run)
            db.commit()
            run_id = run.id
    else:
        run_id = api.post(f"/tasks/{task['id']}/agent/{kind}", message="请列出来源")["id"]
    api.patch("/settings", bark_url="https://bark.example/key")
    calls = []
    monkeypatch.setattr("app.services.bark.send", lambda *a, **kw: calls.append((a, kw)))
    text = json.dumps(EXECUTION) if kind == "scheduled" else REPLY
    adapter = FakeAdapter(TurnOutcome("execution-thread", "completed", text))
    adapter.write_files = True
    scheduled = []

    async def scenario():
        runner = Runner(factory, config, adapter)

        def after_scheduled(db, task, run):
            assert db.get(AgentRun, run.id) is run
            scheduled.append(run.id)

        runner.after_scheduled = after_scheduled
        await runner.start()
        await runner.execute(runner.claim())
        await runner.close()

    asyncio.run(scenario())
    call = adapter.calls[0]
    assert call["thread_id"] == ("refine-thread" if kind == "followup" else None)
    if kind == "execute":
        cwd = config.data_dir / "agent" / "tasks" / task["id"]
        assert adapter.projects == [(task["id"], "测试分析", cwd)]
        assert call["project_id"] == f"project-{task['id']}"
        handoff = (cwd / "HANDOFF.md").read_text()
        assert handoff.startswith("# 交接：测试分析") and "请列出来源" in handoff
        assert f'deliver(task_id="{task["id"]}"' in handoff and handoff.strip() in call["prompt"]
    else:
        assert call["project_id"] is None
    assert call["sandbox"] == Sandbox.workspace_write and call["effort"] == "high"
    if kind == "scheduled":
        assert call["instructions"] == SCHEDULED_INSTRUCTIONS and call["schema"] == EXECUTE_SCHEMA
        assert "2026-09-28" in call["prompt"] and "notes.md" in call["prompt"]
        expected = {**EXECUTION, "delivered": []}
    else:
        assert call["instructions"] == HANDOFF_INSTRUCTIONS and call["schema"] is None
        assert "请列出来源" in call["prompt"] and "schema" not in call["prompt"]
        expected = {
            "summary": "已整理资料，报告在 report.md。",
            "outcome": None,
            "report": REPLY,
            "files": [],
            "questions": [],
            "next_steps": [],
            "delivered": [],
        }
    if kind == "execute":
        assert "任务内容" in call["prompt"]
    saved = api.get(f"/agent/runs/{run_id}")
    assert saved["result"] == expected and saved["status"] == "succeeded"
    assert saved["commit_before"] and saved["commit_after"] != saved["commit_before"]
    assert saved["thread_id"] == "execution-thread"
    current = api.get(f"/tasks/{task['id']}")
    assert current["codex_thread_id"] == "execution-thread"
    assert current["agent_state"] == (None if kind == "scheduled" else "awaiting_review")
    diff = api.get(f"/agent/runs/{run_id}/diff")
    assert diff["files"][0]["path"] == f"tasks/{task['id']}/report.md"
    label = "执行完成" if kind == "scheduled" else "Agent 回复"
    assert calls[0][0][1:3] == (f"{label}：测试分析", expected["summary"])
    assert calls[0][1] == {"group": "agent", "path": f"/tasks/{task['id']}"}
    assert scheduled == ([run_id] if kind == "scheduled" else [])
    assert set(EXECUTE_SCHEMA["required"]) == set(ExecuteResult.model_fields) - {"delivered"}


@pytest.mark.parametrize(
    "failure", ["failed", "cancelled", "timeout", "shutdown", "exception", "invalid"]
)
def test_execution_failure_snapshots(api, factory, config, monkeypatch, failure):
    task = api.task()
    run = api.post(f"/tasks/{task['id']}/agent/execute")
    api.patch("/settings", bark_url="https://bark.example/key")
    calls = []
    monkeypatch.setattr("app.services.bark.send", lambda *a, **kw: calls.append((a, kw)))
    adapter = FakeAdapter(TurnOutcome("failed-thread", "failed", error="执行出错"))
    adapter.write_files = True
    adapter.wait_cancel = failure == "cancelled"
    if failure == "invalid":
        adapter.outcome = TurnOutcome("failed-thread", "completed", "  \n")
    entered = asyncio.Event()
    original = adapter.run_turn

    async def turn(**kwargs):
        result = await original(**kwargs)
        entered.set()
        if failure in ("timeout", "shutdown"):
            await asyncio.sleep(30)
        if failure == "exception":
            raise RuntimeError("执行异常")
        return result

    adapter.run_turn = turn
    config.agent_execute_timeout = 1

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        if failure == "cancelled":
            with factory() as db:
                db.get(AgentRun, run["id"]).cancel_requested = True
                db.commit()
        await runner.tick()
        if failure == "shutdown":
            await entered.wait()
            await runner.close()
        else:
            await asyncio.gather(*runner.active.values())
            await runner.close()

    asyncio.run(scenario())
    saved = api.get(f"/agent/runs/{run['id']}")
    assert saved["status"] == ("cancelled" if failure in ("cancelled", "shutdown") else "failed")
    assert saved["commit_before"] and saved["commit_after"] != saved["commit_before"]
    assert "执行产出" in api.get(f"/agent/runs/{run['id']}/diff")["patch"]
    assert api.get(f"/tasks/{task['id']}")["agent_state"] == "awaiting_review"
    if saved["status"] == "failed":
        assert calls[0][0][1:3] == ("执行失败：task", saved["error"])


def test_execute_recovery_and_auth_snapshots(api, factory, config):
    task = api.task()
    run = api.post(f"/tasks/{task['id']}/agent/execute")
    with factory() as db:
        db.get(AgentRun, run["id"]).status = "running"
        db.commit()
    adapter = FakeAdapter(TurnOutcome("auth-thread", "unauthorized", error="登录失效"))

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        assert api.get(f"/tasks/{task['id']}")["agent_state"] == "awaiting_review"
        retry = api.post(f"/tasks/{task['id']}/agent/execute")
        await runner.execute(runner.claim())
        saved = api.get(f"/agent/runs/{retry['id']}")
        assert saved["status"] == "waiting_auth" and saved["commit_after"]
        assert api.get(f"/tasks/{task['id']}")["agent_state"] == "executing"
        await runner.set_auth("ok")
        adapter.outcome = TurnOutcome("auth-thread", "completed", json.dumps(EXECUTION))
        await runner.execute(runner.claim())
        resumed = api.get(f"/agent/runs/{retry['id']}")
        assert resumed["commit_before"] == saved["commit_before"]
        assert resumed["commit_after"] != saved["commit_after"]
        assert adapter.calls[-1]["thread_id"] == "auth-thread"
        await runner.close()

    asyncio.run(scenario())


def test_snapshot_failure_does_not_fail_run(api, factory, config, monkeypatch):
    task = api.task()
    run = api.post(f"/tasks/{task['id']}/agent/execute")

    async def scenario():
        runner = Runner(
            factory, config, FakeAdapter(TurnOutcome("thread", "completed", json.dumps(EXECUTION)))
        )
        await runner.start()

        def broken(*args):
            raise RuntimeError("git failed")

        monkeypatch.setattr("app.runner.main.snapshot", broken)
        await runner.execute(runner.claim())
        await runner.close()

    asyncio.run(scenario())
    saved = api.get(f"/agent/runs/{run['id']}")
    assert saved["status"] == "succeeded"
    assert saved["commit_before"] is saved["commit_after"] is None


def test_empty_snapshots_and_local_git_config(tmp_path):
    home = ensure_home(tmp_path)
    initial = git(home, "rev-parse", "HEAD").strip()
    ensure_home(tmp_path)
    assert git(home, "rev-parse", "HEAD").strip() == initial
    for key, value in (
        ("user.name", "pd-agent"),
        ("user.email", "agent@localhost"),
        ("commit.gpgsign", "false"),
    ):
        assert git(home, "config", "--local", key).strip() == value
    assert (tmp_path / "agent-env").is_dir()


@pytest.mark.parametrize("phase", ["before", "after"])
def test_shutdown_during_snapshot_finishes_run(api, factory, config, monkeypatch, phase):
    from threading import Event

    from app.runner.workspace import snapshot

    task = api.task()
    run = api.post(f"/tasks/{task['id']}/agent/execute")
    release = Event()

    async def scenario():
        runner = Runner(
            factory, config, FakeAdapter(TurnOutcome("thread", "completed", json.dumps(EXECUTION)))
        )
        await runner.start()
        entered = asyncio.Event()
        loop = asyncio.get_running_loop()

        def slow_snapshot(home, message):
            if message.endswith(phase):
                loop.call_soon_threadsafe(entered.set)
                assert release.wait(5)
            return snapshot(home, message)

        monkeypatch.setattr("app.runner.main.snapshot", slow_snapshot)
        await runner.tick()
        await asyncio.wait_for(entered.wait(), 3)
        pending = runner.active[run["id"]]
        pending.cancel()
        await asyncio.sleep(0)
        assert not pending.done()
        release.set()
        await asyncio.gather(pending, return_exceptions=True)
        await runner.close()
        assert not runner.git_lock.locked()

    asyncio.run(scenario())
    saved = api.get(f"/agent/runs/{run['id']}")
    assert saved["status"] == "cancelled"
    assert saved["commit_before"] and saved["commit_after"]
    assert api.get(f"/tasks/{task['id']}")["agent_state"] == "awaiting_review"


def test_hand_over_reply_counts_deliveries(api, factory, config, monkeypatch):
    from app.mcp import TodoTools

    task = api.task("写报告")
    old = config.data_dir / "agent" / "tasks" / task["id"]
    old.mkdir(parents=True)
    (old / "old.md").write_text("早先交付的")
    TodoTools(factory, config).deliver(task["id"], ["old.md"], "上一版")
    run = api.post(f"/tasks/{task['id']}/agent/execute")
    api.patch("/settings", bark_url="https://bark.example/key")
    calls = []
    monkeypatch.setattr("app.services.bark.send", lambda *a, **kw: calls.append((a, kw)))

    class Delivering(FakeAdapter):
        async def run_turn(self, **kwargs):
            (kwargs["cwd"] / "report.md").write_text("报告")
            TodoTools(factory, config).deliver(task["id"], ["report.md"], "写完了")
            return TurnOutcome("t", "completed", "# 报告写完了\n\n见附件。")

    async def scenario():
        runner = Runner(factory, config, Delivering())
        await runner.start()
        await runner.execute(runner.claim())
        await runner.close()

    asyncio.run(scenario())
    result = api.get(f"/agent/runs/{run['id']}")["result"]
    assert (result["summary"], result["outcome"]) == ("报告写完了", "done")
    assert result["delivered"] == ["Agent 产出/写报告/report.md"]
    assert calls[-1][0][1:3] == ("已交付：写报告", "报告写完了")
    kinds = [r["kind"] for r in api.get("/agent/runs", task_id=task["id"])]
    assert kinds == ["execute", "deliver"]
