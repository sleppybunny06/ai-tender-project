"""Portal reachability diagnostics: can this host reach the tender portals?"""

import json
import re
import secrets
import time
from typing import Annotated

import httpx
from fastapi import APIRouter, Header, HTTPException, status
from pydantic import BaseModel

from app.config import get_settings

router = APIRouter(prefix="/diag", tags=["diag"])

GEM_PAGE = "https://bidplus.gem.gov.in/all-bids"
GEM_DATA = "https://bidplus.gem.gov.in/all-bids-data"
NIC_ORG_PAGES = {
    "cppp": "https://eprocure.gov.in/eprocure/app?page=FrontEndTendersByOrganisation&service=page",
    "jharkhand": "https://jharkhandtenders.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page",
}
GEM_CSRF_RE = re.compile(r"'csrf_bd_gem_nk':\s*'([0-9a-f]+)'")


class PortalCheck(BaseModel):
    portal: str
    url: str
    ok: bool
    status: int | None = None
    bytes: int = 0
    elapsed_ms: int = 0
    marker_found: bool = False
    error: str | None = None


def _require_diag_token(token: str | None) -> None:
    expected = get_settings().diag_token
    if not expected or not token or not secrets.compare_digest(token, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid diag token")


async def _get(client: httpx.AsyncClient, portal: str, url: str, marker: str) -> tuple[PortalCheck, str]:
    started = time.monotonic()
    try:
        resp = await client.get(url)
    except httpx.HTTPError as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        return PortalCheck(portal=portal, url=url, ok=False, elapsed_ms=elapsed, error=f"{type(exc).__name__}: {exc}"), ""
    elapsed = int((time.monotonic() - started) * 1000)
    body = resp.text
    found = marker in body
    return (
        PortalCheck(
            portal=portal,
            url=url,
            ok=resp.status_code == 200 and found,
            status=resp.status_code,
            bytes=len(resp.content),
            elapsed_ms=elapsed,
            marker_found=found,
            error=None if resp.status_code == 200 else f"HTTP {resp.status_code}",
        ),
        body,
    )


async def _gem_data(client: httpx.AsyncClient, page_html: str) -> PortalCheck:
    match = GEM_CSRF_RE.search(page_html)
    if not match:
        return PortalCheck(portal="gem_data", url=GEM_DATA, ok=False, error="CSRF token not found on bid list page")
    payload = {
        "page": 1,
        "param": {"searchBid": "", "searchType": "fullText"},
        "filter": {
            "bidStatusType": "ongoing_bids",
            "byType": "all",
            "highBidValue": "",
            "byEndDate": {"from": "", "to": ""},
            "sort": "Bid-Start-Date-Latest",
        },
    }
    started = time.monotonic()
    try:
        resp = await client.post(
            GEM_DATA,
            data={"payload": json.dumps(payload), "csrf_bd_gem_nk": match.group(1)},
            headers={"Referer": GEM_PAGE, "X-Requested-With": "XMLHttpRequest"},
        )
    except httpx.HTTPError as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        return PortalCheck(portal="gem_data", url=GEM_DATA, ok=False, elapsed_ms=elapsed, error=f"{type(exc).__name__}: {exc}")
    elapsed = int((time.monotonic() - started) * 1000)
    found = False
    try:
        found = "numFound" in resp.json()["response"]["response"]
    except (ValueError, KeyError, TypeError):
        pass
    return PortalCheck(
        portal="gem_data",
        url=GEM_DATA,
        ok=resp.status_code == 200 and found,
        status=resp.status_code,
        bytes=len(resp.content),
        elapsed_ms=elapsed,
        marker_found=found,
        error=None if found else "no bid data in response",
    )


@router.get("/portals", response_model=list[PortalCheck])
async def portals(x_diag_token: Annotated[str | None, Header()] = None) -> list[PortalCheck]:
    _require_diag_token(x_diag_token)
    settings = get_settings()
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": settings.crawl_user_agent}, follow_redirects=True) as client:
        gem, gem_html = await _get(client, "gem", GEM_PAGE, "all-bids-data")
        results = [gem]
        if gem.ok:
            results.append(await _gem_data(client, gem_html))
        else:
            results.append(PortalCheck(portal="gem_data", url=GEM_DATA, ok=False, error="skipped: bid list page unreachable"))
        for portal, url in NIC_ORG_PAGES.items():
            check, _ = await _get(client, portal, url, "FrontEndTendersByOrganisation")
            results.append(check)
    return results
