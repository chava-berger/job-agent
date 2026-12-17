from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # PostgreSQL in docker-compose; SQLite fallback so the app runs with zero setup.
    database_url: str = f"sqlite:///{BASE_DIR / 'data' / 'job_agent.db'}"

    # AI provider: "auto" picks Claude if ANTHROPIC_API_KEY is set, else Gemini if GEMINI_API_KEY is set.
    # With no key at all the app runs in basic mode (heuristics only, no AI writing).
    llm_provider: str = "auto"  # auto | anthropic | gemini
    llm_enabled: bool = True

    anthropic_api_key: str = ""
    llm_writing_model: str = "claude-sonnet-5-5"
    llm_scoring_model: str = "claude-haiku-5-5"

    gemini_api_key: str = ""
    gemini_writing_model: str = "gemini-3.6-flash"
    gemini_scoring_model: str = "gemini-3.6-flash"

    def active_provider(self) -> str | None:
        if not self.llm_enabled:
            return None
        if self.llm_provider in ("auto", "anthropic") and self.anthropic_api_key:
            return "anthropic"
        if self.llm_provider in ("auto", "gemini") and self.gemini_api_key:
            return "gemini"
        return None

    cors_origins: str = "http://localhost:3000"
    max_upload_mb: int = 10

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
