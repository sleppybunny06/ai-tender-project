"""Bid Response Intelligence: Claude drafts the narrative parts of a bid — company introduction, technical approach,
methodology, relevant experience, resource deployment, compliance statements, undertakings — from the tender's
requirements and the company's records, and from the company's previously approved (final) bid documents.

Every paragraph cites the records it rests on (`fact_refs`). Before the draft is kept (`hold_to_evidence`):
- a cited record that doesn't exist is dropped; a paragraph that states figures not in its cited records is replaced
  by a blank for the team to fill;
- a paragraph citing only expired documents is marked to be updated;
- what Claude couldn't support is listed as input the team must give.
The draft is a normal bid document (source "ai"): edited, finalised and downloaded like any other.
"""

import json
import uuid
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.client import structured
from app.ai.company_knowledge import company_knowledge, resolve
from app.ai.context import tender_brief
from app.ai.evidence import fence
from app.drafting.ai_draft import invented_figures
from app.drafting.fill import BLANK, LABELS, model_context
from app.models import BidDocument, Tender

SectionKind = Literal[
    "company_introduction", "technical_approach", "methodology", "relevant_experience", "resource_deployment",
    "compliance_statement", "undertakings",
]
SECTION_TITLES = {
    "company_introduction": "Company introduction",
    "technical_approach": "Technical approach",
    "methodology": "Project methodology",
    "relevant_experience": "Relevant project experience",
    "resource_deployment": "Resource deployment plan",
    "compliance_statement": "Technical compliance statement",
    "undertakings": "Undertakings and declarations",
}
APPROVED_EXCERPT_CHARS = 1500

SYSTEM = """You write sections of a technical bid for an Indian company bidding for a government tender, the way \
an experienced bid writer would: formal, specific to this tender's scope and requirements, no marketing fluff.

You get <tender> (its details, requirements and analysis), <company> (the company's records, every item with a \
`ref`), <approved> (earlier bid documents the company finalised, each with a `ref`; reuse their wording where it \
fits, but only facts that the company records still support), and <facts> (profile and tender values with refs).

Rules:
- Every factual claim about the company (name, registrations, years in business, turnover, projects, clients, \
certifications, staff, equipment) must come from the given records, and the paragraph's fact_refs must list them \
exactly as given. Never invent a project, client, figure, certification, person or capability.
- Do not present an expired document (status expired / expires_before_closing) as current.
- Where a section needs facts the records don't give (team CVs, equipment lists, project values, a work \
schedule), write the paragraph with ______________________ in place of the fact and say in needs_input what the \
team must provide.
- Methodology and approach may describe how the work will be done, based on the tender's scope; don't promise \
anything the tender doesn't ask for, and don't make legal or financial commitments.
- Undertakings: only those the tender asks for, worded as the tender requires, for the authorised signatory to \
sign; never state that something has been done or is true unless the records show it.

Each section: heading, paragraphs (each with text, fact_refs, needs_input — "" if none). inputs_needed: \
everything the team must supply before this can be submitted."""


class AiParagraph(BaseModel):
    text: str
    fact_refs: list[str]
    needs_input: str


class AiSection(BaseModel):
    kind: SectionKind
    heading: str
    paragraphs: list[AiParagraph]


class AiBidResponse(BaseModel):
    title: str
    sections: list[AiSection]
    inputs_needed: list[str]


class BidResponseIn(BaseModel):
    sections: list[SectionKind] = Field(min_length=1, max_length=7)
    instructions: str = Field(default="", max_length=2000)


async def approved_documents(session: AsyncSession, company_id: uuid.UUID, exclude_tender: uuid.UUID | None) -> list[dict]:
    rows = await session.scalars(
        select(BidDocument)
        .where(BidDocument.company_id == company_id, BidDocument.status == "final", BidDocument.removed_at.is_(None))
        .order_by(BidDocument.updated_at.desc())
        .limit(8)
    )
    return [
        {"ref": f"bid.{d.id}", "title": d.title, "finalised": d.updated_at.date().isoformat() if d.updated_at else None,
         "same_tender": d.tender_id == exclude_tender, "excerpt": d.body[:APPROVED_EXCERPT_CHARS]}
        for d in rows if d.company_id == company_id
    ]


