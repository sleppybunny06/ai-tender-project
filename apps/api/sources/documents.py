"""Fetch the GeM document of each shortlisted tender and attach it on the hosted backend.

GeM refuses connections from outside India, so the hosted backend can't download its documents; this runs
on the office PC with the crawl. The backend says which tenders want one (/ingest/wanted-documents).
"""

import asyncio
import re

import httpx

from sources.base import SourceError
from sources.http import send_with_retry

USER_AGENT = "Mozilla/5.0 (compatible; TenderApp/0.1)"
MAX_BYTES = 25 * 1024 * 1024  # the backend's upload limit


def filename_for(portal_ref: str) -> str:
    return "GeM-" + re.sub(r"[^A-Za-z0-9._-]+", "-", portal_ref).strip("-") + ".pdf"


async def _download(portal: httpx.AsyncClient, url: str, delay: float) -> bytes:
    # GeM's firewall drops many connections (sources/http.py), so the download is retried like a crawl request.
    resp = await send_with_retry(lambda: portal.get(url), "download", backoff=delay * 2)
    data = resp.content
    if not data.startswith(b"%PDF"):
        raise ValueError("the portal sent a page, not a PDF")
    if len(data) > MAX_BYTES:
        raise ValueError("larger than 25 MB")
    return data


async def run(api_url: str, token: str, delay: float = 3.0) -> tuple[int, int]:
    """(attached, failed). One tender's failure doesn't stop the others; it is tried again next time."""
    attached = failed = 0
    async with (
        httpx.AsyncClient(base_url=api_url.rstrip("/"), headers={"X-Runner-Token": token}, timeout=120) as api,
        httpx.AsyncClient(timeout=60, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as portal,
    ):
        resp = await api.get("/ingest/wanted-documents")
        resp.raise_for_status()
        for index, want in enumerate(resp.json()):
            if index and delay:
                await asyncio.sleep(delay)
            name = filename_for(want["portal_ref"])
            try:
                data = await _download(portal, want["url"], delay)
                sent = await api.post(
                    f"/ingest/tenders/{want['tender_id']}/documents", files=[("files", (name, data, "application/pdf"))]
                )
                sent.raise_for_status()
                body = sent.json()
                if not body.get("attached"):
                    reasons = "; ".join(r.get("message", "") for r in body.get("rejected", [])) or "not attached"
                    raise ValueError(f"the backend refused it: {reasons}")
            except (httpx.HTTPError, SourceError, ValueError) as exc:
                failed += 1
                print(f"documents: {want['portal_ref']}: FAILED: {exc or type(exc).__name__}", flush=True)
                continue
            attached += 1
            print(f"documents: {want['portal_ref']}: attached {name} ({len(data) // 1024} KB)", flush=True)
    if attached or failed:
        print(f"documents: {attached} attached, {failed} failed", flush=True)
    return attached, failed
