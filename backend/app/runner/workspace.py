import shutil
import subprocess
from pathlib import Path

from app.schemas.agent import DiffFile, RunDiff


def git(home: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(home), *args], check=True, capture_output=True
    ).stdout.decode("utf-8", errors="replace")


def ensure_home(data_dir: Path, repo: Path | None = None) -> Path:
    home = data_dir / "agent"
    home.mkdir(parents=True, exist_ok=True)
    if not (home / ".git").exists():
        subprocess.run(["git", "init", str(home)], check=True, capture_output=True)
    for key, value in (
        ("user.name", "pd-agent"),
        ("user.email", "agent@localhost"),
        ("commit.gpgsign", "false"),
    ):
        git(home, "config", "--local", key, value)
    source = (repo or Path(__file__).resolve().parents[3]) / "deploy" / "agent-home"
    if source.is_dir():
        for item in source.iterdir():
            target = home / item.name
            if not target.exists():
                if item.is_dir():
                    shutil.copytree(item, target)
                else:
                    shutil.copy2(item, target)
    (home / "tasks").mkdir(exist_ok=True)
    (data_dir / "runs").mkdir(parents=True, exist_ok=True)
    (data_dir / "agent-env").mkdir(parents=True, exist_ok=True)
    try:
        git(home, "rev-parse", "--verify", "HEAD")
    except subprocess.CalledProcessError:
        snapshot(home, "初始化 agent 工作区")
    return home


def snapshot(home: Path, message: str) -> str:
    git(home, "add", "-A")
    git(home, "commit", "--allow-empty", "-q", "-m", message)
    return git(home, "rev-parse", "HEAD").strip()


def run_diff(home: Path, before: str, after: str) -> RunDiff:
    """Read file stats and a bounded text patch between snapshots."""
    stats = {}
    parts = iter(
        git(home, "diff", "--find-renames", "--numstat", "-z", before, after, "--").split("\0")
    )
    for entry in parts:
        if not entry:
            continue
        added, deleted, path = entry.split("\t", 2)
        if not path:
            next(parts)  # The old path precedes the destination for renames.
            path = next(parts)
        binary = added == "-" or deleted == "-"
        stats[path] = (0 if binary else int(added), 0 if binary else int(deleted), binary)
    files = []
    parts = iter(
        git(home, "diff", "--find-renames", "--name-status", "-z", before, after, "--").split("\0")
    )
    for status in parts:
        if not status:
            continue
        path, old_path = next(parts), None
        if status.startswith("R"):
            old_path, path = path, next(parts)
        additions, deletions, binary = stats[path]
        files.append(
            DiffFile(
                path=path,
                old_path=old_path,
                status={"A": "added", "D": "deleted", "R": "renamed"}.get(status[0], "modified"),
                additions=additions,
                deletions=deletions,
                binary=binary,
            )
        )
    patch = git(home, "diff", "--find-renames", "--no-color", before, after, "--")
    truncated = len(patch) > 400_000
    if truncated:
        patch = patch[:400_000]
        patch = patch[: patch.rfind("\n") + 1]
    return RunDiff(files=files, patch=patch, truncated=truncated)
