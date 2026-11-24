"""Local runner: crawl portals from a machine in India and send the results to the hosted backend.

Use when a portal refuses the hosted server (see docs/deploy.md). Imports only `sources`, httpx and
the standard library, so it can be copied to an office PC with requirements-runner.txt.

    python -m sources.runner_cli --api https://tender-api.example.com --sources cppp jharkhand
"""

import argparse
import asyncio
import os
import sys
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal

import httpx

from sources.base import TenderSource, WatchSpec
from sources.gem import GemFetcher
from sources.nic import NicFetcher

SOURCES = ("gem", "cppp", "jharkhand")
BATCH_SIZE = 100
USER_AGENT = "Mozilla/5.0 (compatible; TenderApp/0.1)"


def make_fetcher(source: str, client: httpx.AsyncClient, delay: float) -> TenderSource:
    if source == "gem":
        return GemFetcher(client, delay=delay)
    return NicFetcher(source, client, delay=delay)


def _jsonable(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


async def _run_source(api: httpx.AsyncClient, source: str, watch: WatchSpec, delay: float) -> bool:
    resp = await api.get("/ingest/known-refs", params={"portal": source})
    resp.raise_for_status()
    known = {ref: datetime.fromisoformat(c) if c else None for ref, c in resp.json().items()}
    try:
        async with httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as portal:
            result = await make_fetcher(source, portal, delay).fetch(watch, known)
    except Exception as exc:  # report every failure to the server so it shows on the status screen
        message = str(exc) if str(exc) else type(exc).__name__
        (await api.post("/ingest/tenders", json={"source": source, "records": [], "error": message})).raise_for_status()
        print(f"{source}: FAILED: {message}")
        return False

    records = [_jsonable(asdict(r)) for r in result.records]
    batches = [records[i : i + BATCH_SIZE] for i in range(0, len(records), BATCH_SIZE)] or [[]]
    created = updated = 0
    for index, batch in enumerate(batches):
        body = {"source": source, "records": batch, "warnings": result.warnings if index == 0 else []}
        resp = await api.post("/ingest/tenders", json=body)
        resp.raise_for_status()
        created += resp.json()["created"]
        updated += resp.json()["updated"]
    print(f"{source}: {len(records)} found, {created} new, {updated} updated, {len(result.warnings)} warnings")
    return True


async def run(api_url: str, token: str, sources: list[str], delay: float = 3.0) -> int:
    async with httpx.AsyncClient(base_url=api_url.rstrip("/"), headers={"X-Runner-Token": token}, timeout=60) as api:
        resp = await api.get("/ingest/watchlist")
        resp.raise_for_status()
        watch = WatchSpec(**resp.json())
        ok = True
        for source in sources:
            ok = await _run_source(api, source, watch, delay) and ok
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sources.runner_cli", description="Crawl tender portals and send results to the backend.")
    parser.add_argument("--api", required=True, help="backend base URL")
    parser.add_argument("--token", default=os.environ.get("RUNNER_TOKEN"), help="runner token (or env RUNNER_TOKEN)")
    parser.add_argument("--sources", nargs="+", choices=SOURCES, default=list(SOURCES))
    parser.add_argument("--delay", type=float, default=3.0, help="seconds between portal requests")
    args = parser.parse_args(argv)
    if not args.token:
        parser.error("a runner token is required (--token or env RUNNER_TOKEN)")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(run(args.api, args.token, args.sources, args.delay))


if __name__ == "__main__":
    sys.exit(main())
