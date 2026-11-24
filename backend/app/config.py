from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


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


@lru_cache
def get_settings() -> Settings:
    return Settings()
