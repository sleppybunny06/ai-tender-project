"""Client IP resolution, per-client rate limit, body size cap, security headers, prod startup checks."""

import httpx
import pytest

from app.config import get_settings
from app.main import create_app
from app.middleware import client_ip


@pytest.fixture
def env(monkeypatch):
    """Set env vars and rebuild settings; restored after the test."""

    def _set(**values):
        for key, value in values.items():
            monkeypatch.setenv(key.upper(), str(value))
        get_settings.cache_clear()

    yield _set
    monkeypatch.undo()
    get_settings.cache_clear()


def _client(app=None):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app or create_app(start_jobs=False)), base_url="http://test")


def _scope(headers: dict[str, str], peer: str = "10.0.0.1") -> dict:
    return {"type": "http", "client": (peer, 1234), "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}


def test_client_ip_uses_peer_by_default_and_ignores_spoofed_headers(env):
    env(proxy_token="s3cret")
    assert client_ip(_scope({"X-Forwarded-For": "1.1.1.1", "X-Client-IP": "2.2.2.2"})) == "10.0.0.1"
    assert client_ip(_scope({"X-Client-IP": "2.2.2.2", "X-Proxy-Token": "wrong"})) == "10.0.0.1"


def test_client_ip_trusts_x_client_ip_only_with_proxy_token(env):
    env(proxy_token="s3cret")
    assert client_ip(_scope({"X-Client-IP": "2.2.2.2", "X-Proxy-Token": "s3cret"})) == "2.2.2.2"
    env(proxy_token="")  # no token configured: never trusted, even if a header is sent empty-matching
    assert client_ip(_scope({"X-Client-IP": "2.2.2.2", "X-Proxy-Token": ""})) == "10.0.0.1"


def test_client_ip_takes_the_hop_our_proxy_appended(env):
    env(trusted_proxy_hops=1)
    assert client_ip(_scope({"X-Forwarded-For": "6.6.6.6, 3.3.3.3"})) == "3.3.3.3"  # 6.6.6.6 is client-supplied
    env(trusted_proxy_hops=2)
    assert client_ip(_scope({"X-Forwarded-For": "6.6.6.6, 3.3.3.3, 4.4.4.4"})) == "3.3.3.3"
    assert client_ip(_scope({"X-Forwarded-For": "3.3.3.3"})) == "10.0.0.1"  # shorter chain than expected


async def test_rate_limit_returns_429_with_retry_after_per_client(env):
    env(rate_limit_per_minute=3, trusted_proxy_hops=1)
    async with _client() as c:
        for _ in range(3):
            assert (await c.get("/nope", headers={"X-Forwarded-For": "1.1.1.1"})).status_code == 404
        blocked = await c.get("/nope", headers={"X-Forwarded-For": "1.1.1.1"})
        assert blocked.status_code == 429
        assert blocked.json() == {"detail": "too many requests, slow down"}
        assert int(blocked.headers["retry-after"]) >= 1
        assert (await c.get("/nope", headers={"X-Forwarded-For": "2.2.2.2"})).status_code == 404  # other client
        for _ in range(5):
            assert (await c.get("/health", headers={"X-Forwarded-For": "1.1.1.1"})).status_code == 200  # exempt


async def test_auth_paths_have_a_tighter_limit(env):
    env(auth_rate_limit_per_minute=2)
    async with _client() as c:
        codes = [(await c.post("/auth/refresh", json={"refresh_token": "x"})).status_code for _ in range(3)]
        assert codes == [401, 401, 429]


def test_rate_limit_memory_is_bounded(monkeypatch):
    from app.middleware import RateLimitMiddleware

    monkeypatch.setattr(RateLimitMiddleware, "MAX_KEYS", 100)
    limiter = RateLimitMiddleware(app=None)
    for i in range(1000):
        limiter._take(("all", f"ip{i}"), 300, 0.0)
    assert len(limiter.buckets) == 100
    assert ("all", "ip999") in limiter.buckets and ("all", "ip0") not in limiter.buckets


async def test_declared_body_over_limit_is_refused_before_reading(env):
    env(max_body_bytes=100)
    async with _client() as c:
        resp = await c.post("/auth/refresh", content=b"x" * 101, headers={"content-type": "application/json"})
        assert resp.status_code == 413
        assert resp.json() == {"detail": "request body too large"}


async def test_streamed_body_over_limit_is_refused(env):
    env(max_body_bytes=100)

    async def chunks():  # no Content-Length: sent chunked
        for _ in range(5):
            yield b'"xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"'

    async with _client() as c:
        resp = await c.post("/auth/refresh", content=chunks(), headers={"content-type": "application/json"})
        assert resp.status_code == 413


async def test_multipart_gets_the_upload_cap(env):
    env(max_body_bytes=100, max_upload_bytes=1000)
    async with _client() as c:
        # Over the small cap but within the upload cap: reaches the route (401 without a token), not 413.
        resp = await c.post("/active-tender/files", files={"file": ("a.pdf", b"x" * 500)})
        assert resp.status_code == 401
        huge = await c.post(
            "/active-tender/files", content=b"x" * (1000 + 1_048_577),
            headers={"content-type": "multipart/form-data; boundary=x"},
        )
        assert huge.status_code == 413


async def test_security_headers_and_no_store_on_auth():
    async with _client() as c:
        resp = await c.post("/auth/refresh", json={"refresh_token": "x"})
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "DENY"
        assert resp.headers["referrer-policy"] == "no-referrer"
        assert resp.headers["cache-control"] == "no-store"
        assert "strict-transport-security" not in resp.headers  # plain http
        health = await c.get("/health")
        assert "cache-control" not in health.headers
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(start_jobs=False)), base_url="https://test") as c:
        assert "max-age" in (await c.get("/health")).headers["strict-transport-security"]


async def test_docs_hidden_in_production_unless_enabled(env):
    env(environment="production")
    async with _client() as c:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert (await c.get(path)).status_code == 404
    env(environment="production", enable_docs="true")
    async with _client() as c:
        assert (await c.get("/openapi.json")).status_code == 200


def test_production_refuses_a_short_jwt_secret(env):
    env(environment="production", jwt_secret="short")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_app(start_jobs=False)
    env(environment="production", jwt_secret="x" * 32)
    create_app(start_jobs=False)
