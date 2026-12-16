"""Polite HTTP with retries for flaky government portals."""

import asyncio
from collections.abc import Awaitable, Callable

import httpx

from sources.base import SourceError

RETRIES = 2  # a server error (5xx) gets 3 attempts in all
# A dropped or refused connection gets 8 attempts: GeM's firewall drops about half the connections
# from clients it doesn't recognise (measured 2026-12-16, Windows and Docker alike), so 3 in a row was common.
TRANSPORT_RETRIES = 7


async def send_with_retry(
    send: Callable[[], Awaitable[httpx.Response]],
    what: str,
    backoff: float,
    accept: frozenset[int] = frozenset(),
) -> httpx.Response:
    """Retry network errors and 5xx responses; 4xx raise at once unless listed in `accept`."""
    last: Exception | None = None
    attempt = server_errors = transport_errors = 0
    while True:
        if attempt and backoff:
            await asyncio.sleep(backoff * min(attempt, 3))
        attempt += 1
        try:
            resp = await send()
        except httpx.TransportError as exc:
            last = exc
            transport_errors += 1
            if transport_errors > TRANSPORT_RETRIES:
                break
            continue
        if resp.status_code in accept:
            return resp
        if resp.status_code >= 500:
            last = httpx.HTTPStatusError(f"HTTP {resp.status_code}", request=resp.request, response=resp)
            server_errors += 1
            if server_errors > RETRIES:
                break
            continue
        try:
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise SourceError(f"{what} failed: HTTP {resp.status_code}") from exc
        return resp
    raise SourceError(f"{what} failed after {attempt} attempts: {last}") from last
