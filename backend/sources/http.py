"""Polite HTTP with a small retry for flaky government portals."""

import asyncio
from collections.abc import Awaitable, Callable

import httpx

from sources.base import SourceError

RETRIES = 2  # so 3 attempts in all


async def send_with_retry(
    send: Callable[[], Awaitable[httpx.Response]],
    what: str,
    backoff: float,
    accept: frozenset[int] = frozenset(),
) -> httpx.Response:
    """Retry network errors and 5xx responses; 4xx raise at once unless listed in `accept`."""
    last: Exception | None = None
    for attempt in range(RETRIES + 1):
        if attempt and backoff:
            await asyncio.sleep(backoff * attempt)
        try:
            resp = await send()
        except httpx.TransportError as exc:
            last = exc
            continue
        if resp.status_code in accept:
            return resp
        if resp.status_code >= 500:
            last = httpx.HTTPStatusError(f"HTTP {resp.status_code}", request=resp.request, response=resp)
            continue
        try:
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise SourceError(f"{what} failed: HTTP {resp.status_code}") from exc
        return resp
    raise SourceError(f"{what} failed after {RETRIES + 1} attempts: {last}") from last
