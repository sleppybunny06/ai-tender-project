from fastapi import FastAPI

from app.auth.routes import router as auth_router
from app.diag.routes import router as diag_router
from app.tenders.routes import router as tenders_router
from app.watchlist.routes import router as watchlist_router


def create_app(start_jobs: bool = True) -> FastAPI:
    app = FastAPI(title="Tender API")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(diag_router)
    app.include_router(tenders_router)
    app.include_router(watchlist_router)
    return app


app = create_app()
