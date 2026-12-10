"""NIC GePNIC portals (CPPP eProcure, Jharkhand e-tender).

Since December 2026 both portals are a single-page app over a JSON service under `/nggepnic_home_service`. Every list
and search page has a captcha; we never touch those. We read only what the portals publish without one:

- the home page's latest tenders,
- one organisation's active tenders: the page department websites link to (`FrontEndLatestActiveTendersOrgwise`),
- one tender's details.

The organisation list itself is behind the captcha, so the organisations to read come from a bundled starting list
(`nic_orgs.json`), the watch list, the organisations of tenders already stored (`WatchSpec.nic_known_orgs`) and the
organisations of the home page's latest tenders.
"""

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

from sources.base import CaptchaError, FetchResult, PortalDownError, SourceError, TenderRecord, WatchSpec
from sources.http import send_with_retry
from sources.matching import matches_any
from sources.parsing import parse_inr, parse_nic_datetime

NIC_PORTALS = {
    "cppp": "https://eprocure.gov.in",
    "jharkhand": "https://jharkhandtenders.gov.in",
}
SERVICE = "/nggepnic_home_service"
# Jharkhand refuses the portal's own direct tender link ("Unauthorized access to tender details"), so its tenders link
# to their organisation's public list, one click away from the tender.
DIRECT_TENDER_LINKS = {"cppp": True, "jharkhand": False}
PAGE_SIZE = 50
MAX_PAGES_PER_ORG = 20  # 1,000 tenders: a guard against a feed that never ends
SEED_ORGS = json.loads((Path(__file__).with_name("nic_orgs.json")).read_text(encoding="utf-8"))

# NIC takes a portal down by redirecting every page to /Announcement.html. Its title changes ("Portal Maintenance"
# until 3 Dec 2026, "Important Notice" since), so the address is the reliable sign; the title is a second one. Never
# the body: working pages can announce upcoming maintenance in their news ticker.
_MAINTENANCE_TITLE_RE = re.compile(r"<title>[^<]*\bmaintenance\b[^<]*</title>", re.I)
_NOTICE_PATH_RE = re.compile(r"/announcement\.html?$", re.I)
_BLANKS = {"", "na", "n/a", "nil", "null", "none", "-"}


@dataclass
class ListRow:
    """A tender as an organisation's list shows it."""

    published_at: datetime | None
    closing_at: datetime | None
    opening_at: datetime | None
    title: str
    reference_no: str | None
    tender_id: str | None
    organisation_chain: str | None
    work_item_id: str | None


@dataclass
class HomeRow:
    """A tender in the home page's latest list. Its tender ID is only in its details."""

    title: str
    reference_no: str | None
    closing_at: datetime | None
    opening_at: datetime | None
    work_item_id: str


def is_maintenance_page(html: str, url: str = "") -> bool:
    """`url` is where the response ended up, after redirects."""
    return bool(_NOTICE_PATH_RE.search(urlsplit(url).path)) or bool(_MAINTENANCE_TITLE_RE.search(html))


def _clean(value) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return None if text.lower() in _BLANKS else text


