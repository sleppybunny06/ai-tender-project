import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, EmailStr, Field, StringConstraints, field_validator

from app.tenders.schemas import IST

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
FY_RE = re.compile(r"^(\d{4})-(\d{2})$")
MAX_TURNOVER_YEARS = 10
MAX_EXTRAS = 50
MAX_EXTRA_KEY = 100


def _blank_to_none(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _id_format(pattern: re.Pattern[str], label: str):
    def check(value):
        value = _blank_to_none(value)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError(f"{label} must be text")
        value = value.upper()
        if not pattern.fullmatch(value):
            raise ValueError(f"{label} format is not valid")
        return value

    return BeforeValidator(check)


def _optional_text(max_length: int):
    # The length limit sits on the str branch only: on the outer `str | None` pydantic would
    # apply it to the None that a blank value becomes, and fail with a TypeError (a 500).
    return Annotated[Annotated[str, StringConstraints(max_length=max_length)] | None, BeforeValidator(_blank_to_none)]


Text = _optional_text(1000)
Short = _optional_text(50)
Address = _optional_text(2000)


_AMOUNT_NOISE = re.compile(r"^(?:₹|rs\.?|inr)\s*|/-$|[,\s ]", re.IGNORECASE)


def _plain_amount(value):
    """Accept amounts as people in India write them: "1,25,00,000", "₹ 5,00,000.50", "Rs. 12,50,000/-"."""
    if isinstance(value, str):
        previous = None
        while previous != value:  # prefix, suffix and separators can all be present
            previous, value = value, _AMOUNT_NOISE.sub("", value.strip())
    return value


class TurnoverYear(BaseModel):
    year: str
    amount_inr: Annotated[Decimal, BeforeValidator(_plain_amount), Field(ge=0, max_digits=16, decimal_places=2)]

    @field_validator("year")
    @classmethod
    def _financial_year(cls, v: str) -> str:
        v = v.strip()
        m = FY_RE.fullmatch(v)
        if not m or (int(m.group(1)) + 1) % 100 != int(m.group(2)):
            raise ValueError("year must be a financial year like 2024-25")
        return v


MAX_DIRECTORS = 30
MAX_EXPERIENCE = 200
Amount = Annotated[
    Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2)] | None,
    BeforeValidator(lambda v: _plain_amount(_blank_to_none(v))),
]
Required = Annotated[str, BeforeValidator(lambda v: v.strip() if isinstance(v, str) else v), StringConstraints(min_length=1, max_length=1000)]


class Director(BaseModel):
    name: Annotated[str, BeforeValidator(lambda v: v.strip() if isinstance(v, str) else v), StringConstraints(min_length=1, max_length=300)]
    designation: Text = None
    din: Short = None
    pan: Annotated[str | None, _id_format(PAN_RE, "PAN")] = None
    address: Address = None
    share_percent: Short = None
    # Their signature image in the Library (doc type "Signature"), printed when they sign a document.
    signature_document_id: uuid.UUID | None = None


class ExperienceSource(BaseModel):
    library_document_id: uuid.UUID
    page: int | None = None


class ExperienceEntry(BaseModel):
    """One past work: from a work order, a completion or experience certificate, or typed in."""

    id: Annotated[str, StringConstraints(max_length=40)] = Field(default_factory=lambda: uuid.uuid4().hex)
    client: Required
    work: Annotated[str, BeforeValidator(lambda v: v.strip() if isinstance(v, str) else v), StringConstraints(min_length=1, max_length=4000)]
    order_no: Text = None
    order_date: date | None = None
    completion_date: date | None = None
    order_value_inr: Amount = None
    completed_value_inr: Amount = None
    status: Literal["completed", "ongoing"] | None = None
    sources: Annotated[list[ExperienceSource], Field(max_length=20)] = []

    @field_validator("order_date", "completion_date", "status", mode="before")
    @classmethod
    def _blank_none(cls, v):
        return _blank_to_none(v)


class CompanyProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    legal_name: Text = None
    registered_address: Address = None
    pan: Annotated[str | None, _id_format(PAN_RE, "PAN")] = None
    gstin: Annotated[str | None, _id_format(GSTIN_RE, "GSTIN")] = None
    cin: Short = None
    udyam: Short = None
    year_of_incorporation: int | None = None
    signatory_name: Text = None
    signatory_designation: Text = None
    phone: Short = None
    email: Annotated[EmailStr | None, BeforeValidator(_blank_to_none)] = None
    bank_account_name: Text = None
    bank_account_number: Short = None
    bank_ifsc: Annotated[str | None, _id_format(IFSC_RE, "IFSC")] = None
    bank_name_branch: Text = None
    turnover: Annotated[list[TurnoverYear], Field(max_length=MAX_TURNOVER_YEARS)] = []
    directors: Annotated[list[Director], Field(max_length=MAX_DIRECTORS)] = []
    experience: Annotated[list[ExperienceEntry], Field(max_length=MAX_EXPERIENCE)] = []
    extras: dict[str, Annotated[str, Field(max_length=2000)]] = {}

    @field_validator("year_of_incorporation")
    @classmethod
    def _year(cls, v: int | None) -> int | None:
        if v is not None and not 1800 <= v <= datetime.now(IST).year:
            raise ValueError("year of incorporation must be between 1800 and this year")
        return v

    @field_validator("turnover")
    @classmethod
    def _unique_years(cls, v: list[TurnoverYear]) -> list[TurnoverYear]:
        years = [t.year for t in v]
        if len(years) != len(set(years)):
            raise ValueError("each financial year can appear once")
        return v

    @field_validator("extras")
    @classmethod
    def _extras(cls, v: dict[str, str]) -> dict[str, str]:
        if len(v) > MAX_EXTRAS:
            raise ValueError(f"at most {MAX_EXTRAS} extra fields")
        cleaned: dict[str, str] = {}
        for key, value in v.items():
            key = key.strip()
            if not key or len(key) > MAX_EXTRA_KEY:
                raise ValueError(f"extra field names must be 1 to {MAX_EXTRA_KEY} characters")
            cleaned[key] = value
        return cleaned


class CompanyProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    legal_name: str | None
    registered_address: str | None
    pan: str | None
    gstin: str | None
    cin: str | None
    udyam: str | None
    year_of_incorporation: int | None
    signatory_name: str | None
    signatory_designation: str | None
    phone: str | None
    email: str | None
    bank_account_name: str | None
    bank_account_number: str | None
    bank_ifsc: str | None
    bank_name_branch: str | None
    turnover: list[TurnoverYear]
    directors: list[Director] = []
    experience: list[ExperienceEntry] = []
    extras: dict[str, str]
    filled_from: dict[str, dict] = {}
    updated_at: datetime | None
