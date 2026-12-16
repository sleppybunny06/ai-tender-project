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


async def _crawl(api: str, token: str, sources: list[str], delay: float) -> int:
    log(f"crawl started: {' '.join(sources)}")
    try:
        code = await crawl(api, token, sources, delay)
    except Exception as exc:  # the backend asleep or unreachable: log it and keep the loop alive
        log(f"crawl FAILED: {exc or type(exc).__name__}")
        return 1
    log(f"crawl finished, exit code {code}")
    return code


async def _documents(api: str, token: str, delay: float) -> int:
    try:
        _, failed = await fetch_documents(api, token, delay)
    except Exception as exc:
        log(f"documents FAILED: {exc or type(exc).__name__}")
        return 1
    return 1 if failed else 0


async def run_once(api: str, token: str, sources: list[str], delay: float = 3.0) -> int:
    code = await _crawl(api, token, sources, delay)
    return max(code, await _documents(api, token, delay))


async def run_forever(api: str, token: str, sources: list[str], times: list[time], every: timedelta, delay: float) -> None:
    crawl_at = next_crawl(datetime.now(UTC), times)
    documents_at = datetime.now(UTC)  # one document pass straight away, so a fresh start shows it works
    log(f"runner started: crawls at {', '.join(t.strftime('%H:%M') for t in times)} IST, next {crawl_at:%d %b %H:%M}; "
        f"documents every {int(every.total_seconds() // 60)} minutes")
    while True:
        now = datetime.now(UTC)
        if now >= crawl_at:
            await _crawl(api, token, sources, delay)
            crawl_at = next_crawl(datetime.now(UTC), times)
            log(f"next crawl {crawl_at:%d %b %H:%M} IST")
            documents_at = now  # new tenders may be shortlisted soon; check right after a crawl too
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
