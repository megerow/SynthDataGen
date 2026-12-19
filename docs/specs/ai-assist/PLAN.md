# PLAN: AI assist

Design: docs/specs/ai-assist/DESIGN.md

## Status
Implemented (the owner-run live check remains)

Phases can be approved and shipped separately. Phase 2 and 3 also need the owner's written approval of
the data-rule change (task 7) before any code that calls the API is merged.

## Tasks

### Phase 1 — Search and hints (no AI)
- [x] Bundle the guide in the package (`synthgen/assist/guide.md`, package data) with a test that fails when it differs from `docs/guide/USER-GUIDE.md`
- [x] `assist/corpus.py`: split the guide into sections (id, title, text) and map each to the app tab it describes
- [x] `assist/search.py`: dependency-free keyword ranking; tests including a fixed set of at least 20 question-to-section cases
- [x] API `GET /api/assist/search`; search box on the Help page and in the header
- [x] `assist/hints.py`: deterministic rules with one test each: config problems (this also covers missing row counts), no generator for a column that needs one, a pool that is missing or not approved, declared-link candidates, a draft (and a changed base), no preview yet. **Six rules shipped; "failed preview checks" is not included** because the server does not keep the last preview's result (it can follow in a later change)
- [x] API `GET /api/projects/{name}/hints`; "Suggestions" strip on Overview
- [x] Settings sub-tabs deep-linkable (route carries the section), used by hints and links

### Phase 2 — Chat (Claude API)
- [x] Locked settings `assistant_enabled`, `assistant_provider` (only `anthropic` accepted), `assistant_model`, `assistant_tasks`, `assistant_data_classes`, `assistant_max_output_tokens`, `assistant_max_messages`, `assistant_history_messages`, `assistant_max_calls_per_day` in `safety.py` and the shipped `safety.yaml` (off by default); validation; shown on the Safety page
- [x] Expansion structure: `assist/providers.py` (interface), registries for tasks, context providers (each with a data class) and tools (each marked write or not, writes refused), prompts as versioned files in `assist/prompts/`; the task id and prompt version recorded in the audit line; tests for the registries and the policy checks
- [x] Amend the data rules in `CLAUDE.md` (owner-approved wording): name the assistant as a second place LLM calls may happen, its provider, what it may send, and the off-by-default setting
- [x] `assist/claude.py`: Messages API client with a system prompt, multi-turn messages and tool use through `Transport`; fixed host; errors without keys or server text; fake-transport tests
- [x] `assist/context.py`: documentation sections, project snapshot, run tail; the masker (paths, user names, hosts); size caps; leak check on every outgoing string and on the user's message; tests with canary values in data, pools and samples
- [x] System prompt (ground in the supplied sections, cite section ids, say "not in the guide" when unsure) and the `open_tab` tool; reply parsing into `{reply, actions}`
- [x] Limits (per conversation, per user per day, output tokens) and the audit log (`assist.log`: time, user, project, model, token counts, kind; no text); tests
- [x] API `GET /api/assist/status` and `POST /api/projects/{name}/assist/chat` (stateless; only the most recent `assistant_history_messages` are sent on, and the page tells the user to start a new conversation for a new topic); off means a refusal and no outbound call; tests
- [x] UI `assist.js`: side panel and "Ask" button, text-only rendering of replies (paragraphs, lists, bold, code), standing data notice, starter chips from hints, Clear, disabled and not-ready states, "Open <tab>" buttons
- [x] Browser check (headless Edge, fake Claude): panel, answer with citation, Open tab button, off state, not-ready state, limit message

### Phase 3 — Propose and explain
- [x] `propose_edit` tool: server dry-run on the user's current config text with the existing edit code; allowed keys list; config check on the result; before/after diff and problems returned; never saved by the server; tests (protected path, disallowed key, invalid result)
- [x] UI diff card with **Apply to my draft** using the existing edit endpoint; tests and browser check
- [x] "Explain this failure" on a failed run: masked tail and the settings check's findings; tests for masking. **Failed previews are not covered**: a preview's check results are not kept by the server, so there is nothing to send (it can follow if previews keep their results)
- [x] Prompt-injection tests: hostile text in a column name, rule or run line cannot cause a change without the user's Apply

### Close-out
- [x] Automated retrieval check run in the test suite (24 real questions). **Owner-run, still open:** answer-quality checklist and one live Claude check (answer, citation, tool use). I did not make a live call: it is a billable model call with your key, so it waits for your go-ahead
- [x] Docs: user guide (new section), glossary and Help, Safety page text, `docs/docker.md`, `docs/ai-providers.md`, `docs/e2e-report.md`
- [x] Full test run and ruff; commit per task on `feature/ai-assist`; do not push

### Amendment 1 (requested after trying it; approved by the request)
- [x] Candidate links: also match a column whose name ends with another table's single-column key name; tests
- [x] Give the model the tool's own findings: a `suggestions` context part (data class `names`; settings-derived facts only when `settings` is allowed) built from the hint rules; tests including the data-class gating and that no row data can enter
- [x] Prompts: use the findings for suggestions, explain why a link is a guess, propose `schema.declared_fks` as the whole list (existing entries plus the new ones)
- [x] Amend the data rule in `CLAUDE.md`: conversations are kept only in the user's own browser (`localStorage`), never on the server
- [x] UI: keep the conversation per person and project in `localStorage` (hide on Close, Esc and leaving the project; Clear deletes it; 40 messages, 200 KB, 7 days; storage errors tolerated); notice text; the static test allows `localStorage` in `assist.js` only; `/api/assist/status` returns the user name for the key
- [x] Tests (browser): the conversation survives Close and reopen, a tab change, a visit to another page and a reload; a second project has its own; Clear ends it; old or broken saved data is ignored
- [x] Docs: guide, Help, design; sync the bundled guide; full test run and ruff; commit per task
