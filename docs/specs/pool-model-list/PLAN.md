# PLAN: Model drop-down for building text pools

Design: docs/specs/pool-model-list/DESIGN.md

## Status
Implemented

## Tasks
- [x] Locked setting `azure_openai_deployments` (list of exact names, default empty) in `safety.py` and the shipped `safety.yaml`; validation; shown on the Safety page
- [x] `pools/models.py`: `ModelList` and `list_models` for `azure_openai` (the locked names, no call)
- [x] `pools/models.py`: Ollama: `/api/tags` on the loopback base URL, filtered by `ollama_model_patterns`; same loopback guard as the provider
- [x] `pools/models.py`: Claude: `GET /v1/models` (`limit=1000`, `lifecycle=active`), `x-api-key` first then `Bearer` only after a 401, follow `has_more`/`last_id` to a page cap, keep API order, id and display name; errors name host and status only
- [x] API: `GET /api/projects/{name}/pools/models?provider=…` with a 10-minute in-memory cache per provider and a refresh option; unknown provider refused; no key value in any response
- [x] UI `pools.js`: Model becomes a drop-down with **Other…** (text box); fetched when the build form opens and when the provider changes; loading state; text-box fallback with a one-line reason; *Refresh* link
- [x] Tests (fake transport): Claude list (order, paging, lifecycle query, labels, 401 then Bearer, HTTP error, bad JSON, no key); Ollama (patterns, non-loopback refused, server down); Azure (locked names, no call)
- [x] Tests: API (cache, refresh, unknown provider, key never in output); safety setting validation; static JS
- [x] Browser check (headless Edge, fake provider servers): drop-down per provider, Other…, fallback text box, build form still submits the chosen value
- [x] Docs: user guide (Text pools, `safety.yaml`, environment variables), glossary and help, `docs/docker.md` (`-e ANTHROPIC_API_KEY`), `docs/e2e-report.md` (owner-run: one live Claude list call to confirm the header)
- [x] Full test run and ruff; commit per task on `feature/pool-model-list`; do not push
