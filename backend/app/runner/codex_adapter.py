import asyncio
import json
import os
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from openai_codex import ApprovalMode, AsyncCodex, CodexConfig, Sandbox, TransportClosedError

from app.core.config import Config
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


class CodexAdapter:
    def __init__(self, config: Config):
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
        roots = [str((config.data_dir / "agent").resolve()), str(cache_home)]
        self.codex_config = CodexConfig(
            env=env,
            config_overrides=(
                f"mcp_servers.todo.url={json.dumps(config.app_url.rstrip('/') + '/mcp/')}",
                'mcp_servers.todo.default_tools_approval_mode="approve"',
                f"sandbox_workspace_write.writable_roots={json.dumps(roots)}",
                'web_search="live"',
            ),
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
            return await self.codex.thread_start(**options)

        thread = await self._retrying(open_thread)
        turn = await thread.turn(prompt, output_schema=schema, effort=effort, sandbox=sandbox)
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
