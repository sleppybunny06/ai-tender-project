import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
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
