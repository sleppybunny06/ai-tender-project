"""Annexure Intelligence: Claude fills in, and analyses field by field, a form from a tender (an annexure, appendix,
proforma or format) for the bidding company.

Filling (`fill_form_with_ai`): known labels ("Name of the bidder : ____") are filled by the rules first
(fill.fill_form_text, deterministic); Claude then writes the whole form out, completing what needs reading or
judgement from the same facts. Its draft is checked before it is kept (`check_fill`): the form's own wording must
survive, and every figure in the draft must come from the form itself or the company/tender facts. A draft that
fails is rejected (AiError) and the caller falls back to the rules' copy.

Analysis (`analyse_form`): every field of the form with what it asks, the suggested response, the facts it rests
on (each resolved to a real record), whether it needs a person's input or approval, and what is missing. A
response is kept only when its sources exist and its figures appear in them; declarations, signatures, prices and
legal commitments are never answered on the company's behalf.

Without AI, the form is copied from the tender and its "Label : ____" lines are filled by rules (fill.fill_form_text).
"""

import json
import re
from typing import Literal

from pydantic import BaseModel

from app.ai.client import AiError, structured
from app.ai.company_knowledge import resolve
from app.ai.evidence import fence
from app.drafting.fill import BLANK, LABELS, fill_form_text, model_context
from app.reading.numbers import parse_inr

SYSTEM = """You prepare bid documents for an Indian company bidding in government tenders. You are given one form \
copied from a tender document (an annexure, appendix, proforma or format; the text may come from OCR), the \
company's details and the tender's details as JSON. Some "Label: value" lines were already filled from the \
company's records; keep those values.

Write the form out completely, filled in for this company:
- Keep the form's own title, wording, numbering, tables and order. Do not summarise, shorten or reword it, and do \
not add clauses it doesn't have. You may fix obvious OCR spacing only.
- Fill every field you can from the JSON: the bidder's name, address, registrations, contacts, bank details, \
signatory, the tender's reference, title and authority, today's date and place.
- Where the form asks for something the JSON doesn't give (an experience list, turnover figures, prices, a stamp \
paper number, a choice the bidder must make), leave exactly ______________________ there. Never invent facts, \
numbers, names, projects or amounts, and never write a figure that is not in the form or the JSON.
- Do not tick, choose or answer declarations, undertakings or options on the company's behalf unless the JSON \
says so; leave them for the signatory.
- Write "I/We" statements in the company's name. Keep instructions meant for the bidder ("to be submitted on \
letterhead") out of the filled form.

Markup for `body`: "# " for the title, "## " for subheadings; a blank line between paragraphs (single line breaks \
are kept); tables as rows of "| cell | cell |" with the header row first; put the line [[signature]] where the \
signatory signs (it prints the company name, signature, name, designation, date and place, so don't repeat those \
around it).

`missing`: short names of the fields you had to leave blank."""

ANALYSE_SYSTEM = """You analyse one form copied from an Indian government tender (an annexure, appendix, proforma \
or format; the text may come from OCR) so a bid team can complete it accurately. You get the form and <facts>: \
company and tender facts, each with a `ref`.

List every field the form asks the bidder to complete, in the form's order: labelled blanks, table columns to \
fill (one field per column per row the bidder fills), questions, choices, declarations to affirm, and the \
signature/stamp area. For each:
- field_id: the form's own numbering ("3", "4(b)", "Table 1 row 2: Value") or a short position label.
- question: the label or question exactly as the form words it.
- kind: company_fact (name, address, registration numbers, contacts, bank, signatory), tender_fact (reference, \
title, authority, EMD), date_place, financial (turnover, net worth, amounts), experience (past projects), \
technical (compliance with specifications, methodology), declaration (an undertaking or affirmation), choice \
(tick / select), signature (signature, stamp, seal), other.
- fact_refs: the refs from <facts> the answer rests on (exactly as given). Empty if none.
- suggested_response: the answer, taken only from the referenced facts. "" when the facts don't support an \
answer, and always "" for declarations, choices, signatures and prices: those are the signatory's to give.
- needs_reasoning: true when answering needs judgement beyond copying a value (technical compliance, \
methodology, matching experience to the scope).
- missing: what information or document is needed to answer ("" if nothing).
- critical: true for declarations, legal commitments, financial figures, prices and anything signed.

Also: title (the form's title), instructions (instructions to the bidder, verbatim, short), declarations \
(each declaration or undertaking sentence the signatory makes, verbatim). Never invent facts or figures."""

