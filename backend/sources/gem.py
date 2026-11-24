"""GeM public bid list (bidplus.gem.gov.in). No captcha; data via the page's own JSON endpoint."""

import asyncio
import json
import re
from datetime import datetime

import httpx

from sources.base import CaptchaError, FetchResult, SourceError, TenderRecord, WatchSpec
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

    def __init__(self, client: httpx.AsyncClient, delay: float, max_pages: int = 20):
        self.client = client
        self.delay = delay
        self.max_pages = max_pages
        self._requests = 0

    async def _pause(self) -> None:
        if self._requests and self.delay:
            await asyncio.sleep(self.delay)
        self._requests += 1

    async def _csrf_token(self) -> str:
        await self._pause()
        try:
            resp = await self.client.get(GEM_PAGE)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise SourceError(f"GeM bid list page failed: {exc}") from exc
        match = CSRF_RE.search(resp.text)
        if not match:
            raise SourceError("GeM CSRF token not found on the bid list page")
        return match.group(1)

    async def _page(self, token: str, keyword: str, page: int) -> list[TenderRecord]:
        await self._pause()
        try:
            resp = await self.client.post(
                GEM_DATA,
                data={"payload": _payload(keyword, page), "csrf_bd_gem_nk": token},
                headers={"Referer": GEM_PAGE, "X-Requested-With": "XMLHttpRequest"},
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise SourceError(f"GeM bid data request failed: {exc}") from exc
        try:
            data = resp.json()
        except ValueError:
            if "captcha" in resp.text.lower():
                raise CaptchaError("GeM showed a captcha instead of bid data") from None
            raise SourceError("GeM bid data was not JSON") from None
        if data.get("code") != 200:
            raise SourceError(f"GeM bid data returned code {data.get('code')}")
        return parse_gem_response(data)

    async def fetch(self, watch: WatchSpec, known: dict[str, datetime | None]) -> FetchResult:
        if not watch.keywords:
            return FetchResult(warnings=["no GeM keywords in watch list"])
        categories = [c.lower() for c in watch.gem_categories]
        token = await self._csrf_token()
        found: dict[str, TenderRecord] = {}
        for keyword in watch.keywords:
            for page in range(1, self.max_pages + 1):
                records = await self._page(token, keyword, page)
                if not records:
                    break
                for record in records:
                    if categories and not any(c in record.title.lower() for c in categories):
                        continue
                    found.setdefault(record.portal_ref, record)
                if all(r.portal_ref in known for r in records):
                    break
        return FetchResult(records=list(found.values()))
