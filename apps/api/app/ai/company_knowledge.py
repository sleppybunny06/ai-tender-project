"""Company Knowledge: what the company's own records show, with where each fact comes from and how far it can be
trusted, for the AI modules that judge a tender against the company.

Every item has a `ref` the AI cites ("profile.gstin", "turnover.2023-24", "doc.<uuid>"), so a claim about the
company always resolves to a real record (`resolve`). Statuses:

- confirmed: a value a person typed or kept in the company profile;
- extracted: read by the app from an uploaded company document (page and quote kept), not yet confirmed by a person;
- conflicting: a company document says something different from the profile (both shown; a person decides);
- valid / expired / expires_before_closing / no_expiry_recorded: a library document's validity, judged on the
  tender's closing date when there is one;
- missing: a standard document the library doesn't have.

Only this company's rows are read (every query filters on company_id, and each row is checked again). PAN and bank
details are never included as values: only whether they are on record.
"""

import re
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CompanyProfile, LibraryDocument, WatchItem
from app.reading.numbers import IST

SENSITIVE = {"pan", "bank_account_number", "bank_ifsc", "bank_account_name", "bank_name_branch"}
PROFILE_FIELDS = (
    "legal_name", "registered_address", "gstin", "cin", "udyam", "year_of_incorporation", "signatory_name",
    "signatory_designation", "phone", "email", "pan", "bank_account_number",
)
# Documents nearly every tender asks for, by library doc_type.
STANDARD_DOCUMENTS = (
    "GST certificate", "PAN card", "Incorporation certificate", "MSME/Udyam certificate", "CA turnover certificate",
    "Audited balance sheet", "Experience certificate", "Work order",
)
EXPERIENCE_TYPES = {"Experience certificate", "Work order"}
FINANCIAL_TYPES = {"CA turnover certificate", "Audited balance sheet"}
TOPICS = {
    "registration": re.compile(r"gst|pan|incorporat|registration|cin|udyam|msme|epf|esi|labou?r", re.I),
    "financial": re.compile(r"turnover|balance|financ|net\s*worth|profit|audit|ca\b|bank", re.I),
    "experience": re.compile(r"experience|work\s*order|completion|similar|project|purchase\s*order", re.I),
    "certification": re.compile(r"iso|certif|bis|licen[cs]e|accredit", re.I),
    "signatory": re.compile(r"signator|director|power\s+of\s+attorney|authori[sz]", re.I),
}


