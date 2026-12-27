from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DESK_", env_file=None, extra="ignore")

    database_url: str
    owner_database_url: str = ""  # only the one-shot migration job receives this
    session_secret: str = Field(min_length=32)
    encryption_key: str  # Fernet key for integration tokens
    checkpoint_key: str = Field(min_length=32)

    data_dir: Path = ROOT / ".data" / "files"
    checkpoint_dir: Path = ROOT / ".data" / "checkpoints"
    static_dir: Path = ROOT / "frontend" / "dist"
    synthetic_dir: Path = ROOT / "synthetic-data"

    cookie_secure: bool = True
    allowed_origins: list[str] = []
    session_hours: int = 10
    session_idle_minutes: int = 60
    demo_mode: bool = False
    jobs_inline: bool = False  # tests and seeding only: run jobs in the calling process
    pool_size: int = 10
    rate_limit_per_minute: int = 600

    ai_provider: str = "offline"  # offline | anthropic
    ai_model: str = "claude-opus-5-6"
    ai_model_matcher: str = ""
    ai_model_investigator: str = ""
    ai_model_drafter: str = ""
    ai_model_checker: str = ""
    ai_timeout_seconds: float = 60
    ai_breaker_failures: int = 4
    ai_breaker_seconds: int = 120

    github_api: str = "https://api.github.com"

    def model_for(self, step: str) -> str:
        return getattr(self, f"ai_model_{step}", "") or self.ai_model


@lru_cache
def settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
