import uuid
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from sources.base import TenderRecord

Portal = Literal["gem", "cppp", "jharkhand", "manual"]
CrawlSource = Literal["gem", "cppp", "jharkhand"]
TenderStatus = Literal["new", "shortlisted", "documents_received", "analysed", "dropped"]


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


class TenderFilters(BaseModel):
    portal: Portal | None = None
    status: TenderStatus | None = None
    q: str | None = None
    authority: str | None = None
    closing_from: datetime | None = None
    closing_to: datetime | None = None
    value_min: Decimal | None = None
    value_max: Decimal | None = None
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
    closing_at: datetime | None = None
    value_inr: Decimal | None = None
    emd_inr: Decimal | None = None
    portal_url: str | None = None


class StatusChange(BaseModel):
    status: TenderStatus


class UpsertResult(BaseModel):
    created: int
    updated: int


class IngestIn(BaseModel):
    source: CrawlSource
    records: list[TenderIn]
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
