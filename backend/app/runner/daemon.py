"""The shared Codex app-server: `python -m app.runner.daemon` (pd-codex.service).

The runner and the ChatGPT desktop app (over SSH, through `codex app-server proxy`) both connect
to it, so one process holds the login and both see the same projects and threads (§9.10).
"""

import os

from codex_cli_bin import bundled_codex_path, bundled_path_dir

from app.core.config import Config, config
from app.runner.codex_settings import codex_env, codex_overrides


def command(config: Config) -> list[str]:
    args = [str(bundled_codex_path())]
    for override in codex_overrides(config):
        args += ["--config", override]
    return [*args, "app-server", "--listen", "unix://"]


def main():
    env = codex_env(config)
    if (helpers := bundled_path_dir()) is not None:
        env["PATH"] = f"{helpers}{os.pathsep}{env['PATH']}"
    args = command(config)
    os.execve(args[0], args, env)


if __name__ == "__main__":
    main()
