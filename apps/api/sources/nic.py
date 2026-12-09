"""NIC GePNIC portals (CPPP eProcure, Jharkhand e-tender, other state NIC portals).

Search pages have a captcha; we never touch them. We read only pages that need none:
the home page "latest tenders" table and Tenders by Organisation -> organisation list -> tender detail.
Links are Tapestry DirectLinks bound to the cookie session, so they are followed within one session.
"""

import asyncio
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup, Tag

from sources.base import CaptchaError, FetchResult, PortalDownError, SourceError, TenderRecord, WatchSpec
from sources.http import send_with_retry
from sources.matching import matches_any
from sources.parsing import parse_inr, parse_nic_datetime

NIC_PORTALS = {
    "cppp": "https://eprocure.gov.in/eprocure/app",
    "jharkhand": "https://jharkhandtenders.gov.in/nicgep/app",
}
ORG_PAGE_QUERY = "?page=FrontEndTendersByOrganisation&service=page"
MAX_HOME_ROWS = 10

# NIC takes a portal down by redirecting every page to /Announcement.html, titled "Portal Maintenance". Match the
# title, not the body: working home pages can announce upcoming maintenance in their news ticker.
_MAINTENANCE_TITLE_RE = re.compile(r"<title>[^<]*\bmaintenance\b[^<]*</title>", re.I)
_FILE_RE = re.compile(r"[\w\-. ()]+\.(pdf|xls|xlsx|zip|rar|doc|docx)", re.I)
_TITLE_CELL_RE = re.compile(r"\[([^\[\]]*)\]\s*\[([^\[\]]*)\]\s*$")
_ROW_CLASSES = ["even", "odd"]


@dataclass
class OrgRow:
    name: str
    count: int
    href: str


@dataclass
class ListRow:
    published_at: datetime | None
    closing_at: datetime | None
    opening_at: datetime | None
    title: str
    reference_no: str | None
    tender_id: str | None
    organisation_chain: str | None
    detail_href: str | None


def _text(node: Tag | None) -> str:
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def _has_captcha(html: str) -> bool:
    return "captchaText" in html


def is_maintenance_page(html: str) -> bool:
    return bool(_MAINTENANCE_TITLE_RE.search(html))


def parse_org_list(html: str) -> list[OrgRow]:
    orgs = []
    for row in _soup(html).find_all("tr", class_=_ROW_CLASSES):
        cells = row.find_all("td")
        link = row.find("a", href=True)
        if len(cells) < 3 or link is None:
            continue
        try:
            count = int(_text(cells[2]))
        except ValueError:
            continue
        orgs.append(OrgRow(name=_text(cells[1]), count=count, href=link["href"]))
    return orgs


def parse_org_tenders(html: str) -> list[ListRow]:
    rows = []
    for row in _soup(html).find_all("tr", class_=_ROW_CLASSES):
        cells = [_text(c) for c in row.find_all("td")]
        title_cell = next((c for c in cells if _TITLE_CELL_RE.search(c)), None)
        if title_cell is None or len(cells) < 4:
            continue
        match = _TITLE_CELL_RE.search(title_cell)
        title = title_cell[: match.start()].strip()
        if title.startswith("[") and title.endswith("]"):
            title = title[1:-1].strip()
        link = row.find("a", href=re.compile("FrontEndViewTender"))
        rows.append(
            ListRow(
                published_at=parse_nic_datetime(cells[1]),
                closing_at=parse_nic_datetime(cells[2]),
                opening_at=parse_nic_datetime(cells[3]),
                title=title,
                reference_no=match.group(1).strip() or None,
                tender_id=match.group(2).strip() or None,
                organisation_chain=cells[-1] or None,
                detail_href=link["href"] if link else None,
            )
        )
    return rows


def parse_home_latest(html: str) -> list[ListRow]:
    table = _soup(html).find("table", id="activeTenders")
    if table is None:
        return []
    rows = []
    for row in table.find_all("tr", class_=_ROW_CLASSES):
        cells = row.find_all("td")
        link = row.find("a", href=True)
        if len(cells) < 4 or link is None:
            continue
        title = re.sub(r"^\d+\.\s*", "", _text(cells[0]))
        rows.append(
            ListRow(
                published_at=None,
                closing_at=parse_nic_datetime(_text(cells[2])),
                opening_at=parse_nic_datetime(_text(cells[3])),
                title=title,
                reference_no=_text(cells[1]) or None,
                tender_id=None,
                organisation_chain=None,
                detail_href=link["href"],
            )
        )
    return rows


