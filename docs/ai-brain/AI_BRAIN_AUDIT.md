# AI Brain Audit — Tender Desk

Audit date: 2026-12-12. Branch base: `main` @ `4ce55fc`. Scope: the Claude layer in `apps/api`.

Baseline test run before any change: **481 passed, 2 skipped** (`pytest` against an isolated Postgres DB).

Installed SDK: **`anthropic` 2.20.0** (`requirements.txt` pins `>=2.18`). Confirmed in the installed package:
`beta.messages.parse(output_format=<pydantic model>)`, `fallbacks`, `output_config.effort`, `thinking`,
`beta.messages.stream`, and `usage.{input_tokens, output_tokens, cache_creation_input_tokens, cache_read_input_tokens}`.
No dependency upgrade is needed for anything in this upgrade.

---

## 1. What Claude does today

| # | Workflow | Entry point | Called from | Output | Stored at |
|---|---|---|---|---|---|
| 1 | **Tender reading** | `ai/reading.py::read_with_ai` | `reading/pipeline.py::_read_with_ai` (job `read_tender`) | 7 key values, eligibility / required documents / annexures lists, summary, risks | `ExtractedItem(source="ai")`, `Tender.ai.reading` |
| 2 | **Company document reading** | `library/ai_facts.py::read_facts_with_ai` | `library/reading.py::run_library_reading` (job `library_read`) | doc type, 17 profile keys, validity dates, turnover per FY | `LibraryDocument.facts`, `CompanyProfile` (+`filled_from`) |
| 3 | **Bid/no-bid assessment** | `ai/assist.py::assess_tender` | `POST /ai/tenders/{id}/assessment`, chat tool `assess_bid` | verdict, fit score, strengths, gaps, missing docs, questions, next steps | `Tender.ai.assessment` |
| 4 | **Relevance ranking** | `ai/assist.py::rank_new_tenders` | job `ai_rank` (queued on crawl), `POST /ai/rank` | 0–100 score + reason per new tender | `Tender.ai.relevance` |
| 5 | **Annexure / form filling** | `drafting/ai_draft.py::fill_form_with_ai` | `drafting/routes.py::_create_from_form` (route + job `bid_prepare`) | whole form rewritten as markup + `missing` list | `BidDocument(source="ai")` |
| 6 | **Ask AI (chat agent)** | `ai/chat.py::chat_events` | `POST /ai/chat` (SSE) | streamed answer; 6 tools | not stored (browser keeps history) |

All six go through `ai/client.py`: `structured()` (workflows 1–5) or `get_client()` + `request_options()` (chat).

## 2. Centralized client (`ai/client.py`)

Good:
- One `AsyncAnthropic`, key only from server settings (`ANTHROPIC_API_KEY`), never sent to the browser.
- `structured()` uses `beta.messages.parse` with a Pydantic `output_format` → schema-validated answers.
- Server-side refusal fallback (`fallbacks: "default"`), `refusal` and `max_tokens` stop reasons handled.
- SDK retries (`max_retries=3`); API errors mapped to one `AiError`.

Missing:
- **No token, latency or cost tracking** — `response.usage` is discarded everywhere (including chat).
- **No request logging** (operation, model, duration, stop reason).
- No per-operation model/effort/max-token configuration (effort is global except `rank`=low, library=medium).
- No configurable timeout; no spend limits; no organisation attribution of calls.
- `max_tokens=16000` is fixed; a large reading could be cut off and the whole reading is lost.

## 3. What data reaches Claude

| Workflow | Input |
|---|---|
| Reading | Every read page of every tender file, as `<document index name><page n>` text, cut at `AI_MAX_DOCUMENT_CHARS` (600k chars). File names are interpolated raw into an XML attribute (a `"` in a filename breaks the framing). |
| Library | One document's pages, cut at 60k chars. |
| Assessment | JSON: tender row, live eligibility / annexure items (text + page), checklist (required docs with library match), reading summary + risks; company profile (minus PAN & bank), library list (type, title, year, expiry), watch list. |
| Ranking | Company brief + up to 40 tender rows per call. |
| Form fill | Up to 3 pages of the annexure text + the drafting context dict (**includes PAN and bank account number** — legitimate for forms, but contradicts the `context.py` docstring). |
| Chat | System prompt + tool results (JSON, capped at 30k chars). |

**Company information never includes document evidence**: the assessment sees only that a "GST certificate" exists, not what it says, which page proves it, or whether the profile value was typed by a person or extracted by a machine.

## 4. Validation of responses

- Pydantic schema validation on every `structured()` call.
- Reading: `parse_field` validates money (0 < x < 1e12), ISO dates (IST), days (0–3650). Items citing a non-existent document index are dropped.
- Library: values pass `CompanyProfileIn` validation before reaching the profile; GSTIN/PAN/CIN/etc. from the rules win over Claude's.
- **Assessment: no validation beyond the schema.** A criterion can be "met" with no evidence; the verdict is not checked against the gaps.
- **Form fill: no validation.** Claude rewrites the whole form; nothing checks that the wording, numbering or tables were preserved, or that a filled value came from the context.

## 5. Source-citation verification

