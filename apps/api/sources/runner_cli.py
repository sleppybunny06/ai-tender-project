"""Local runner: crawl portals from a machine in India and send the results to the hosted backend.

Use when a portal refuses the hosted server (see docs/deploy.md). Imports only `sources`, httpx and
the standard library, so it can be copied to an office PC with requirements-runner.txt.

    python -m sources.runner_cli --api https://tender-api.example.com --sources cppp jharkhand
"""

import argparse
import asyncio
import faulthandler
import os
import sys
from dataclasses import asdict, fields
from datetime import datetime
from decimal import Decimal

import httpx

from sources.base import TenderSource, WatchSpec
from sources.gem import GemFetcher
from sources.nic import NicFetcher

SOURCES = ("gem", "cppp", "jharkhand")
BATCH_SIZE = 100
USER_AGENT = "Mozilla/5.0 (compatible; TenderApp/0.1)"
# A portal normally takes 3-15 minutes. One that runs longer is stopped, so the other portals still run.
SOURCE_TIME_LIMIT = 45 * 60
# The whole run. If anything at all blocks past this (even outside the network code), Python writes every
# thread's stack to stderr, which run-crawl.ps1 logs, and exits. It fires before the scheduled task's 3-hour
# limit, which would kill the process silently.
RUN_TIME_LIMIT = 150 * 60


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


def _duration(seconds: float) -> str:
    return f"{round(seconds / 60)} minutes" if seconds >= 60 else f"{seconds:g} seconds"


async def _run_source(
    api: httpx.AsyncClient, source: str, watch: WatchSpec, delay: float, time_limit: float = SOURCE_TIME_LIMIT
) -> bool:
    print(f"{source}: started", flush=True)
    resp = await api.get("/ingest/known-refs", params={"portal": source})
    resp.raise_for_status()
    known = {ref: datetime.fromisoformat(c) if c else None for ref, c in resp.json().items()}
    try:
        async with httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as portal:
            result = await asyncio.wait_for(make_fetcher(source, portal, delay).fetch(watch, known), time_limit)
    except Exception as exc:  # report every failure to the server so it shows on the status screen
        if isinstance(exc, asyncio.TimeoutError):
            message = f"{source}: stopped after {_duration(time_limit)} without finishing; the next crawl will try again"
        else:
            message = str(exc) if str(exc) else type(exc).__name__
        (await api.post("/ingest/tenders", json={"source": source, "records": [], "error": message})).raise_for_status()
        print(f"{source}: FAILED: {message}", flush=True)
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
    print(f"{source}: {len(records)} found, {created} new, {updated} updated, {len(result.warnings)} warnings", flush=True)
    return True


async def run(
    api_url: str, token: str, sources: list[str], delay: float = 3.0, source_time_limit: float = SOURCE_TIME_LIMIT
) -> int:
    async with httpx.AsyncClient(base_url=api_url.rstrip("/"), headers={"X-Runner-Token": token}, timeout=60) as api:
        resp = await api.get("/ingest/watchlist")
        resp.raise_for_status()
        # Only the fields this runner knows: a newer server may send more, and an older runner must keep working.
        names = {f.name for f in fields(WatchSpec)}
        watch = WatchSpec(**{k: v for k, v in resp.json().items() if k in names})
        ok = True
        for source in sources:
            ok = await _run_source(api, source, watch, delay, source_time_limit) and ok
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
    faulthandler.dump_traceback_later(RUN_TIME_LIMIT, exit=True)
    return asyncio.run(run(args.api, args.token, args.sources, args.delay))


if __name__ == "__main__":
    sys.exit(main())
