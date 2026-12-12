from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.active_tender.routes import router as active_tender_router
from app.ai.routes import router as ai_router
from app.drafting.routes import router as drafting_router
from app.annexures.routes import router as annexures_router
from app.auth.routes import router as auth_router
from app.company.routes import router as company_router
from app.config import get_settings
from app.diag.routes import router as diag_router
from app.files.routes import router as files_router
from app.jobs.routes import router as jobs_router
from app.library.routes import router as library_router
from app.logging_filters import quiet_internal_health_checks
from app.middleware import BodyLimitMiddleware, RateLimitMiddleware, SecurityHeadersMiddleware
from app.reading.routes import router as reading_router
from app.tenders.routes import router as tenders_router
from app.watchlist.routes import router as watchlist_router


def create_app(start_jobs: bool = True) -> FastAPI:
    quiet_internal_health_checks()
    settings = get_settings()
    if settings.environment == "production" and len(settings.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET must be at least 32 characters in production")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runner = None
        if start_jobs and get_settings().database_url:
            from app.db import get_sessionmaker
            from app.jobs.runner import JobRunner

            runner = JobRunner(get_sessionmaker())
            runner.start()
        yield
        if runner is not None:
            await runner.stop()

    docs = settings.enable_docs if settings.enable_docs is not None else settings.environment == "development"
    app = FastAPI(
        title="Tender API",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    # Last added runs first: security headers wrap everything, then CORS (so 429/413 still carry
    # CORS headers for the extension), then the rate limit, then the body cap.
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(diag_router)
    app.include_router(tenders_router)
    app.include_router(watchlist_router)
    app.include_router(jobs_router)
    app.include_router(files_router)
    app.include_router(library_router)
    app.include_router(company_router)
    app.include_router(active_tender_router)
    app.include_router(reading_router)
    app.include_router(ai_router)
    app.include_router(drafting_router)
    app.include_router(annexures_router)
    return app


app = create_app()