- `ai/reading.py::quote_found` — whitespace/case-insensitive substring of the quote on the cited page.
  - Reading: unverified items are kept with `needs_review=True` (good).
  - Library: unverified values are **dropped** (good).
- A quote found on the *adjacent* page (clauses spanning pages, off-by-one page citations) counts as unverified; nothing tries to locate it.
- **Risks and the summary carry no citations at all.**
- **Assessment carries no citations** — neither to the tender clause nor to the company document.
- **Chat**: citation is a prompt instruction only; nothing checks it.

## 6. Company information retrieval

`ai/context.py::company_brief` — profile (no PAN/bank), library documents (type/title/year/validity/expired), watch list. All queries filter by `company_id`. Missing:
- the facts already extracted from each library document (`LibraryDocument.facts`, with page + quote);
- the provenance of profile values (`CompanyProfile.filled_from`) → no verified vs. extracted distinction;
- conflicts between documents and the profile (`library/reading.py::profile_suggestions` computes them, but no AI path uses them);
- expiry evaluated against the **tender closing date** (only against today).

## 7. Tender document retrieval

- `context.py::tender_pages` loads all read page text for a tender (company-scoped via the tender).
- `context.py::search_pages` keyword scoring; `vectors.py` semantic search in Cloudflare Vectorize (metadata filter on `company_id` **and** re-checked in code — good). Chat fuses both with RRF.
- No retrieval is used for the assessment or form fill (they get pre-extracted items only).

## 8. Annexure filling

`drafting/routes.py::_form_text` copies up to 3 pages starting at the annexure's page (stopping at the next form). With AI on, `fill_form_with_ai` rewrites the whole form, filling from the context dict and leaving `______` for unknowns; `missing` lists them. Without AI, `fill.py::fill_form_text` fills "Label : ____" lines by regex.

Gaps vs. the brief:
- No field-level output (field id, question, suggested value, source, verification status, review flag).
- No distinction between simple substitution (deterministic) and questions that need reasoning — Claude does both.
- Facts are only the profile context dict; no library-document evidence, no experience records.
- No check that Claude did not invent a value: a filled value is not traced to the context.

## 9. Deterministic fallbacks

| Workflow | AI off / AI fails |
|---|---|
| Reading | Rules (`reading/fields`, `requirements`, `eligibility`, `annexures`) are the whole reading; Claude's missing fields are back-filled from the rules. |
| Library | Rules (`library/facts.py`) |
| Form fill | Regex label filler (`fill.py::fill_form_text`) |
| Assessment, ranking, chat | **None** — 503 when off, 502 on failure. |

## 10. Missing or incomplete AI capability (vs. the brief)

1. **Tender analysis depth** — no technical, financial (performance security, payment terms, LD/penalties), submission (stamp paper, DSC, signature) categories; no pre-bid meeting / milestones; no corrigendum change log; no conflict / ambiguity detection; no "missing information"; risks uncited.
2. **Eligibility** — no per-criterion status, no tender/company sources, no deterministic turnover/date maths. The prompt *tells* Claude to assume MSE/startup exemptions when Udyam exists (**directly contrary to the brief** — exemptions must be verified against the clause and its limits).
3. **Evidence model** — no shared evidence structure; each module invents its own.
4. **Company knowledge** — no verified/extracted/expired/missing/conflicting classification.
5. **Annexures** — no field-level, evidence-backed output.
6. **Bid response generation** — none (only fixed templates + form copying).
7. **Ask AI** — no tools for company evidence, checklist/compliance, or comparing tenders; no explicit untrusted-data rule for tool results.
8. **Competitor intelligence** — **the application collects no competitor data at all** (no bidder lists, award/L1 results, or participation records anywhere in `app/` or `sources/`). Nothing exists for Claude to reason over.
9. **Prompt-injection hardening** — documents are not framed as untrusted data; filenames are not escaped.
10. **Cost/performance** — every re-read re-sends all documents to Claude even when nothing changed; every assessment is a fresh call; no usage accounting; no spend limit.

## 11. Security observations

- Org isolation is sound in every existing AI path (`company_id` filter on every query; chat tools bind the user's company; Vectorize hits re-checked). No cross-tenant leak found.
- `chat.py::Tools.assess_bid` commits mid-stream — acceptable (the assessment is the only write).
- Library facts include PAN and bank details; they must not be forwarded to Claude where not needed (assessment, chat).

## 12. Constraints found for the implementation

- A parallel branch (`feat/annexure-workflow`) is editing `library/ai_facts.py`, `library/reading.py`, `library/routes.py` and adds Alembic revision `0008`. Changes in those files are kept minimal; the new migration on this branch must be re-parented when both land (done: this branch is now rebased onto it and the migration is `0009`).
- Frontend (`apps/web/src/features/ai/AiInsights.tsx`) reads `assessment.verdict` (`bid|no_bid|review`), `fit_score`, `summary`, `gaps[{criterion,issue,fix}]`, `strengths`, `missing_documents`, `next_steps`, `questions_for_authority`, and `reading.summary` / `reading.risks` (strings). These shapes must be preserved; new data is added alongside.
