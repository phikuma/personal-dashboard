import asyncio
import json
import runpy
from types import SimpleNamespace

import pytest

from app.models import AgentRun, Task
from app.runner.codex_adapter import TurnOutcome
from app.runner.main import Runner
from app.runner.workspace import ensure_home
from app.services.agent import runtime

RESULT = {
    "summary": "整理计划",
    "verdict": "actionable",
    "duplicates": [],
    "priority": 3,
    "suggested_due": None,
    "tags": [],
    "subtasks": [],
    "agent_can_do": ["调研"],
    "questions": [],
    "notes": "信息充足",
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

    async def start(self):
        self.started = True

    async def close(self):
        self.closed = True

    async def account(self):
        return self.state, "user@example.com" if self.state == "ok" else None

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
        kwargs["on_event"]({"ts": "now", "method": "turn/started", "payload": {}})
        if self.wait_cancel:
            while not kwargs["should_cancel"]():
                await asyncio.sleep(0.01)
            self.interrupted = True
            return TurnOutcome("thread-1", "interrupted")
        return self.outcome


def enqueue(api):
    task = api.task("测试分析", content="任务内容")
    return task, api.post(f"/tasks/{task['id']}/agent/triage")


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
    saved = api.get(f"/agent/runs/{run['id']}")
    assert saved["status"] == "succeeded" and saved["result"] == RESULT
    assert saved["thread_id"] == "thread-1" and saved["started_at"] and saved["finished_at"]
    assert "收集箱" in saved["prompt"] and "任务内容" in saved["prompt"]
    current = api.get(f"/tasks/{task['id']}")
    assert (
        current["agent_state"] == "awaiting_decision" and current["codex_thread_id"] == "thread-1"
    )
    assert (
        json.loads((config.data_dir / "runs" / f"{run['id']}.jsonl").read_text())["method"]
        == "turn/started"
    )
    assert calls[0][0][1:3] == ("分析完成：测试分析", "整理计划")
    assert calls[0][1] == {"group": "agent", "path": f"/tasks/{task['id']}"}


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
            assert db.get(Task, task["id"]).agent_state == "triaging"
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
    _, run = enqueue(api)

    async def scenario():
        runner = Runner(factory, config, FakeAdapter())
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
            assert saved.status == "succeeded" and saved.result == RESULT

    asyncio.run(scenario())
