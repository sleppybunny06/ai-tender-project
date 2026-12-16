"""The Docker runner's main loop: crawl at set times (India time) and fetch GeM documents in between.

    python -m sources.schedule                 # run for ever (the container's command)
    python -m sources.schedule --once          # one crawl and one document pass now, then exit

Settings come from the environment so the compose file holds no secrets: API_URL, RUNNER_TOKEN,
CRAWL_SOURCES ("gem jharkhand cppp"), CRAWL_TIMES ("07:00,16:00"), DOCUMENTS_EVERY_MINUTES (30).
"""

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sources.documents import run as fetch_documents
from sources.runner_cli import SOURCES
from sources.runner_cli import run as crawl

IST = ZoneInfo("Asia/Kolkata")
TICK_SECONDS = 30
# GeM has bad spells of several minutes when its firewall drops most connections (2026-12-16); quick
# retries can't outlast them, so a portal that fails is crawled again later, on its own.
RETRY_AFTER = timedelta(minutes=30)
RETRY_TIMES = 2


def log(text: str) -> None:
    print(f"{datetime.now(IST):%Y-%m-%d %H:%M:%S} {text}", flush=True)


def parse_times(value: str) -> list[time]:
    times = []
    for part in value.split(","):
        hours, _, minutes = part.strip().partition(":")
        if not (hours.isdigit() and minutes.isdigit()):
            raise ValueError(f"not a time like 07:00: {part!r}")
        times.append(time(int(hours), int(minutes)))
    return sorted(times)


def next_crawl(now: datetime, times: list[time]) -> datetime:
    """The first listed time (India) strictly after `now`."""
    local = now.astimezone(IST)
    for days in (0, 1):
        day = local.date() + timedelta(days=days)
        for t in times:
            at = datetime.combine(day, t, tzinfo=IST)
            if at > local:
                return at
    raise ValueError("no crawl times")


async def crawl_sources(api: str, token: str, sources: list[str], delay: float) -> list[str]:
    """Crawl each portal on its own; the portals that failed."""
    log(f"crawl started: {' '.join(sources)}")
    failed = []
    for source in sources:
        try:
            code = await crawl(api, token, [source], delay)
        except Exception as exc:  # the backend asleep or unreachable: log it and keep the loop alive
            log(f"{source}: FAILED: {exc or type(exc).__name__}")
            code = 1
        if code:
            failed.append(source)
    log(f"crawl finished{', failed: ' + ' '.join(failed) if failed else ''}")
    return failed


class Retry:
    """Portals waiting to be crawled again after failing: each up to RETRY_TIMES, RETRY_AFTER apart."""

    def __init__(self) -> None:
        self._at: dict[str, datetime] = {}
        self._count: dict[str, int] = {}

    def failed(self, failed: list[str], now: datetime, tried: list[str] | None = None) -> None:
        for source in tried if tried is not None else failed:
            if source not in failed:
                self._at.pop(source, None)
                self._count.pop(source, None)
        for source in failed:
            self._count[source] = self._count.get(source, 0) + 1
            if self._count[source] > RETRY_TIMES:
                self._at.pop(source, None)  # wait for the next scheduled crawl
            else:
                self._at[source] = now + RETRY_AFTER

    def due(self, now: datetime) -> list[str]:
        return [source for source, at in self._at.items() if now >= at]

    def clear(self) -> None:
        self._at.clear()
        self._count.clear()


async def _documents(api: str, token: str, delay: float) -> int:
    try:
        _, failed = await fetch_documents(api, token, delay)
    except Exception as exc:
        log(f"documents FAILED: {exc or type(exc).__name__}")
        return 1
    return 1 if failed else 0


async def run_once(api: str, token: str, sources: list[str], delay: float = 3.0) -> int:
    failed = await crawl_sources(api, token, sources, delay)
    return max(1 if failed else 0, await _documents(api, token, delay))


async def run_forever(api: str, token: str, sources: list[str], times: list[time], every: timedelta, delay: float) -> None:
    crawl_at = next_crawl(datetime.now(UTC), times)
    documents_at = datetime.now(UTC)  # one document pass straight away, so a fresh start shows it works
    retry = Retry()
    log(f"runner started: crawls at {', '.join(t.strftime('%H:%M') for t in times)} IST, next {crawl_at:%d %b %H:%M}; "
        f"documents every {int(every.total_seconds() // 60)} minutes")
    while True:
        now = datetime.now(UTC)
        if now >= crawl_at:
            retry.clear()
            retry.failed(await crawl_sources(api, token, sources, delay), datetime.now(UTC), tried=sources)
            crawl_at = next_crawl(datetime.now(UTC), times)
            log(f"next crawl {crawl_at:%d %b %H:%M} IST")
            documents_at = now  # new tenders may be shortlisted soon; check right after a crawl too
        elif again := retry.due(now):
            log(f"trying again: {' '.join(again)}")
            retry.failed(await crawl_sources(api, token, again, delay), datetime.now(UTC), tried=again)
        if now >= documents_at:
            await _documents(api, token, delay)
            documents_at = datetime.now(UTC) + every
        await asyncio.sleep(TICK_SECONDS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sources.schedule", description="Crawl on a schedule and fetch GeM documents.")
    parser.add_argument("--api", default=os.environ.get("API_URL"))
    parser.add_argument("--sources", nargs="+", choices=SOURCES, default=os.environ.get("CRAWL_SOURCES", " ".join(SOURCES)).split())
    parser.add_argument("--times", default=os.environ.get("CRAWL_TIMES", "07:00,16:00"))
    parser.add_argument("--documents-every", type=int, default=int(os.environ.get("DOCUMENTS_EVERY_MINUTES", "30")))
    parser.add_argument("--delay", type=float, default=float(os.environ.get("CRAWL_DELAY", "3")))
    parser.add_argument("--once", action="store_true", help="crawl and fetch documents now, then exit")
    parser.add_argument("--documents-only", action="store_true", help="fetch documents now, then exit")
    args = parser.parse_args(argv)
    token = os.environ.get("RUNNER_TOKEN")
    if not args.api or not token:
        parser.error("API_URL and RUNNER_TOKEN must be set")
    if args.documents_only:
        return asyncio.run(_documents(args.api, token, args.delay))
    if args.once:
        return asyncio.run(run_once(args.api, token, args.sources, args.delay))
    asyncio.run(run_forever(args.api, token, args.sources, parse_times(args.times), timedelta(minutes=args.documents_every), args.delay))
    return 0


if __name__ == "__main__":
    sys.exit(main())
