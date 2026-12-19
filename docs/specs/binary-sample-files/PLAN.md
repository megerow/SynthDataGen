# PLAN: Sample files for binary (VARBINARY) columns

Design: docs/specs/binary-sample-files/DESIGN.md

## Status
Approved (owner, in chat)

Build order: `ui-approval` first, because the library upload needs the approver list. The first nine tasks do not depend on it and can start earlier if wanted.

## Tasks
- [x] Script that builds the built-in fictional samples (pdf, docx, xlsx, txt, csv, png, jpg, rtf, eml) plus a manifest with SHA-256; commit the outputs; tests that each file parses and matches its hash
- [x] Sample library loader: built-in plus optional workspace `samples/`, manifest validation, size cap (5 MB), type list; tests
- [x] `sample_file` generator (binary columns only): `types`, `samples`, `follow`; deterministic; shared bytes; tests including follow-the-extension and the missing-type error
- [x] Config loader checks and JSON Schema entry: unknown types, bad `follow` column, followed `filename` generator whose extensions have no sample; errors name file and line; regenerate `schema/config.schema.json`
- [x] Engine ordering: the followed column generates before the binary column (reuse the `date_offset` mechanism); a clear error if two columns follow each other
- [x] Defaults and report: binary columns are still left NULL by default; the schema report and the init heuristic suggest `sample_file` (with `follow`) for a VARBINARY column next to a `...Name` text column
- [x] Output: SQLite and SQL Server loaders bind real bytes (round-trip test on SQLite); CSV/Excel/JSON placeholders; SQL-script hex with a total-size cap; tests
- [x] Preview: type and size in the grid, byte-estimate guard with advice, Excel/CSV downloads use the placeholder; tests
- [x] UI: Settings, Columns file-type multi-select, "match the file name in column" picker, size and usage notes; Help, glossary, tooltips; static tests and a headless-browser pass
- [x] Library management for approvers (after `ui-approval`): upload endpoint with size, type, magic-number, "fictional" confirmation, leak check on extracted text, audit line; 403 for non-approvers; UI page; tests
- [x] Docs: user guide, config guide section, safety note on samples, e2e report (including the manual open-in-Word/Excel/PDF-viewer check)
