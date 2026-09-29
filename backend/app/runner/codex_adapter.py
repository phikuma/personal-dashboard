import asyncio
import json
import os
import sys
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from openai_codex import (
    ApprovalMode,
    AsyncCodex,
    AsyncThread,
    AsyncTurnHandle,
    CodexConfig,
    Sandbox,
    TransportClosedError,
)
from pydantic import BaseModel, ConfigDict

from app.core.config import Config
from app.core.ids import new_id
from app.core.types import utcnow
from app.schemas.agent import AuthState


@dataclass
class TurnOutcome:
    thread_id: str | None
    status: Literal["completed", "failed", "interrupted", "unauthorized"]
    final_text: str = ""
    error: str | None = None


class LoginHandle(Protocol):
    @property
    def verification_url(self) -> str: ...
    @property
    def user_code(self) -> str: ...
    async def wait(self): ...
    async def cancel(self): ...


class _Raw(BaseModel):
    """Untyped JSON-RPC result, for protocol methods the SDK has no model for."""

    model_config = ConfigDict(extra="allow")


def writable_roots(config: Config) -> list[str]:
    return [str((config.data_dir / folder).resolve()) for folder in ("agent", "agent-env")]


def codex_env(config: Config) -> dict[str, str]:
    """Environment of the app-server, and so of every command the agent runs."""
    env = {**os.environ, "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    if config.codex_home is not None:
        # Codex refuses to start when CODEX_HOME is missing; holds auth.json, so owner-only.
        config.codex_home.mkdir(mode=0o700, parents=True, exist_ok=True)
        env["CODEX_HOME"] = str(config.codex_home.resolve())
    cache_home = (config.data_dir / "agent-env").resolve()
    for key, folder in (
        ("UV_CACHE_DIR", "uv-cache"),
        ("UV_TOOL_DIR", "uv-tools"),
        ("UV_PYTHON_INSTALL_DIR", "uv-python"),
        ("npm_config_cache", "npm-cache"),
        ("PIP_CACHE_DIR", "pip-cache"),
        ("XDG_CACHE_HOME", "cache"),
    ):
        env[key] = str(cache_home / folder)
    # Python with the document libraries the deploy script installs (§9.10).
    env["PATH"] = f"{cache_home / 'py' / 'bin'}{os.pathsep}{env.get('PATH', '')}"
    return env


def codex_overrides(config: Config) -> tuple[str, ...]:
    return (
        f"mcp_servers.todo.url={json.dumps(config.app_url.rstrip('/') + '/mcp/')}",
        'mcp_servers.todo.default_tools_approval_mode="approve"',
        f"sandbox_workspace_write.writable_roots={json.dumps(writable_roots(config))}",
        # Sessions opened from the desktop client get the same network access as runner turns.
        "sandbox_workspace_write.network_access=true",
        'web_search="live"',
    )


def control_socket(config: Config) -> Path:
    home = config.codex_home if config.codex_home is not None else Path.home() / ".codex"
    return home.resolve() / "app-server-control" / "app-server-control.sock"


def sandbox_policy(sandbox: Sandbox, roots: list[str]) -> dict:
    """Per-turn policy with network access; the SDK's presets can't turn it on (§9.10)."""
    if sandbox == Sandbox.read_only:
        return {"type": "readOnly", "networkAccess": True}
    return {"type": "workspaceWrite", "networkAccess": True, "writableRoots": roots}


class CodexAdapter:
    def __init__(self, config: Config):
        self.roots = writable_roots(config)
        if config.codex_daemon:
            # The shared app-server (pd-codex.service) speaks WebSocket on a unix socket;
            # the bridge turns that into the stdio the SDK expects.
            self.codex_config = CodexConfig(
                launch_args_override=(
                    sys.executable,
                    "-m",
                    "app.runner.codex_bridge",
                    str(control_socket(config)),
                ),
                cwd=str(Path(__file__).resolve().parents[2]),
            )
        else:
            self.codex_config = CodexConfig(
                env=codex_env(config), config_overrides=codex_overrides(config)
            )
        self.codex = AsyncCodex(self.codex_config)

    async def start(self) -> None:
        await self.codex.__aenter__()

    async def close(self) -> None:
        await self.codex.close()

    async def restart(self) -> None:
        """The app-server subprocess died: start a fresh one."""
        with suppress(Exception):
            await self.codex.close()
        self.codex = AsyncCodex(self.codex_config)
        await self.start()

    async def _retrying(self, call):
        try:
            return await call()
        except TransportClosedError:
            await self.restart()
            return await call()

    async def account(self) -> tuple[AuthState, str | None]:
        account = (await self._retrying(self.codex.account)).account
        return (
            ("waiting_auth", None)
            if account is None
            else ("ok", getattr(account.root, "email", None))
        )

    async def start_device_login(self) -> LoginHandle:
        return await self.codex.login_chatgpt_device_code()

    async def request(self, method: str, params: dict) -> dict:
        async def call():
            return await self.codex._client.request(method, params, response_model=_Raw)

        return (await self._retrying(call)).model_dump()

    async def ensure_project(self, task_id: str, name: str, root: Path) -> str:
        """The Codex project for a task's folder, found by its `pd_task_id` or created."""
        cursor = None
        while True:
            page = await self.request("project/list", {"cursor": cursor})
            for project in page["data"]:
                if project.get("metadata", {}).get("pd_task_id") == task_id:
                    return project["id"]
            if not (cursor := page.get("nextCursor")):
                break
        # A key is spent once its project is deleted in the client, so never reuse one.
        created = await self.request(
            "project/create",
            {
                "idempotencyKey": f"pd-task-{task_id}-{new_id()}",
                "name": name,
                "roots": [{"path": str(root.resolve())}],
                "metadata": {"pd_task_id": task_id},
            },
        )
        return created["project"]["id"]

    async def _start_thread(self, options: dict, project_id: str) -> AsyncThread:
        started = await self.codex._client.thread_start(
            {
                "cwd": options["cwd"],
                "sandbox": options["sandbox"].value,
                "approvalPolicy": "never",
                "developerInstructions": options["developer_instructions"],
                "projectId": project_id,
            }
        )
        return AsyncThread(self.codex, started.thread.id)

    async def _start_turn(self, thread, prompt: str, schema: dict, effort: str, sandbox: Sandbox):
        await self.codex._ensure_initialized()
        params = {
            "effort": effort,
            "outputSchema": schema,
            "sandboxPolicy": sandbox_policy(sandbox, self.roots),
        }
        started, subscription = await self.codex._client._start_turn(
            thread.id, prompt, params, for_handle=True
        )
        return AsyncTurnHandle(self.codex, thread.id, started.turn.id, _subscription=subscription)

    async def run_turn(
        self,
        cwd: Path,
        instructions: str,
        prompt: str,
        schema: dict,
        on_event: Callable[[dict], None],
        should_cancel: Callable[[], bool],
        thread_id: str | None = None,
        sandbox: Sandbox = Sandbox.read_only,
        effort: str = "medium",
        project_id: str | None = None,
    ) -> TurnOutcome:
        options = dict(
            cwd=str(cwd),
            sandbox=sandbox,
            approval_mode=ApprovalMode.deny_all,
            developer_instructions=instructions,
        )

        async def open_thread():
            if thread_id:
                try:
                    return await self.codex.thread_resume(thread_id, **options)
                except TransportClosedError:
                    raise
                except Exception:
                    thread = await self.codex.thread_start(**options)
                    on_event(
                        {
                            "ts": utcnow().isoformat(),
                            "method": "runner/threadRestarted",
                            "payload": {"previous": thread_id},
                        }
                    )
                    return thread
            if project_id:
                return await self._start_thread(options, project_id)
            return await self.codex.thread_start(**options)

        thread = await self._retrying(open_thread)
        turn = await self._start_turn(thread, prompt, schema, effort, sandbox)
        outcome = TurnOutcome(thread.id, "failed", error="事件流提前结束")
        final, last = "", ""

        async def watch_cancel():
            while not should_cancel():
                await asyncio.sleep(0.25)
            await turn.interrupt()

        watcher = asyncio.create_task(watch_cancel())
        try:
            async for event in turn.stream():
                payload = event.payload.model_dump(mode="json", by_alias=True)
                on_event({"ts": utcnow().isoformat(), "method": event.method, "payload": payload})
                if event.method == "item/completed":
                    item = payload.get("item", {})
                    if item.get("type") == "agentMessage":
                        last = item["text"]
                        if item.get("phase") == "final_answer":
                            final = last
                if event.method == "turn/completed":
                    completed = payload["turn"]
                    error = completed.get("error") or {}
                    status = completed["status"]
                    if error.get("codexErrorInfo") == "unauthorized":
                        status = "unauthorized"
                    outcome.status = status
                    outcome.error = error.get("message")
            outcome.final_text = final or last
            return outcome
        except asyncio.CancelledError:
            # wait_for/runner shutdown must also stop the server-side turn.
            with suppress(Exception):
                await asyncio.wait_for(turn.interrupt(), 5)
            raise
        finally:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
