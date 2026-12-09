import httpx
import pytest

from app.config import get_settings
from app.main import create_app

ALLOWED = "https://tender.example.com"
EXTENSION = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"


@pytest.fixture
def cors_client(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", f'["{ALLOWED}", "{EXTENSION}"]')
    get_settings.cache_clear()
    app = create_app(start_jobs=False)
    yield httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    get_settings.cache_clear()


async def _preflight(client, origin):
    return await client.options(
        "/auth/login",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type,authorization"},
    )


async def test_cors_allows_configured_origin_only(cors_client):
    ok = await _preflight(cors_client, ALLOWED)
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == ALLOWED
    bad = await _preflight(cors_client, "https://evil.example.com")
    assert "access-control-allow-origin" not in bad.headers


async def test_cors_allows_extension_origin(cors_client):
    resp = await _preflight(cors_client, EXTENSION)
    assert resp.headers["access-control-allow-origin"] == EXTENSION


async def test_simple_request_from_other_origin_gets_no_cors_header(cors_client):
    resp = await cors_client.get("/health", headers={"Origin": "https://evil.example.com"})
    assert resp.status_code == 200
    assert "access-control-allow-origin" not in resp.headers


async def test_extension_preflight_for_upload(cors_client):
    resp = await cors_client.options(
        "/active-tender/files",
        headers={"Origin": EXTENSION, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization"},
    )
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == EXTENSION
