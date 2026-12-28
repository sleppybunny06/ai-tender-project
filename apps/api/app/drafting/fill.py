"""Filling drafts: template fields from the company profile and the tender, and a tender's own forms by their labels.

`build_context` gathers the values; `fill_template` puts them into a template's fields and lists what was missing;
`fill_form_text` fills a form copied from a tender ("Name of the bidder : ______") line by line;
`suggest_templates` picks the templates a tender calls for from its annexures and required documents.
"""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from app.drafting.templates import ALWAYS, BY_KEY, TEMPLATES
from app.models import CompanyProfile, Tender
from app.tenders.schemas import IST

BLANK = "______________________"
_FIELD = re.compile(r"\{(extra\.[^{}\n]{1,60}|[a-z]+\.[a-z_]+|today|place)\}")

LABELS = {
    "company.legal_name": "Company name", "company.address": "Registered address", "company.pan": "PAN",
    "company.gstin": "GSTIN", "company.cin": "CIN", "company.udyam": "Udyam number", "company.year": "Year of incorporation",
    "company.phone": "Phone", "company.email": "E-mail", "company.bank_account_name": "Bank account name",
    "company.bank_account_number": "Bank account number", "company.bank_ifsc": "IFSC",
    "company.bank_name_branch": "Bank and branch", "signatory.name": "Signatory's name",
    "signatory.designation": "Signatory's designation", "tender.title": "Tender title",
    "tender.reference_no": "Tender reference number", "tender.id": "Tender ID", "tender.authority": "Tender inviting authority",
    "tender.organisation": "Organisation", "tender.emd": "EMD amount", "tender.value": "Tender value",
    "tender.bid_validity_days": "Bid validity (days)", "tender.closing": "Closing date", "place": "Place",
}


def indian_amount(value) -> str | None:
    """12345678.00 -> '1,23,45,678'."""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    whole, _, fraction = f"{amount:.2f}".partition(".")
    sign = "-" if whole.startswith("-") else ""
    whole = whole.lstrip("-")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return sign + whole + ("" if fraction == "00" else f".{fraction}")


def _place(address: str | None) -> str | None:
    """The town before the PIN code: '..., Morabadi, Ranchi-834006, Jharkhand' -> 'Ranchi'."""
    if not address:
        return None
    m = re.search(r"([A-Za-z][A-Za-z .]{1,30}?)\s*[-,]?\s*\d{3}\s?\d{3}\b", address)
    if not m:
        return None
    place = m.group(1).strip(" ,.-")
    place = re.sub(r"(?i)^(?:dist(?:rict)?\.?|p\.?o\.?|p\.?s\.?)\s+", "", place)
    return place.title() if place.isupper() else place


def top_org(chain: str | None) -> str | None:
    return (chain or "").split("||")[0].strip() or None


