"""One job runs an annexure's remaining steps in order. Each step commits its state, so the tracker shows
progress, and the checker runs after every step. A failing step stops the run with its message."""

import logging
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.client import ai_operation
from app.annexures import steps
from app.files.store import FileStore
from app.jobs.queue import enqueue
from app.models import Annexure

log = logging.getLogger(__name__)
JOB_KIND_ANNEXURE = "annexure_process"

# Each step's runner returns the message shown under the step. A runner that calls steps.needs_attention()
# or steps.finish() itself keeps that state. Filled by read.py, identify.py, match.py and fill.py.
StepRunner = Callable[[AsyncSession, FileStore, Annexure], Awaitable[str | None]]
STEP_RUNNERS: dict[str, StepRunner] = {}
# Called after every step (the checker registers itself here).
AFTER_STEP: list[Callable[[AsyncSession, Annexure], Awaitable[None]]] = []


async def request_processing(session: AsyncSession, a: Annexure, from_step: str = "read") -> None:
    steps.reset_from(a, from_step)
    a.steps = {k: v for k, v in a.steps.items() if k != "_requeued"}  # a person's run again earns a fresh automatic restart
    await session.flush()
    await enqueue(session, JOB_KIND_ANNEXURE, {"annexure_id": str(a.id)})


async def _after(session: AsyncSession, a: Annexure) -> None:
    for hook in AFTER_STEP:
        try:
            await hook(session, a)
        except Exception:  # the checker must never stop the work it checks
            log.exception("after-step hook failed for annexure %s", a.id)
    await session.commit()


def load_step_modules() -> None:
    """Import the step modules; each registers its runner in STEP_RUNNERS (they import this module, so not at the top)."""
    import importlib

    for name in STEP_MODULES:
        importlib.import_module(f"app.annexures.{name}")


STEP_MODULES = ("read", "identify", "match", "fill", "checker")
AI_STEPS = {"identify", "match", "fill"}


async def run_annexure(session: AsyncSession, store: FileStore, annexure_id: uuid.UUID) -> None:
    load_step_modules()
    a = await session.get(Annexure, annexure_id)
    if a is None or a.removed_at is not None:
        return
    resume = True
    while (step := steps.next_step(a, resume=resume)) is not None:
        resume = False
        runner = STEP_RUNNERS.get(step)
        steps.start(a, step)
        await session.commit()
        if runner is None:
            steps.fail(a, step, "This step isn't available on this server.")
            await _after(session, a)
            return
        try:
            if step in AI_STEPS:  # usage attributed to the company; over budget, the step falls back to its rules
                async with ai_operation(session, "annexure_workflow", company_id=a.company_id, tender_id=a.tender_id,
                                        user_id=a.created_by, raise_on_budget=False):
                    message = await runner(session, store, a)
            else:
                message = await runner(session, store, a)
            if steps.state(a, step) == "running":
                steps.finish(a, step, message)
            await session.commit()
        except Exception as exc:
            log.exception("annexure %s: step %s failed", annexure_id, step)
            await session.rollback()
            a = await session.get(Annexure, annexure_id, populate_existing=True)
            steps.fail(a, step, f"{step.capitalize()} failed: {exc or type(exc).__name__}")
            await _after(session, a)
            return
        await _after(session, a)
