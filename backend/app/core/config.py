from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PD_")
    data_dir: Path = Path(__file__).resolve().parents[3] / "data"
    database_url: str | None = None
    scheduler_enabled: bool = True
    public_base_url: str | None = None
    frontend_dist: Path = Path(__file__).resolve().parents[3] / "frontend/dist"

    codex_home: Path | None = None
    # Connect to the shared app-server (pd-codex.service) instead of starting one (§9.10).
    codex_daemon: bool = False
    agent_concurrency: int = Field(1, ge=1)
    app_url: str = "http://127.0.0.1:8000"
    agent_turn_timeout: int = Field(900, ge=1)
    agent_execute_timeout: int = Field(3600, ge=1)

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.data_dir / 'app.db'}"


config = Config()
