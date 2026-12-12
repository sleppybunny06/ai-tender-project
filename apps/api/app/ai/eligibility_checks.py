"""Eligibility Intelligence, deterministic half: the tender's criteria in one structured list, and the checks Python
does itself — turnover arithmetic over financial years, document validity on the closing date, registrations on
record, whether an MSE/startup exemption clause exists *and* the company holds the qualifying registration, and the
deadline. Claude (app/ai/assist.py) interprets wording and explains; these results bound what it may conclude.

Check results: pass | fail | insufficient_data | info. A check never passes on a value nobody can trace: each
carries the evidence (refs into the company knowledge pack) it used.
"""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ExtractedItem, Tender, TenderFile
from app.reading.numbers import IST, parse_inr
from app.reading.queries import live_items
from app.reading.sections import normalise

_EXEMPTION = re.compile(r"exempt|relax|waiv", re.I)
_CATEGORY_GUESS = (
    ("average_turnover", re.compile(r"average\s+annual\s+(?:financial\s+)?turnover|average\s+turnover", re.I)),
    ("turnover", re.compile(r"turnover", re.I)),
    ("net_worth", re.compile(r"net\s*-?\s*worth", re.I)),
    ("similar_work", re.compile(r"similar\s+(?:nature\s+of\s+)?work|experience|completed|work\s+orders?", re.I)),
    ("blacklisting", re.compile(r"black\s*-?\s*list|debarred|banned", re.I)),
    ("joint_venture", re.compile(r"joint\s+venture|\bjv\b|consortium", re.I)),
    ("oem_authorisation", re.compile(r"\boem\b|manufacturer'?s?\s+authori[sz]ation|\bmaf\b", re.I)),
    ("msme_startup", re.compile(r"\bmse\b|msme|udyam|start\s*-?\s*up", re.I)),
    ("certification", re.compile(r"\biso\b|\bbis\b|certif", re.I)),
    ("registration", re.compile(r"\bgst|\bpan\b|registration|registered|incorporat|licen[cs]e|epf|esi", re.I)),
)
_WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "seven": 7, "ten": 10}
_YEARS = re.compile(r"(?:last|preceding|past|previous)\s+(\d+|one|two|three|four|five|seven|ten)\s+(?:\(\w+\)\s+)?"
                    r"(?:audited\s+)?(?:financial\s+|f\.?y\.?\s*)?years?", re.I)
# Registrations a criterion can name: (pattern, profile field, library doc types).
REGISTRATIONS = (
    ("GST registration", re.compile(r"\bgst", re.I), "gstin", {"GST certificate"}),
    ("PAN", re.compile(r"\bpan\b", re.I), "pan", {"PAN card"}),
    ("Company registration", re.compile(r"incorporat|registrar\s+of\s+companies|\bcin\b|company\s+registration", re.I), "cin",
     {"Incorporation certificate"}),
    ("Udyam / MSME registration", re.compile(r"udyam|msme|\bmse\b|udyog\s+aadhaar|nsic", re.I), "udyam", {"MSME/Udyam certificate"}),
    ("ISO certification", re.compile(r"\biso\b", re.I), None, {"ISO certificate"}),
    ("EPF registration", re.compile(r"\bepf\b|provident\s+fund", re.I), None, {"EPF registration"}),
    ("ESI registration", re.compile(r"\besi\b|esic|employees'?\s+state\s+insurance", re.I), None, {"ESI registration"}),
    ("Labour licence", re.compile(r"labou?r\s+licen[cs]e", re.I), None, {"Labour licence"}),
)


_YEARS_LOOSE = re.compile(r"\(?\s*(\d{1,2})\s*(?:financial\s+)?years?\b", re.I)
_MONEY_PART = re.compile(r"(?:₹|rs\.?|inr)?\s*\d[\d,]*(?:\.\d+)?\s*(?:lakhs?|lacs?|crores?|cr\b\.?)?", re.I)


def guess_category(text: str) -> str:
    """The criterion's category by its words (used when no AI reading structured it)."""
    if _EXEMPTION.search(text) and re.search(r"\bmse\b|msme|udyam|start\s*-?\s*up|nsic", text, re.I):
        return "msme_startup"  # an exemption clause, not the criterion it exempts from
    return next((name for name, pattern in _CATEGORY_GUESS if pattern.search(text)), "other")