def _source(ref: str, knowledge: dict, approved: dict[str, dict], ctx: dict[str, str | None]) -> dict | None:
    if ref.startswith("bid."):
        doc = approved.get(ref)
        return {"source": "approved_bid_document", "ref": ref, "title": doc["title"], "finalised": doc["finalised"]} if doc else None
    if ref.startswith("ctx."):
        value = ctx.get(ref[4:])
        return {"source": "profile", "ref": ref, "label": LABELS.get(ref[4:], ref[4:]), "value": value} if value else None
    return resolve(knowledge, ref)


def hold_to_evidence(ai: AiBidResponse, knowledge: dict, approved: list[dict], ctx: dict[str, str | None]) -> tuple[str, list[str], list[dict]]:
    """(body markup, inputs needed, evidence per paragraph)."""
    by_ref = {a["ref"]: a for a in approved}
    lines = [f"# {ai.title.strip() or 'Technical bid'}", ""]
    inputs = [i for i in ai.inputs_needed if i.strip()]
    evidence = []
    for s_index, section in enumerate(ai.sections):
        lines += [f"## {section.heading.strip() or SECTION_TITLES[section.kind]}", ""]
        for p_index, p in enumerate(section.paragraphs):
            sources = [src for r in p.fact_refs if (src := _source(r, knowledge, by_ref, ctx)) is not None]
            dropped = [r for r in p.fact_refs if _source(r, knowledge, by_ref, ctx) is None]
            text, status = p.text.strip(), "supported" if sources else "general"
            bad = invented_figures(text, json.dumps(sources, ensure_ascii=False, default=str), *(str(v) for v in ctx.values() if v))
            if p.fact_refs and not sources:
                text, status = f"{BLANK} (to be written by the team: the draft cited company records that don't exist)", "unsupported"
                inputs.append(f"{section.heading}: paragraph {p_index + 1} must be written from the company's own records.")
            elif bad:
                text, status = f"{BLANK} (to be written by the team: the draft stated figures not in the company's records)", "unsupported"
                inputs.append(f"{section.heading}: paragraph {p_index + 1} needs figures from the team ({', '.join(bad[:3])} could not be traced).")
            elif sources and all(src.get("status") in ("expired", "expires_before_closing") for src in sources):
                text += " [Update before use: it cites only expired documents.]"
                status = "outdated"
            if p.needs_input.strip():
                inputs.append(f"{section.heading}: {p.needs_input.strip()}")
            lines += [text, ""]
            evidence.append({"section": s_index, "paragraph": p_index, "status": status, "sources": sources, "dropped_refs": dropped})
    lines += ["[[signature]]"]
    return "\n".join(lines), list(dict.fromkeys(inputs))[:40], evidence


async def draft_bid_response(session: AsyncSession, tender: Tender, request: BidResponseIn, ctx: dict[str, str | None]) -> tuple[AiBidResponse, str, list[str], list[dict]]:
    knowledge = await company_knowledge(session, tender.company_id, closing_at=tender.closing_at)
    approved = await approved_documents(session, tender.company_id, tender.id)
    brief = await tender_brief(session, tender)
    analysis = ((tender.ai or {}).get("reading") or {}).get("analysis") or {}
    tender_data = {**brief, "findings": analysis.get("findings", []), "criteria": analysis.get("criteria", [])}
    facts = [{"ref": f"ctx.{k}", "label": LABELS.get(k, k), "value": v} for k, v in model_context(ctx).items()
             if not k.startswith("company.bank") and k != "company.pan"]
    wanted = ", ".join(f"{k} ({SECTION_TITLES[k]})" for k in request.sections)
    content = [
        {"type": "text", "text": f"<tender>\n{fence(json.dumps(tender_data, ensure_ascii=False, default=str))}\n</tender>"},
        {"type": "text", "text": f"<company>\n{json.dumps(knowledge, ensure_ascii=False, default=str)}\n</company>\n"
                                 f"<approved>\n{fence(json.dumps(approved, ensure_ascii=False, default=str))}\n</approved>\n"
                                 f"<facts>\n{json.dumps(facts, ensure_ascii=False, default=str)}\n</facts>"},
        {"type": "text", "text": f"Write these sections, in this order: {wanted}."
                                 + (f"\nThe team's instructions (follow them unless they conflict with the rules): {request.instructions}"
                                    if request.instructions.strip() else "")},
    ]
    ai = await structured(SYSTEM, content, AiBidResponse)
    body, inputs, evidence = hold_to_evidence(ai, knowledge, approved, ctx)
    return ai, body, inputs, evidence
