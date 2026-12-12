import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.annexures.steps import STEPS


class StepOut(BaseModel):
    name: str
    label: str
    state: str
    started_at: str | None
    finished_at: str | None
    message: str | None


class AnnexureOut(BaseModel):
    id: uuid.UUID
    title: str
    source: str
    tender_id: uuid.UUID | None
    extracted_item_id: uuid.UUID | None
    tender_file_id: uuid.UUID | None
    stored_file_id: uuid.UUID | None
    parent_id: uuid.UUID | None
    page_from: int | None
    page_to: int | None
    steps: list[StepOut]
    items: list[dict]
    orphaned_edits: list[dict]
    checks: list[dict]
    reading_mode: str | None
    signatory: dict
    bid_document_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime | None


class RerunIn(BaseModel):
    from_step: Literal[STEPS]  # type: ignore[valid-type]
