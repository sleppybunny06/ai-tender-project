import asyncio
import os
import subprocess
import sys
from pathlib import Path

if sys.platform == "win32":  # psycopg async needs the selector loop on Windows
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5433/tender_test"
)

# Settings read by the app under test.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-that-is-long-enough-123456")
os.environ.setdefault("CRON_TOKEN", "test-cron-token")
os.environ.setdefault("RUNNER_TOKEN", "test-runner-token")
os.environ.setdefault("DIAG_TOKEN", "test-diag-token")


def _alembic(*args: str) -> None:
    env = {**os.environ, "DATABASE_URL": TEST_DATABASE_URL}
    subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND_DIR, env=env, check=True)


@pytest.fixture(scope="session")
def migrated_db():
    _alembic("downgrade", "base")
    _alembic("upgrade", "head")
    yield TEST_DATABASE_URL


@pytest.fixture(scope="session")
async def engine(migrated_db):
    eng = create_async_engine(migrated_db)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine):
    """A session inside an outer transaction that is rolled back after each test."""
    async with engine.connect() as conn:
        trans = await conn.begin()
        sess = AsyncSession(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
        try:
            yield sess
        finally:
            await sess.close()
            await trans.rollback()


@pytest.fixture
async def company(session):
    from app.models import Company

    return (await session.execute(select(Company))).scalars().first()


@pytest.fixture
async def client(session):
    from app.db import get_session
    from app.main import create_app

    app = create_app(start_jobs=False)

    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
