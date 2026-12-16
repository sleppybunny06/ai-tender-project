"""Retries for flaky portals (sources/http.py). GeM drops about half its connections on a bad day (2026-12-16)."""

import httpx
import pytest

from sources.base import SourceError
from sources.http import send_with_retry

REQ = httpx.Request("GET", "https://portal.example/")


def _sender(outcomes):
    calls = []

    async def send():
        calls.append(1)
        outcome = outcomes[len(calls) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return httpx.Response(outcome, request=REQ)

    return send, calls


async def test_dropped_connections_get_eight_attempts():
    drop = httpx.RemoteProtocolError("Server disconnected without sending a response.")
    send, calls = _sender([drop] * 7 + [200])
    assert (await send_with_retry(send, "page", backoff=0)).status_code == 200
    assert len(calls) == 8


async def test_eight_dropped_connections_fail():
    drop = httpx.ConnectError("refused")
    send, calls = _sender([drop] * 8)
    with pytest.raises(SourceError, match="after 8 attempts"):
        await send_with_retry(send, "page", backoff=0)


async def test_server_errors_still_stop_after_three_attempts():
    send, calls = _sender([503, 503, 503, 200])
    with pytest.raises(SourceError, match="after 3 attempts"):
        await send_with_retry(send, "page", backoff=0)
    assert len(calls) == 3
