import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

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


ItemState = Literal["matched", "needs_input", "not_applicable"]


class ItemPatchIn(BaseModel):
    """A person's change to one item. Values typed here win over anything matched."""

    value: str | None = Field(default=None, max_length=2000)
    state: ItemState | None = None
    rows: list[list[str]] | None = Field(default=None, max_length=200)
    library_document_id: uuid.UUID | None = None
    selected_experience_ids: list[str] | None = Field(default=None, max_length=200)


class SignatoryIn(BaseModel):
    kind: Literal["profile", "director"]
    index: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _director_needs_index(self):
        if self.kind == "director" and self.index is None:
            raise ValueError("choose which director signs")
        return self


class AnnexurePatchIn(BaseModel):
    signatory: SignatoryIn | None = None
    page_from: int | None = Field(default=None, ge=1)
    page_to: int | None = Field(default=None, ge=1)
