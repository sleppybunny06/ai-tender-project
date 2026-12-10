"""Shared types for tender sources. No imports from `app`, so the local runner can ship alone."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Protocol


@dataclass
class TenderRecord:
    portal: str
    portal_ref: str
    title: str
    reference_no: str | None = None
    authority: str | None = None
    organisation_chain: str | None = None
    ministry: str | None = None
    department: str | None = None
    location: str | None = None
    pincode: str | None = None
    category: str | None = None
    contract_type: str | None = None
    covers: int | None = None
    value_inr: Decimal | None = None
    emd_inr: Decimal | None = None
    emd_exempt: bool | None = None
    tender_fee_inr: Decimal | None = None
    published_at: datetime | None = None
    closing_at: datetime | None = None
    opening_at: datetime | None = None
    bid_validity_days: int | None = None
    work_period_days: int | None = None
    portal_url: str | None = None
    expected_documents: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)


@dataclass
class WatchSpec:
    keywords: list[str] = field(default_factory=list)
    gem_categories: list[str] = field(default_factory=list)
    nic_orgs: dict[str, list[str]] = field(default_factory=dict)
    # portal -> top-level organisations of NIC tenders already stored. The portals' organisation list is behind a
    # captcha, so these (with a bundled list) are the organisations a keyword search reads.
    nic_known_orgs: dict[str, list[str]] = field(default_factory=dict)
    # portal -> refs of open tenders the team is working on; fetchers re-read these every run
    # so corrigenda and date extensions are seen even when nothing else changed.
    recheck: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class FetchResult:
    records: list[TenderRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class SourceError(Exception):
    """The portal could not be read (network, HTTP error, unexpected response)."""


class CaptchaError(SourceError):
    """The portal answered with a captcha page where data was expected."""


class PortalDownError(SourceError):
    """The portal shows its maintenance notice instead of any page: nothing to read until it is back."""


class TenderSource(Protocol):
    name: str

    async def fetch(self, watch: WatchSpec, known: dict[str, datetime | None]) -> FetchResult: ...
