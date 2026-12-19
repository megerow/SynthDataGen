# PLAN: Synthetic Test Data Generator (Legal Enterprise)

Design: docs/specs/synthetic-data-generator/DESIGN.md (rev 10)

## Status
Approved (owner approved the full plan including rev 10 additions, and asked me to proceed through all tasks unless input is needed).

## Tasks
### Foundation
- [x] Python project skeleton (pyproject, src layout, pytest, ruff, CLI entry point)
- [x] Fictional legal DDL in `examples/legal_schema/` (~12 tables: clients, client_contacts, matters, timekeepers, matter_timekeepers, time_entries, invoices, invoice_lines, rate_cards, conflict_checks, practice_groups, offices; one self-referencing FK)
- [x] Schema model + T-SQL DDL parser (tables, columns, types, PK/FK/unique/check); tests against the fictional DDL
- [x] T-SQL to SQLite type mapping and DDL emitter; document unsupported constructs; tests
- [x] Dependency planner (topological order, self-ref two-pass, cycle detection); tests
### Config and determinism
- [x] YAML config loader + JSON Schema validation; example config
- [x] Publish the config JSON Schema with property descriptions; add the `# yaml-language-server: $schema=` header to example configs and a recommended `.vscode` setting (Red Hat YAML extension)
- [x] `synthgen validate-config`: schema plus semantic checks (rules/distributions referencing unknown tables or columns, bad weights, circular rules); errors name the file and line; tests
- [x] Rules authoring guide with annotated examples, and the edit/validate/preview/review workflow (option 1: rules edited as YAML in VS Code, changes via code review)
- [x] Per-column derived seeding; determinism test (two runs identical)
### Generators
- [x] Core generators: ids, dates, numerics, choices/weights, nullable
- [x] Legal-flavored generators: fictional entity names, matter types, billing codes, rate cards by level, reserved-range emails/phones
- [x] Template/grammar free-text generator (default mode)
- [x] Declarative rule engine, row-level part (cross-column rules within one table, plus DDL CHECKs); tests
- [x] Cross-table rules (owner: required in the final version, aggregates included, order is my call; the mechanism design below was proposed in chat and not otherwise reviewed). Rules and generators can refer to parent rows through named foreign keys (e.g. `matter.client_id = invoice.client_id`)
- [x] cross-table row assertions, checked during generation with the parent row looked up through the FK; validate-config checks aliases and columns
- [x] constraint-aware foreign-key choice (`match:` on `foreign_key`), so a child picks only parents that satisfy an equality condition instead of relying on rejection sampling
- [x] parent-relative dates (a date generated relative to a parent's date column, e.g. work_date on or after the matter's opened_on)
- [x] derived aggregate columns filled after children exist (e.g. invoice total = sum of its lines)
- [x] cross-table rule validator (checks the finished dataset, not just generation); update authoring guide and example config
- [x] Distribution config with invented placeholder aggregates
- [x] Engine: generate all tables in order with FK sampling; tests
- [x] Edge-case injector
### Validators and safety
- [x] Integrity validator (PK/FK/unique/check)
- [x] Rule validator and distribution-tolerance validator
- [x] Leak check against denylist (names + identifier regexes); fails run; tests with injected terms
- [x] Safety settings locked from CLI/user overrides; tests
- [x] Audit manifest per dataset (incl. pool versions, target type)
### AI text pools
- [x] Provider adapter interface + mocked-provider tests
- [x] Azure OpenAI adapter (GPT-5x); credentials from environment only
- [x] Anthropic API adapter (Claude models); credentials from environment only
- [x] Ollama adapter (local Llama 3): loopback-only endpoint enforcement, no credentials, mocked tests
- [x] Model allowlist in the safety config (Llama 3 family by name pattern); refuse unlisted models; record model name and Ollama digest in pool provenance
- [ ] Document and test container-to-host Ollama connectivity (`host.docker.internal`), with local-install fallback — DOCS DONE (docs/ai-providers.md); live container test needs Docker Desktop + Ollama, owner to run
- [x] Fabricated seed files and prompt templates in repo, with a guard rejecting non-repo seed input
- [x] `synthgen pool build`: generate, de-duplicate, leak-check every item (any hit fails), write versioned pool with provenance metadata
- [x] Pool-mode free-text generator (seeded sampling from a pool) and pool-provenance validator
- [ ] Record the Microsoft and Anthropic retention agreement references in docs (agreements signed off per owner); live pool builds use fabricated seeds only — BLOCKED ON OWNER: needs the agreement references (table in docs/ai-providers.md)
### Output and loading
- [x] CSV/JSON/SQL writers; byte-identical reproducibility test
- [x] Loader interface; SQLite loader (FK pragma on, local file only)
- [x] SQL Server loader with dev-target allowlist (exact names, empty default, no wildcards), required TLS, batching with `fast_executemany`, FK-safe order; refusal tests (host, no TLS)
- [x] Entra ID authentication via `azure-identity` token passed to pyodbc: interactive browser (local), device code (Docker), service principal/managed identity (environment); in-memory tokens only, never logged; tests with mocked credentials
- [x] `synthgen check-target`: verify allowlist, TLS, reachability, auth, and required permissions without writing; clear message for each failure
- [x] Target-state safety: refuse non-empty target unless explicit replace; replace limited to tool-created tables recorded in the manifest; tests
- [x] Azure SQL compatibility check on the schema model (unsupported features/types reported before load)
- [x] Surface device-code prompt and auth status in the UI/CLI output — prompt printed by the CLI; the Run screen streams it to the browser (device-code sign-in option)
- [ ] Manual smoke test and load-time benchmark against the Azure sandbox over VPN (fabricated data, owner-run); document results and network/permission prerequisites
- [ ] Loader integration test against SQL Server in a Docker container
- [x] Metadata-only SQL Server introspection into the schema model (no reads of user tables; allowlist enforced; tests assert only catalog queries are issued)
- [x] Drift detection between a DDL file and a live dev schema (both targets)
- [x] Parser warning report for unsupported constructs; test with a second, deliberately awkward fictional DDL (computed columns, multiple schemas, unusual types)
### Projects, scaffolding, presets, and domain packs (NEW, rev 10)
- [x] NEW: Workspace layout and `project.yaml` manifest (DDL, configs, presets, packs, extra denylist files); workspace path from config/environment; warn if inside a git repository; refuse to write projects into this repo
- [x] NEW: Per-user drafts and atomic file writes so a shared-drive workspace is safe for several analysts
- [x] NEW: `synthgen init --ddl`: scaffold a starter config (generators inferred from column names/types, CHECK value lists, foreign keys, placeholder volumes, rules lifted from CHECKs); tests on the legal DDL and a second non-legal fictional DDL
- [x] NEW: `synthgen check-schema`: plain-language compatibility report (skipped statements, computed columns, unsupported types, cycles, columns needing a generator); tests with a deliberately awkward DDL
- [x] NEW: Domain packs: per-project YAML word lists, text templates, and identifier patterns; JSON Schema; loader; leak-check and reserved-format checks applied to pack content
- [x] NEW: Second fictional example project (non-legal, patents-style, with its own pack and a clearly fictional identifier format) proving scenarios are independent of the legal example
- [x] NEW: Presets: named run settings stored in the project; CLI `--preset`; audit manifest records the preset and any overrides
### Analyst UI (revised rev 10; was Basic UI)
- [x] UI skeleton: FastAPI app + a static page with plain JavaScript modules (no build step, no inline code; strict CSP), bound to 127.0.0.1
- [x] Run screen: choose a preset or config, seed, row counts, edge-case rate, target; start generate/validate/load as CLI subprocesses
- [x] NEW: Projects screen: pick a project; Import DDL runs `init` and shows the compatibility report
- [x] NEW: Edit screens: forms generated from the config JSON Schema for volumes, distributions, generators, and edge cases; plain-language validation messages
- [x] NEW: Rule builder for row-level and cross-table rules, with the resulting expression shown and a test against a small preview dataset
- [x] NEW: Drafts: save/discard per user, diff view, export for review (patch/bundle); the UI never edits shipped configs, the DDL, or safety settings
- [x] Live output streaming and validation report view; output download
- [x] `synthgen summarize` report in the engine: row counts, first/random N rows per table, distribution-vs-target summary, free-text samples with leak-check status; tests
- [x] Data Preview screen rendering the summarize report (per-table tabs, resample button)
- [x] NEW: Data browser: sort, filter, and search rows per table, beyond the preview
- [x] NEW: CSV and Excel export of a generated dataset
- [x] History screen from audit manifests
- [x] Read-only Safety screen; tests that no UI endpoint can modify safety settings or targets outside the allowlist
- [ ] UI tests (API-level) and a smoke test inside the Docker image — API-level tests DONE (tests/test_ui_*.py, plus a headless-browser smoke test run by hand); the Docker-image smoke test lands with the Dockerfile
- [ ] NEW: Plain-language help text for every setting; usability check of the UI with an analyst (owner-run; findings recorded) — help text DONE (Help screen, field hints, rule-builder guidance); analyst usability check is owner-run
### Packaging
- [x] Dockerfile (package + ODBC driver + default safety config; no credentials); documented `docker run` workflow incl. volume mounts on Windows and publishing the UI port to localhost only — WRITTEN (Dockerfile, .dockerignore, docs/docker.md); NOT YET BUILT: no Docker daemon was available
- [x] Bake safety config and approved text pools into the image; record image version in the audit manifest — via overridable `safety` and `projects` build stages; image version in SYNTHGEN_IMAGE_VERSION (audit manifest); shipped projects are seeded into the workspace without overwriting; unbuilt
- [x] Release script: build, local vulnerability scan (e.g. Trivy), `docker save` to versioned tar, write SHA-256 checksum file — scripts/release.ps1 (tests, build, in-image smoke tests, Trivy, docker save, SHA-256); first run is the owner's
- [x] Release/install docs: verify checksum, `docker load`, run; release-note template; owner handover notes — docs/docker.md and docs/release-notes-TEMPLATE.md
### Wrap-up
- [x] CLI commands: generate, validate, load, introspect, pool build — all present; listed in docs/user-guide.md and `synthgen --help`
- [x] README and docs: add a table, rule, distribution, text column; data-handling rules; Docker usage — README, docs/user-guide.md, docs/docker.md, tests/test_docs.py
- [ ] End-to-end run at 10k+ time entries on SQLite and SQL Server; report against success criteria — SQLITE AND FILES DONE, report in docs/e2e-report.md; SQL Server part needs the sandbox or a SQL Server container (owner-run)
