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


class FakeClient:
    def __init__(self, sdk):
        self.sdk = sdk

    async def _start_turn(self, thread_id, prompt, params, for_handle):
        assert for_handle
        self.sdk.turn_args = thread_id, prompt, params
        return SimpleNamespace(turn=SimpleNamespace(id="turn-1")), None

    async def thread_start(self, params):
        self.sdk.project_thread = params
        return SimpleNamespace(thread=SimpleNamespace(id="thread-in-project"))

    async def request(self, method, params, response_model):
        self.sdk.requests.append((method, params))
        return response_model.model_validate(self.sdk.responses[method].pop(0))


class FakeCodex:
    def __init__(self, config):
        self.config = config
        self.started = self.closed = False
        self.turn_handle = FakeTurn([])
        self.logged_in = True
        self._client = FakeClient(self)
        self.requests, self.responses = [], {}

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

    async def thread_resume(self, thread_id, **kwargs):
        self.resumed = thread_id
        if getattr(self, "resume_error", None):
            raise self.resume_error
        return await self.thread_start(**kwargs)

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
        "sandbox_workspace_write.writable_roots="
        + json.dumps(
            [
                str((config.data_dir / "agent").resolve()),
                str((config.data_dir / "agent-env").resolve()),
            ]
        ),
        "sandbox_workspace_write.network_access=true",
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
        "sandbox": module.Sandbox.read_only,
        "approval_mode": module.ApprovalMode.deny_all,
        "developer_instructions": "instructions",
    }
    assert sdk.turn_args == (
        "thread-123",
        "prompt",
        {
            "effort": "medium",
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
        "thread-123",
        "feedback",
        {
            "effort": "high",
            "outputSchema": {},
            "sandboxPolicy": {
                "type": "workspaceWrite",
                "networkAccess": True,
                "writableRoots": adapter.roots,
            },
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


def test_projects(config, monkeypatch):
    monkeypatch.setattr(module, "AsyncCodex", FakeCodex)
    adapter = module.CodexAdapter(config)
    sdk = adapter.codex
    other = {"id": "p0", "metadata": {}}
    mine = {"id": "p1", "metadata": {"pd_task_id": "task-1"}}
    sdk.responses["project/list"] = [
        {"data": [other], "nextCursor": "c1"},
        {"data": [mine], "nextCursor": None},
        {"data": [other, mine]},
    ]
    root = config.data_dir / "agent" / "tasks" / "task-2"
    assert asyncio.run(adapter.ensure_project("task-1", "报告", root)) == "p1"
    assert sdk.requests == [("project/list", {"cursor": None}), ("project/list", {"cursor": "c1"})]
    sdk.responses["project/create"] = [{"project": {"id": "p2"}}]
    assert asyncio.run(adapter.ensure_project("task-2", "报告", root)) == "p2"
    method, body = sdk.requests[-1]
    assert method == "project/create" and body["idempotencyKey"].startswith("pd-task-task-2-")
    assert body["roots"] == [{"path": str(root.resolve())}]
    assert (body["name"], body["metadata"]) == ("报告", {"pd_task_id": "task-2"})

    outcome = asyncio.run(
        adapter.run_turn(
            config.data_dir,
            "instructions",
            "go",
            {},
            lambda event: None,
            lambda: False,
            sandbox=module.Sandbox.workspace_write,
            project_id="p2",
        )
    )
    assert outcome.thread_id == "thread-in-project"
    assert sdk.project_thread == {
        "cwd": str(config.data_dir),
        "sandbox": "workspace-write",
        "approvalPolicy": "never",
        "developerInstructions": "instructions",
        "projectId": "p2",
    }


def test_daemon_mode_connects_through_the_bridge(config, monkeypatch):
    monkeypatch.setattr(module, "AsyncCodex", FakeCodex)
    config.codex_home = config.data_dir / "codex"
    config.codex_daemon = True
    launch = module.CodexAdapter(config).codex.config.launch_args_override
    socket = str(config.codex_home.resolve() / "app-server-control" / "app-server-control.sock")
    assert launch[1:] == ("-m", "app.runner.codex_bridge", socket)


def test_daemon_command(config, monkeypatch):
    from app.runner import daemon

    config.codex_home = config.data_dir / "codex"
    args = daemon.command(config)
    assert args[-3:] == ["app-server", "--listen", "unix://"]
    assert args[1::2][: len(module.codex_overrides(config))] == ["--config"] * 5
    calls = []
    monkeypatch.setattr(daemon, "config", config)
    monkeypatch.setattr(daemon.os, "execve", lambda *call: calls.append(call))
    daemon.main()
    path, argv, env = calls[0]
    assert path == argv[0] == args[0] and env["CODEX_HOME"] == str(config.codex_home.resolve())


def test_bridge_relays_lines_and_frames():
    import os
    import shutil
    import subprocess
    import sys
    import tempfile

    from websockets.asyncio.server import unix_serve

    # pytest's tmp_path is too long for a unix socket on macOS.
    folder = tempfile.mkdtemp(prefix="pd")
    socket = os.path.join(folder, "s.sock")

    async def scenario():
        async def echo(ws):
            async for message in ws:
                await ws.send(json.dumps({"echo": json.loads(message)}))

        async with unix_serve(echo, socket):
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "app.runner.codex_bridge",
                socket,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                cwd=os.getcwd(),
            )
            proc.stdin.write(b'{"id": 1}\n\n{"id": 2}\n')
            await proc.stdin.drain()
            lines = [json.loads(await proc.stdout.readline()) for _ in range(2)]
            proc.stdin.close()
            await asyncio.wait_for(proc.wait(), 5)
            return lines, proc.returncode

    try:
        lines, code = asyncio.run(scenario())
    finally:
        shutil.rmtree(folder)
    assert lines == [{"echo": {"id": 1}}, {"echo": {"id": 2}}] and code == 0
