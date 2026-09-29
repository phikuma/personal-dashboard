"""What the Codex app-server runs with: environment and `-c` overrides.

Shared by the adapter (which starts its own app-server in development) and by the shared
app-server daemon (pd-codex.service). The deploy script restarts pd-codex only when this file,
daemon.py or the lock file changes, since a restart cuts off desktop-client sessions.
"""

import json
import os
from pathlib import Path

from app.core.config import Config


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
