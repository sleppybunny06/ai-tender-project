"""Step 3, match: every identified item is matched to the company's stored information.

Fields go to profile, director and tender values through a table of the labels forms use (Claude proposes a key
for labels the table doesn't know); tables are filled from turnover, directors or past works (works picked against
the table's conditions); attachments are linked to Library documents. Every value keeps its source. A person's
edits are never overwritten. A value with no source is never used: the item needs the person's input instead.
"""

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.client import AiError, ai_enabled, structured
from app.annexures.jobs import STEP_RUNNERS
from app.drafting.fill import LABELS, build_context, indian_amount
from app.files.store import FileStore
from app.models import Annexure, CompanyProfile, LibraryDocument, Tender
from app.tenders.schemas import IST

KNOWN_KEYS = tuple(dict.fromkeys([*LABELS, "company.name_and_address", "today", "place"]))

# Labels that look like company details but aren't: a guarantee or draft, a yes/no question, or another party's
# details (the signatory's PAN, the client's address). They are left for the person, never filled from the profile.
NOT_COMPANY = [
    re.compile(p, re.I)
    for p in (
        r"guarantee|\bbg\b|demand\s+draft|\bdd\b|\bfdr\b|banker'?s\s+cheque",
        r"\bwhether\b|yes\s*/\s*no|\by\s*/\s*n\b",
        r"\b(?:signatory|director|client|employer|authority|partner|proprietor|owner|customer|department|consignee|"
        r"manufacturer|oem|principal|nominee|witness)\b.*\b(?:pan|address|phone|mobile|e-?mail|gst(?:in)?|account|din|aadhaa?r)\b"
        r"|\b(?:pan|address|phone|mobile|e-?mail|gst(?:in)?|account|din|aadhaa?r)\b.*\b(?:signatory|director|client|employer|"
        r"authority|partner|proprietor|owner|customer|department|consignee|manufacturer|oem|principal|nominee|witness)\b",
    )
]

# The first pattern that matches a field's label wins: specific ones come first.
SYNONYMS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(p, re.I), key)
    for p, key in (
        (r"\bifsc\b", "company.bank_ifsc"),
        (r"(?:account|a/c)\s*(?:no|number)|bank\s+account(?!\s*(?:holder|name))", "company.bank_account_number"),
        (r"account\s*(?:holder|name)|name\s+of\s+(?:the\s+)?account", "company.bank_account_name"),
        (r"name\s+of\s+(?:the\s+)?bank|bank(?:'s)?\s+name|bank\s*(?:and|&|/)\s*branch|\bbranch\b", "company.bank_name_branch"),
        (r"\bgstin\b|\bgst\s*(?:no\b|number|registration|reg\b|identification|in\b)|goods\s+and\s+services\s+tax\s+(?:identification|registration)",
         "company.gstin"),
        (r"\bpan\b|permanent\s+account", "company.pan"),
        (r"\bcin\b|corporate\s+identi", "company.cin"),
        (r"udyam|\bmsme\b|\bnsic\b", "company.udyam"),
        (r"(?:year|date)\s+of\s+(?:incorporation|establishment|registration|formation)|established\s+in", "company.year"),
        (r"e-?\s?mail", "company.email"),
        (r"phone|mobile|contact\s*(?:no|number)|telephone|\btel\b", "company.phone"),
        (r"designation", "signatory.designation"),
        (r"signatory|person\s+signing|signed\s+by", "signatory.name"),
        (r"name\s+of\s+(?:the\s+)?(?:work|tender|project|assignment)|(?:tender|work)\s+title|title\s+of", "tender.title"),
        (r"(?:tender|nit|bid|rfp|rfq|e-?tender)\s*(?:ref(?:erence)?\.?\s*)?(?:no|number|id)|reference\s*(?:no|number)", "tender.reference_no"),
        (r"\bemd\b|earnest\s+money", "tender.emd"),
        (r"name\s*(?:and|&)\s*(?:full\s+)?address", "company.name_and_address"),
        (r"address", "company.address"),
        (r"name\s+of\s+(?:the\s+)?(?:bidder|firm|company|tenderer|applicant|organi[sz]ation|agency|contractor|manufacturer|vendor)"
         r"|(?:bidder|firm|company|tenderer|applicant)'?s?\s+name|^\s*(?:company|firm|bidder)\s*$", "company.legal_name"),
        (r"^\s*date\b", "today"),
        (r"^\s*place\b", "place"),
    )
]
PROFILE_FIELD = {
    "company.legal_name": "legal_name", "company.address": "registered_address", "company.pan": "pan",
    "company.gstin": "gstin", "company.cin": "cin", "company.udyam": "udyam", "company.year": "year_of_incorporation",
    "company.phone": "phone", "company.email": "email", "company.bank_account_name": "bank_account_name",
    "company.bank_account_number": "bank_account_number", "company.bank_ifsc": "bank_ifsc",
    "company.bank_name_branch": "bank_name_branch", "signatory.name": "signatory_name",
    "signatory.designation": "signatory_designation",
}


