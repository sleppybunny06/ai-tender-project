import uuid
from datetime import datetime

from pydantic import BaseModel


class ActiveTenderIn(BaseModel):
    tender_id: uuid.UUID


class ActiveTenderOut(BaseModel):
    tender_id: uuid.UUID
    title: str
    portal: str
    portal_ref: str
    reference_no: str | None
    portal_url: str | None
    expected_documents: list[str]
    expires_at: datetime
