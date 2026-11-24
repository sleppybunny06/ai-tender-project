from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

CrawlMode = Literal["hosted", "runner"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = ""
    jwt_secret: str = ""
    cron_token: str = ""
    runner_token: str = ""
    diag_token: str = ""
    public_base_url: str = ""
    crawl_delay_seconds: float = 3.0
    crawl_user_agent: str = "Mozilla/5.0 (compatible; TenderApp/0.1)"
    cors_origins: list[str] = []
    crawl_mode_gem: CrawlMode = "hosted"
    crawl_mode_cppp: CrawlMode = "hosted"
    crawl_mode_jharkhand: CrawlMode = "hosted"
    gem_max_pages: int = 20
    gem_require_title_match: bool = True
    job_poll_seconds: float = 5.0
    job_stale_minutes: int = 15
    job_max_attempts: int = 3


@lru_cache
def get_settings() -> Settings:
    return Settings()
