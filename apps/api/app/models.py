import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

TENDER_STATUSES = ("new", "shortlisted", "documents_received", "analysed", "dropped")
PORTALS = ("gem", "cppp", "jharkhand", "manual")
Money = Numeric(14, 2)


class TimestampMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


def company_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("companies.id"), index=True)


class Company(TimestampMixin, Base):
    __tablename__ = "companies"
    name: Mapped[str] = mapped_column(String(200))


class User(TimestampMixin, Base):
    __tablename__ = "users"
    company_id: Mapped[uuid.UUID] = company_fk()
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="member", server_default="member")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # The tender the Chrome extension sends downloads to (plan 4). Expired means unset.
    active_tender_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tenders.id", name="fk_users_active_tender_id", ondelete="SET NULL")
    )
    active_tender_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Tender(TimestampMixin, Base):
    __tablename__ = "tenders"
    __table_args__ = (
        UniqueConstraint("company_id", "portal", "portal_ref", name="uq_tender_portal_ref"),
        Index("ix_tenders_closing_at", "closing_at"),
        Index("ix_tenders_status", "status"),
    )
    company_id: Mapped[uuid.UUID] = company_fk()
    portal: Mapped[str] = mapped_column(String(20))
    portal_ref: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(Text)
    reference_no: Mapped[str | None] = mapped_column(Text)
    authority: Mapped[str | None] = mapped_column(Text)
    organisation_chain: Mapped[str | None] = mapped_column(Text)
    ministry: Mapped[str | None] = mapped_column(Text)
    department: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(Text)
    pincode: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    contract_type: Mapped[str | None] = mapped_column(Text)
    covers: Mapped[int | None] = mapped_column(Integer)
    value_inr: Mapped[Decimal | None] = mapped_column(Money)
    emd_inr: Mapped[Decimal | None] = mapped_column(Money)
    emd_exempt: Mapped[bool | None] = mapped_column(Boolean)
    tender_fee_inr: Mapped[Decimal | None] = mapped_column(Money)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opening_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bid_validity_days: Mapped[int | None] = mapped_column(Integer)
    work_period_days: Mapped[int | None] = mapped_column(Integer)
    portal_url: Mapped[str | None] = mapped_column(Text)
    expected_documents: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    raw: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(30), default="new", server_default="new")
    documents_changed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Claude's results: {"reading": {...}, "assessment": {...}, "relevance": {...}} (app/ai)
    ai: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")


class WatchItem(TimestampMixin, Base):
    __tablename__ = "watch_items"
    __table_args__ = (
        UniqueConstraint("company_id", "kind", "portal", "value", name="uq_watch_item", postgresql_nulls_not_distinct=True),
    )
    company_id: Mapped[uuid.UUID] = company_fk()
    kind: Mapped[str] = mapped_column(String(20))
    portal: Mapped[str | None] = mapped_column(String(20))
    value: Mapped[str] = mapped_column(String(300))


class CrawlRun(TimestampMixin, Base):
    __tablename__ = "crawl_runs"
    company_id: Mapped[uuid.UUID] = company_fk()
    source: Mapped[str] = mapped_column(String(20))
    mode: Mapped[str] = mapped_column(String(10))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="running")
    found: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    warnings: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_run_after", "status", "run_after"),)
    kind: Mapped[str] = mapped_column(String(50))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(20), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class ActivityLog(TimestampMixin, Base):
    __tablename__ = "activity_log"
    company_id: Mapped[uuid.UUID] = company_fk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(100))
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[uuid.UUID | None] = mapped_column()
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")


# --- Documents (plan 3) ------------------------------------------------------------------------


class StoredFile(TimestampMixin, Base):
    """One blob in the file store, identified by its SHA-256. Never deleted (records must be kept)."""

    __tablename__ = "stored_files"
    __table_args__ = (UniqueConstraint("company_id", "sha256", name="uq_stored_file_sha"),)
    company_id: Mapped[uuid.UUID] = company_fk()
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(BigInteger)
    content_type: Mapped[str] = mapped_column(String(200))
    storage_key: Mapped[str] = mapped_column(Text)
    original_name: Mapped[str] = mapped_column(Text)