def synonym_key(label: str) -> str | None:
    if any(p.search(label or "") for p in NOT_COMPANY):
        return None
    return next((key for pattern, key in SYNONYMS if pattern.search(label or "")), None)


def _chosen_director(directors: list[dict], choice: dict) -> dict | None:
    """The director chosen to sign, found by DIN, then name (positions shift when one is removed)."""
    din, name = (choice.get("din") or "").strip(), (choice.get("name") or "").strip().lower()
    if din:
        return next((d for d in directors if (d.get("din") or "").strip() == din), None)
    if name:
        return next((d for d in directors if (d.get("name") or "").strip().lower() == name), None)
    index = choice.get("index")  # chosen before names were recorded
    return directors[index] if isinstance(index, int) and 0 <= index < len(directors) else None


def build_match_context(profile: CompanyProfile | None, tender: Tender | None, signatory: dict | None) -> dict:
    ctx: dict = dict(build_context(profile, tender))
    ctx["directors"] = list((profile.directors if profile else None) or [])
    ctx["experience"] = list((profile.experience if profile else None) or [])
    ctx["turnover"] = list((profile.turnover if profile else None) or [])
    ctx["_filled_from"] = dict((profile.filled_from if profile else None) or {})
    if ctx.get("company.legal_name") and ctx.get("company.address"):
        ctx["company.name_and_address"] = f"{ctx['company.legal_name']}, {ctx['company.address']}"
    ctx["_signer_type"] = "profile"
    choice = signatory or {"kind": "profile"}
    if choice.get("kind") == "director":
        director = _chosen_director(ctx["directors"], choice) or {}
        ctx["signatory.name"] = director.get("name")  # None when the chosen director was removed: ask, don't guess
        ctx["signatory.designation"] = director.get("designation")
        ctx["_signer_type"] = "director"
    return ctx


def _source(key: str, ctx: dict) -> dict:
    if key.startswith("tender."):
        return {"type": "tender", "ref": key}
    if key == "today":
        return {"type": "today", "ref": key}
    if key.startswith("signatory.") and ctx.get("_signer_type") == "director":
        return {"type": "director", "ref": key}
    source: dict = {"type": "profile", "ref": key}
    doc = ctx.get("_filled_from", {}).get(PROFILE_FIELD.get(key, ""))
    if doc and doc.get("library_document_id"):
        source["document"] = {k: doc.get(k) for k in ("library_document_id", "title", "doc_type", "page")}
    return source


def match_field(item: dict, ctx: dict) -> dict:
    if item.get("edited_by_person"):
        return item
    key = synonym_key(item.get("label", "")) or item.get("key")
    value = ctx.get(key) if key else None
    if value not in (None, ""):
        return {**item, "key": key, "value": str(value), "state": "matched", "source": _source(key, ctx)}
    return {**item, "key": key, "value": None, "state": "needs_input", "source": None}


# --- Claude proposes keys for labels the table doesn't know ---------------------------------------

KEYS_SYSTEM = """You map the field labels of an Indian government tender form to the keys of a company's stored \
details. For each label answer one key from the list, or null when no key holds that information (never a near \
miss: a label asking for a count, a choice or a figure the list doesn't have is null).

Keys: """


class KeyAnswer(BaseModel):
    label: str
    key: str | None


class KeyAnswers(BaseModel):
    answers: list[KeyAnswer]


async def propose_keys_with_ai(labels: list[str]) -> dict[str, str | None]:
    keys = ", ".join(f"{k} ({LABELS.get(k, k)})" for k in KNOWN_KEYS)
    answer = await structured(KEYS_SYSTEM + keys, "\n".join(f"- {label}" for label in labels), KeyAnswers, effort="low")
    proposed = {a.label: a.key for a in answer.answers}
    return {label: (proposed.get(label) if proposed.get(label) in KNOWN_KEYS else None) for label in labels}


