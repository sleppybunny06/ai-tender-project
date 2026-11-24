from fastapi import FastAPI

from app.diag.routes import router as diag_router


def create_app() -> FastAPI:
    app = FastAPI(title="Tender API")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(diag_router)
    return app


app = create_app()
