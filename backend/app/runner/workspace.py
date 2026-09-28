import shutil
import subprocess
from pathlib import Path


def ensure_home(data_dir: Path, repo: Path | None = None) -> Path:
    home = data_dir / "agent"
    home.mkdir(parents=True, exist_ok=True)
    if not (home / ".git").exists():
        subprocess.run(["git", "init", str(home)], check=True, capture_output=True)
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
    return home
