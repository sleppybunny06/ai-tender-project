"""Claude reads a company document for the details tender forms ask for. Every value cites its page and quotes the
text it came from; a value whose quote isn't on that page is dropped. The rules (app/library/facts.py) run first and
are the whole reading when AI is off or fails."""

from typing import Literal

from pydantic import BaseModel

from app.ai.client import structured
from app.ai.evidence import quote_found
from app.ai.reading import documents_content
from app.library.facts import PROFILE_KEYS, Fact
from app.reading.convert import PageText

MAX_CHARS = 60_000  # certificates are a few pages; a long balance sheet only needs its first pages

AiKey = Literal[
    "legal_name", "registered_address", "pan", "gstin", "cin", "udyam", "year_of_incorporation",
    "signatory_name", "signatory_designation", "phone", "email",
    "bank_account_name", "bank_account_number", "bank_ifsc", "bank_name_branch",
    "valid_from", "valid_until",
]
assert set(AiKey.__args__) == set(PROFILE_KEYS) | {"valid_from", "valid_until"}

DocType = Literal[
    "GST certificate", "PAN card", "Incorporation certificate", "MSME/Udyam certificate", "ISO certificate",
    "Audited balance sheet", "CA turnover certificate", "Experience certificate", "Work order", "Power of attorney",
    "EPF registration", "ESI registration", "Labour licence", "Cancelled cheque or bank letter",
    "Company profile", "Director details", "Other",
]

SYSTEM = """You read one document belonging to an Indian company (a registration certificate, licence, PAN, bank \
letter or cancelled cheque, CA certificate, balance sheet, work order, ...). The company will reuse the details in \
government tender forms, so accuracy matters more than completeness.

The document is given as <page n=".."> blocks. Pages read by OCR can have broken lines and misread characters.

Return only details about the company that owns the document (not the issuing authority, the auditor or a client):
- legal_name, registered_address (one line, comma separated), pan, gstin, cin, udyam (UDYAM-XX-00-0000000), \
year_of_incorporation (4 digits), signatory_name and signatory_designation (an authorised signatory, director or \
proprietor named as such), phone, email, bank_account_name, bank_account_number, bank_ifsc, bank_name_branch.
- valid_from, valid_until: the document's own validity period, as YYYY-MM-DD.
- turnover: the company's annual turnover per financial year ("2023-24") in rupees as a plain number, only from a \
CA certificate or audited accounts.

For every value give the page and `quote`: the shortest exact passage from that page (copied character for \
character, at most 200 characters) that shows it. Leave out anything the document doesn't state. Never guess."""


class AiValue(BaseModel):
    key: AiKey
    value: str
    page: int
    quote: str


class AiTurnover(BaseModel):
    financial_year: str
    amount_inr: str
    page: int
    quote: str


class AiCompanyFacts(BaseModel):
    doc_type: DocType
    values: list[AiValue]
    turnover: list[AiTurnover]


async def read_facts_with_ai(pages: list[PageText]) -> list[Fact]:
    text, _ = documents_content([("document", pages)], MAX_CHARS)
    answer = await structured(SYSTEM, [{"type": "text", "text": text}, {"type": "text", "text": "Read this document."}],
                              AiCompanyFacts)
    facts: list[Fact] = []
    first_page = pages[0].page if pages else 1
    if answer.doc_type != "Other":
        doc_type = "Other" if answer.doc_type == "Cancelled cheque or bank letter" else answer.doc_type
        facts.append(Fact(key="doc_type", value=doc_type, page=first_page, quote=answer.doc_type, source="ai"))
    for item in answer.values:
        if item.value.strip() and quote_found(item.quote, pages, item.page):
            facts.append(Fact(key=item.key, value=item.value.strip(), page=item.page, quote=item.quote[:200], source="ai"))
    for row in answer.turnover:
        if quote_found(row.quote, pages, row.page):
            facts.append(Fact(key=f"turnover:{row.financial_year.strip()}", value=row.amount_inr.strip(), page=row.page,
                              quote=row.quote[:200], source="ai"))
    return facts


LISTS_SYSTEM = """You read one document belonging to an Indian company bidding in government tenders: a director \
list or company profile, an incorporation certificate, a work order, or a completion / experience certificate. \
The company will reuse the details in tender forms, so accuracy matters more than completeness.

The document is given as <page n=".."> blocks. Pages read by OCR can have broken lines and misread characters.

Return:
- directors: each director, partner or proprietor of the company named in the document: name, designation, din \
(8 digits), pan, address, share_percent. Not the client's or the issuing authority's officers.
- works: each piece of work the company was ordered or completed for a client: client (the organisation that \
ordered it), work (the name or scope of the work, as written), order_no, order_date and completion_date \
(YYYY-MM-DD), order_value_inr and completed_value_inr (rupees as written), status ("completed" or "ongoing", only \
if stated).

For every entry give the page and `quote`: the shortest exact passage from that page (copied character for \
character, at most 200 characters) that shows it. Leave out anything the document doesn't state. Never guess."""


class AiDirector(BaseModel):
    name: str
    designation: str | None = None
    din: str | None = None
    pan: str | None = None
    address: str | None = None
    share_percent: str | None = None
    page: int
    quote: str


class AiWork(BaseModel):
    client: str
    work: str
    order_no: str | None = None
    order_date: str | None = None
    completion_date: str | None = None
    order_value_inr: str | None = None
    completed_value_inr: str | None = None
    status: Literal["completed", "ongoing"] | None = None
    page: int
    quote: str


class AiLists(BaseModel):
    directors: list[AiDirector]
    works: list[AiWork]


async def read_lists_with_ai(pages: list[PageText], doc_type: str) -> tuple[list[dict], list[dict]]:
    """Directors and past works in one document, each kept only if its quote is on its page."""
    text, _ = documents_content([("document", pages)], MAX_CHARS)
    answer = await structured(
        LISTS_SYSTEM,
        [{"type": "text", "text": text}, {"type": "text", "text": f"This document is a {doc_type}. Read it."}],
        AiLists, effort="medium",
    )
    directors = [d.model_dump() for d in answer.directors if d.name.strip() and quote_found(d.quote, pages, d.page)]
    works = [w.model_dump() for w in answer.works if w.client.strip() and quote_found(w.quote, pages, w.page)]
    return directors, works