def guess_years(text: str) -> int:
    """The number of years a criterion is counted over: "last three financial years", "(3 years)", "3 Year (s)"."""
    m = _YEARS.search(text)
    if m:
        word = m.group(1).lower()
        return int(word) if word.isdigit() else _WORD_NUMBERS.get(word, 0)
    m = _YEARS_LOOSE.search(text)
    return int(m.group(1)) if m and 0 < int(m.group(1)) <= 15 else 0


def guess_amount(text: str) -> str:
    """The largest rupee amount in the text (thresholds are the big numbers; "3 years" and "40%" are not money)."""
    amounts = [a for m in _MONEY_PART.finditer(text) if (a := parse_inr(text[m.start():])) is not None]
    best = max((a for a in amounts if a >= 10_000), default=None)
    return format(best.normalize(), "f") if best is not None else ""


def financial_year(day: date) -> str:
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def _fy_start(fy: str) -> int:
    return int(fy[:4])


async def tender_criteria(session: AsyncSession, tender: Tender) -> list[dict]:
    """The tender's live eligibility items (the team's edits included), each enriched with the structured reading
    (category, threshold, years, count, hard) when Claude read the documents, else with the rules' best guess."""
    items: list[ExtractedItem] = await live_items(session, tender, ExtractedItem.kind == "eligibility")
    analysis = ((tender.ai or {}).get("reading") or {}).get("analysis") or {}
    structured = {normalise(c.get("text", "")): c for c in analysis.get("criteria", [])}
    file_ids = {i.tender_file_id for i in items if i.tender_file_id}
    names = {
        f.id: f.filename
        for f in (await session.scalars(select(TenderFile).where(TenderFile.id.in_(file_ids)))) if f.tender_id == tender.id
    } if file_ids else {}
    out = []
    for index, item in enumerate(items):
        known = structured.get(normalise(item.origin_text or item.text)) or structured.get(normalise(item.text)) or {}
        amount = known.get("amount_inr") or guess_amount(item.text)
        if item.source == "user":
            evidence = {"source": "tender", "status": "no_source", "note": "Added by a team member."}
        else:
            evidence = {
                "source": "tender", "document_id": str(item.tender_file_id) if item.tender_file_id else None,
                "file_name": names.get(item.tender_file_id), "page": item.page, "quote": item.snippet or "",
                "status": "unverified" if item.needs_review else "verified",
            }
        out.append({
            "index": index, "item_id": str(item.id), "text": item.text,
            "category": known.get("category") or guess_category(item.text),
            "hard": known.get("hard", True), "amount_inr": amount,
            "period_years": known.get("period_years") or guess_years(item.text),
            "project_count": known.get("project_count") or 0,
            "evidence": evidence,
        })
    return out


def _check(criterion: dict | None, kind: str, result: str, detail: str, evidence: list[str] | None = None, **extra) -> dict:
    return {"criterion_index": criterion["index"] if criterion else None, "kind": kind, "result": result,
            "detail": detail, "evidence_refs": evidence or [], **extra}