def build_context(profile: CompanyProfile | None, tender: Tender | None) -> dict[str, str | None]:
    p = profile
    ctx: dict[str, str | None] = {
        "company.legal_name": p and p.legal_name,
        "company.address": p and p.registered_address,
        "company.pan": p and p.pan,
        "company.gstin": p and p.gstin,
        "company.cin": p and p.cin,
        "company.udyam": p and p.udyam,
        "company.year": str(p.year_of_incorporation) if p and p.year_of_incorporation else None,
        "company.phone": p and p.phone,
        "company.email": p and p.email,
        "company.bank_account_name": p and p.bank_account_name,
        "company.bank_account_number": p and p.bank_account_number,
        "company.bank_ifsc": p and p.bank_ifsc,
        "company.bank_name_branch": p and p.bank_name_branch,
        "signatory.name": p and p.signatory_name,
        "signatory.designation": p and p.signatory_designation,
        "today": datetime.now(IST).strftime("%d-%m-%Y"),
        "place": None,
    }
    extras = {k.strip().lower(): v for k, v in ((p.extras or {}) if p else {}).items()}
    ctx["place"] = extras.get("place") or _place(ctx["company.address"])
    for key, value in extras.items():
        ctx[f"extra.{key}"] = value
    t = tender
    organisation = t and (top_org(t.organisation_chain) or t.department or t.ministry)
    authority = t and ", ".join(x for x in (t.authority, organisation) if x) or None
    ctx.update({
        "tender.title": t and t.title,
        "tender.reference_no": t and (t.reference_no or t.portal_ref),
        "tender.id": t and t.portal_ref,
        "tender.authority": authority or (f"The Tender Inviting Authority" if t else None),
        "tender.organisation": organisation or (t and t.authority),
        "tender.emd": t and t.emd_inr is not None and indian_amount(t.emd_inr) or None,
        "tender.value": t and t.value_inr is not None and indian_amount(t.value_inr) or None,
        "tender.fee": t and t.tender_fee_inr is not None and indian_amount(t.tender_fee_inr) or None,
        "tender.bid_validity_days": str(t.bid_validity_days) if t and t.bid_validity_days else None,
        "tender.closing": t.closing_at.astimezone(IST).strftime("%d-%m-%Y %I:%M %p") if t and t.closing_at else None,
        "tender.location": t and t.location,
    })
    return ctx


# What a drafting request may show Claude of the context above (the private context stays here, for filling
# documents locally). The PAN, GSTIN (it contains the PAN) and bank account number are never shown: only a token
# Claude can write where the value belongs, which app/ai/client.py resolves locally in the answer. The request
# boundary (app/ai/privacy.py) also removes these numbers from everything else sent.
AI_CONTEXT_FIELDS = frozenset({
    "company.legal_name", "company.address", "company.name_and_address", "company.cin", "company.udyam",
    "company.year", "company.phone", "company.email", "company.bank_account_name", "company.bank_ifsc",
    "company.bank_name_branch", "signatory.name", "signatory.designation", "today", "place",
    "tender.title", "tender.reference_no", "tender.id", "tender.authority", "tender.organisation", "tender.emd",
    "tender.value", "tender.fee", "tender.bid_validity_days", "tender.closing", "tender.location",
})
AI_TOKEN_FIELDS = {"company.pan": "[[COMPANY_PAN]]", "company.gstin": "[[COMPANY_GSTIN]]",
                   "company.bank_account_number": "[[COMPANY_BANK_ACCOUNT]]"}


def model_context(ctx: dict[str, str | None]) -> dict[str, str]:
    """The allowlisted, non-empty context values for a Claude request; protected values as tokens."""
    out: dict[str, str] = {}
    for key, value in ctx.items():
        if value in (None, "") or not isinstance(value, str | int | float):
            continue
        if key in AI_TOKEN_FIELDS:
            out[key] = AI_TOKEN_FIELDS[key]
        elif key in AI_CONTEXT_FIELDS or key.startswith("extra."):
            out[key] = str(value)
    return out


def fill_template(body: str, ctx: dict[str, str | None]) -> tuple[str, list[str]]:
    """The body with its fields filled; blanks for missing values, which are listed (as human labels)."""
    missing: list[str] = []

    def value(match: re.Match) -> str:
        key = match.group(1)
        lookup = f"extra.{key[6:].strip().lower()}" if key.startswith("extra.") else key
        found = ctx.get(lookup)
        if found not in (None, ""):
            return str(found)
        label = LABELS.get(key, key[6:] if key.startswith("extra.") else key)
        if label not in missing:
            missing.append(label)
        return BLANK

    return _FIELD.sub(value, body), missing


# --- a tender's own forms ----------------------------------------------------------------------

