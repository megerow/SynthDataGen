# PLAN: Export and import a project definition

Design: docs/specs/project-export-import/DESIGN.md

## Status
Implemented

## Tasks
- [x] Bundle format: `export.json` (format version, tool version, project, description, who/when, per-file SHA-256, reminder field), the allow-listed layout, and the exclusion list; deterministic zip writer
- [x] `export_project`: collect definition files, own samples, approved pools and their seeds, referenced packs; leave out and report unapproved pools and a dropped `extra_denylist_files`
- [x] `import_project` step 1 to 3: container checks (entry count, sizes, ratio, names, symlinks, duplicates, no `extractall`), integrity hashes, new-name rules and clash refusal
- [x] `import_project` step 4 to 6: DDL parse, config check against it (relative `schema.ddl`, packs inside the project), sample checks as for uploads (type, size, tags, caps, name clashes)
- [x] `import_project` step 7 to 9: pools validated and written unapproved, leak check over every text, staging folder and one-rename creation, `imported` record in `project.yaml`, `imports.log`; full cleanup on failure
- [x] Pools tab: show *imported, needs approval* for pools without an approval record; approval flow unchanged
- [x] CLI: `synthgen workspace export` and `synthgen workspace import` (`--name`, `--out`), messages and exit codes
- [x] API: `GET /api/projects/{name}/export` and `POST /api/projects/import` with upload size cap and the existing protections
- [x] UI: Export button and summary on Overview; Import form on the Projects page showing every problem found or the result and the pools needing approval
- [x] Tests: round trip (new name, same preview), exclusions, deterministic bytes, every crafted bad archive, denylist hit, pools unapproved, name clash, CLI, API, static JS
- [x] Browser check (headless Edge): export download, import with a name clash then a new name, imported pool shows needing approval
- [x] Docs: user guide, help text, glossary, `docs/e2e-report.md` (owner-run: move a real project between two workspaces)
- [x] Full test run and ruff; commit per task on `feature/project-export-import`; do not push