# --- tables -----------------------------------------------------------------------------------------


def _date(value) -> str:
    try:
        return date.fromisoformat(str(value)).strftime("%d-%m-%Y") if value else ""
    except ValueError:
        return ""


def _money(value) -> str:
    return (indian_amount(value) or "") if value not in (None, "") else ""


_COLUMNS = {
    "experience": (
        (r"s\.?\s*no|sl\.?\s*no|sr\.?\s*no|^#$", "sno"),
        (r"client|employer|organi[sz]ation|department|awarded\s+by|owner|customer", "client"),
        (r"complet.*date|date.*complet|end\s+date|completed\s+on", "completion_date"),
        (r"(?:order|agreement|contract|award|start|commence).*date|date.*(?:order|agreement|award|start|commence)", "order_date"),
        (r"(?:order|agreement|contract|wo|po)\s*(?:no|number)", "order_no"),
        (r"(?:completed|executed|actual).*(?:value|amount|cost)", "completed_value_inr"),
        (r"value|amount|cost|\brs\b|inr|lakh|crore|₹", "order_value_inr"),
        (r"status", "status"),
        (r"work|project|scope|description|nature|item", "work"),
    ),
    "turnover": (
        (r"s\.?\s*no|sl\.?\s*no|sr\.?\s*no", "sno"),
        (r"year|\bf\.?y\b|period", "year"),
        (r"turnover|amount|value|\brs\b|inr|lakh|crore|₹", "amount_inr"),
    ),
    "directors": (
        (r"s\.?\s*no|sl\.?\s*no|sr\.?\s*no", "sno"),
        (r"designation|position|role", "designation"),
        (r"\bdin\b", "din"),
        (r"\bpan\b", "pan"),
        (r"address", "address"),
        (r"share|holding|%", "share_percent"),
        (r"name", "name"),
    ),
}


def _column_fields(kind: str, columns: list[str]) -> list[str | None]:
    patterns = [(re.compile(p, re.I), name) for p, name in _COLUMNS.get(kind, ())]
    return [next((name for pattern, name in patterns if pattern.search(column)), None) for column in columns]


def table_rows(item: dict, ctx: dict, picked_experience: list[dict]) -> list[list[str]]:
    kind = item.get("asks_for")
    entries = {"turnover": ctx.get("turnover", []), "directors": ctx.get("directors", []), "experience": picked_experience}.get(kind)
    if not entries:
        return []
    fields = _column_fields(kind, item.get("columns", []))
    rows = []
    for index, entry in enumerate(entries, start=1):
        row = []
        for name in fields:
            if name is None:
                row.append("")
            elif name == "sno":
                row.append(str(index))
            elif name in ("order_value_inr", "completed_value_inr", "amount_inr"):
                row.append(_money(entry.get(name)))
            elif name in ("order_date", "completion_date"):
                row.append(_date(entry.get(name)))
            else:
                row.append(str(entry.get(name) or ""))
        rows.append(row)
    return rows


# --- picking past works for an experience table ------------------------------------------------------

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_MIN_VALUE = re.compile(
    r"(?:\b(?:above|more\s+than|exceeding|not\s+less\s+than|minimum(?:\s+of)?|at\s+least|over)\b|>=?)\s*(?:rs\.?|₹|inr)?\s*"
    r"([0-9][0-9,]*(?:\.[0-9]+)?)\s*(%|crores?|cr\b\.?|lakhs?|lacs?)?",
    re.I,
)
_MIN_AFTER = re.compile(
    r"(?:rs\.?|₹|inr)\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(crores?|cr\b\.?|lakhs?|lacs?)?\s*(?:or\s+(?:more|above)|and\s+above)", re.I
)
_YEARS = re.compile(r"(?:last|past|preceding|previous)\s+([0-9]+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:financial\s+)?years?", re.I)
_STATES_VALUE = re.compile(r"value|cost|amount|\brs\b|₹|lakh|crore|inr", re.I)
_STATES_PERIOD = re.compile(r"\byears?\b|since\s+\d{4}|after\s+\d{4}", re.I)