FieldKind = Literal[
    "company_fact", "tender_fact", "date_place", "financial", "experience", "technical", "declaration", "choice",
    "signature", "other",
]
NEVER_ANSWERED = {"declaration", "choice", "signature"}
CRITICAL_KINDS = {"declaration", "financial", "signature", "choice"}


class AiFilledForm(BaseModel):
    title: str
    body: str
    missing: list[str]


class AiFormField(BaseModel):
    field_id: str
    question: str
    kind: FieldKind
    fact_refs: list[str]
    suggested_response: str
    needs_reasoning: bool
    missing: str
    critical: bool


class AiFormAnalysis(BaseModel):
    title: str
    instructions: list[str]
    declarations: list[str]
    fields: list[AiFormField]


# --- checks -------------------------------------------------------------------------------------

_WORD = re.compile(r"[A-Za-z\u0900-\u097F]{3,}")
# A number as documents write it: 60,00,000 / 5033333.33 / 2.5 crore / 50 lakh.
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?(?:\s*(?:lakhs?|lacs?|crores?|cr\b))?", re.IGNORECASE)
MIN_WORDING_KEPT = 0.75


def _figures(text: str) -> set[str]:
    """The figures in a text (2+ digits) as plain whole numbers; amounts in lakh/crore converted to rupees."""
    out = set()
    for m in _NUMBER.finditer(text or ""):
        raw = m.group(0)
        whole = re.sub(r"\D", "", raw.split(".")[0])
        if re.search(r"[a-z]", raw, re.IGNORECASE) and (amount := parse_inr(raw)) is not None:
            out.add(str(int(amount)))
        elif len(whole) >= 2:
            out.add(whole)
    return out


def invented_figures(draft: str, *sources: str) -> list[str]:
    """Figures in `draft` that appear in none of `sources` (a draft may only repeat figures it was given)."""
    known: set[str] = set()
    for source in sources:
        known |= _figures(source)
    # Short values (a phone number, a registration number) may be re-spaced: "98765 43210" for "9876543210".
    compact = [re.sub(r"\D", "", s) for s in sources if s and len(s) <= 200]
    return sorted(f for f in _figures(draft) if f not in known and not (len(f) >= 3 and any(f in c for c in compact)))


def wording_kept(original: str, draft: str) -> float:
    words = [w.lower() for w in _WORD.findall(original)]
    if not words:
        return 1.0
    have = {w.lower() for w in _WORD.findall(draft)}
    return sum(w in have for w in words) / len(words)


def check_fill(original: str, draft: str, ctx: dict[str, str | None]) -> list[str]:
    """Why Claude's filled form can't be kept as it is ([] when it can)."""
    problems = []
    kept = wording_kept(original, draft)
    if kept < MIN_WORDING_KEPT:
        problems.append(f"only {kept:.0%} of the form's wording was kept")
    invented = invented_figures(draft, original, *[str(v) for v in ctx.values() if v])
    if invented:
        problems.append("figures not found in the form or the company's records: " + ", ".join(invented[:5]))
    return problems


# --- filling ------------------------------------------------------------------------------------


async def fill_form_with_ai(form_title: str, form_text: str, ctx: dict[str, str | None]) -> AiFilledForm:
    known = model_context(ctx)  # allowlisted; the PAN and account number only as tokens
    # Deterministic first: known labels from the records, filled with tokens where a protected value goes (the
    # real values are put back locally in the answer).
    prefilled, _ = fill_form_text(form_text, {**ctx, **{k: v for k, v in known.items() if v.startswith("[[")}})
    content = [
        {"type": "text", "text": f"<form title={json.dumps(form_title)}>\n{fence(prefilled)}\n</form>"},
        {"type": "text", "text": f"<details>\n{json.dumps(known, ensure_ascii=False, indent=1)}\n</details>\n\nFill in this form."},
    ]
    filled = await structured(SYSTEM, content, AiFilledForm)
    problems = check_fill(form_text, filled.body, ctx)
    if problems:
        raise AiError("the AI draft failed its checks (" + "; ".join(problems) + ")")
    return filled