def _money(value) -> Decimal | None:
    try:
        return Decimal(str(value).replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def turnover_check(criterion: dict, turnover: list[dict], closing: date) -> dict:
    """Average or each-year turnover against the threshold, over the most recent financial years on record."""
    required = _money(criterion.get("amount_inr"))
    if not required:
        return _check(criterion, "turnover", "insufficient_data", "The criterion states no amount the backend could read.")
    years = criterion.get("period_years") or 3
    rows = sorted(turnover, key=lambda r: r["financial_year"], reverse=True)[:years]
    if len(rows) < years:
        on_record = ", ".join(r["financial_year"] for r in rows) or "none"
        return _check(criterion, "turnover", "insufficient_data",
                      f"Needs {years} financial years of turnover; on record: {on_record}.", [r["ref"] for r in rows])
    newest_allowed = _fy_start(financial_year(closing)) - 1  # the last completed FY before closing
    if _fy_start(rows[0]["financial_year"]) < newest_allowed - 1:
        return _check(criterion, "turnover", "insufficient_data",
                      f"The latest turnover on record is {rows[0]['financial_year']}; the tender will expect figures up to "
                      f"{newest_allowed}-{(newest_allowed + 1) % 100:02d} or the year before.", [r["ref"] for r in rows])
    amounts = [_money(r["amount_inr"]) or Decimal(0) for r in rows]
    average = sum(amounts) / len(amounts)
    unconfirmed = [r["financial_year"] for r in rows if r["status"] != "confirmed"]
    refs = [r["ref"] for r in rows]
    figures = ", ".join(f"{r['financial_year']}: ₹{r['amount_inr']}" for r in rows)
    if criterion["category"] == "average_turnover":
        ok = average >= required
        detail = f"Average of {figures} = ₹{average:.2f} vs required ₹{required}."
    else:
        each = all(a >= required for a in amounts)
        some = any(a >= required for a in amounts)
        if each != some:  # passes in some years only: depends on "in each year" vs "in any year"
            return _check(criterion, "turnover", "insufficient_data",
                          f"{figures} vs ₹{required}: met in some years only; the clause's wording decides.", refs,
                          computed={"average": str(round(average, 2)), "required": str(required)})
        ok = each
        detail = f"{figures} vs required ₹{required} per year."
    if unconfirmed:
        detail += f" Figures for {', '.join(unconfirmed)} were read from documents and not yet confirmed by a person."
    return _check(criterion, "turnover", "pass" if ok else "fail", detail, refs,
                  computed={"average": str(round(average, 2)), "required": str(required)}, unconfirmed=bool(unconfirmed))


def registration_checks(criterion: dict, knowledge: dict) -> list[dict]:
    profile = {p["field"]: p for p in knowledge.get("profile", [])}
    docs = knowledge.get("documents", [])
    checks = []
    for label, pattern, field, types in REGISTRATIONS:
        if not pattern.search(criterion["text"]):
            continue
        matching = [d for d in docs if d["type"] in types]
        usable = [d for d in matching if d["status"] in ("valid", "no_expiry_recorded")]
        refs = [d["ref"] for d in usable] + ([f"profile.{field}"] if field in profile else [])
        if usable:
            checks.append(_check(criterion, "registration", "pass", f"{label}: {', '.join(d['title'] for d in usable)} in the library.", refs))
        elif matching:
            states = ", ".join(f"{d['title']} ({d['status'].replace('_', ' ')})" for d in matching)
            checks.append(_check(criterion, "registration", "fail", f"{label}: only {states}.", [d["ref"] for d in matching]))
        elif field in profile:
            checks.append(_check(criterion, "registration", "insufficient_data",
                                 f"{label}: number on the profile, but no certificate in the library to submit.", refs))
        else:
            checks.append(_check(criterion, "registration", "fail", f"{label}: nothing on record."))
    return checks


def _as_date(value) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def past_works_check(criterion: dict, works: list[dict], closing: date) -> dict:
    """Count the company's past works that meet the criterion's value and period. Whether a work is of "similar
    nature" is a reading of its scope, left to the AI: a pass here means the numbers are met."""
    needed = criterion.get("project_count") or 1
    threshold = _money(criterion.get("amount_inr")) if criterion.get("amount_inr") else None
    if threshold is None and re.search(r"%|per\s*cent", criterion["text"]):
        return _check(criterion, "similar_work", "insufficient_data",
                      f"The threshold is a share of the estimated cost; compare the {len(works)} past work(s) by hand.",
                      [w["ref"] for w in works])
    years = criterion.get("period_years") or 0
    since = closing.replace(year=closing.year - years) if years else None
    qualifying, unknown = [], []
    for w in works:
        value = _money(w.get("completed_value_inr") or w.get("order_value_inr") or "")
        when = _as_date(w.get("completion_date")) or _as_date(w.get("order_date"))
        if (threshold and value is None) or (since and when is None):
            unknown.append(w)
        elif (not threshold or value >= threshold) and (not since or when >= since):
            qualifying.append(w)
    refs = [w["ref"] for w in qualifying + unknown]
    rule = (f"{needed} work(s)" + (f" of at least ₹{threshold}" if threshold else "")
            + (f" since {since.isoformat()}" if since else ""))
    listed = "; ".join(f"{w.get('client') or '?'}: ₹{w.get('completed_value_inr') or w.get('order_value_inr') or '?'}"
                       for w in qualifying[:5])
    if len(qualifying) >= needed:
        return _check(criterion, "similar_work", "pass",
                      f"{len(qualifying)} past work(s) meet {rule} ({listed}); whether they are of similar nature is a "
                      "judgement on their scope.", [w["ref"] for w in qualifying])
    if unknown:
        return _check(criterion, "similar_work", "insufficient_data",
                      f"{len(qualifying)} past work(s) meet {rule}; {len(unknown)} lack a value or date.", refs)
    return _check(criterion, "similar_work", "fail", f"No past works on the profile meet {rule}.", refs)


def experience_check(criterion: dict, knowledge: dict, closing: date | None = None) -> dict:
    works = knowledge.get("past_works", [])
    if works:
        return past_works_check(criterion, works, closing or date.today())
    records = knowledge.get("experience_records", [])
    needed = criterion.get("project_count") or 0
    if not records:
        return _check(criterion, "similar_work", "insufficient_data",
                      "No past works on the profile and no work orders or experience certificates in the library.")
    detail = f"{len(records)} work order / experience document(s) in the library"
    detail += f" (the criterion asks for {needed})." if needed else "."
    detail += " Their values and scope must be compared with the criterion."
    # Never "pass" or "fail" here: the library may be incomplete and project values aren't read yet.
    return _check(criterion, "similar_work", "insufficient_data", detail, [r["ref"] for r in records])


def exemption_checks(exemptions: list[dict], knowledge: dict) -> list[dict]:
    """For each exemption clause: is it verified in the documents, and does the company hold the registration it
    needs (valid on the closing date)? Supported is not applied: its limits still need reading."""
    docs = knowledge.get("documents", [])
    profile = {p["field"] for p in knowledge.get("profile", [])}
    udyam = [d for d in docs if d["type"] == "MSME/Udyam certificate" and d["status"] in ("valid", "no_expiry_recorded")]
    out = []
    for n, ex in enumerate(exemptions):
        clause_ok = (ex.get("evidence") or {}).get("status") == "verified"
        if ex.get("beneficiary") == "startup":
            has, refs, what = False, [], "No DPIIT startup recognition is recorded in the company's documents."
        else:
            has = bool(udyam)
            refs = [d["ref"] for d in udyam] + (["profile.udyam"] if "udyam" in profile else [])
            what = (f"Udyam certificate: {', '.join(d['title'] for d in udyam)}." if udyam else
                    "Udyam number on the profile but no valid Udyam certificate in the library." if "udyam" in profile else
                    "No Udyam registration on record.")
        result = "pass" if clause_ok and has else "fail" if not has else "insufficient_data"
        detail = (f"Exemption from {ex.get('applies_to')} for {ex.get('beneficiary')}: clause "
                  f"{'verified' if clause_ok else 'NOT verified'} in the documents. {what}")
        if ex.get("conditions"):
            detail += f" Stated conditions: {ex['conditions']}"
        out.append(_check(None, "exemption", result, detail, refs, exemption_index=n, applies_to=ex.get("applies_to")))
    return out


def deterministic_checks(tender: Tender, criteria: list[dict], knowledge: dict, exemptions: list[dict]) -> list[dict]:
    now = datetime.now(IST)
    closing = tender.closing_at.astimezone(IST).date() if tender.closing_at else now.date()
    checks: list[dict] = []
    if tender.closing_at is None:
        checks.append(_check(None, "deadline", "insufficient_data", "The closing date is not known."))
    elif tender.closing_at < now:
        checks.append(_check(None, "deadline", "fail", f"The tender closed on {tender.closing_at.astimezone(IST):%d-%m-%Y %H:%M}."))
    else:
        days = (tender.closing_at - now).days
        checks.append(_check(None, "deadline", "info", f"{days} day(s) to closing ({tender.closing_at.astimezone(IST):%d-%m-%Y %H:%M} IST)."))
    for c in criteria:
        if c["category"] in ("turnover", "average_turnover"):
            checks.append(turnover_check(c, knowledge.get("turnover", []), closing))
        elif c["category"] in ("registration", "certification", "msme_startup"):
            checks += registration_checks(c, knowledge)
        elif c["category"] == "similar_work":
            checks.append(experience_check(c, knowledge, closing))
        elif c["category"] == "net_worth":
            checks.append(_check(c, "net_worth", "insufficient_data", "Net worth is not recorded in the company's data."))
    for doc in knowledge.get("documents", []):
        if doc["status"] in ("expired", "expires_before_closing"):
            checks.append(_check(None, "document_validity", "info",
                                 f"{doc['title']} ({doc['type']}) is {doc['status'].replace('_', ' ')} (valid until {doc['valid_until']}).",
                                 [doc["ref"]]))
    checks += exemption_checks(exemptions, knowledge)
    return checks
