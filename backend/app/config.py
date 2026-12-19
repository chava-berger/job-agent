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

    llm_timeout_seconds: int = 120  # per AI request; a stuck request must not block scans forever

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

    # Scheduled scans (phase 2). Times are local to `timezone`.
    scheduler_enabled: bool = True
    scan_times: str = "07:00,16:00"
    digest_time: str = "07:30"
    timezone: str = "Asia/Jerusalem"
    max_ai_scores_per_scan: int = 40  # cost cap: only the best heuristic matches get an AI score
    max_auto_documents_per_scan: int = 5

    # automatic source discovery
    discovery_enabled: bool = True  # master switch; per-method toggles live in the search preferences
    discovery_catalog_probes_per_scan: int = 30  # how many catalog companies to look up per scan (cached 30 days)
    discovery_web_min_hours: int = 20  # Gemini + Google Search at most once per this many hours
    discovery_web_max_sources: int = 15  # new boards added from one web search

    # Daily digest delivery (optional). Without these the digest is only shown in the app.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    digest_email_to: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    app_url: str = "http://localhost:3000"

    # Applying (phase 3). dry_run fills the form and takes a screenshot but never clicks submit.
    submit_mode: str = "dry_run"  # dry_run | live
    playwright_headless: bool = True
    playwright_executable_path: str = ""  # empty = Playwright's own browser (`playwright install chromium`)
    submit_timeout_seconds: int = 60
    data_dir: str = str(BASE_DIR / "data")

    # Optional: when set, every /api request must carry this value in the X-API-Token header (the Next.js app
    # adds it when the frontend has the same API_TOKEN). Leave empty when the server only listens on localhost.
    api_token: str = ""

    cors_origins: str = "http://localhost:3000"
    max_upload_mb: int = 10

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
