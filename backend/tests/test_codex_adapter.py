import asyncio
import json
from types import SimpleNamespace

import pytest

from app.runner import codex_adapter as module


class Payload:
    def __init__(self, data):
        self.data = data

    def model_dump(self, **kwargs):
        assert kwargs == {"mode": "json", "by_alias": True}
        return self.data


def notification(method, data):
    return SimpleNamespace(method=method, payload=Payload(data))


class FakeTurn:
    def __init__(self, events):
        self.events = events
        self.interrupted = asyncio.Event()
        self.hang = False

    async def stream(self):
        for event in self.events:
            yield event
        if self.hang:
            await self.interrupted.wait()
            yield notification("turn/completed", {"turn": {"status": "interrupted", "error": None}})

    async def interrupt(self):
        self.interrupted.set()


class FakeCodex:
    def __init__(self, config):
        self.config = config
        self.started = self.closed = False
        self.turn_handle = FakeTurn([])
        self.logged_in = True

    async def __aenter__(self):
        self.started = True
        return self

    async def close(self):
        self.closed = True

    async def account(self):
        return SimpleNamespace(
            account=SimpleNamespace(root=SimpleNamespace(email="me@example.com"))
            if self.logged_in
            else None
        )

    async def login_chatgpt_device_code(self):
        return "login-handle"

    async def thread_resume(self, thread_id, **kwargs):
        self.resumed = thread_id
        if getattr(self, "resume_error", None):
            raise self.resume_error
        return await self.thread_start(**kwargs)

    async def thread_start(self, **kwargs):
        self.thread_args = kwargs

        async def turn(prompt, **kwargs):
            self.turn_args = prompt, kwargs
            return self.turn_handle

        return SimpleNamespace(id="thread-123", turn=turn)


def test_adapter_configuration_and_lifecycle(config, monkeypatch):
    monkeypatch.setattr(module, "AsyncCodex", FakeCodex)
    config.codex_home = config.data_dir / "codex"
    adapter = module.CodexAdapter(config)
    sdk = adapter.codex
    assert sdk.config.env["CODEX_HOME"] == str(config.codex_home)
    assert config.codex_home.is_dir() and config.codex_home.stat().st_mode & 0o777 == 0o700
    assert sdk.config.env["NO_PROXY"] == sdk.config.env["no_proxy"] == "127.0.0.1,localhost"
    assert sdk.config.config_overrides == (
        'mcp_servers.todo.url="http://127.0.0.1:8000/mcp/"',
        'mcp_servers.todo.default_tools_approval_mode="approve"',
        "sandbox_workspace_write.writable_roots="
        + json.dumps(
            [
                str((config.data_dir / "agent").resolve()),
                str((config.data_dir / "agent-env").resolve()),
            ]
        ),
        'web_search="live"',
    )

    for key, folder in (
        ("UV_CACHE_DIR", "uv-cache"),
        ("UV_TOOL_DIR", "uv-tools"),
        ("UV_PYTHON_INSTALL_DIR", "uv-python"),
        ("npm_config_cache", "npm-cache"),
        ("PIP_CACHE_DIR", "pip-cache"),
        ("XDG_CACHE_HOME", "cache"),
    ):
        assert sdk.config.env[key] == str((config.data_dir / "agent-env" / folder).resolve())

    async def scenario():
        await adapter.start()
        assert await adapter.account() == ("ok", "me@example.com")
        sdk.logged_in = False
        assert await adapter.account() == ("waiting_auth", None)
        assert await adapter.start_device_login() == "login-handle"
        await adapter.close()

    asyncio.run(scenario())
    assert sdk.started and sdk.closed