def parse_conditions(text: str) -> tuple[Decimal | None, int | None]:
    """(minimum value in rupees, period in years) when the conditions state them in a way the rules can read."""
    minimum = None
    for m in [*_MIN_VALUE.finditer(text), *_MIN_AFTER.finditer(text)]:
        unit = (m.group(2) or "").lower()
        if unit == "%":
            continue  # a share of the estimated cost: the rules can't know that cost
        try:
            amount = Decimal(m.group(1).replace(",", ""))
        except InvalidOperation:
            continue
        minimum = amount * (Decimal(10_000_000) if unit.startswith("cr") else Decimal(100_000) if unit.startswith("la") else 1)
        break
    years = None
    if y := _YEARS.search(text):
        raw = y.group(1).lower()
        years = int(raw) if raw.isdigit() else _WORDS[raw]
    return minimum, years


def conditions_unreadable(conditions: str | None) -> bool:
    """The conditions state a value or a period the rules can't read (so rules alone mustn't pick works)."""
    if not (conditions or "").strip():
        return False
    minimum, years = parse_conditions(conditions)
    return (minimum is None and bool(_STATES_VALUE.search(conditions) or "%" in conditions)) or (
        years is None and bool(_STATES_PERIOD.search(conditions))
    )


def _value(entry: dict) -> Decimal | None:
    values = []
    for key in ("completed_value_inr", "order_value_inr"):
        try:
            if entry.get(key) not in (None, ""):
                values.append(Decimal(str(entry[key])))
        except InvalidOperation:
            pass
    return max(values) if values else None


def _completed(entry: dict) -> date | None:
    try:
        return date.fromisoformat(str(entry.get("completion_date"))) if entry.get("completion_date") else None
    except ValueError:
        return None


def _meets(entry: dict, minimum: Decimal | None, years: int | None, today: date) -> bool:
    if minimum is not None and (_value(entry) is None or _value(entry) < minimum):
        return False
    if years is not None and (_completed(entry) is None or _completed(entry) < today - timedelta(days=round(365.25 * years))):
        return False
    return True


def _reason(entry: dict, conditions: str) -> str:
    parts = []
    if (value := _value(entry)) is not None:
        parts.append(f"Rs {indian_amount(value)}")
    if (done := _completed(entry)) is not None:
        parts.append(f"completed {done.strftime('%b %Y')}")
    return f"{', '.join(parts) or entry.get('work', '')}: meets \"{conditions.strip()}\""


PICK_SYSTEM = """You choose which of an Indian company's past works qualify for an experience table in a government \
tender form. You are given the table's conditions as the form states them and the works as JSON. Pick every work \
that meets all the conditions (period, minimum value, kind of work) and only those. For each pick give the work's \
id and a one-line reason naming the figures that meet the conditions. Never pick a work whose details don't show \
that it meets them."""


class Pick(BaseModel):
    id: str
    reason: str


class Picks(BaseModel):
    picks: list[Pick]


async def pick_experience(conditions: str | None, entries: list[dict]) -> tuple[list[tuple[dict, str]], list[str]]:
    """The works for an experience table, each with why it qualifies, and the ids of works left out because they
    lack the value or completion date the conditions need."""
    newest = sorted(entries, key=lambda e: (_completed(e) or date.min), reverse=True)
    if not (conditions or "").strip():
        return [(e, "No conditions stated") for e in newest], []
    minimum, years = parse_conditions(conditions)
    needs_value = minimum is not None or bool(_STATES_VALUE.search(conditions))
    needs_date = years is not None or bool(_STATES_PERIOD.search(conditions))
    incomplete = [e.get("id") for e in newest if (needs_value and _value(e) is None) or (needs_date and _completed(e) is None)]
    eligible = [e for e in newest if e.get("id") not in incomplete]
    today = datetime.now(IST).date()
    if ai_enabled() and eligible:
        import json

        works = [{k: e.get(k) for k in ("id", "client", "work", "order_date", "completion_date", "order_value_inr", "completed_value_inr")}
                 for e in eligible]
        answer = await structured(PICK_SYSTEM, f"<conditions>{conditions}</conditions>\n<works>{json.dumps(works)}</works>", Picks, effort="medium")
        by_id = {e.get("id"): e for e in eligible}
        picked = [(by_id[p.id], p.reason.strip()) for p in answer.picks if p.id in by_id and _meets(by_id[p.id], minimum, years, today)]
        return picked, incomplete
    if conditions_unreadable(conditions):
        return [], incomplete  # the person chooses: a work the rules can't check is never shown as meeting them
    return [(e, _reason(e, conditions)) for e in eligible if _meets(e, minimum, years, today)], incomplete