class TenderFile(TimestampMixin, Base):
    """A file attached to a tender. Removing it sets removed_at; the blob stays."""

    __tablename__ = "tender_files"
    __table_args__ = (Index("ix_tender_files_tender_id", "tender_id"),)
    company_id: Mapped[uuid.UUID] = company_fk()
    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    stored_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_files.id"))
    filename: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20), default="tender_document", server_default="tender_document")
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LibraryDocument(TimestampMixin, Base):
    """A reusable company document (GST certificate, turnover certificate, ...)."""

    __tablename__ = "library_documents"
    company_id: Mapped[uuid.UUID] = company_fk()
    doc_type: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(Text)
    stored_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_files.id"))
    filename: Mapped[str] = mapped_column(Text)
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)
    year: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Reading the document for company details (app/library/reading.py).
    read_status: Mapped[str | None] = mapped_column(String(20))  # queued | reading | done | unsupported | failed
    read_message: Mapped[str | None] = mapped_column(Text)
    facts: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")


class CompanyProfile(TimestampMixin, Base):
    """The details annexures are filled from. One per company."""

    __tablename__ = "company_profiles"
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), unique=True)
    legal_name: Mapped[str | None] = mapped_column(Text)
    registered_address: Mapped[str | None] = mapped_column(Text)
    pan: Mapped[str | None] = mapped_column(String(10))
    gstin: Mapped[str | None] = mapped_column(String(15))
    cin: Mapped[str | None] = mapped_column(String(50))
    udyam: Mapped[str | None] = mapped_column(String(50))
    year_of_incorporation: Mapped[int | None] = mapped_column(Integer)
    signatory_name: Mapped[str | None] = mapped_column(Text)
    signatory_designation: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(String(50))
    email: Mapped[str | None] = mapped_column(String(320))
    bank_account_name: Mapped[str | None] = mapped_column(Text)
    bank_account_number: Mapped[str | None] = mapped_column(String(50))
    bank_ifsc: Mapped[str | None] = mapped_column(String(11))
    bank_name_branch: Mapped[str | None] = mapped_column(Text)
    turnover: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default="[]")
    # Lists of company_schemas.Director and ExperienceEntry, as JSON.
    directors: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default="[]")
    experience: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default="[]")
    extras: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    # field -> {library_document_id, title, page, quote, at}: the document a field was filled from automatically.
    filled_from: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")


class BidDocument(TimestampMixin, Base):
    """A draft letter, declaration or form for a bid: from a template, from a tender's own form, or by Claude.
    `body` uses the markup of app/drafting/templates.py and is rendered to PDF or Word on download."""

    __tablename__ = "bid_documents"
    __table_args__ = (Index("ix_bid_documents_tender_id", "tender_id"),)
    company_id: Mapped[uuid.UUID] = company_fk()
    tender_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tenders.id"))
    template_key: Mapped[str | None] = mapped_column(String(60))
    source: Mapped[str] = mapped_column(String(20))  # template | tender_form | ai | annexure
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    missing: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    # Blanks Claude filled (app/drafting/ai_blanks.py): [{value, context, source, at}], for a person to review.
    ai_fills: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")  # draft | final
    extracted_item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("extracted_items.id"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Reading documents (plan 5) ----------------------------------------------------------------

ITEM_KINDS = ("field", "eligibility", "required_document", "annexure")
CHECKLIST_CHOICES = ("auto", "file", "not_applicable", "will_arrange")
# The Tender columns that values read from the documents may fill (only while they are empty).
FIELD_KEYS = ("value_inr", "emd_inr", "tender_fee_inr", "closing_at", "opening_at", "bid_validity_days", "work_period_days")


class DocumentText(TimestampMixin, Base):
    """Page text of one stored file. The text itself is gzip JSON in the file store (text_key)."""

    __tablename__ = "document_texts"
    __table_args__ = (UniqueConstraint("company_id", "stored_file_id", name="uq_document_text_file"),)
    company_id: Mapped[uuid.UUID] = company_fk()
    stored_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_files.id"))
    status: Mapped[str] = mapped_column(String(20))  # converting | ocr | done | unsupported | failed
    page_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    ocr_pages_total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    ocr_pages_done: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    text_key: Mapped[str | None] = mapped_column(Text)
    message: Mapped[str | None] = mapped_column(Text)


class TenderAnalysis(TimestampMixin, Base):
    """One run of reading a tender's documents."""

    __tablename__ = "tender_analyses"
    __table_args__ = (Index("ix_tender_analyses_tender_id", "tender_id"),)
    company_id: Mapped[uuid.UUID] = company_fk()
    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    status: Mapped[str] = mapped_column(String(20), default="queued", server_default="queued")  # queued | running | done | failed
    step: Mapped[str | None] = mapped_column(String(20))  # convert | ocr | extract
    message: Mapped[str | None] = mapped_column(Text)
    trigger: Mapped[str] = mapped_column(String(10))  # auto | manual
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExtractedItem(TimestampMixin, Base):
    """A value, eligibility criterion, required document or annexure read from a tender's documents
    (source "rule"), by Claude (source "ai") or added by a user (source "user"). Never deleted: removed or superseded."""

    __tablename__ = "extracted_items"
    __table_args__ = (Index("ix_extracted_items_tender_id", "tender_id"),)
    company_id: Mapped[uuid.UUID] = company_fk()
    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    analysis_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tender_analyses.id"))
    kind: Mapped[str] = mapped_column(String(20))  # ITEM_KINDS
    field_key: Mapped[str | None] = mapped_column(String(30))  # FIELD_KEYS, for kind "field"
    text: Mapped[str] = mapped_column(Text)
    # The text as the rules first read it (rule items only). A user's edit changes `text`, not this,
    # so reading again recognises the edited item and doesn't add the original back.
    origin_text: Mapped[str | None] = mapped_column(Text)
    value: Mapped[dict | None] = mapped_column(JSONB)
    doc_type: Mapped[str | None] = mapped_column(String(100))
    years_required: Mapped[int | None] = mapped_column(Integer)
    tender_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tender_files.id"))
    page: Mapped[int | None] = mapped_column(Integer)
    snippet: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(10))  # rule | user
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    user_edited: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checklist_choice: Mapped[str] = mapped_column(String(20), default="auto", server_default="auto")  # CHECKLIST_CHOICES
    chosen_library_document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("library_documents.id"))