@pytest.mark.parametrize(
    "status,error,expected",
    [
        ("completed", None, "completed"),
        ("failed", {"message": "expired", "codexErrorInfo": "unauthorized"}, "unauthorized"),
        ("failed", {"message": "failure", "codexErrorInfo": "other"}, "failed"),
    ],
)
def test_adapter_events(config, monkeypatch, status, error, expected):
    monkeypatch.setattr(module, "AsyncCodex", FakeCodex)
    adapter = module.CodexAdapter(config)
    sdk = adapter.codex
    sdk.turn_handle.events = [
        notification(
            "item/completed",
            {"item": {"type": "agentMessage", "text": "analysis", "phase": "commentary"}},
        ),
        notification(
            "item/completed",
            {"item": {"type": "agentMessage", "text": "final", "phase": "final_answer"}},
        ),
        notification(
            "item/completed",
            {"item": {"type": "agentMessage", "text": "later", "phase": "commentary"}},
        ),
        notification("turn/completed", {"turn": {"status": status, "error": error}}),
    ]
    events = []
    outcome = asyncio.run(
        adapter.run_turn(
            config.data_dir, "instructions", "prompt", {}, events.append, lambda: False
        )
    )
    assert outcome.status == expected and outcome.thread_id == "thread-123"
    assert outcome.final_text == "final"
    assert len(events) == 4 and all(set(event) == {"ts", "method", "payload"} for event in events)
    assert sdk.thread_args == {
        "cwd": str(config.data_dir),
        "sandbox": module.Sandbox.read_only,
        "approval_mode": module.ApprovalMode.deny_all,
        "developer_instructions": "instructions",
    }
    assert sdk.turn_args == (
        "prompt",
        {"output_schema": {}, "effort": "medium", "sandbox": module.Sandbox.read_only},
    )


@pytest.mark.parametrize("timeout", [False, True])
def test_adapter_interrupt(config, monkeypatch, timeout):
    monkeypatch.setattr(module, "AsyncCodex", FakeCodex)
    adapter = module.CodexAdapter(config)
    adapter.codex.turn_handle.hang = True

    async def scenario():
        turn = adapter.run_turn(
            config.data_dir, "", "", {}, lambda event: None, lambda: not timeout
        )
        if timeout:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(turn, 0.02)
        else:
            assert (await turn).status == "interrupted"
        assert adapter.codex.turn_handle.interrupted.is_set()

    asyncio.run(scenario())


def test_restarts_app_server_after_transport_closed(monkeypatch, tmp_path):
    from openai_codex import TransportClosedError

    from app.core.config import Config
    from app.runner import codex_adapter

    instances = []

    class FakeCodex:
        def __init__(self, _config):
            self.calls = 0
            instances.append(self)

        async def __aenter__(self):
            return self

        async def close(self):
            pass

        async def account(self):
            self.calls += 1
            if len(instances) == 1:
                raise TransportClosedError("app-server exited")
            return type("Resp", (), {"account": None})()

    monkeypatch.setattr(codex_adapter, "AsyncCodex", FakeCodex)
    adapter = codex_adapter.CodexAdapter(Config(data_dir=tmp_path))
    assert asyncio.run(adapter.account()) == ("waiting_auth", None)
    assert len(instances) == 2


@pytest.mark.parametrize("fail", [False, True])
def test_resume_and_fallback(config, monkeypatch, fail):
    monkeypatch.setattr(module, "AsyncCodex", FakeCodex)
    adapter = module.CodexAdapter(config)
    sdk = adapter.codex
    if fail:
        sdk.resume_error = RuntimeError("expired thread")
    events = []
    outcome = asyncio.run(
        adapter.run_turn(
            config.data_dir,
            "execute instructions",
            "feedback",
            {},
            events.append,
            lambda: False,
            thread_id="previous",
            sandbox=module.Sandbox.workspace_write,
            effort="high",
        )
    )
    assert sdk.resumed == "previous" and outcome.thread_id == "thread-123"
    assert sdk.thread_args == {
        "cwd": str(config.data_dir),
        "sandbox": module.Sandbox.workspace_write,
        "approval_mode": module.ApprovalMode.deny_all,
        "developer_instructions": "execute instructions",
    }
    assert sdk.turn_args == (
        "feedback",
        {
            "output_schema": {},
            "effort": "high",
            "sandbox": module.Sandbox.workspace_write,
        },
    )
    assert len(events) == int(fail)
    if fail:
        assert set(events[0]) == {"ts", "method", "payload"}
        assert events[0]["method"] == "runner/threadRestarted"
        assert events[0]["payload"] == {"previous": "previous"}


def test_resume_transport_error_retries_without_fallback(config, monkeypatch):
    instances = []

    class ReconnectingCodex(FakeCodex):
        def __init__(self, config):
            super().__init__(config)
            instances.append(self)
            if len(instances) == 1:
                self.resume_error = module.TransportClosedError("closed")

    monkeypatch.setattr(module, "AsyncCodex", ReconnectingCodex)
    adapter = module.CodexAdapter(config)
    events = []
    asyncio.run(
        adapter.run_turn(
            config.data_dir,
            "",
            "",
            {},
            events.append,
            lambda: False,
            thread_id="previous",
        )
    )
    assert len(instances) == 2 and instances[0].closed
    assert instances[1].resumed == "previous" and not events
