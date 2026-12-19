# PLAN: Schema builder — add tables and columns in the UI, or start a project blank

Design: docs/specs/schema-builder/DESIGN.md

## Status
Approved

## Tasks
- [x] Config schema: `schema.added` (tables, columns) in `schema_build.py`; regenerate `config.schema.json` and the published copy
- [x] `schema/additions.py`: validate and apply additions to a parsed schema (types, names, key, unique, links, defaults); unit tests for each refusal
- [x] Loader: build the schema as DDL, then additions, then declared links, then exclusions; line-numbered errors on `schema.added`
- [x] `additions_tsql` (CREATE TABLE and ALTER TABLE ADD, parents first, built on `schema/tsql.py`); round-trip test through `parse_ddl`
- [x] Combined script for SQL Server load, `write_schema_files`, Azure SQL check; SQLite load and run output test with an added table and column
- [x] Audit manifest records the additions; ensure bundles export and import the new key
- [x] Blank project: `create_project` without DDL (placeholder `schema.sql`, starter config with a default volume); service, route and CLI path; tests
- [x] Download DDL endpoint (this user's draft) and button
- [x] Name check against the safety denylist and identifier rules on save and at load; tests that errors never show the term
- [x] UI: Schema section on Settings (list, Add table, Add column, remove added items)
- [x] UI: table/column dialog (types, length or precision, nullable, default, identity, key, unique, links)
- [x] UI: Start blank on the new-project page; screens cope with no DDL tables
- [x] Other screens read the combined schema: diagram, Documentation, exclusions panel, rules and generator pickers, assistant context
- [x] Browser check: build a blank project with two linked tables, preview, download the script
- [x] Real-data check on a copy of the Pitchbook project: add a column and a table
- [x] Documentation: USER-GUIDE and `assist/guide.md`, glossary and help text
- [x] Full suite, `ruff check src tests`, norms review of the diff
