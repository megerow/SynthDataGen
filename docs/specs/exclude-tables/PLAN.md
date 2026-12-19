# PLAN: Exclude tables and columns from a project

Design: docs/specs/exclude-tables/DESIGN.md

## Status
Approved

## Tasks
- [x] Config schema: `exclude_tables` and `tables.<T>.exclude_columns` in `schema_build.py`; regenerate `config.schema.json` and the published copy
- [x] Schema filter: `without_excluded(schema, tables, columns)` built on `tableset.resolve_skip`; unit tests for names, schema-qualified names, unknown names, dependants
- [x] Column protection: `protected_columns` (primary key, foreign key either side including declared, NOT NULL without default, unique, rule use, `*_link` use, CHECK text); tests for each reason
- [x] Loader: validate both settings with errors on their paths, set `Config.schema` without the excluded items, record `Config.excluded`; skip settings that refer to them and count them
- [x] Engine and writers: confirm plan, preview, checks, output files and INSERT column lists use `Config.schema`; test no rows or columns for excluded items
- [x] SQLite load test: a project with an excluded defaulted column and an excluded nullable column loads and the database fills them
- [x] UI service: apply the draft's exclusions in the diagram, documentation, report and assistant context
- [x] Tables endpoint: per table `excluded`, `required_by`; per column `excluded`, `protected_reason`
- [x] Settings tab: Tables panel (search, checkboxes, expandable columns, disabled reasons, counts, Exclude selected, Include again)
- [x] Project bundle and CLI paths: apply or validate the settings (import, export, `check`, `generate`)
- [x] Tests: excluded items absent from every screen and export; restoring brings back their settings; each refusal case
- [x] Browser check for the Tables panel
- [x] Real-data check on a copy of the Pitchbook project (28 tables, 702 columns)
- [x] Documentation: USER-GUIDE and `assist/guide.md`, glossary and help text
- [x] Full suite, `ruff check src tests`, norms review of the diff