def _captions(soup: BeautifulSoup) -> list[tuple[str, str]]:
    pairs = []
    for cap in soup.find_all("td", class_="td_caption"):
        value = cap.find_next_sibling("td")
        pairs.append((_text(cap), _text(value)))
    return pairs


def _int(text: str | None) -> int | None:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def _yes_no(text: str | None) -> bool | None:
    value = (text or "").strip().lower()
    return True if value == "yes" else False if value == "no" else None


def parse_detail(html: str) -> dict:
    soup = _soup(html)
    fields: dict[str, str] = {}
    for label, value in _captions(soup):
        fields.setdefault(label, value)
    # The authority's "Name" row is the first "Name" caption after the Tender Inviting Authority heading.
    authority = None
    heading = soup.find(string=re.compile("Tender Inviting Authority"))
    if heading is not None:
        cap = heading.find_next("td", class_="td_caption", string=re.compile(r"^\s*Name\s*$"))
        authority = _text(cap.find_next_sibling("td")) if cap else None

    documents: list[str] = []
    for td in soup.find_all("td"):
        text = _text(td)
        if _FILE_RE.fullmatch(text) and text not in documents:
            documents.append(text)

    return {
        "tender_id": fields.get("Tender ID") or None,
        "reference_no": fields.get("Tender Reference Number") or None,
        "title": fields.get("Title") or fields.get("Work Description") or None,
        "work_description": fields.get("Work Description") or None,
        "organisation_chain": fields.get("Organisation Chain") or None,
        "value_inr": parse_inr(fields.get("Tender Value in ₹")),
        "emd_inr": parse_inr(fields.get("EMD Amount in ₹")),
        "emd_exempt": _yes_no(fields.get("EMD Exemption Allowed")),
        "tender_fee_inr": parse_inr(fields.get("Tender Fee in ₹")),
        "category": fields.get("Product Category") or None,
        "contract_type": fields.get("Form Of Contract") or None,
        "covers": _int(fields.get("No. of Covers")),
        "bid_validity_days": _int(fields.get("Bid Validity(Days)")),
        "work_period_days": _int(fields.get("Period Of Work(Days)")),
        "location": fields.get("Location") or None,
        "pincode": fields.get("Pincode") or None,
        "authority": authority or None,
        "published_at": parse_nic_datetime(fields.get("Published Date")),
        "closing_at": parse_nic_datetime(fields.get("Bid Submission End Date")),
        "opening_at": parse_nic_datetime(fields.get("Bid Opening Date")),
        "expected_documents": documents,
    }


_DETAIL_TO_RECORD = (
    "reference_no", "title", "organisation_chain", "value_inr", "emd_inr", "emd_exempt", "tender_fee_inr",
    "category", "contract_type", "covers", "bid_validity_days", "work_period_days", "location", "pincode",
    "authority", "published_at", "closing_at", "opening_at", "expected_documents",
)


