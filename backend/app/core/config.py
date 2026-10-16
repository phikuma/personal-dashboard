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
    agent_concurrency: int = Field(1, ge=1)
    # Chat runs have their own slots, so a long knowledge refresh doesn't hold them up (§9.12).
    chat_concurrency: int = Field(2, ge=1)
    app_url: str = "http://127.0.0.1:8000"
    agent_turn_timeout: int = Field(900, ge=1)

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.data_dir / 'app.db'}"


config = Config()