def _int(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _yes_no(value) -> bool | None:
    text = (_clean(value) or "").lower()
    return True if text == "yes" else False if text == "no" else None


def top_org(chain: str | None) -> str | None:
    """'BCD EinC||BCD CE||BCD EE, KODERMA' -> 'BCD EinC': the name the portal's organisation pages use."""
    return _clean((chain or "").split("||")[0])


def parse_org_rows(data: dict) -> list[ListRow]:
    rows = []
    for item in data.get("frontEndLatestActiveTendersList") or []:
        title = _clean(item.get("tenderTitle"))
        if not title:
            continue
        rows.append(
            ListRow(
                published_at=parse_nic_datetime(item.get("publishDate")),
                closing_at=parse_nic_datetime(item.get("closingDate")),
                opening_at=parse_nic_datetime(item.get("openingDate")),
                title=title,
                reference_no=_clean(item.get("tenderRefNo")),
                tender_id=_clean(item.get("tenderId")),
                organisation_chain=_clean(item.get("orgDept")),
                work_item_id=_clean(item.get("workItemId")),
            )
        )
    return rows


def parse_home_latest(data: dict) -> list[HomeRow]:
    rows = []
    for item in (data.get("latestTenders") or {}).get("latestTendersList") or []:
        title, work_item_id = _clean(item.get("tenderTitle")), _clean(item.get("id"))
        if not title or not work_item_id:
            continue
        rows.append(
            HomeRow(
                title=title,
                reference_no=_clean(item.get("referenceNo")),
                closing_at=parse_nic_datetime(item.get("closingDate")),
                opening_at=parse_nic_datetime(item.get("BidOpeningDate")),
                work_item_id=work_item_id,
            )
        )
    return rows


def parse_detail(data: dict) -> dict:
    details = data.get("tenderDetails") or {}
    other = data.get("tenderOtherInfo") or {}
    basic = other.get("tenderBasicDetails") or {}
    work = other.get("tenderWorkItemDetails") or {}
    dates = other.get("tenderCriticalDates") or {}
    emd = other.get("emdfeeDetails") or {}
    fee = other.get("tenderFeeDetails") or {}
    authority = other.get("tenderInvitingAuthority") or {}

    documents: list[str] = []
    for key in ("nitDocuments", "workItemDocuments"):
        for doc in other.get(key) or []:
            name = _clean((doc or {}).get("documentName"))
            if name and name not in documents:
                documents.append(name)

    extra = {
        "tender_type": _clean(basic.get("tenderType")),
        "tender_category": _clean(basic.get("tenderCategory")),
        "pre_bid_meeting": _clean(work.get("preBidMeetingDate")) or _clean(dates.get("preBidMeetingDate")),
        "pre_bid_meeting_place": _clean(work.get("prebidMeetingPlace")),
        "bid_opening_place": _clean(work.get("bidOpeningPlace")),
        "inviting_officer_address": _clean(authority.get("invitingOfficerAddress")),
    }
    return {
        "tender_id": _clean(details.get("tenderId")),
        "reference_no": _clean(details.get("tenderRefNo")),
        "title": _clean(details.get("tenderTitle")) or _clean(work.get("tenderTitle")),
        "work_description": _clean(work.get("workDescription")),
        "organisation_chain": _clean(details.get("orgChain")),
        # A hidden value comes as "0" or with showTenderValue "false": not given, rather than zero rupees.
        "value_inr": (parse_inr(work.get("tenderValue")) or None) if str(work.get("showTenderValue")).lower() != "false" else None,
        "emd_inr": parse_inr(emd.get("emdAmount")),
        "emd_exempt": _yes_no(emd.get("emdExemptionAllowed")),
        "tender_fee_inr": parse_inr(fee.get("tenderFee")),
        "category": _clean(work.get("productCategory")),
        "contract_type": _clean(basic.get("formOfContract")) or _clean(details.get("formOfContract")),
        "covers": _int(basic.get("noOfCovers")),
        "bid_validity_days": _int(work.get("bidValidity")),
        "work_period_days": _int(work.get("periodOfWork")),
        "location": _clean(work.get("location")),
        "pincode": _clean(work.get("pincode")),
        "authority": _clean(authority.get("invitingOfficer")),
        "published_at": parse_nic_datetime(dates.get("publishDate") or basic.get("publishDate")),
        "closing_at": parse_nic_datetime(dates.get("bidSubEndDate")),
        "opening_at": parse_nic_datetime(dates.get("bidOpeningDate")),
        "expected_documents": documents,
        "extra": {k: v for k, v in extra.items() if v},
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
        self.client = client
        self.delay = delay
        self._requests = 0
        self._headers = {"Accept": "application/json, text/plain, */*", "Origin": self.base, "Referer": self.base + "/"}

    # --- talking to the portal ----------------------------------------------------------------

    async def _send(self, method: str, path: str, what: str, body: dict | None = None) -> httpx.Response:
        if self._requests and self.delay:
            await asyncio.sleep(self.delay)
        self._requests += 1
        url = self.base + SERVICE + path
        resp = await send_with_retry(
            lambda: self.client.request(method, url, json=body, headers=self._headers),
            f"{self.portal}: {what}",
            backoff=self.delay * 2,
            accept=frozenset({400, 401}),
        )
        if is_maintenance_page(resp.text, str(resp.url)):
            raise PortalDownError(f"{self.portal}: the portal is down for maintenance; the next crawl will try again")
        return resp

    async def _start_session(self) -> None:
        """What the portal's own page does first. Without it the home page's lists answer with an error."""
        resp = await self._send("GET", "/home/getToken", "start")
        if resp.text.strip() != "Server is up":
            raise PortalDownError(f"{self.portal}: the portal says its server is not up; the next crawl will try again")
        await self._send("GET", "/home/get-home-page-content-by-portal-url", "start")

    async def _post(self, path: str, body: dict, what: str) -> dict | None:
        """The answer as a dict; None for an empty answer (the portal's reply to an organisation it doesn't know).
        A 401 means the session lapsed: it is started again once."""
        for attempt in (1, 2):
            resp = await self._send("POST", path, what, body)
            text = resp.text.strip()
            if not text:
                return None
            try:
                data = json.loads(text)
            except ValueError:
                raise SourceError(f"{self.portal}: {what} was not readable (unexpected answer)") from None
            if not isinstance(data, dict):
                raise SourceError(f"{self.portal}: {what} was not readable (unexpected answer)")
            error = str(data.get("error-details") or data.get("error") or "")
            if "captcha" in error.lower():
                raise CaptchaError(f"{self.portal}: the portal asked for a captcha for {what}")
            if resp.status_code == 401 or data.get("status-code") == 401:
                if attempt == 1:
                    await self._start_session()
                    continue
                raise SourceError(f"{self.portal}: the portal ended the session during {what}")
            if resp.status_code == 400 or (error and not any(k in data for k in ("tenderDetails", "frontEndLatestActiveTendersList", "latestTenders"))):
                raise SourceError(f"{self.portal}: {what} failed: {error or 'HTTP 400'}")
            return data
        return None  # unreachable

    async def _org_rows(self, org: str) -> list[ListRow] | None:
        """All active tenders of one organisation, page by page; None if the portal doesn't know the name."""
        rows: list[ListRow] = []
        count = None
        for page in range(MAX_PAGES_PER_ORG):
            body = {"limit": PAGE_SIZE, "offset": page * PAGE_SIZE, "isCountRequest": page == 0, "org": org}
            data = await self._post("/home/front-end-latest-active-tenders-orgwise", body, f"the tender list for {org}")
            if data is None:
                return None if page == 0 else rows
            if page == 0:
                count = _int(data.get("tendersCount"))
            batch = parse_org_rows(data)
            rows.extend(batch)
            if not batch or count is None or len(rows) >= count:
                break
        return rows

    async def _detail(self, work_item_id: str, label: str, warnings: list[str]) -> dict | None:
        """One tender's details. A failure skips that tender with a warning; a captcha or maintenance stops the run."""
        try:
            data = await self._post("/home/tender-details", {"workItemId": work_item_id}, f"tender {label}")
        except (CaptchaError, PortalDownError):
            raise
        except SourceError as exc:
            warnings.append(f"{self.portal}: could not read tender {label}: {exc}")
            return None
        detail = parse_detail(data or {})
        if not detail["tender_id"]:
            warnings.append(f"{self.portal}: the details of {label} had no tender ID")
            return None
        return detail

    # --- records ------------------------------------------------------------------------------

    def tender_url(self, work_item_id: str | None, chain: str | None) -> str:
        if DIRECT_TENDER_LINKS[self.portal] and work_item_id:
            return f"{self.base}/#/FrontEndTenderDetailsExternal?tnid={quote(work_item_id, safe='')}"
        org = top_org(chain)
        if org:
            return f"{self.base}/#/FrontEndLatestActiveTendersOrgwise?org={quote(org, safe='')}"
        return self.base + "/"

    def _record(self, detail: dict, row: ListRow | HomeRow | None, work_item_id: str) -> TenderRecord:
        values = {k: detail.get(k) for k in _DETAIL_TO_RECORD}
        if row is not None:
            for key in ("reference_no", "title", "organisation_chain", "published_at", "closing_at", "opening_at"):
                if values.get(key) is None:
                    values[key] = getattr(row, key, None)
        values["title"] = values.get("title") or detail["tender_id"]
        values["expected_documents"] = values.get("expected_documents") or []
        raw = {"work_description": detail.get("work_description"), "work_item_id": work_item_id, **detail.get("extra", {})}
        return TenderRecord(
            portal=self.portal,
            portal_ref=detail["tender_id"],
            portal_url=self.tender_url(work_item_id, values.get("organisation_chain")),
            raw=raw,
            **values,
        )

    # --- one crawl ----------------------------------------------------------------------------

    def _organisations(self, watch: WatchSpec, learned: list[str]) -> tuple[list[str], set[str]]:
        """Organisations to read, watched first, and the watched ones (lower-cased). A watched name typed in another
        case takes the spelling of a known organisation, since the portal matches names exactly."""
        known = [*SEED_ORGS.get(self.portal, []), *watch.nic_known_orgs.get(self.portal, []), *learned]
        spelling = {name.strip().lower(): name.strip() for name in known if name and name.strip()}
        ordered: dict[str, str] = {}
        watched: set[str] = set()
        for name in watch.nic_orgs.get(self.portal, []):
            key = name.strip().lower()
            if key:
                watched.add(key)
                ordered.setdefault(key, spelling.get(key, name.strip()))
        for key, name in spelling.items():
            ordered.setdefault(key, name)
        return list(ordered.values()), watched

    async def fetch(self, watch: WatchSpec, known: dict[str, datetime | None]) -> FetchResult:
        """Keywords set: every known organisation's list is read and only tenders whose title matches a keyword are
        opened (titles are on the lists, so non-matching tenders cost nothing extra). Watched organisations contribute
        all their tenders. Rechecked tenders are re-opened wherever they appear."""
        result = FetchResult()
        found: dict[str, TenderRecord] = {}
        opened: set[str] = set()
        recheck = set(watch.recheck.get(self.portal, []))
        keywords = watch.keywords
        await self._start_session()

        # 1. The home page's latest tenders. Each is opened: its details give its tender ID and its organisation,
        #    whose list is then read below even if no stored tender came from it yet.
        home = await self._post("/home/get-home-page-active-tenders", {}, "the home page's latest tenders")
        learned: list[str] = []
        home_rows = parse_home_latest(home or {})
        watched_names = {n.strip().lower() for n in watch.nic_orgs.get(self.portal, [])}
        for row in home_rows:
            detail = await self._detail(row.work_item_id, row.reference_no or row.title[:60], result.warnings)
            if not detail:
                continue
            opened.add(detail["tender_id"])
            org = top_org(detail["organisation_chain"])
            if org:
                learned.append(org)
            wanted = (
                not keywords
                or matches_any(row.title, keywords)
                or detail["tender_id"] in recheck
                or (org or "").lower() in watched_names
            )
            if wanted:
                found.setdefault(detail["tender_id"], self._record(detail, row, row.work_item_id))

        # 2. Organisations: all known ones when searching by keyword, otherwise only the watched ones.
        orgs, watched = self._organisations(watch, learned)
        to_walk = [o for o in orgs if keywords or o.lower() in watched]
        lists_failed = 0
        for org in to_walk:
            take_all = org.lower() in watched
            try:
                rows = await self._org_rows(org)
            except (CaptchaError, PortalDownError):
                raise
            except SourceError as exc:  # one organisation's list must not sink a long walk
                lists_failed += 1
                result.warnings.append(f"{self.portal}: could not read the tender list for {org}: {exc}")
                continue
            if rows is None:
                if take_all:
                    result.warnings.append(
                        f"{self.portal}: organisation '{org}' not found on the portal (the name must match the portal's exactly)"
                    )
                continue
            for row in rows:
                if not row.tender_id or not row.work_item_id or row.tender_id in opened:
                    continue
                wanted = take_all or row.tender_id in recheck or matches_any(row.title, keywords)
                if not wanted:
                    continue
                unchanged = row.tender_id in known and known[row.tender_id] == row.closing_at
                if unchanged and row.tender_id not in recheck:
                    continue
                opened.add(row.tender_id)
                detail = await self._detail(row.work_item_id, row.tender_id, result.warnings)
                if detail:
                    found.setdefault(detail["tender_id"], self._record(detail, row, row.work_item_id))

        if to_walk and lists_failed == len(to_walk):
            raise SourceError(f"{self.portal}: no organisation's tender list could be read ({lists_failed} failed)")
        result.records = list(found.values())
        return result
