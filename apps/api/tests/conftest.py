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
os.environ["ANTHROPIC_API_KEY"] = ""  # tests never call Claude; AI tests fake the client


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


async def _make_user(session, company, *, email: str, role: str, password: str = "Passw0rd!long"):
    from app.auth.security import hash_password
    from app.models import User

    user = User(company_id=company.id, email=email, name=email.split("@")[0], role=role, password_hash=hash_password(password))
    session.add(user)
    await session.flush()
    return user


@pytest.fixture
async def admin_user(session, company):
    return await _make_user(session, company, email="admin@example.com", role="admin")


@pytest.fixture
async def member_user(session, company):
    return await _make_user(session, company, email="member@example.com", role="member")


@pytest.fixture
def auth_headers():
    from app.auth.security import create_tokens

    def _headers(user) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_tokens(user.id, user.token_version).access_token}"}

    return _headers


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


@pytest.fixture
def store(tmp_path):
    from app.files.store import LocalFileStore

    return LocalFileStore(tmp_path)


@pytest.fixture
async def fclient(session, store):
    """Like `client`, with the file store pointed at a LocalFileStore on tmp_path."""
    from app.db import get_session
    from app.files.store import get_file_store
    from app.main import create_app

    app = create_app(start_jobs=False)

    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    app.dependency_overrides[get_file_store] = lambda: store
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def outsider(session):
    """An admin of a second company, for cross-company 404 checks."""
    from app.models import Company, User

    other = Company(name="Other Co")
    session.add(other)
    await session.flush()
    user = User(company_id=other.id, email="admin@other.example", password_hash="x", name="Other", role="admin")
    session.add(user)
    await session.flush()
    return user


@pytest.fixture(autouse=True)
def _reset_login_limiter():
    from app.auth.ratelimit import login_limiter

    login_limiter.reset()
    yield
    login_limiter.reset()
