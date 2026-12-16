"""Eligibility Intelligence: the bid/no-bid assessment of one tender, and relevance ranking of new tenders.

The assessment compares each eligibility criterion of the tender with the company's evidence:

1. The criteria come from the tender's live eligibility items (the team's edits included), structured by the AI
   reading when there is one (app/ai/eligibility_checks.py::tender_criteria), each with its checked tender source.
2. The company's evidence pack (app/ai/company_knowledge.py) gives every record a `ref` and a trust status.
3. Python computes what it can (turnover maths, validity on the closing date, registrations, exemption support,
   the deadline) — app/ai/eligibility_checks.py.
4. Claude interprets each criterion's wording against the evidence and the checks, and explains.
5. Guardrails (`apply_guardrails`) then hold the answer to the evidence: no COMPLIANT without a company record that
   exists, a failed backend check is never overruled by Claude, an exemption counts only when its clause is verified
   and the registration is on record, and the recommendation can't be BID while a hard criterion is unresolved.

Results are kept on Tender.ai so they are paid for once and shown to everyone; an assessment is reused while its
inputs are unchanged. The stored shape keeps the fields the web app reads (verdict, fit_score, summary, strengths,
gaps, missing_documents, questions_for_authority, next_steps) and adds criteria, checks and overrides.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.client import ai_enabled, ai_operation, model_for, note_reuse, structured
from app.ai.company_knowledge import company_knowledge, resolve
from app.ai.context import company_brief, tender_brief, tender_row
from app.ai.eligibility_checks import deterministic_checks, tender_criteria
from app.jobs.queue import enqueue
from app.models import Job, Tender

JOB_KIND_RANK = "ai_rank"
RANK_BATCH = 40
PROMPT_VERSION = "assessment-v2"

Status = Literal["COMPLIANT", "NON_COMPLIANT", "PARTIALLY_COMPLIANT", "NEEDS_VERIFICATION", "MISSING_INFORMATION"]
Recommendation = Literal["BID", "NO_BID", "REVIEW"]
RANK = {"NO_BID": 0, "REVIEW": 1, "BID": 2}

ASSESS_SYSTEM = """You are the eligibility reviewer for an Indian company deciding whether to bid for a \
government tender. You get, inside <data>:
- tender: its details, required documents (with whether the library has each), annexures, AI summary and risks;
- criteria: the tender's eligibility criteria, numbered by `index`, each with its category, whether it is hard \
(disqualifying), threshold, years, project count and its tender source;
- exemptions: MSE/startup exemption clauses found in the tender, with their stated conditions;
- checks: results the backend computed itself (turnover arithmetic, document validity on the closing date, \
registrations on record, exemption support, deadline). They are authoritative for the numbers and dates;
- company: the company's records. Every item has a `ref` and a status: confirmed (kept by a person), extracted \
(read by the app from a company document, not yet confirmed by a person), conflicting, valid / expired / \
expires_before_closing / no_expiry_recorded (documents), and missing_standard_documents.

Assess EVERY criterion (one entry per index) with a status:
- COMPLIANT: the company's records show it is met. Cite the supporting records in company_refs (refs exactly as \
given). Never COMPLIANT without a supporting ref.
- NON_COMPLIANT: the records show it is not met (amount below the threshold, registration absent, document expired).
- PARTIALLY_COMPLIANT: part is met (e.g. 2 of 3 projects, some years).
- NEEDS_VERIFICATION: evidence exists but is unconfirmed, conflicting, or the clause's wording is unclear.
- MISSING_INFORMATION: the records don't say (no turnover figures, no experience values, no net worth).
A missing document is never compliant. Extracted values count as evidence but say they are unconfirmed.

Exemptions: never assume an MSE or startup exemption applies. Rely on one (relies_on_exemption=true) only when \
the exemptions list has the clause for that requirement, the checks show the company holds the qualifying \
registration, and the clause's conditions don't exclude this tender; say which clause and what remains to confirm.

