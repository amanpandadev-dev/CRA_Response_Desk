from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = {"nvidia": "nvidia/nemotron-3.5-super-vl-120b-a12b", "openai": "", "azure": ""}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DESK_", env_file=None, env_ignore_empty=True, extra="ignore")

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

    ai_provider: Literal["offline", "anthropic", "openai", "azure", "nvidia"] = "offline"
    ai_model: str = ""  # empty: the provider's default. OpenAI and Azure have none
    ai_model_matcher: str = ""
    ai_model_investigator: str = ""
    ai_model_drafter: str = ""
    ai_model_checker: str = ""
    ai_model_helper: str = ""
    ai_price_input: Decimal | None = Field(None, ge=0)  # US dollars per million tokens, for models that model_prices does not list
    ai_price_output: Decimal | None = Field(None, ge=0)
    ai_timeout_seconds: float = 60
    ai_breaker_failures: int = 4
    ai_breaker_seconds: int = 120

    erp_mock_url: str = ""  # demo mode only: the local stand-in for a Supabase project
    github_api: str = "https://api.github.com"

    def model_for(self, step: str) -> str:
        return getattr(self, f"ai_model_{step}", "") or self.ai_model or DEFAULT_MODEL.get(self.ai_provider, "claude-opus-5-6")

    def fallback_price(self) -> tuple[Decimal, Decimal] | None:
        if self.ai_price_input is not None and self.ai_price_output is not None:
            return self.ai_price_input, self.ai_price_output
        return (Decimal(0), Decimal(0)) if self.ai_provider == "nvidia" else None  # the trial service is free

    @model_validator(mode="after")
    def ai_is_usable(self) -> "Settings":
        """Refuse to start with a setting that would send data where it may not go, or make the daily cost cap blind."""
        if self.erp_mock_url and not self.demo_mode:
            raise ValueError("DESK_ERP_MOCK_URL works in demo mode only.")
        p = self.ai_provider
        if p == "nvidia" and not self.demo_mode:
            raise ValueError("DESK_AI_PROVIDER=nvidia works in demo mode only. NVIDIA's trial terms allow neither production use nor confidential data.")
        if p in ("openai", "azure") and not self.ai_model:
            raise ValueError("Set DESK_AI_MODEL to the " + ("name of your Azure deployment." if p == "azure" else "OpenAI model to use."))
        if p in ("openai", "nvidia") and self.ai_model.startswith("claude"):
            raise ValueError(f"DESK_AI_MODEL is a Claude model, but DESK_AI_PROVIDER is {p}.")
        if p in ("openai", "azure") and self.fallback_price() is None:
            raise ValueError("Set DESK_AI_PRICE_INPUT and DESK_AI_PRICE_OUTPUT, in US dollars per million tokens. Without them the daily cost cap cannot work.")
        return self


@lru_cache
def settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