# --- field-by-field analysis --------------------------------------------------------------------


def form_facts(ctx: dict[str, str | None], knowledge: dict) -> list[dict]:
    """The facts a form may be answered from, each with a ref: the drafting context (profile and tender values,
    deterministic) and the company's turnover, documents and their extracted facts."""
    facts = [{"ref": f"ctx.{k}", "label": LABELS.get(k, k), "value": v} for k, v in model_context(ctx).items()]
    facts += [{"ref": t["ref"], "label": f"Turnover {t['financial_year']}", "value": t["amount_inr"], "status": t["status"]}
              for t in knowledge.get("turnover", [])]
    facts += [{"ref": d["ref"], "label": f"{d['type']}: {d['title']}", "status": d["status"], "valid_until": d.get("valid_until"),
               "facts": d.get("facts", [])} for d in knowledge.get("documents", [])]
    return facts


def _resolve(ref: str, ctx: dict[str, str | None], knowledge: dict) -> dict | None:
    if ref.startswith("ctx."):
        key = ref[4:]
        value = ctx.get(key)
        return {"source": "tender" if key.startswith("tender.") else "profile", "ref": ref, "value": value,
                "label": LABELS.get(key, key)} if value not in (None, "") else None
    return resolve(knowledge, ref)


def review_fields(analysis: AiFormAnalysis, ctx: dict[str, str | None], knowledge: dict) -> list[dict]:
    """Each field with its response held to its sources: verified_fact (copied from a record), supported (drafted
    from records it cites), needs_input (left for a person), unsupported (Claude's answer dropped)."""
    out = []
    for f in analysis.fields:
        sources = [s for r in f.fact_refs if (s := _resolve(r, ctx, knowledge)) is not None]
        response, status, missing = f.suggested_response.strip(), "", f.missing.strip()
        ctx_values = [s for s in sources if s["ref"].startswith("ctx.")]
        if f.kind in NEVER_ANSWERED:
            response, status = "", "needs_input"
            missing = missing or ("The authorised signatory must sign." if f.kind == "signature"
                                  else "The authorised signatory must decide and confirm this.")
        elif f.kind in ("company_fact", "tender_fact", "date_place") and len(ctx_values) == 1 and not f.needs_reasoning:
            response, status = str(ctx_values[0]["value"]), "verified_fact"  # deterministic: the record's value
        elif not response:
            status = "needs_input"
        elif not sources:
            response, status = "", "unsupported"
            missing = missing or "No company record supports an answer."
        elif bad := invented_figures(response, *[json.dumps(s, ensure_ascii=False, default=str) for s in sources]):
            response, status = "", "unsupported"
            missing = missing or f"Figures {', '.join(bad[:3])} are not in the cited records."
        else:
            status = "supported"
        critical = f.critical or f.kind in CRITICAL_KINDS
        out.append({
            "field_id": f.field_id, "question": f.question, "kind": f.kind, "suggested_response": response,
            "sources": sources, "status": status, "missing": missing, "needs_reasoning": f.needs_reasoning,
            "critical": critical, "review_required": critical or status != "verified_fact",
            "blank": BLANK if not response else None,
        })
    return out


async def analyse_form(form_title: str, form_text: str, ctx: dict[str, str | None], knowledge: dict) -> dict:
    facts = form_facts(ctx, knowledge)
    content = [
        {"type": "text", "text": f"<form title={json.dumps(form_title)}>\n{fence(form_text)}\n</form>"},
        {"type": "text", "text": f"<facts>\n{json.dumps(facts, ensure_ascii=False, default=str)}\n</facts>\n\nAnalyse this form."},
    ]
    analysis = await structured(ANALYSE_SYSTEM, content, AiFormAnalysis)
    fields = review_fields(analysis, ctx, knowledge)
    return {
        "title": analysis.title or form_title, "instructions": analysis.instructions,
        "declarations": analysis.declarations, "fields": fields,
        "counts": {s: sum(f["status"] == s for f in fields) for s in ("verified_fact", "supported", "needs_input", "unsupported")},
    }