recommendation: BID when every hard criterion is COMPLIANT (or easily fixed before closing), NO_BID when a hard \
criterion can't be met in time, REVIEW when it hinges on facts not in the records. fit_score 0-100 for how well \
the tender fits the company's business and capacity. Explanations: short, concrete, with numbers, document \
names and pages. action_required: what the team must do ("" if nothing). missing_documents: documents the bid \
needs that the library lacks or that are expired. questions_for_authority: real ambiguities worth a pre-bid query."""

RANK_SYSTEM = """You sort new government tenders for an Indian company by how likely it is to bid. \
You get the company (profile, document library, watch list: the keywords and organisations it \
follows describe what it sells) and a list of tenders. Score each 0-100: 80+ squarely its line of \
business, 50-79 related or partly in scope, below 50 not its business. reason: one short line. \
Return every tender id given, once."""


class CriterionAssessment(BaseModel):
    criterion_index: int
    status: Status
    company_evidence: str
    company_refs: list[str]
    explanation: str
    risk: Literal["high", "medium", "low"]
    action_required: str
    relies_on_exemption: bool


class Assessment(BaseModel):
    recommendation: Recommendation
    fit_score: int = Field(ge=0, le=100)
    summary: str
    criteria: list[CriterionAssessment]
    strengths: list[str]
    missing_documents: list[str]
    questions_for_authority: list[str]
    next_steps: list[str]


class Relevance(BaseModel):
    tender_id: str
    score: int = Field(ge=0, le=100)
    reason: str


class Ranking(BaseModel):
    tenders: list[Relevance]


def _stamp() -> str:
    return datetime.now(UTC).isoformat()


# --- guardrails ---------------------------------------------------------------------------------

_EXEMPTION_FOR = {"turnover": "turnover", "average_turnover": "turnover", "similar_work": "experience"}


def _check_outcome(checks: list[dict]) -> str | None:
    results = {c["result"] for c in checks}
    if "fail" in results:
        return "fail"
    if "insufficient_data" in results:
        return "insufficient_data"
    return "pass" if "pass" in results else None


def apply_guardrails(ai: Assessment, criteria: list[dict], checks: list[dict], knowledge: dict) -> dict:
    """Claude's assessment held to the evidence. Returns {criteria, recommendation, overrides}."""
    overrides: list[str] = []
    by_index = {c.criterion_index: c for c in ai.criteria}
    exemption_ok = {c.get("applies_to") for c in checks if c["kind"] == "exemption" and c["result"] == "pass"}
    out = []
    for crit in criteria:
        own_checks = [c for c in checks if c["criterion_index"] == crit["index"]]
        outcome = _check_outcome(own_checks)
        a = by_index.get(crit["index"])
        if a is None:
            status, explanation, refs, evidence, risk, action, exempt = (
                "NEEDS_VERIFICATION", "Not assessed by the AI; check it by hand.", [], "", "medium", "Check this criterion.", False)
            overrides.append(f"Criterion {crit['index']} was not assessed by the AI.")
        else:
            status, explanation, refs = a.status, a.explanation, a.company_refs
            evidence, risk, action, exempt = a.company_evidence, a.risk, a.action_required, a.relies_on_exemption
        sources = [s for r in refs if (s := resolve(knowledge, r)) is not None]
        invented = [r for r in refs if resolve(knowledge, r) is None]
        if invented:
            overrides.append(f"Criterion {crit['index']}: dropped company sources that don't exist ({', '.join(invented)}).")

        def lower(to: str, why: str) -> None:
            nonlocal status, risk
            overrides.append(f"Criterion {crit['index']}: {status} → {to}: {why}")
            status, risk = to, "high" if to == "NON_COMPLIANT" else max(risk, "medium", key=["low", "medium", "high"].index)

        if status == "COMPLIANT" and exempt:
            if _EXEMPTION_FOR.get(crit["category"], "other") not in exemption_ok:
                lower("NEEDS_VERIFICATION", "the exemption it relies on is not verified for this company.")
        elif status == "COMPLIANT" and outcome == "fail":
            lower("NON_COMPLIANT", "the backend check failed (" + "; ".join(c["detail"] for c in own_checks if c["result"] == "fail") + ")")
        elif status == "COMPLIANT" and outcome == "insufficient_data":
            lower("NEEDS_VERIFICATION", "the backend could not confirm it (" + "; ".join(
                c["detail"] for c in own_checks if c["result"] == "insufficient_data") + ")")
        if status == "COMPLIANT" and not sources:
            lower("NEEDS_VERIFICATION", "no company record supports it.")
        if status == "COMPLIANT" and any(s.get("status") in ("expired", "expires_before_closing") for s in sources) \
                and not any(s.get("status") in ("valid", "no_expiry_recorded", "confirmed", "extracted") for s in sources):
            lower("NEEDS_VERIFICATION", "its only supporting documents are expired or expire before closing.")
        out.append({
            "index": crit["index"], "requirement": crit["text"], "category": crit["category"], "hard": crit["hard"],
            "tender_source": crit["evidence"], "status": status, "company_evidence": evidence,
            "company_sources": sources, "explanation": explanation, "risk": risk, "action_required": action,
            "relies_on_exemption": exempt, "checks": own_checks,
        })

    computed = "BID"
    hard = [c for c in out if c["hard"]]
    if any(c["status"] == "NON_COMPLIANT" for c in hard):
        computed = "NO_BID"
    elif any(c["status"] != "COMPLIANT" for c in hard) or not criteria:
        computed = "REVIEW"
    if any(c["kind"] == "deadline" and c["result"] == "fail" for c in checks):
        computed = "NO_BID"
    recommendation = min(ai.recommendation, computed, key=RANK.get)
    if recommendation != ai.recommendation:
        why = ("the tender has closed" if computed == "NO_BID" and any(c["kind"] == "deadline" and c["result"] == "fail" for c in checks)
               else "a hard criterion is not met" if computed == "NO_BID"
               else "no eligibility criteria were read" if not criteria
               else "not every hard criterion is shown to be met")
        overrides.insert(0, f"Recommendation {ai.recommendation} → {recommendation}: {why}.")
    return {"criteria": out, "recommendation": recommendation, "overrides": overrides}


# --- assessment ---------------------------------------------------------------------------------