def _plain(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def _closing_date(closing_at: datetime | None) -> date | None:
    return closing_at.astimezone(IST).date() if closing_at else None


def validity(doc: LibraryDocument, today: date, closing: date | None) -> str:
    if doc.valid_until is None:
        return "no_expiry_recorded"
    if doc.valid_until < today:
        return "expired"
    if closing and doc.valid_until < closing:
        return "expires_before_closing"
    return "valid"


def _source(filled: dict | None) -> dict | None:
    if not filled:
        return None
    return {
        "source": "library", "document_id": filled.get("library_document_id"), "file_name": filled.get("title"),
        "doc_type": filled.get("doc_type"), "page": filled.get("page"), "quote": filled.get("quote") or "",
        "read_by": filled.get("via", "rule"),
    }


def _profile_item(profile: CompanyProfile, key: str, filled_from: dict) -> dict | None:
    value = getattr(profile, key, None)
    if value in (None, ""):
        return None
    filled = filled_from.get(key)
    auto = bool(filled) and str(filled.get("value")) == str(value)
    item = {
        "ref": f"profile.{key}", "field": key, "status": "extracted" if auto else "confirmed",
        "value": "on record" if key in SENSITIVE else _plain(value),
    }
    if auto:
        item["source"] = _source(filled)
    return item


def _turnover(profile: CompanyProfile, filled_from: dict) -> list[dict]:
    rows = []
    for row in profile.turnover or []:
        year, amount = row.get("year"), row.get("amount_inr")
        if not year or amount in (None, ""):
            continue
        filled = filled_from.get(f"turnover:{year}")
        auto = bool(filled) and str(filled.get("value")) == str(amount)
        item = {"ref": f"turnover.{year}", "financial_year": year, "amount_inr": str(amount),
                "status": "extracted" if auto else "confirmed"}
        if auto:
            item["source"] = _source(filled)
        rows.append(item)
    return sorted(rows, key=lambda r: r["financial_year"], reverse=True)


def _past_works(profile: CompanyProfile) -> list[dict]:
    """The profile's experience list: past works a person typed or accepted (from work orders and certificates)."""
    out = []
    for n, w in enumerate(profile.experience or []):
        if not isinstance(w, dict) or not w.get("work"):
            continue
        out.append({
            "ref": f"experience.{w.get('id') or n}", "status": "confirmed", "client": w.get("client"),
            "work": str(w["work"])[:400], "order_no": w.get("order_no"), "order_date": w.get("order_date"),
            "completion_date": w.get("completion_date"), "order_value_inr": w.get("order_value_inr"),
            "completed_value_inr": w.get("completed_value_inr"), "work_status": w.get("status"),
            "sources": [{"source": "library", "document_id": str(s.get("library_document_id")), "page": s.get("page")}
                        for s in w.get("sources") or [] if isinstance(s, dict)],
        })
    return out


def _directors(profile: CompanyProfile) -> list[dict]:
    """Names and designations only (no PAN, DIN or address)."""
    return [{"ref": f"director.{n}", "status": "confirmed", "name": d.get("name"), "designation": d.get("designation")}
            for n, d in enumerate(profile.directors or []) if isinstance(d, dict) and d.get("name")]


def _facts(doc: LibraryDocument) -> list[dict]:
    out = []
    for f in (doc.facts or {}).get("items", []):
        key = f.get("key", "")
        if key in SENSITIVE or key == "doc_type" or not f.get("value"):
            continue
        out.append({"key": key, "value": f["value"], "page": f.get("page"), "quote": f.get("quote", ""),
                    "read_by": f.get("source", "rule")})
    return out


def _conflicts(profile: CompanyProfile, docs: list[LibraryDocument]) -> list[dict]:
    """Values a company document states differently from the profile."""
    turnover = {r.get("year"): str(r.get("amount_inr")) for r in profile.turnover or []}
    out, seen = [], set()
    for doc in docs:
        for f in (doc.facts or {}).get("items", []):
            key, value = f.get("key", ""), str(f.get("value", "")).strip()
            if not value:
                continue
            if key.startswith("turnover:"):
                year = key.split(":", 1)[1]
                current = turnover.get(year)
                try:
                    differs = current is not None and Decimal(current) != Decimal(value.replace(",", ""))
                except InvalidOperation:
                    differs = False
                field = f"turnover {year}"
            elif key in PROFILE_FIELDS and key not in SENSITIVE:
                current = getattr(profile, key, None)
                differs = current not in (None, "") and re.sub(r"\W", "", str(current)).lower() != re.sub(r"\W", "", value).lower()
                field = key
            else:
                continue
            if differs and (field, value) not in seen:
                seen.add((field, value))
                out.append({
                    "field": field, "profile_value": str(current), "document_value": value, "status": "conflicting",
                    "source": {"source": "library", "document_id": str(doc.id), "file_name": doc.title,
                               "doc_type": doc.doc_type, "page": f.get("page"), "quote": f.get("quote", "")},
                })
    return out


async def company_knowledge(
    session: AsyncSession, company_id: uuid.UUID, *, closing_at: datetime | None = None, topics: list[str] | None = None,
) -> dict:
    """The company's evidence pack (see the module docstring). `topics` (TOPICS keys) narrows the documents."""
    profile = await session.scalar(select(CompanyProfile).where(CompanyProfile.company_id == company_id))
    docs = [
        d for d in await session.scalars(
            select(LibraryDocument)
            .where(LibraryDocument.company_id == company_id, LibraryDocument.removed_at.is_(None))
            .order_by(LibraryDocument.created_at.desc())
        )
        if d.company_id == company_id
    ]
    watch = await session.scalars(select(WatchItem).where(WatchItem.company_id == company_id))
    today, closing = date.today(), _closing_date(closing_at)
    filled_from = dict(profile.filled_from or {}) if profile else {}
    profile_items = [i for k in PROFILE_FIELDS if profile and (i := _profile_item(profile, k, filled_from))]
    extras = {k: v for k, v in ((profile.extras or {}) if profile else {}).items() if v not in (None, "")}

    def wanted(doc: LibraryDocument) -> bool:
        if not topics:
            return True
        text = f"{doc.doc_type} {doc.title}"
        return any(TOPICS[t].search(text) for t in topics if t in TOPICS)

    documents = [
        {
            "ref": f"doc.{d.id}", "document_id": str(d.id), "type": d.doc_type, "title": d.title, "year": d.year,
            "valid_from": _plain(d.valid_from), "valid_until": _plain(d.valid_until),
            "status": validity(d, today, closing), "read": d.read_status or "not read", "facts": _facts(d),
        }
        for d in docs if wanted(d)
    ]
    have = {d.doc_type for d in docs}
    return {
        "judged_on": (closing or today).isoformat(),
        "profile": profile_items,
        "profile_extras": [{"ref": f"profile.extras.{k}", "field": k, "value": v, "status": "confirmed"} for k, v in extras.items()],
        "turnover": _turnover(profile, filled_from) if profile else [],
        "documents": documents,
        "past_works": _past_works(profile) if profile else [],
        "directors": _directors(profile) if profile else [],
        "experience_records": [d for d in documents if d["type"] in EXPERIENCE_TYPES],
        "financial_records": [d for d in documents if d["type"] in FINANCIAL_TYPES],
        "conflicts": _conflicts(profile, docs) if profile else [],
        "missing_standard_documents": [t for t in STANDARD_DOCUMENTS if t not in have],
        "watch_list": [{"kind": w.kind, "value": w.value} for w in watch],
    }


def refs(knowledge: dict) -> dict[str, dict]:
    """Every citable item of a knowledge pack by its ref."""
    out: dict[str, dict] = {}
    for section in ("profile", "profile_extras", "turnover", "documents", "past_works", "directors"):
        for item in knowledge.get(section, []):
            out[item["ref"]] = item
    return out


def resolve(knowledge: dict, ref: str) -> dict | None:
    """Evidence for a cited ref, or None when the ref isn't in the pack (an invented source)."""
    item = refs(knowledge).get(ref.strip())
    if item is None:
        return None
    if ref.startswith("doc."):
        return {"source": "library", "ref": ref, "document_id": item["document_id"], "file_name": item["title"],
                "doc_type": item["type"], "status": item["status"], "valid_until": item.get("valid_until")}
    if ref.startswith("experience."):
        return {"source": "profile", "ref": ref, "status": "confirmed", "value": f"{item.get('client') or ''}: {item['work'][:120]}",
                "completed_value_inr": item.get("completed_value_inr"), "documents": item.get("sources", [])}
    value = item.get("value") or item.get("amount_inr") or item.get("name")
    ev = {"source": "profile", "ref": ref, "value": value, "status": item["status"]}
    if item.get("source"):
        ev["document"] = item["source"]
    return ev
