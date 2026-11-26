"""GeM public bid list (bidplus.gem.gov.in). No captcha; data via the page's own JSON endpoint."""

import asyncio
import json
import re
from datetime import datetime

import httpx

from sources.base import CaptchaError, FetchResult, SourceError, TenderRecord, WatchSpec
from sources.http import send_with_retry
from sources.matching import matches_any
from sources.parsing import parse_gem_datetime

GEM_BASE = "https://bidplus.gem.gov.in"
GEM_PAGE = f"{GEM_BASE}/all-bids"
GEM_DATA = f"{GEM_BASE}/all-bids-data"
CSRF_RE = re.compile(r"'csrf_bd_gem_nk':\s*'([0-9a-f]+)'")


def _first(doc: dict, key: str):
    value = doc.get(key)
    if isinstance(value, list):
        return value[0] if value else None
    return value


def parse_gem_response(data: dict) -> list[TenderRecord]:
    docs = (((data or {}).get("response") or {}).get("response") or {}).get("docs") or []
    records = []
    for doc in docs:
        bid_number = _first(doc, "b_bid_number")
        if not bid_number:
            continue
        b_id = _first(doc, "b_id")
        single_packet = _first(doc, "ba_is_single_packet")
        records.append(
            TenderRecord(
                portal="gem",
                portal_ref=str(bid_number),
                title=str(_first(doc, "b_category_name") or bid_number),
                ministry=_first(doc, "ba_official_details_minName"),
                department=_first(doc, "ba_official_details_deptName"),
                authority=_first(doc, "ba_official_details_deptName"),
                published_at=parse_gem_datetime(_first(doc, "final_start_date_sort")),
                closing_at=parse_gem_datetime(_first(doc, "final_end_date_sort")),
                covers=None if single_packet is None else (1 if single_packet == 1 else 2),
                portal_url=f"{GEM_BASE}/showbidDocument/{b_id}" if b_id else None,
                raw={
                    "b_id": b_id,
                    "quantity": _first(doc, "b_total_quantity"),
                    "is_high_value": _first(doc, "is_high_value"),
                    "bid_type": _first(doc, "b_bid_type"),
                },
            )
        )
    return records


def _payload(keyword: str, page: int) -> str:
    return json.dumps(
        {
            "page": page,
            "param": {"searchBid": keyword, "searchType": "fullText"},
            "filter": {
                "bidStatusType": "ongoing_bids",
                "byType": "all",
                "highBidValue": "",
                "byEndDate": {"from": "", "to": ""},
                "sort": "Bid-Start-Date-Latest",
            },
        }
    )