def _key(data: dict, model: str) -> str:
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(f"{PROMPT_VERSION}\x00{model}\x00{ASSESS_SYSTEM}\x00{raw}".encode()).hexdigest()


async def assessment_inputs(session: AsyncSession, tender: Tender) -> dict:
    """Everything the assessment is based on (also what decides whether a stored one can be reused)."""
    analysis = ((tender.ai or {}).get("reading") or {}).get("analysis") or {}
    criteria = await tender_criteria(session, tender)
    knowledge = await company_knowledge(session, tender.company_id, closing_at=tender.closing_at)
    exemptions = analysis.get("exemptions", [])
    checks = deterministic_checks(tender, criteria, knowledge, exemptions)
    brief = await tender_brief(session, tender)
    brief.pop("eligibility", None)  # given as `criteria`
    return {"tender": brief, "criteria": criteria, "exemptions": exemptions, "checks": checks, "company": knowledge}


async def assess_tender(session: AsyncSession, tender: Tender, *, force: bool = True, user_id: uuid.UUID | None = None) -> dict:
    """Assess the tender, store the result on it (the caller commits), and return it. With force=False a stored
    assessment whose inputs are unchanged is returned without calling Claude."""
    data = await assessment_inputs(session, tender)
    model = model_for("assess")
    key = _key(data, model)
    stored = (tender.ai or {}).get("assessment") or {}
    async with ai_operation(session, "assess", company_id=tender.company_id, tender_id=tender.id, user_id=user_id):
        if not force and stored.get("input_key") == key:
            note_reuse(stored.get("model"))
            return {**stored, "reused": True}
        content = f"<data>\n{json.dumps(data, ensure_ascii=False, default=str)}\n</data>\nAssess this tender for the company."
        ai = await structured(ASSESS_SYSTEM, content, Assessment)
    held = apply_guardrails(ai, data["criteria"], data["checks"], data["company"])
    summary = ai.summary
    if held["recommendation"] != ai.recommendation:
        summary = f"{held['overrides'][0]} {summary}"
    gaps = [
        {"criterion": c["requirement"], "issue": f"{c['status'].replace('_', ' ').title()}: {c['explanation']}",
         "fix": c["action_required"] or "Confirm with the documents."}
        for c in held["criteria"] if c["status"] != "COMPLIANT"
    ]
    result = {
        "verdict": held["recommendation"].lower(), "recommendation": held["recommendation"],
        "ai_recommendation": ai.recommendation, "fit_score": ai.fit_score, "summary": summary,
        "strengths": ai.strengths, "gaps": gaps, "missing_documents": ai.missing_documents,
        "questions_for_authority": ai.questions_for_authority, "next_steps": ai.next_steps,
        "criteria": held["criteria"], "checks": data["checks"], "overrides": held["overrides"],
        "company_conflicts": data["company"].get("conflicts", []),
        "model": model, "at": _stamp(), "input_key": key, "prompt_version": PROMPT_VERSION,
    }
    tender.ai = {**(tender.ai or {}), "assessment": result}
    return result


# --- ranking ------------------------------------------------------------------------------------


async def rank_new_tenders(session: AsyncSession, company_id: uuid.UUID, limit: int = 120) -> int:
    """Score the company's new tenders that have no relevance yet. Returns how many were scored."""
    pending = list(
        await session.scalars(
            select(Tender)
            .where(Tender.company_id == company_id, Tender.status == "new", ~Tender.ai.has_key("relevance"))
            .order_by(Tender.created_at.desc())
            .limit(limit)
        )
    )
    if not pending:
        return 0
    company = await company_brief(session, company_id)
    await session.commit()  # no transaction held open across the API calls
    scored = 0
    for start in range(0, len(pending), RANK_BATCH):
        batch = {str(t.id): t for t in pending[start:start + RANK_BATCH]}
        rows = [
            {k: v for k, v in tender_row(t).items() if k in ("id", "title", "authority", "department", "category", "location", "value_inr")}
            for t in batch.values()
        ]
        content = (
            f"<company>\n{json.dumps(company, ensure_ascii=False, default=str)}\n</company>\n"
            f"<tenders>\n{json.dumps(rows, ensure_ascii=False, default=str)}\n</tenders>"
        )
        async with ai_operation(session, "rank", company_id=company_id):
            ranking = await structured(RANK_SYSTEM, content, Ranking)
        for r in ranking.tenders:
            tender = batch.get(r.tender_id)
            if tender is not None:
                tender.ai = {**(tender.ai or {}), "relevance": {"score": r.score, "reason": r.reason, "at": _stamp()}}
                scored += 1
        await session.commit()
    return scored


async def queue_ranking(session: AsyncSession, company_id: uuid.UUID) -> None:
    """Queue a ranking job unless AI is off or one is already waiting. Flushes; the caller commits."""
    if not ai_enabled():
        return
    waiting = await session.scalar(
        select(Job.id).where(Job.kind == JOB_KIND_RANK, Job.status == "queued", Job.payload["company_id"].astext == str(company_id))
    )
    if waiting is None:
        await enqueue(session, JOB_KIND_RANK, {"company_id": str(company_id)})
