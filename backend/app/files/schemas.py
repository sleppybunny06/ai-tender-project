import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

TenderFileKind = Literal["tender_document", "extra"]


class TenderFileOut(BaseModel):
    id: uuid.UUID
    stored_file_id: uuid.UUID
    filename: str
    kind: str
    size: int
    content_type: str
    uploaded_by_name: str | None
    created_at: datetime


class RejectedFile(BaseModel):
    filename: str
    status: int
    message: str


class UploadOut(BaseModel):
    attached: list[TenderFileOut]
    rejected: list[RejectedFile]
    skipped: list[str]


class ExpectedDocument(BaseModel):
    name: str
    received: bool
    file_id: uuid.UUID | None


class TenderFilesOut(BaseModel):
    files: list[TenderFileOut]
    expected: list[ExpectedDocument]
    unexpected: list[uuid.UUID]


class SignedUrlOut(BaseModel):
    url: str
    expires_in: int


class StorageUsageOut(BaseModel):
    used_bytes: int
    quota_bytes: int
    percent: float
    level: Literal["ok", "warn", "critical"]