_FORM_LABELS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.I), key)
    for pattern, key in (
        (r"name\s+of\s+(?:the\s+)?(?:bidder|tenderer|firm|company|agency|applicant|organi[sz]ation|contractor|supplier|vendor)", "company.legal_name"),
        (r"(?:registered|postal|office|full|complete)?\s*address(?:\s+of\s+(?:the\s+)?(?:bidder|firm|company|registered office))?", "company.address"),
        (r"\bpan\b(?:\s*(?:no\.?|number|card))?", "company.pan"),
        (r"\bgst(?:in)?\b(?:\s*(?:no\.?|number|registration))?", "company.gstin"),
        (r"\bcin\b|corporate\s+identi(?:ty|fication)\s+(?:no\.?|number)", "company.cin"),
        (r"udyam|msme\s+(?:registration|no)|udyog\s+aadhaar", "company.udyam"),
        (r"year\s+of\s+(?:establishment|incorporation|registration|formation)|date\s+of\s+incorporation", "company.year"),
        (r"e-?\s?mail(?:\s*(?:id|address))?", "company.email"),
        (r"(?:telephone|phone|mobile|contact)\s*(?:no\.?|number)?", "company.phone"),
        (r"name\s+of\s+(?:the\s+)?(?:authori[sz]ed\s+(?:signatory|person|representative)|contact\s+person)", "signatory.name"),
        (r"designation", "signatory.designation"),
        (r"(?:name\s+of\s+(?:the\s+)?bank|bank\s+name)", "company.bank_name_branch"),
        (r"(?:account|a/c)\s*(?:no\.?|number)", "company.bank_account_number"),
        (r"ifs\s?c(?:\s*code)?", "company.bank_ifsc"),
        (r"(?:tender|nit|bid)\s*(?:no\.?|number|reference|ref\.?)", "tender.reference_no"),
        (r"name\s+of\s+(?:the\s+)?work|tender\s+title|title\s+of\s+(?:the\s+)?(?:work|tender)", "tender.title"),
        (r"^\s*place\b", "place"),
        (r"^\s*date\b", "today"),
    )
)
_EMPTY_VALUE = re.compile(r"^[\s:.\-–_…]*$")


def fill_form_text(text: str, ctx: dict[str, str | None]) -> tuple[str, list[str]]:
    """Fill 'Label : ______' lines of a form copied from a tender. Lines that already carry a value are left alone."""
    filled_keys: list[str] = []
    out = []
    for line in text.split("\n"):
        stripped = line.strip()
        done = False
        if 0 < len(stripped) <= 140:
            for pattern, key in _FORM_LABELS:
                m = pattern.search(stripped)
                if not m or m.start() > 12:  # the label must start the line (after a number like "3." or "(c)")
                    continue
                rest = stripped[m.end():]
                rest = re.sub(r"^\s*(?:of\s+the\s+\w+)?", "", rest)
                if ":" in rest[:4] or _EMPTY_VALUE.match(rest) or re.match(r"^[\s:]*_{3,}", rest):
                    value = ctx.get(key)
                    if value and _EMPTY_VALUE.match(rest.split(":", 1)[-1] if ":" in rest else rest):
                        label = stripped[: m.end()].rstrip(" :")
                        out.append(f"{label}: {value}")
                        filled_keys.append(key)
                        done = True
                break
        if not done:
            out.append(line)
    return "\n".join(out), filled_keys


# --- which templates a tender calls for -------------------------------------------------------


def suggest_templates(texts: list[str]) -> list[tuple[str, str]]:
    """(template key, why) for the templates a tender's annexures and required documents call for, plus the ones
    almost every tender needs. `texts` are annexure titles, required documents and eligibility lines."""
    lowered = [t.lower() for t in texts if t]
    chosen: dict[str, str] = {}
    for template in TEMPLATES:
        for text in lowered:
            hit = next((k for k in template.keywords if k in text), None)
            if hit:
                chosen.setdefault(template.key, f"The tender asks for: {text[:120]}")
                break
    for key in ALWAYS:
        chosen.setdefault(key, "Needed in almost every tender")
    order = {t.key: i for i, t in enumerate(TEMPLATES)}
    return sorted(chosen.items(), key=lambda kv: order.get(kv[0], 999))


def template_title(key: str) -> str:
    return BY_KEY[key].title if key in BY_KEY else key
