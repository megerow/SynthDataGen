# PLAN: Empty tables first, and skip tables, when loading SQL Server or SQLite

Design: docs/specs/empty-and-skip-tables/DESIGN.md

## Status
Implemented

## Tasks
- [x] Locked settings: `allow_empty_tables` (bool, default false) and `protected_tables` (exact names, no wildcards) in `safety.py` and the shipped `safety.yaml`; validation; shown on the Safety page
- [x] Config: optional `load: {skip_tables: [...]}` block; schema file regenerated; names checked against the schema when the config loads
- [x] Loader: resolve the skip set (case-insensitive, `schema.name` or bare name, ambiguity and unknown names refused); closure check naming the tables that must also be skipped
- [x] Loader: skipped tables left out of the load plan, the count check, the emptiness check and the deferred-key steps
- [x] `plan_ddl`: drop `CREATE TABLE`, `ALTER TABLE` and `CREATE INDEX` for skipped tables with a note; existing-schema mode does not require skipped tables to exist
- [x] Loader: `empty_first` option: refuse unless `allow_empty_tables`; refuse when creating tables; empty set = dataset minus skipped minus protected; refuse for foreign keys from outside tables that hold rows; `DELETE FROM` children first inside the load's transaction; protected non-empty table stops the load with advice
- [x] Shared code: move skip resolution, closure check, protected list and plan output into one module used by both loaders
- [x] SQLite loader: `skip_tables`; skipped tables not created, replaced, emptied or loaded
- [x] SQLite loader: `--existing-schema` (tables must exist, refused with `--replace`) and `empty_first` (same rules, in the transaction; `:memory:` ignores it; confirmation is the file name)
- [x] Plan output: target, tables to empty with current row counts, skipped tables; `emptied` and `skipped` recorded in the manifest
- [x] CLI: `--skip-table NAME` (repeatable), `--empty-first`, `--confirm-database NAME` (must equal `--database`); help text avoids the forbidden words test
- [x] Run API (`runs.py`): the same fields for the SQLite action; `skip_tables`, `empty_first`, `confirm_database`; a plan endpoint returning the row counts; server checks the typed name and the locked setting
- [x] UI Run screen (both targets): "Tables to skip" checklist (config ones ticked and marked), "Empty these tables first" tick (disabled with the reason when off), plan panel, typed database name before *Load*
- [x] UI Settings: "Tables to skip when loading" checklist writing `load.skip_tables`
- [x] Tests (SQLite, real temporary files): skip, existing schema, empty first and rollback, protected tables, confirmation by file name, setting off, `--replace` unchanged
- [x] Tests (fake driver): setting off refuses; empty order and transaction rollback; protected tables; outside-FK refusal; skip closure; skip in create and existing modes; manifest fields; name matching; unchanged default behaviour
- [x] Tests: CLI flags and confirmation; run API; static JS; config schema
- [x] Browser check (headless Edge): skip checklist, disabled tick with reason, plan panel and typed confirmation (against a fake target)
- [x] Docs: user guide, `docs/specs` notes, glossary and help text, `docs/e2e-report.md` (owner-run: empty and reload on the real server)
- [x] Full test run and ruff; commit per task on `feature/empty-and-skip-tables`; do not push