class ProfileListSuggestion(TimestampMixin, Base):
    """A director or past work read from a Library document, offered for the company profile's lists.
    One row per company, kind and merge key: a work order and its completion certificate merge into one."""

    __tablename__ = "profile_list_suggestions"
    __table_args__ = (UniqueConstraint("company_id", "kind", "merge_key", name="uq_profile_list_suggestion"),)
    company_id: Mapped[uuid.UUID] = company_fk()
    kind: Mapped[str] = mapped_column(String(20))  # director | experience
    merge_key: Mapped[str] = mapped_column(String(300))
    data: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    sources: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")  # [{library_document_id, page, quote}]
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")  # pending | accepted | dismissed


class Annexure(TimestampMixin, Base):
    """One tender annexure (a form, declaration or format) on its way from a file to a filled document.
    `items` holds what was identified and matched; `steps` the state of read, identify, match, fill and
    ready; `checks` the checker's current problems (app/annexures)."""

    __tablename__ = "annexures"
    __table_args__ = (Index("ix_annexures_tender_id", "tender_id"),)
    company_id: Mapped[uuid.UUID] = company_fk()
    tender_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tenders.id"))
    source: Mapped[str] = mapped_column(String(20))  # upload | tender_reading
    extracted_item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("extracted_items.id"))
    stored_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_files.id"))
    tender_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tender_files.id"))
    page_from: Mapped[int | None] = mapped_column(Integer)
    page_to: Mapped[int | None] = mapped_column(Integer)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("annexures.id"))
    title: Mapped[str] = mapped_column(Text)
    items: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    orphaned_edits: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    steps: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    checks: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    reading_mode: Mapped[str | None] = mapped_column(String(10))  # ai | basic
    signatory: Mapped[dict] = mapped_column(JSONB, default=lambda: {"kind": "profile"}, server_default='{"kind": "profile"}')
    bid_document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bid_documents.id"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AiUsage(TimestampMixin, Base):
    """One Claude call (or a result reused instead of a call), for usage and cost reporting by company and operation.
    Holds counts only, never prompt or answer text."""

    __tablename__ = "ai_usage"
    __table_args__ = (Index("ix_ai_usage_company_created", "company_id", "created_at"),)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id"))
    tender_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tenders.id"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    operation: Mapped[str] = mapped_column(String(40))  # app/ai/client.py OPERATIONS
    model: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20))  # ok | cached | refused | cut_off | error | budget
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0), server_default="0")