class GemFetcher:
    name = "gem"

    def __init__(self, client: httpx.AsyncClient, delay: float, max_pages: int = 20, require_title_match: bool = True):
        self.client = client
        self.delay = delay
        self.max_pages = max_pages
        # GeM's search also matches inside specifications; keep a bid only if its item title has a keyword.
        self.require_title_match = require_title_match
        self._requests = 0

    async def _pause(self) -> None:
        if self._requests and self.delay:
            await asyncio.sleep(self.delay)
        self._requests += 1

    async def _csrf_token(self) -> str:
        await self._pause()
        resp = await send_with_retry(lambda: self.client.get(GEM_PAGE), "GeM bid list page", backoff=self.delay * 2)
        match = CSRF_RE.search(resp.text)
        if not match:
            raise SourceError("GeM CSRF token not found on the bid list page")
        return match.group(1)

    async def _page(self, token: str, keyword: str, page: int) -> tuple[list[TenderRecord], bool]:
        """One results page. Returns (records, not_found); GeM answers 404 when a search matches nothing."""
        await self._pause()
        resp = await send_with_retry(
            lambda: self.client.post(
                GEM_DATA,
                data={"payload": _payload(keyword, page), "csrf_bd_gem_nk": token},
                headers={"Referer": GEM_PAGE, "X-Requested-With": "XMLHttpRequest"},
            ),
            "GeM bid data request",
            backoff=self.delay * 2,
            accept=frozenset({404}),
        )
        if resp.status_code == 404:
            return [], True
        try:
            data = resp.json()
        except ValueError:
            if "captcha" in resp.text.lower():
                raise CaptchaError("GeM showed a captcha instead of bid data") from None
            raise SourceError("GeM bid data was not JSON") from None
        if data.get("code") != 200:
            raise SourceError(f"GeM bid data returned code {data.get('code')}")
        return parse_gem_response(data), False

    async def fetch(self, watch: WatchSpec, known: dict[str, datetime | None]) -> FetchResult:
        result = FetchResult()
        recheck = list(dict.fromkeys(watch.recheck.get("gem", [])))
        if not watch.keywords:
            result.warnings.append("no GeM keywords in watch list")
            if not recheck:
                return result
        categories = [c.lower() for c in watch.gem_categories]
        token = await self._csrf_token()
        found: dict[str, TenderRecord] = {}
        returned: set[str] = set()  # every bid the searches returned, kept or not
        failed: list[str] = []
        not_found = 0
        for keyword in watch.keywords:
            try:
                if await self._search_keyword(token, keyword, categories, known, found, returned, watch.keywords):
                    not_found += 1
            except CaptchaError:
                raise
            except SourceError as exc:  # one bad keyword must not sink the whole run
                failed.append(str(exc))
                result.warnings.append(f"GeM: search for '{keyword}' failed: {exc}")
        if watch.keywords and len(failed) == len(watch.keywords):
            raise SourceError(f"GeM: every keyword search failed (last error: {failed[-1]})")
        if watch.keywords and not_found == len(watch.keywords):
            # A real search 404s only when nothing matches; all of them 404-ing means the endpoint moved.
            raise SourceError("GeM: every search answered 'not found' - the GeM bid search may have moved")
        if watch.keywords and not failed and not found:
            if returned:
                n = len(returned)
                result.warnings.append(f"GeM: {n} bid{'s' if n != 1 else ''} found, but none had a keyword in its item title")
            else:
                result.warnings.append("GeM: no open bids matched any keyword")
        # Bids the team is working on: search each by its number so date extensions are seen
        # even when the bid sits far down the newest-first list.
        for ref in recheck:
            if ref in found:
                continue
            try:
                records, _ = await self._page(token, ref, 1)
            except CaptchaError:
                raise
            except SourceError as exc:
                result.warnings.append(f"GeM: recheck of {ref} failed: {exc}")
                continue
            match = next((r for r in records if r.portal_ref == ref), None)
            if match is not None:
                found[ref] = match
        result.records = list(found.values())
        return result

    async def _search_keyword(
        self,
        token: str,
        keyword: str,
        categories: list[str],
        known: dict[str, datetime | None],
        found: dict[str, TenderRecord],
        returned: set[str],
        keywords: list[str],
    ) -> bool:
        """Page through one keyword's results, newest first. Returns True if GeM said 'not found'.

        Stops when a page brings nothing new to keep and either contains a bid already stored (we've
        reached what earlier crawls saw) or follows another such page (the rest is likely filtered noise).
        """
        term = " ".join(keyword.replace("-", " ").split())  # search hyphens as spaces
        idle_pages = 0
        for page in range(1, self.max_pages + 1):
            records, not_found = await self._page(token, term, page)
            if not records:
                return not_found and page == 1
            new_kept = 0
            for record in records:
                returned.add(record.portal_ref)
                if categories and not any(c in record.title.lower() for c in categories):
                    continue
                if self.require_title_match and not matches_any(record.title, keywords):
                    continue
                if record.portal_ref not in found and record.portal_ref not in known:
                    new_kept += 1
                found.setdefault(record.portal_ref, record)
            if new_kept:
                idle_pages = 0
                continue
            idle_pages += 1
            if idle_pages >= 2 or any(r.portal_ref in known for r in records):
                return False
        return False
