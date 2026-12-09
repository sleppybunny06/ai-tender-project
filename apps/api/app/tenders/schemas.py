import uuid
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from sources.base import TenderRecord

Portal = Literal["gem", "cppp", "jharkhand", "manual"]
CrawlSource = Literal["gem", "cppp", "jharkhand"]
TenderStatus = Literal["new", "shortlisted", "documents_received", "analysed", "dropped"]

IST = ZoneInfo("Asia/Kolkata")
MAX_AMOUNT = Decimal("999999999999.99")  # Numeric(14, 2)


def _assume_ist(value: datetime | None) -> datetime | None:
    """A time without an offset (e.g. a browser datetime-local value) is Indian time."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value


def _amount_in_range(value: Decimal | None) -> Decimal | None:
    """Portal typos like an extra digit would overflow the column; drop them rather than fail the crawl."""
    if value is not None and abs(value) > MAX_AMOUNT:
        return None
    return value


IstDatetime = Annotated[datetime | None, AfterValidator(_assume_ist)]
Amount = Annotated[Decimal | None, AfterValidator(_amount_in_range)]


class TenderContent(BaseModel):
    title: str = Field(min_length=1)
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
    value_inr: Amount = None
    emd_inr: Amount = None
    emd_exempt: bool | None = None
    tender_fee_inr: Amount = None
    published_at: IstDatetime = None
    closing_at: IstDatetime = None
    opening_at: IstDatetime = None
    bid_validity_days: int | None = None
    work_period_days: int | None = None
    portal_url: str | None = None
    expected_documents: list[str] = Field(default_factory=list)


class TenderIn(TenderContent):
    """A tender as produced by a source (pydantic mirror of sources.base.TenderRecord)."""

    portal: Portal
    portal_ref: str = Field(min_length=1, max_length=200)
    raw: dict = Field(default_factory=dict)

    @classmethod
    def from_record(cls, record: TenderRecord) -> "TenderIn":
        return cls(**asdict(record))


CONTENT_FIELDS = tuple(f for f in TenderContent.model_fields if f != "expected_documents")


class TenderOut(TenderIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    status: TenderStatus
    documents_changed: bool
    created_at: datetime
    updated_at: datetime
    ai: dict = Field(default_factory=dict)  # Claude's reading summary, assessment, relevance (app/ai)


class TenderFilters(BaseModel):
    portal: Portal | None = None
    status: TenderStatus | None = None
    q: str | None = None
    authority: str | None = None
    closing_from: IstDatetime = None
    closing_to: IstDatetime = None
    value_min: Amount = None
    value_max: Amount = None
    sort: Literal["closing", "relevance"] = "closing"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=200)


class TenderPage(BaseModel):
    items: list[TenderOut]
    total: int
    page: int
    page_size: int


class ManualTenderIn(BaseModel):
    title: str = Field(min_length=1)
    reference_no: str | None = None
    authority: str | None = None
    closing_at: IstDatetime = None
    value_inr: Amount = None
    emd_inr: Amount = None
    portal_url: str | None = None


class StatusChange(BaseModel):
    status: TenderStatus


class UpsertResult(BaseModel):
    created: int
    updated: int


class IngestIn(BaseModel):
    source: CrawlSource
    records: list[dict]  # validated one by one, so one bad record doesn't reject the batch
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


def validate_records(items: list, portal: str | None = None) -> tuple[list[TenderIn], list[str]]:
    """Validate source records individually; invalid ones are skipped with a warning."""
    valid: list[TenderIn] = []
    warnings: list[str] = []
    for item in items:
        data = asdict(item) if isinstance(item, TenderRecord) else item
        ref = data.get("portal_ref") if isinstance(data, dict) else None
        try:
            record = TenderIn.model_validate(data)
        except ValidationError as exc:
            fields = ", ".join(".".join(str(p) for p in e["loc"]) for e in exc.errors()[:3])
            warnings.append(f"skipped tender {ref or '?'}: invalid {fields}")
            continue
        if portal and record.portal != portal:
            warnings.append(f"skipped tender {record.portal_ref}: portal {record.portal} is not {portal}")
            continue
        valid.append(record)
    return valid, warnings
