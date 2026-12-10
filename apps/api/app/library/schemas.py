import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

DOC_TYPE_MAX = 100


def clean_doc_type(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("document type is required")
    if len(value) > DOC_TYPE_MAX:
        raise ValueError(f"document type must be at most {DOC_TYPE_MAX} characters")
    return value


class LibraryDocumentOut(BaseModel):
    id: uuid.UUID
    doc_type: str
    title: str
    filename: str
    stored_file_id: uuid.UUID
    size: int
    valid_from: date | None
    valid_until: date | None
    year: str | None
    notes: str | None
    expired: bool
    expires_soon: bool
    created_at: datetime
    read_status: str | None = None
    read_message: str | None = None
    facts: list[dict] = []


class LibraryPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_type: str | None = None
    title: str | None = None
    valid_from: date | None = None
    valid_until: date | None = None
    year: str | None = Field(default=None, max_length=20)
    notes: str | None = None

    @field_validator("doc_type")
    @classmethod
    def _doc_type(cls, v: str | None) -> str:
        if v is None:
            raise ValueError("document type cannot be empty")
        return clean_doc_type(v)

    @field_validator("title")
    @classmethod
    def _title(cls, v: str | None) -> str:
        if v is None or not v.strip():
            raise ValueError("title cannot be empty")
        return v.strip()
