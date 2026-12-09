"""Abuse protection as pure ASGI middleware: per-client rate limit, request body cap, security headers.

State is in memory: one process serves the app (single free Render instance), so that is enough.
Counts reset on restart and would not be shared if we ever ran more than one instance.
"""

import json
import math
import secrets
import time
from collections import OrderedDict

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings

UPLOAD_MARGIN_BYTES = 1_048_576  # multipart boundaries and form fields around the file itself


def client_ip(scope: Scope) -> str:
    """The address to rate-limit by.

    1. The web app's Worker sends X-Client-IP; trusted only with a valid X-Proxy-Token (PROXY_TOKEN).
    2. Else, with TRUSTED_PROXY_HOPS=N, the Nth entry from the right of X-Forwarded-For: the one our
       own proxies (Render) appended. Entries further left are whatever the client sent.
    3. Else the socket peer. Note uvicorn's --forwarded-allow-ips '*' rewrites it to the leftmost
       X-Forwarded-For entry, which a client can spoof: set TRUSTED_PROXY_HOPS in production.
    """
    settings = get_settings()
    headers = Headers(scope=scope)
    token = headers.get("x-proxy-token", "")
    if settings.proxy_token and token and secrets.compare_digest(token.encode(), settings.proxy_token.encode()):
        ip = headers.get("x-client-ip", "").strip()
        if ip:
            return ip
    hops = settings.trusted_proxy_hops
    if hops > 0:
        chain = [h.strip() for h in ",".join(headers.getlist("x-forwarded-for")).split(",") if h.strip()]
        if len(chain) >= hops:
            return chain[-hops]
    client = scope.get("client")
    return client[0] if client else "unknown"


async def _send_json(send: Send, status: int, detail: str, headers: tuple[tuple[bytes, bytes], ...] = ()) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *headers],
    })
    await send({"type": "http.response.body", "body": body})


class RateLimitMiddleware:
    """Token bucket per (client, bucket): RATE_LIMIT_PER_MINUTE overall, AUTH_RATE_LIMIT_PER_MINUTE on /auth/*."""

    MAX_KEYS = 10_000  # least recently seen clients are dropped beyond this; a dropped bucket is just full again

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.buckets: OrderedDict[tuple[str, str], tuple[float, float]] = OrderedDict()  # key -> (tokens, at)

    def _take(self, key: tuple[str, str], per_minute: int, now: float) -> float:
        """Spend one token; return 0 if allowed, else seconds until one is available."""
        rate = per_minute / 60.0
        tokens, at = self.buckets.pop(key, (float(per_minute), now))
        tokens = min(float(per_minute), tokens + (now - at) * rate)
        wait = 0.0
        if tokens >= 1:
            tokens -= 1
        else:
            wait = (1 - tokens) / rate
        self.buckets[key] = (tokens, now)  # re-insert at the end: most recently seen
        while len(self.buckets) > self.MAX_KEYS:
            self.buckets.popitem(last=False)
        return wait

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or path == "/health":
            return await self.app(scope, receive, send)
        settings = get_settings()
        ip, now = client_ip(scope), time.monotonic()
        wait = 0.0
        if path.startswith("/auth/"):
            wait = self._take(("auth", ip), settings.auth_rate_limit_per_minute, now)
        if not wait:
            wait = self._take(("all", ip), settings.rate_limit_per_minute, now)
        if wait:
            retry = str(max(1, math.ceil(wait))).encode()
            return await _send_json(send, 429, "too many requests, slow down", ((b"retry-after", retry),))
        await self.app(scope, receive, send)


class BodyLimitMiddleware:
    """413 for bodies over MAX_BODY_BYTES (multipart uploads: MAX_UPLOAD_BYTES plus a margin).

    A declared Content-Length is refused before reading; chunked bodies are counted as they stream.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        settings = get_settings()
        headers = Headers(scope=scope)
        if headers.get("content-type", "").startswith("multipart/form-data"):
            limit = settings.max_upload_bytes + UPLOAD_MARGIN_BYTES
        else:
            limit = settings.max_body_bytes
        declared = headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            return await _send_json(send, 413, "request body too large")

        seen = 0

        async def counted() -> Message:
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    # An HTTPException, so FastAPI's body parsing re-raises it as is and answers 413.
                    raise HTTPException(413, "request body too large")
            return message

        await self.app(scope, counted, send)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        extra = [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
        ]
        if scope.get("path", "").startswith("/auth/"):
            extra.append((b"cache-control", b"no-store"))
        if scope.get("scheme") == "https":  # uvicorn --proxy-headers sets this from X-Forwarded-Proto
            extra.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                names = {k.lower() for k, _ in extra}
                message["headers"] = [h for h in message.get("headers", []) if h[0].lower() not in names] + extra
            await send(message)

        await self.app(scope, receive, with_headers)