class NicFetcher:
    def __init__(self, portal: str, client: httpx.AsyncClient, delay: float):
        if portal not in NIC_PORTALS:
            raise ValueError(f"unknown NIC portal {portal!r}")
        self.name = portal
        self.portal = portal
        self.base = NIC_PORTALS[portal]
        self.org_page_url = self.base + ORG_PAGE_QUERY
        self.client = client
        self.delay = delay
        self._requests = 0

    async def _get(self, url: str) -> str:
        if self._requests and self.delay:
            await asyncio.sleep(self.delay)
        self._requests += 1
        target = urljoin(self.base, url)
        resp = await send_with_retry(lambda: self.client.get(target), f"{self.portal}: request", backoff=self.delay * 2)
        if is_maintenance_page(resp.text):
            raise PortalDownError(f"{self.portal}: the portal is down for maintenance; the next crawl will try again")
        return resp.text

    def _captcha(self, what: str) -> CaptchaError:
        return CaptchaError(f"{self.portal}: the portal showed a captcha instead of {what}")

    async def _detail(self, href: str, label: str, warnings: list[str]) -> dict | None:
        """One tender's detail page. A failure here skips that tender with a warning; a captcha stops the run."""
        try:
            html = await self._get(href)
        except (CaptchaError, PortalDownError):
            raise
        except SourceError as exc:
            warnings.append(f"{self.portal}: could not read tender {label}: {exc}")
            return None
        detail = parse_detail(html)
        if not detail["tender_id"]:
            if _has_captcha(html):
                raise self._captcha("a tender detail page")
            warnings.append(f"{self.portal}: detail page for {label} had no tender ID")
            return None
        return detail

    def _record(self, detail: dict, row: ListRow | None) -> TenderRecord:
        values = {k: detail.get(k) for k in _DETAIL_TO_RECORD}
        if row is not None:
            for key in ("reference_no", "title", "organisation_chain", "published_at", "closing_at", "opening_at"):
                if values.get(key) is None:
                    values[key] = getattr(row, key)
        values["title"] = values.get("title") or detail["tender_id"]
        values["expected_documents"] = values.get("expected_documents") or []
        return TenderRecord(
            portal=self.portal,
            portal_ref=detail["tender_id"],
            portal_url=self.org_page_url,
            raw={"work_description": detail.get("work_description")},
            **values,
        )

    async def fetch(self, watch: WatchSpec, known: dict[str, datetime | None]) -> FetchResult:
        """Keywords set: every organisation's list is read and only tenders whose title matches a keyword are
        opened (titles are on the list pages, so non-matching tenders cost nothing extra). Watched organisations
        contribute all their tenders. Rechecked tenders are re-opened wherever they appear."""
        result = FetchResult()
        found: dict[str, TenderRecord] = {}
        opened: set[str] = set()
        recheck = set(watch.recheck.get(self.portal, []))
        keywords = watch.keywords

        # 1. Home page latest tenders. Their tender IDs are only on the detail page, so a row is opened when it
        #    matches a keyword (or always, when there are no keywords).
        home_html = await self._get(self.base)
        for row in parse_home_latest(home_html)[:MAX_HOME_ROWS]:
            if keywords and not matches_any(row.title, keywords):
                continue
            detail = await self._detail(row.detail_href, row.reference_no or row.title[:60], result.warnings)
            if detail:
                opened.add(detail["tender_id"])
                found.setdefault(detail["tender_id"], self._record(detail, row))

        # 2. Organisations: all of them when searching by keyword, otherwise only the watched ones.
        org_html = await self._get(self.org_page_url)
        orgs = parse_org_list(org_html)
        if not orgs:
            if _has_captcha(org_html):
                raise self._captcha("the organisation list")
            raise SourceError(f"{self.portal}: the organisation list could not be read (no organisations found)")
        by_name = {o.name.strip().lower(): o for o in orgs}
        watched: set[str] = set()
        for name in watch.nic_orgs.get(self.portal, []):
            org = by_name.get(name.strip().lower())
            if org is None:
                result.warnings.append(f"{self.portal}: organisation '{name}' not found on the portal")
            else:
                watched.add(org.name.strip().lower())
        to_walk = [o for o in orgs if keywords or o.name.strip().lower() in watched]

        lists_failed = 0
        for org in to_walk:
            take_all = org.name.strip().lower() in watched
            try:
                list_html = await self._get(org.href)
            except CaptchaError:
                raise
            except SourceError as exc:  # one organisation's page must not sink a long walk
                lists_failed += 1
                result.warnings.append(f"{self.portal}: could not read the tender list for {org.name}: {exc}")
                continue
            rows = parse_org_tenders(list_html)
            if not rows and org.count and _has_captcha(list_html):
                raise self._captcha(f"the tender list for {org.name}")
            if len(rows) < org.count:
                result.warnings.append(
                    f"{self.portal}: {org.name} lists {org.count} tenders but only {len(rows)} could be read"
                )
            for row in rows:
                if not row.tender_id or not row.detail_href or row.tender_id in opened:
                    continue
                wanted = take_all or row.tender_id in recheck or matches_any(row.title, keywords)
                if not wanted:
                    continue
                unchanged = row.tender_id in known and known[row.tender_id] == row.closing_at
                if unchanged and row.tender_id not in recheck:
                    continue
                opened.add(row.tender_id)
                detail = await self._detail(row.detail_href, row.tender_id, result.warnings)
                if detail:
                    found.setdefault(detail["tender_id"], self._record(detail, row))

        if to_walk and lists_failed == len(to_walk):
            raise SourceError(f"{self.portal}: no organisation's tender list could be read ({lists_failed} failed)")
        result.records = list(found.values())
        return result
