"""The checker: runs after every step (and from a cron route) and says what isn't progressing correctly.

Each problem is {code, severity (error | warning), step, message, action}. Errors mean the annexure can't be
trusted or can't go on; warnings mean a person has something to do before submitting. Problems are stored in
`Annexure.checks`; timing problems (a step stuck or never started) are recomputed whenever the annexure is read,
because they appear without anything running.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.annexures import steps
from app.annexures.jobs import AFTER_STEP, JOB_KIND_ANNEXURE
from app.jobs.queue import enqueue
from app.models import Annexure, BidDocument

NOT_STARTED_AFTER = timedelta(minutes=5)
TIMING_CODES = ("stalled", "not_started")
REQUEUED_KEY = "_requeued"  # in Annexure.steps: the cron already restarted a stalled step once


def _problem(code: str, severity: str, step: str | None, message: str, action: str) -> dict:
    return {"code": code, "severity": severity, "step": step, "message": message, "action": action}


def _when(value) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _names(items: list[dict], limit: int = 6) -> str:
    """Attachments by the document they ask for, everything else by its label."""
    labels = [str((i.get("doc_type") if i.get("kind") == "attachment" else None) or i.get("label") or "item") for i in items]
    more = f" and {len(labels) - limit} more" if len(labels) > limit else ""
    return ", ".join(labels[:limit]) + more


def timing_problems(a: Annexure, now: datetime) -> list[dict]:
    problems = []
    previous_done: datetime | None = _when(a.created_at.isoformat()) if a.created_at else None
    for name in steps.STEPS:
        info = (a.steps or {}).get(name, {})
        state = info.get("state", "waiting")
        if state == "running":
            started = _when(info.get("started_at"))
            if started and now - started > timedelta(seconds=steps.STEP_LIMIT_SECONDS[name]):
                minutes = int((now - started).total_seconds() // 60)
                problems.append(_problem(
                    "stalled", "error", name, f"{steps.LABELS[name]} has been running for {minutes} minutes.",
                    "It is restarted once automatically; if it stays stuck, use \"Run again\".",
                ))
            return problems
        if state == "waiting":
            if previous_done and now - previous_done > NOT_STARTED_AFTER:
                problems.append(_problem(
                    "not_started", "error", name, f"{steps.LABELS[name]} hasn't started.",
                    "The background worker may be down; use \"Run again\" or check the worker.",
                ))
            return problems
        if state != "done":
            return problems
        previous_done = _when(info.get("finished_at"))
    return problems


def _step_problems(a: Annexure) -> list[dict]:
    problems = []
    for name in steps.STEPS:
        info = (a.steps or {}).get(name, {})
        state, message = info.get("state"), info.get("message") or ""
        if state == "failed":
            code = "render_failed" if name == "ready" else "failed"
            problems.append(_problem(code, "error", name, message or f"{steps.LABELS[name]} failed.", "Use \"Run again\" from this step."))
        elif state == "attention":
            code = {"read": "no_text", "identify": "no_items"}.get(name, "needs_attention")
            action = {
                "read": "Upload a clearer copy, or a Word or text version of the annexure.",
                "identify": "Check the pages chosen for this annexure, or upload the form on its own.",
            }.get(name, "Fix what the message says, then run again.")
            problems.append(_problem(code, "error", name, message, action))
    return problems


def _done(a: Annexure, step: str) -> bool:
    return steps.state(a, step) == "done"


def check(a: Annexure, doc: dict, now: datetime) -> list[dict]:
    """Every problem with the annexure now. `doc` is its filled document as {body, missing}, or {} if none."""
    items = list(a.items or [])
    problems = timing_problems(a, now) + _step_problems(a)
    if _done(a, "identify"):
        dropped = int(((a.steps or {}).get("identify") or {}).get("dropped") or 0)
        if dropped:
            problems.append(_problem(
                "ungrounded_items", "warning", "identify",
                f"{dropped} item{'s' if dropped != 1 else ''} the AI found could not be traced to the annexure's text and "
                f"{'were' if dropped != 1 else 'was'} left out.",
                "Compare the filled document with the original form and add anything missing.",
            ))
        if ((a.steps or {}).get("identify") or {}).get("cut"):
            problems.append(_problem(
                "text_cut", "warning", "identify", "The annexure is too long to read whole: items after the cut were not found.",
                "Set its pages to just the form (or upload the form on its own), then run again.",
            ))
        if a.reading_mode == "basic":
            problems.append(_problem(
                "basic_reading", "warning", "identify", "The annexure was read by the basic rules, without AI.",
                "Check every field was found; run again when AI is available for a fuller reading.",
            ))
    if _done(a, "match"):
        fields = [i for i in items if i["kind"] == "field"]
        if fields and not any(i.get("state") == "matched" for i in fields):
            problems.append(_problem(
                "nothing_matched", "error", "match", "None of the fields could be matched to your company's details.",
                "Fill in the Company page (or upload your company documents to the Library), then run again.",
            ))
        gaps = [i for i in fields if i.get("state") == "needs_input" and str(i.get("key") or "").startswith(("company.", "signatory."))]
        if gaps:
            problems.append(_problem(
                "profile_gaps", "warning", "match", f"Your company details don't have: {_names(gaps)}.",
                "Add them on the Company page, then fill again — or type them into this annexure.",
            ))
        attachments = [i for i in items if i["kind"] == "attachment"]
        missing = [i for i in attachments if not i.get("library_document_id")]
        expired = [i for i in attachments if i.get("library_document_id") and i.get("expired")]
        if missing:
            problems.append(_problem(
                "attachment_missing", "warning", "match", f"Not in the Library yet: {_names(missing)}.",
                "Upload them to the Library, or pick a document for each attachment.",
            ))
        if expired:
            problems.append(_problem(
                "attachment_expired", "warning", "match", f"The Library copy has expired: {_names(expired)}.",
                "Upload a current copy to the Library.",
            ))
        unchecked = [i for i in items if i["kind"] == "table" and i.get("conditions_unchecked")]
        if unchecked:
            problems.append(_problem(
                "experience_unchecked", "warning", "match",
                f"The conditions of {_names(unchecked)} couldn't be checked without AI, so no past works were picked.",
                "Choose the works for the table yourself.",
            ))
        incomplete = sum(len(i.get("incomplete_entry_ids") or []) for i in items if i["kind"] == "table")
        if incomplete:
            problems.append(_problem(
                "experience_incomplete", "warning", "match",
                f"{incomplete} past work{'s' if incomplete != 1 else ''} lack the value or completion date the conditions "
                f"need, so {'they were' if incomplete != 1 else 'it was'} not considered.",
                "Add the missing values on the Company page, or choose the works for this table yourself.",
            ))
    untraceable = [i for i in items if i["kind"] == "field" and i.get("value") not in (None, "") and not i.get("source")]
    if untraceable:
        problems.append(_problem(
            "untraceable_value", "error", "match", f"These values have no source and were left blank: {_names(untraceable)}.",
            "Type the value yourself, or add it on the Company page.",
        ))
    if _done(a, "fill") and doc:
        body = doc.get("body") or ""
        lost = [
            i for i in items
            if i["kind"] == "field" and i.get("state") == "matched" and i.get("source") and i.get("value") not in (None, "")
            and str(i["value"]).replace("\n", " ") not in body
        ]
        lost += [
            i for i in items
            if i["kind"] == "table" and i.get("rows") and not all(str(c) in body for c in i["rows"][0] if str(c).strip())
        ]
        if lost:
            problems.append(_problem(
                "item_lost", "error", "fill", f"Matched but missing from the filled document: {_names(lost)}.",
                "Use \"Fill again\"; if it stays missing, add it to the document by hand.",
            ))
        blanks = len(doc.get("missing") or [])
        if blanks:
            problems.append(_problem(
                "blanks_left", "warning", "fill", f"{blanks} blank{'s' if blanks != 1 else ''} left to fill: {', '.join(doc['missing'][:6])}.",
                "Fill them in on this page, or in the downloaded Word file before submitting.",
            ))
    if a.orphaned_edits:
        n = len(a.orphaned_edits)
        problems.append(_problem(
            "orphaned_edits", "warning", "identify",
            f"{n} of your earlier edit{'s' if n != 1 else ''} no longer match{'' if n != 1 else 'es'} an item after the annexure was read again.",
            "Copy each into the right field, then dismiss it.",
        ))
    return problems


async def _doc_info(session: AsyncSession, a: Annexure) -> dict:
    doc = await session.get(BidDocument, a.bid_document_id) if a.bid_document_id else None
    return {"body": doc.body, "missing": list(doc.missing or [])} if doc is not None and doc.removed_at is None else {}


async def check_and_store(session: AsyncSession, a: Annexure) -> list[dict]:
    a.checks = check(a, await _doc_info(session, a), datetime.now(UTC))
    return a.checks


def current_checks(a: Annexure, now: datetime | None = None) -> list[dict]:
    """The stored problems with the timing ones recomputed (a step can get stuck while nothing runs)."""
    stored = [p for p in (a.checks or []) if p.get("code") not in TIMING_CODES]
    return timing_problems(a, now or datetime.now(UTC)) + stored


async def check_unfinished(session: AsyncSession) -> dict:
    """For the cron: check every unfinished annexure, restart a stalled one once."""
    rows = (await session.scalars(select(Annexure).where(Annexure.removed_at.is_(None)))).all()
    checked = requeued = 0
    now = datetime.now(UTC)
    for a in rows:
        if all(steps.state(a, name) == "done" for name in steps.STEPS):
            continue
        checked += 1
        problems = check(a, await _doc_info(session, a), now)
        stalled = next((p for p in problems if p["code"] in TIMING_CODES), None)
        if stalled and not (a.steps or {}).get(REQUEUED_KEY):
            a.steps = {**(a.steps or {}), REQUEUED_KEY: {"step": stalled["step"], "at": now.isoformat()}}
            await enqueue(session, JOB_KIND_ANNEXURE, {"annexure_id": str(a.id)})
            requeued += 1
            problems = [p for p in problems if p["code"] not in TIMING_CODES]
        a.checks = problems
    await session.commit()
    return {"checked": checked, "requeued": requeued}


if check_and_store not in AFTER_STEP:
    AFTER_STEP.append(check_and_store)
