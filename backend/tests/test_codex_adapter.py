import asyncio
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


class FakeClient:
    def __init__(self, sdk):
        self.sdk = sdk

    async def _start_turn(self, thread_id, prompt, params, for_handle):
        assert for_handle
        self.sdk.turn_args = thread_id, prompt, params
        return SimpleNamespace(turn=SimpleNamespace(id="turn-1")), None


class FakeCodex:
    def __init__(self, config):
        self.config = config
        self.started = self.closed = False
        self.turn_handle = FakeTurn([])
        self.logged_in = True
        self._client = FakeClient(self)

    async def _ensure_initialized(self):
        pass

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

    async def thread_start(self, **kwargs):
        self.thread_args = kwargs
        return SimpleNamespace(id="thread-123")


@pytest.fixture(autouse=True)
def fake_turn_handle(monkeypatch):
    monkeypatch.setattr(
        module,
        "AsyncTurnHandle",
        lambda codex, thread_id, turn_id, _subscription: codex.turn_handle,
    )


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
        'web_search="live"',
    )
    tools = str((config.data_dir / "agent-env" / "py" / "bin").resolve())
    assert sdk.config.env["PATH"].startswith(tools + ":")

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
        "model": "gpt-5.6-sol",
        "sandbox": module.Sandbox.read_only,
        "approval_mode": module.ApprovalMode.deny_all,
        "developer_instructions": "instructions",
    }
    assert sdk.turn_args == (
        "thread-123",
        "prompt",
        {
            "effort": "high",
            "outputSchema": {},
            "sandboxPolicy": {"type": "readOnly", "networkAccess": True},
        },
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
def test_resume_or_restart_without_schema(config, monkeypatch, fail):
    monkeypatch.setattr(module, "AsyncCodex", FakeCodex)
    adapter = module.CodexAdapter(config)
    sdk = adapter.codex
    sdk.turn_handle.events = [
        notification("turn/completed", {"turn": {"status": "completed", "error": None}})
    ]

    async def resume(thread_id, **kwargs):
        sdk.resumed = (thread_id, kwargs)
        if fail:
            raise RuntimeError("thread not found")
        return SimpleNamespace(id=thread_id)

    sdk.thread_resume = resume
    events = []
    outcome = asyncio.run(
        adapter.run_turn(
            config.data_dir,
            "chat",
            "next message",
            None,
            events.append,
            lambda: False,
            thread_id="thread-old",
            restart_prompt="history + next message",
        )
    )
    assert sdk.resumed[0] == "thread-old"
    assert sdk.resumed[1]["sandbox"] == module.Sandbox.read_only
    thread, prompt, params = sdk.turn_args
    assert "outputSchema" not in params
    restarted = [e for e in events if e["method"] == "runner/threadRestarted"]
    if fail:
        assert (thread, prompt) == ("thread-123", "history + next message")
        assert restarted[0]["payload"] == {"previous": "thread-old"}
    else:
        assert (thread, prompt) == ("thread-old", "next message") and not restarted
    assert outcome.thread_id == thread
