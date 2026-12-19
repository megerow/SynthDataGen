# PLAN: `values_file` for the `choice` generator (project lists)

Design: docs/specs/choice-values-file/DESIGN.md

## Status
Approved

## Tasks
- [x] Spike: check how a draft, a run and the CLI resolve `packs/...` today, how inline `choice` treats a value longer than its column, and what limits the sample files use; note the answers in DESIGN.md and set the list limits (file size, values, value length, lists per project)
- [x] Add `src/synthgen/lists.py`: path rule, parser (comments, trimmed lines, trailing weight after the last tab or comma), duplicate and size checks with file and line in every error
- [x] Add the leak check of every value in `lists.py`, using the same safety settings (including extra denylist files) as packs
- [x] Load `values_file` in `src/synthgen/config/loader.py`: exclusive with `values`, text columns only, errors at the config location; hand the generator the values (list or weight map)
- [x] Register `values_file` in `src/synthgen/config/generators.py` and `generator_reference.py`; make `values` optional there
- [x] Record each list used (name, count, SHA-256) in the run manifest
- [x] Export referenced lists in `src/synthgen/projectbundle.py` (name pattern, limits, checksum in `export.json`) and re-check them on import before anything is written
- [x] Add `src/synthgen/ui/lists.py`: list, upload with the fictional confirmation, view, download, delete (refused while used), audit log with counts only; register routes in `ui/app.py`
- [x] Add the Lists panel in the app (`static/lists.js` and its place in `index.html`/`project.js`), following the sample-file panel
- [x] Check the assistant: its context must hold the `values_file` path but never list contents; add a test
- [x] Regenerate `schema/config.schema.json`, the generator section of `docs/guide/USER-GUIDE.md` and the assistant guide copy; add a "Lists" section (format, limits, fictional-only rule, export/import)
- [x] Add tests: parsing (comma title, weights, comments, BOM), each rejection, weights honoured, same-seed repeatability, path traversal and symlink cases, export/import round trip and tampered list, UI routes (upload, confirm, delete while used), manifest entry, assistant context
- [x] Try it end to end in the running app: upload a 200-title list, use it in a title column, generate, export and re-import the project
- [x] Run the full test suite and `ruff`