# --- attachments --------------------------------------------------------------------------------------


async def best_library_document(session: AsyncSession, company_id, doc_type: str | None) -> LibraryDocument | None:
    """The company's document of that type: a valid one before an expired one, the latest expiry, then the newest."""
    if not doc_type:
        return None
    docs = (
        await session.scalars(
            select(LibraryDocument).where(
                LibraryDocument.company_id == company_id, LibraryDocument.doc_type == doc_type, LibraryDocument.removed_at.is_(None)
            )
        )
    ).all()
    if not docs:
        return None
    today = datetime.now(IST).date()
    return max(docs, key=lambda d: (d.valid_until is None or d.valid_until >= today, d.valid_until or date.max, d.created_at))


# --- the step -----------------------------------------------------------------------------------------


async def run_match(session: AsyncSession, store: FileStore, a: Annexure) -> str | None:
    profile = await session.scalar(select(CompanyProfile).where(CompanyProfile.company_id == a.company_id))
    tender = await session.get(Tender, a.tender_id) if a.tender_id else None
    ctx = build_match_context(profile, tender, a.signatory)
    items = [dict(i) for i in (a.items or [])]
    note = ""
    unknown = [i["label"] for i in items if i["kind"] == "field" and not i.get("edited_by_person") and not synonym_key(i.get("label", ""))]
    if unknown and ai_enabled():
        try:
            proposed = await propose_keys_with_ai(sorted(set(unknown)))
            for i in items:
                if i["kind"] == "field" and i["label"] in proposed and not i.get("edited_by_person"):
                    i["key"] = proposed[i["label"]]
        except AiError as exc:
            note = f" Labels the rules don't know were not matched (AI unavailable: {exc})."
    today = datetime.now(IST).date()
    out = []
    for item in items:
        kind = item["kind"]
        if kind == "field":
            item = match_field(item, ctx)
        elif kind == "table" and not item.get("edited_by_person"):
            picked: list[dict] = []
            if item.get("asks_for") == "experience":
                selected = item.get("selected_experience_ids")
                if selected:
                    by_id = {e.get("id"): e for e in ctx["experience"]}
                    picked = [by_id[i] for i in selected if i in by_id]
                    item["picked"] = [{"id": e.get("id"), "reason": "Chosen by you"} for e in picked]
                    item["incomplete_entry_ids"], item["conditions_unchecked"] = [], False
                else:
                    try:
                        choice, incomplete = await pick_experience(item.get("conditions"), ctx["experience"])
                    except AiError as exc:
                        choice, incomplete = [], []
                        note += f" Past works were not picked (AI unavailable: {exc})."
                    picked = [e for e, _ in choice]
                    item["picked"] = [{"id": e.get("id"), "reason": reason} for e, reason in choice]
                    item["incomplete_entry_ids"] = incomplete
                    item["conditions_unchecked"] = not ai_enabled() and conditions_unreadable(item.get("conditions"))
            item["rows"] = table_rows(item, ctx, picked)
            item["state"] = "matched" if item["rows"] else "needs_input"
            item["source"] = {"type": item.get("asks_for") or "other"} if item["rows"] else None
        elif kind == "attachment" and not item.get("edited_by_person"):
            doc = await best_library_document(session, a.company_id, item.get("doc_type"))
            item["library_document_id"] = str(doc.id) if doc else None
            item["library_title"] = doc.title if doc else None
            item["expired"] = bool(doc and doc.valid_until and doc.valid_until < today)
            item["state"] = "matched" if doc and not item["expired"] else "needs_input"
        elif kind == "declaration":
            item["state"] = item.get("state") if item.get("edited_by_person") else "matched"
        elif kind == "signature" and not item.get("edited_by_person"):
            item["signer"] = {"name": ctx.get("signatory.name"), "designation": ctx.get("signatory.designation")}
            item["state"] = "matched" if ctx.get("signatory.name") else "needs_input"
        out.append(item)
    a.items = out
    fields = [i for i in out if i["kind"] == "field"]
    matched = sum(1 for i in fields if i["state"] == "matched")
    waiting = sum(1 for i in out if i["state"] == "needs_input")
    message = f"Matched {matched} of {len(fields)} fields"
    message += f"; {waiting} item{'s' if waiting != 1 else ''} need your input." if waiting else "."
    return message + note


STEP_RUNNERS["match"] = run_match
