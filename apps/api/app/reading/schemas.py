import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.reading.pipeline import field_value_from_json, field_value_json

ItemKind = Literal["field", "eligibility", "required_document", "annexure"]
FieldKey = Literal["value_inr", "emd_inr", "tender_fee_inr", "closing_at", "opening_at", "bid_validity_days", "work_period_days"]
ItemText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
DocType = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Years = Annotated[int, Field(ge=1, le=20)]
Page = Annotated[int, Field(ge=1, le=100_000)]
VALUE_HELP = 'a value like {"inr": "195100"}, {"at": "2026-12-05T15:00"} or {"days": 90}'


def normalised_field_value(key: str, value: dict | None) -> dict:
    """The value in its stored form, or ValueError when it doesn't fit the field's type."""
    if isinstance(value, dict) and "inr" in value and isinstance(value["inr"], str):
        value = {"inr": value["inr"].replace(",", "").replace("₹", "").strip()}
    parsed = field_value_from_json(key, value)
    if parsed is None:
        raise ValueError(f"{key} needs {VALUE_HELP}")
    if key.endswith("_inr") and not 0 <= parsed <= 999_999_999_999:
        raise ValueError("amount is out of range")
    if key.endswith("_days") and not 0 <= parsed <= 3650:
        raise ValueError("days must be between 0 and 3650")
    return field_value_json(key, parsed)


class AnalysisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    status: str
    step: str | None
    message: str | None
    trigger: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class FileReadingOut(BaseModel):
    tender_file_id: uuid.UUID
    filename: str
    status: str | None  # None until the file has been converted
    page_count: int
    ocr_pages_done: int
    ocr_pages_total: int
    message: str | None


class ItemFileOut(BaseModel):
    tender_file_id: uuid.UUID
    filename: str


class ItemOut(BaseModel):
    id: uuid.UUID
    kind: str
    field_key: str | None
    text: str
    value: dict | None
    doc_type: str | None
    years_required: int | None
    file: ItemFileOut | None
    page: int | None
    snippet: str | None
    source: str
    needs_review: bool
    user_edited: bool
    checklist_choice: str
    differs_from_portal: bool


class ReadingOut(BaseModel):
    analysis: AnalysisOut | None
    files: list[FileReadingOut]
    items: list[ItemOut]


class ItemIn(BaseModel):
    kind: ItemKind
    text: ItemText
    field_key: FieldKey | None = None
    value: dict | None = None
    doc_type: DocType | None = None
    years_required: Years | None = None
    page: Page | None = None
    tender_file_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _by_kind(self) -> "ItemIn":
        if self.kind == "field":
            if self.field_key is None:
                raise ValueError("a value needs field_key")
            self.value = normalised_field_value(self.field_key, self.value)
        else:
            self.field_key, self.value = None, None
        if self.kind == "required_document" and self.doc_type is None:
            self.doc_type = "Other"
        return self


class ItemPatch(BaseModel):
    text: ItemText | None = None
    doc_type: DocType | None = None
    years_required: Years | None = None
    page: Page | None = None
    value: dict | None = None


ChecklistChoice = Literal["auto", "file", "not_applicable", "will_arrange"]


class ChecklistDocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    doc_type: str
    valid_until: date | None
    stored_file_id: uuid.UUID


class ChecklistDraftOut(BaseModel):
    id: uuid.UUID
    title: str
    status: str


class ChecklistEntryOut(BaseModel):
    item: ItemOut
    status: Literal["present", "missing", "not_applicable", "will_arrange"]
    document: ChecklistDocumentOut | None
    match: Literal["type", "title", "user"] | None
    warnings: list[dict]
    # A bid document drafted for this requirement (a turnover statement for "Bidder turnover", ...).
    draft: ChecklistDraftOut | None = None


class ChecklistCounts(BaseModel):
    present: int
    missing: int
    not_applicable: int
    will_arrange: int


class ChecklistOut(BaseModel):
    entries: list[ChecklistEntryOut]
    counts: ChecklistCounts


class ChecklistChoiceIn(BaseModel):
    choice: ChecklistChoice
    library_document_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _file_needs_document(self) -> "ChecklistChoiceIn":
        if self.choice == "file" and self.library_document_id is None:
            raise ValueError("choose a library document")
        if self.choice != "file":
            self.library_document_id = None
        return self
