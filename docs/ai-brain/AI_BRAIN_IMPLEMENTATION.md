# AI Brain Implementation — Tender Desk

Branch: `sleppybunny06/feat-upgrade-anthropic-ai`, rebased onto `feat/annexure-workflow`. SDK: `anthropic` 2.20.0 (no upgrade needed). Default model
`claude-opus-5-5` (unchanged).

## Files

### New
| File | Purpose |
|---|---|
| `apps/api/app/ai/evidence.py` | Evidence shape, quote verification with page relocation, escaping |
| `apps/api/app/ai/company_knowledge.py` | Company evidence pack with refs and trust status |
| `apps/api/app/ai/eligibility_checks.py` | Criteria structuring + deterministic checks |
| `apps/api/app/ai/bid_response.py` | Bid response drafting held to evidence |
| `apps/api/alembic/versions/0009_ai_usage.py` | `ai_usage` table (revises the annexure workflow's `0008`) |
| `apps/api/tests/test_ai_brain.py` | 25 tests |
| `docs/ai-brain/AI_BRAIN_AUDIT.md`, `AI_BRAIN_ARCHITECTURE.md`, `AI_BRAIN_IMPLEMENTATION.md` | These docs |

### Modified
| File | Change |
|---|---|
| `apps/api/app/ai/client.py` | Operations, per-op model/effort, fallbacks only where supported, streamed structured output, usage/cost/logging, `ai_operation` scope, budget, untrusted-data rule |
| `apps/api/app/ai/reading.py` | Expanded schema (structured criteria, exemptions, findings, amendments, conflicts, missing info, cited risks), page selection for long tenders, escaping, `reading_key`, `analysis_of` |
| `apps/api/app/ai/assist.py` | Per-criterion assessment, guardrails, reuse, usage scopes (ranking too) |
| `apps/api/app/ai/chat.py` | 5 new tools, upgraded prompt (tool routing, conflicts, competitors, no claimed actions), untrusted rule, budget, usage rows |
| `apps/api/app/ai/routes.py` | `force` on assessment, `GET /ai/usage` |
| `apps/api/app/reading/pipeline.py` | Page-corrected citations, reading reuse, stored analysis, usage scope |
| `apps/api/app/drafting/ai_draft.py` | Deterministic-first fill + post-checks; field-by-field analysis |
| `apps/api/app/drafting/routes.py` | Usage scope on form fill; `POST /tenders/{id}/forms/{item_id}/analysis`; `POST /tenders/{id}/bid-response` |
| `apps/api/app/library/reading.py`, `library/ai_facts.py` | Usage scopes only (`library_reading`, `library_lists`) |
| `apps/api/app/annexures/jobs.py` | The identify/match/fill steps run in a `annexure_workflow` usage scope; over budget, each Claude call fails and the step falls back to its rules |
| `apps/api/app/models.py` | `AiUsage` |
| `apps/api/app/config.py` | New AI settings |
| `apps/api/tests/test_ai.py` | Two fakes updated to the new schemas (assertions unchanged) |
| `docs/deploy.md` | New environment variables |

## API changes (all backward compatible)

| Endpoint | Change |
|---|---|
| `POST /ai/tenders/{id}/assessment` | Optional `?force=true`; otherwise an unchanged assessment is reused. Response keeps `verdict`, `fit_score`, `summary`, `strengths`, `gaps`, `missing_documents`, `questions_for_authority`, `next_steps`; adds `recommendation`, `ai_recommendation`, `criteria`, `checks`, `overrides`, `company_conflicts`, `reused` |
| `GET /ai/tenders/{id}/assessment` | `reading` now also carries `analysis`, `reused` (`summary`, `risks` as strings unchanged) |
| `GET /ai/usage?days=30` | **New** (admins) |
| `POST /tenders/{id}/forms/{item_id}/analysis?force=` | **New**: field-level annexure analysis |
| `POST /tenders/{id}/bid-response` | **New**: body `{"sections": [...], "instructions": ""}` → `{document, evidence, inputs_needed}` |

Database: one new table `ai_usage` (migration `0009`, revises the annexure workflow's `0008`; single head).

## How each workflow works

**Tender reading** (job `read_tender`): rules run → if AI on: hash documents+prompt+schema+model; if equal to
`Tender.ai.reading_cache.key`, reuse (no call, `cached` usage row); else select pages (all, or the most relevant
when over `AI_MAX_DOCUMENT_CHARS`), escape, call Claude (`tender_reading`) → values and lists become
`ExtractedItem`s with page-corrected citations (unverified → `needs_review`); the analysis (every item with
evidence) is stored at `Tender.ai.reading.analysis`. AI failure or budget → rules only, with a note.

**Company document reading** (job `library_read`): unchanged logic; calls attributed to `library_reading`.

**Eligibility assessment** (`POST /ai/tenders/{id}/assessment`, chat `assess_bid`): criteria (live items +
structured reading) → company pack → deterministic checks → input hash (reuse unless forced) → Claude (`assess`)
→ guardrails → stored at `Tender.ai.assessment`.

**Compliance check** (chat `get_compliance`): same criteria + checks + saved assessment + checklist, no AI call.

**Ranking** (job `ai_rank`): unchanged prompt; each batch attributed to `rank`.

**Form fill** (route + job `bid_prepare`): rules fill known labels → Claude completes the form (`form_fill`) →
`check_fill` (wording ≥75% kept, no untraceable figures) → kept, or rejected with the rules' copy used instead.

**Annexure analysis** (new route): form text + facts (drafting context + company pack, with refs) → Claude
(`annexure_analysis`) → `review_fields` → statuses `verified_fact` / `supported` / `needs_input` /
`unsupported`, `review_required` for anything critical or not a verified fact. Cached on
`Tender.ai.annexure_analysis[item_id]`.

**Bid response** (new route): tender brief + analysis findings + company pack + last 8 final bid documents +
facts → Claude (`bid_response`) → `hold_to_evidence` → new `BidDocument(source="ai")`, evidence kept at
`Tender.ai.bid_responses[doc_id]`.

**Ask AI** (`POST /ai/chat`): tools `search_tenders`, `get_tender`, `get_tender_analysis`, `get_compliance`,
`search_documents`, `read_document_page`, `get_company` (topic), `read_company_document`, `compare_tenders`,
`assess_bid`; all bound to the user's company. Usage stored after each answer.

## Environment variables

Unchanged: `ANTHROPIC_API_KEY` (required to enable AI), `AI_MODEL` (`claude-opus-5-5`), `AI_EFFORT` (`high`),
`AI_CHAT_EFFORT` (`medium`), `AI_MAX_DOCUMENT_CHARS` (`600000`), and the Cloudflare vector settings.

New (all optional):

| Variable | Default | Meaning |
|---|---|---|
| `AI_MODEL_OVERRIDES` | `{}` | JSON model per operation |
| `AI_EFFORT_OVERRIDES` | `{}` | JSON effort per operation |
| `AI_MAX_OUTPUT_TOKENS` | `32000` | Output limit per structured answer |
| `AI_TIMEOUT_SECONDS` | `600` | Request timeout |
| `AI_MAX_RETRIES` | `3` | SDK retries |
| `AI_MONTHLY_BUDGET_USD` | `0` (off) | Estimated monthly spend limit per company |
| `AI_PRICES` | `{}` | JSON price overrides (USD / million tokens) |

Operations: `tender_reading`, `library_reading`, `library_lists`, `assess`, `rank`, `form_fill`,
`annexure_analysis`, `annexure_workflow`, `bid_response`, `chat`.

## Test results

Run against an isolated Postgres database (`tender_test_snakehead`; the shared `tender_test` was at another
branch's migration):

- Before: **481 passed, 2 skipped**.
- After (this branch alone): **503 passed, 2 skipped** (481 existing, of which 2 had their fakes updated to the new schemas, + 22 new).
- After rebasing onto `feat/annexure-workflow`: **604 passed, 2 skipped** (that branch's tests + 25 AI-brain tests).
- The migration is exercised by the suite (`alembic downgrade base` + `upgrade head` in `conftest.py`).

New tests cover: usage/cost per operation, API error/refusal/cut-off handling, monthly budget, per-operation
overrides, quote verification and page relocation, tag-injection escaping, page selection for long tenders,
reading reuse by hash, cited analysis storage, analysis of citations to missing documents, company knowledge
trust statuses + validity on closing date + conflicts + PAN masking + org isolation, turnover arithmetic
(average, each-year ambiguity, missing years, stale years), exemption support, every guardrail, end-to-end
assessment on a real NIC tender (backend sum overrules Claude's BID; reuse; force; usage report), form-fill
rejection (invented figures, rewording), field-level annexure review, form-analysis route scoping and cache, bid
response evidence holding, assistant tools grounding and cross-company scoping, chat usage recording.

**Accuracy:** the rule-based criteria structuring (category, threshold, years) scores 18/18 on the 6 eligibility
lines in the real sample tenders (`nic_nit.txt`, `gem_bid.txt`). Those 6 were also used to tune the rules, so this
is a regression guard, **not** an independent accuracy measure. Claude's own extraction accuracy is not measured
here: tests fake Claude and no API key was used.

## Known limitations

1. **No live-model evaluation.** Every Claude path is tested with fakes; prompt quality on real tenders must be
   measured with an API key on a labelled set (see Remaining work).
2. **Competitor intelligence does not exist**: the app collects no bidder, award or L1 data. The assistant says so.
   Building it needs a data source (e.g. GeM/CPPP award pages) first.
3. Similar-work checks use the profile's past works (from the annexure workflow: client, value, dates). The
   backend checks value, period and count; whether a work is of "similar nature" is left to Claude. A threshold
   given as a percentage of the estimated cost is not computed (NEEDS_VERIFICATION).
4. Net worth is not recorded anywhere → always MISSING_INFORMATION.
5. Turnover year coverage: the most recent N years on record are used, and figures older than the last completed
   FY minus one are treated as stale; tenders with other rules (e.g. "any 3 of the last 5 years") rely on Claude's
   reading plus NEEDS_VERIFICATION.
6. Quote verification is substring-based after normalisation; heavily garbled OCR can leave genuine quotes
   `unverified` (they're kept for review, never dropped silently).
7. The form-fill wording threshold (75%) and figure check are heuristics: a legitimate fill can be rejected (the
   rules' copy is used instead) and small rewordings can pass.
8. Cost is estimated from list prices (and `AI_PRICES`); fallback-model and fast-mode pricing are approximations.
9. Usage rows are added to the caller's transaction: if that transaction rolls back after an unexpected error, the
   row is lost (the call is still logged).
10. The reading cache stores the full structured reading on `Tender.ai` (tens of KB per tender).
11. Library-document reading has no reuse-by-hash (each document is read once per upload anyway).
12. No frontend changes: the new data (criteria table, evidence, field analysis, bid responses, usage) is in the
    API but not yet shown in the web app beyond the existing fields.

## Remaining work

1. A labelled evaluation set (10–20 real tenders with hand-checked values, criteria, exemptions and assessment
   outcomes) and a script that runs the real model and scores it; tune prompts against it.
2. Web UI for: per-criterion assessment table with sources, field-level annexure analysis, bid-response drafting,
   usage report.
3. Extract net worth from audited balance sheets; compute percentage-of-estimate experience thresholds.
4. Competitor data collection (award/L1 results) before any competitor reasoning.
5. Optional: Message Batches for ranking (50% cheaper, not latency-sensitive).
