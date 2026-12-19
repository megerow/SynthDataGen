# PLAN: Declared foreign keys

Design: docs/specs/declared-foreign-keys/DESIGN.md

## Status
Implemented

## Tasks
- [x] Model: `ForeignKey.declared: bool = False` (default keeps every existing use unchanged)
- [x] Config: optional `schema.declared_fks` list (`table`, `columns`, `references: {table, columns}`, optional `name`); schema file regenerated in `config/schema_build.py`
- [x] Loader: `apply_declared_fks` after the DDL is parsed: case-insensitive table/column matching, generated names, the validation errors and warnings listed in the design, appended as `declared=True` keys
- [x] Planner: cycle check runs after declarations; the message names the declared key; `schema.break_fks` accepts declared key names
- [x] Writers: `schema/tsql.py` and `schema/sqlite.py` skip declared keys; exported `schema.sqlserver.sql` and `CREATE TABLE` plans unchanged
- [x] Verify the SQL Server and SQLite loaders ignore declared keys: SQLite load (no constraint created, rows link up) and the SQL Server CREATE plan (no FOREIGN KEY, parents first) are tested; the SQL Server loader reads real constraints from the database, so declared keys are invisible to it by construction
- [x] Self-referencing key: test and fix the engine/planner as needed; document the nullable/`break_fks` requirement
- [x] Composite key and non-key parent column: tests (data integrity, warning text)
- [x] Schema report: no change needed. It reads the DDL only and has no hint about columns that look like keys, so there was nothing to stop; declared keys are listed in Settings > Relationships and in the tables API instead
- [x] `ui/service.py`: return declared keys (marked) with the table info; config edit operations add and remove entries
- [x] UI Settings: **Relationships** tab: DDL keys (read-only) and declared keys (removable), a form for child table/columns and parent table/columns, optional name, inline validation; broken entries shown with a remove button
- [x] Glossary, help text and Settings explanation for the new tab
- [x] Tests: loader validation (every message), generation integrity on a key-less DDL, determinism, output unchanged without declarations, writers skip declared keys, CLI `validate-config`, run API, static JS
- [x] Example: a small key-less DDL fixture (fictional) in tests
- [x] Browser check (headless Edge): add, list, remove a declared key; the preview passes `integrity`
- [x] Docs: user guide (config reference and Settings section), `docs/e2e-report.md`, project export/import notes (declared keys travel in the config)
- [x] Full test run and ruff; commit per task on `feature/declared-foreign-keys`; do not push
