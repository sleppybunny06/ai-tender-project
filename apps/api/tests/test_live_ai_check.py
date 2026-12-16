"""Live check of the AI brain against the real Claude API, on the real GeM bids in tests/fixtures/reading.

Skipped unless LIVE_AI=1 and a key is in apps/api/.env (ANTHROPIC_API_KEY=...). Spend is capped by the app's own
monthly budget (LIVE_AI_BUDGET_USD, default 3): once reached, further calls are refused before reaching Anthropic.
Writes a report to LIVE_AI_REPORT (JSON). Not part of the normal suite.
"""

import json
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from dotenv import dotenv_values
from sqlalchemy import select

from app.ai import client
from app.config import get_settings
from app.models import AiUsage, ExtractedItem
from tests.reading_fixtures import attach, make_tender
from tests.test_ai_brain import profile
from tests.test_reading_checklist import library_doc
from tests.test_reading_pipeline import read

FIXTURES = Path(__file__).parent / "fixtures" / "reading"
KEY = dotenv_values(Path(__file__).parent.parent / ".env").get("ANTHROPIC_API_KEY") or ""
pytestmark = pytest.mark.skipif(os.environ.get("LIVE_AI") != "1" or not KEY, reason="live AI check: LIVE_AI=1 and a key")
BUDGET = float(os.environ.get("LIVE_AI_BUDGET_USD", "3"))


@pytest.fixture
def live(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "anthropic_api_key", KEY)
    monkeypatch.setattr(s, "ai_monthly_budget_usd", BUDGET)
    client.get_client.cache_clear()
    yield
    client.get_client.cache_clear()


async def spent(session) -> list[dict]:
    rows = (await session.scalars(select(AiUsage).order_by(AiUsage.created_at))).all()
    return [{"operation": r.operation, "model": r.model, "status": r.status, "in": r.input_tokens, "out": r.output_tokens,
             "cache_read": r.cache_read_tokens, "seconds": round(r.duration_ms / 1000, 1), "usd": float(r.cost_usd)} for r in rows]


async def items_of(session, tender) -> list[dict]:
    rows = (await session.scalars(select(ExtractedItem).where(ExtractedItem.tender_id == tender.id,
                                                              ExtractedItem.removed_at.is_(None)))).all()
    out = []
    for i in rows:
        out.append({"kind": i.kind, "field": i.field_key, "text": (i.text or "")[:300], "value": i.value,
                    "source": i.source, "needs_review": i.needs_review, "page": i.page,
                    "snippet": (i.snippet or "")[:200]})
    return out


async def test_live_ai_brain(fclient, session, store, company, admin_user, auth_headers, live):
    report: dict = {"budget_usd": BUDGET, "at": datetime.now(UTC).isoformat(), "tenders": {}}
    tenders = {}
    for name in ("gem_10020063_service.pdf", "gem_10137874_goods.pdf"):
        t = await make_tender(session, company, ref=f"live-{name}", title=name,
                              closing_at=datetime.now(UTC) + timedelta(days=20))
        await attach(session, store, company, t, name, (FIXTURES / name).read_bytes())
        await read(session, store, t)
        reading = (t.ai or {}).get("reading", {})
        report["tenders"][name] = {"notes": reading.get("notes"), "summary": reading.get("summary"),
                                   "risks": reading.get("risks"), "analysis": reading.get("analysis"),
                                   "items": await items_of(session, t)}
        tenders[name] = t

    # Same documents again: must reuse the reading (no call, no cost).
    again = tenders["gem_10020063_service.pdf"]
    await read(session, store, again)
    report["reread_reused"] = bool(((again.ai or {}).get("reading") or {}).get("reused"))

    # Assessment with a small, realistic company record.
    fy = date.today().year if date.today().month >= 4 else date.today().year - 1
    years = [f"{y}-{(y + 1) % 100:02d}" for y in (fy - 1, fy - 2, fy - 3)]
    await library_doc(session, company, "GST certificate", "GST registration")
    await profile(session, company, legal_name="Sample Services Pvt Ltd", gstin="20ABCDE1234F1Z5", pan="ABCDE1234F",
                  turnover=[{"year": y, "amount_inr": a} for y, a in zip(years, ("9000000", "7500000", "6000000"))],
                  year_of_incorporation=2015)
    r = await fclient.post(f"/ai/tenders/{again.id}/assessment", headers=auth_headers(admin_user))
    report["assessment_status"] = r.status_code
    report["assessment"] = r.json() if r.status_code == 200 else r.text

    # Assessing again without force must reuse (no call).
    r2 = await fclient.post(f"/ai/tenders/{again.id}/assessment", headers=auth_headers(admin_user))
    report["reassess_reused"] = r2.status_code == 200 and bool(r2.json().get("assessment", {}).get("reused") or r2.json().get("reused"))

    report["usage"] = await spent(session)
    report["total_usd"] = round(sum(u["usd"] for u in report["usage"]), 4)
    out = Path(os.environ.get("LIVE_AI_REPORT", "live_ai_report.json"))
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"\nLIVE AI: total ${report['total_usd']} over {len(report['usage'])} usage rows -> {out}")
    assert report["total_usd"] <= BUDGET + 1.0
