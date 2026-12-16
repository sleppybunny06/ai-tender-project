from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

CrawlMode = Literal["hosted", "runner"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "production"] = "development"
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
    # Files (plan 3)
    file_store: Literal["local", "supabase"] = "local"
    local_file_dir: str = "./data/files"
    supabase_url: str = ""
    supabase_secret_key: str = ""
    storage_bucket: str = "tender-files"
    max_upload_bytes: int = 26_214_400  # 25 MB
    storage_quota_bytes: int = 1_073_741_824  # Supabase free tier: 1 GB
    # Chrome extension (plan 4)
    active_tender_minutes: int = 30
    # Reading documents (plan 5)
    ocr_languages: str = "eng+hin"
    ocr_dpi: int = 200
    ocr_max_pages_per_file: int = 60
    ocr_timeout_seconds: int = 180
    # "rapid": RapidOCR (PaddleOCR models in ONNX, Apache-2.0) with Tesseract as fallback for pages it
    # reads poorly (Hindi, faint scans). "tesseract": Tesseract only, for hosts under ~700 MB of RAM.
    ocr_engine: Literal["rapid", "tesseract"] = "rapid"
    rapid_ocr_max_side: int = 1024  # page images are scaled to this; ~380 MB peak at 1024
    rapid_ocr_min_confidence: float = 0.75  # below this mean score the page goes to Tesseract
    # AI (Claude). Off when no key is set: everything still works on the rules and OCR alone.
    anthropic_api_key: str = ""
    ai_model: str = "claude-opus-5-5"
    ai_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    ai_chat_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    ai_max_document_chars: int = 600_000  # ~150k tokens of tender text per reading
    # Per-operation overrides (app/ai/client.py OPERATIONS), JSON in the environment, e.g.
    # AI_MODEL_OVERRIDES='{"rank": "claude-sonnet-5-5"}', AI_EFFORT_OVERRIDES='{"assess": "xhigh"}'.
    ai_model_overrides: dict[str, str] = {}
    ai_effort_overrides: dict[str, str] = {}
    ai_max_output_tokens: int = 32_000  # per structured answer (streamed, so no HTTP timeout)
    ai_timeout_seconds: float = 600.0
    ai_max_retries: int = 3
    # Spend limit per company per calendar month in US dollars (estimated from token usage); 0 = no limit.
    ai_monthly_budget_usd: float = 0.0
    # USD per million tokens, {"model": {"input": x, "output": y}}; merged over the built-in table.
    ai_prices: dict[str, dict[str, float]] = {}
    # Retrieval (app/ai/vectors.py): chunk vectors in Cloudflare Vectorize, embedded by Workers AI.
    # Off when either is empty; the assistant then searches documents by keyword only.
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""  # Vectorize Write + Workers AI Read/Edit
    vectorize_index: str = "tender-chunks"
    embedding_model: str = "@cf/baai/bge-m3"  # multilingual (Hindi), 1024 dimensions
    embedding_dimensions: int = 1024
    # Vectorize Free stores 5M dimensions: 4,880 chunks at 1024. Keep headroom; raise on Workers Paid.
    vector_max_chunks: int = 4500
    chunk_chars: int = 1800
    chunk_overlap_chars: int = 200
    # Sign in with Google (app/auth/google.py): the Firebase project whose ID tokens are accepted. Empty: off.
    firebase_project_id: str = ""
    # Abuse protection (app/middleware.py)
    proxy_token: str = ""  # shared with the web app's Worker; lets it pass the visitor's IP in X-Client-IP
    trusted_proxy_hops: int = 0  # proxies of ours that append to X-Forwarded-For (Render: see docs/deploy.md)
    rate_limit_per_minute: int = 300
    auth_rate_limit_per_minute: int = 20
    max_body_bytes: int = 1_048_576  # non-multipart requests; uploads get max_upload_bytes plus a margin
    enable_docs: bool | None = None  # /docs, /redoc, /openapi.json; default: on in development only


@lru_cache
def get_settings() -> Settings:
    return Settings()
