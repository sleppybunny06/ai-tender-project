"""The state of an annexure's steps, kept in `Annexure.steps` as {name: {state, started_at, finished_at, message}}.

States: waiting | running | done | failed | attention | stale (a person changed something; waits for "Fill again"). Every helper assigns a new dict so SQLAlchemy sees the change.
"""

from datetime import UTC, datetime

from app.models import Annexure

STEPS = ("read", "identify", "match", "fill", "ready")
LABELS = {"read": "Read", "identify": "Identified", "match": "Matched", "fill": "Filled", "ready": "Ready"}
# How long a step may run before the checker calls it stalled.
STEP_LIMIT_SECONDS = {"read": 300, "identify": 300, "match": 180, "fill": 300, "ready": 60}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _blank() -> dict:
    return {"state": "waiting", "started_at": None, "finished_at": None, "message": None}


def _set(a: Annexure, step: str, **values) -> None:
    current = dict(a.steps or {})
    current[step] = {**_blank(), **current.get(step, {}), **values}
    a.steps = current


def state(a: Annexure, step: str) -> str:
    return (a.steps or {}).get(step, {}).get("state", "waiting")


def start(a: Annexure, step: str) -> None:
    _set(a, step, state="running", started_at=_now(), finished_at=None, message=None)


def finish(a: Annexure, step: str, message: str | None) -> None:
    _set(a, step, state="done", finished_at=_now(), message=message)


def fail(a: Annexure, step: str, message: str) -> None:
    _set(a, step, state="failed", finished_at=_now(), message=message)


def needs_attention(a: Annexure, step: str, message: str) -> None:
    """The step ran but the annexure can't go on without a person (no text, nothing found, ...)."""
    _set(a, step, state="attention", finished_at=_now(), message=message)


STALE_MESSAGE = "Changed — fill again"


def mark_stale(a: Annexure, step: str) -> None:
    """A person's change means this step must run again, when they ask: not stuck, not running by itself."""
    _set(a, step, state="stale", started_at=None, finished_at=None, message=STALE_MESSAGE)


def reset_from(a: Annexure, step: str) -> None:
    """That step and every later one go back to waiting."""
    current = dict(a.steps or {})
    for name in STEPS[STEPS.index(step):]:
        current[name] = _blank()
    for name in STEPS:
        current.setdefault(name, _blank())
    a.steps = current


def next_step(a: Annexure, resume: bool = False) -> str | None:
    """The first step not done, if it can run now. `resume`: a step left "running" (the worker stopped) runs again."""
    for name in STEPS:
        s = state(a, name)
        if s == "done":
            continue
        if s == "waiting" or (resume and s == "running"):
            return name
        return None
    return None


def as_list(a: Annexure) -> list[dict]:
    return [{"name": n, "label": LABELS[n], **_blank(), **(a.steps or {}).get(n, {})} for n in STEPS]
