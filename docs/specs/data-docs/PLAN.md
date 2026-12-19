# PLAN: Data documentation (data dictionary, data model, draft ontology)

Design: docs/specs/data-docs/DESIGN.md

## Status
Approved

## Tasks
- [x] Config: add optional `description` (table, column) and `label` keys to the config schema and loader, with a length cap; tests for round-trip, export/import bundle and unknown-key behaviour (columns documented under `tables.<T>.column_docs`; the bundle copies the config file as is, so it round-trips)
- [x] Test (failing first): `build_dictionary` for a small schema: types, nullability, PK/FK, linked parent, generator summary (names only, no choice values), descriptions
- [x] Implement `src/synthgen/docs/dictionary.py`
- [x] Test: renderers: Markdown (with the ERD block and link/cardinality list), CSV, XLSX (read back with openpyxl), HTML (self-contained, no script); deterministic output
- [x] Test: escaping and injection: CSV formula guard, Markdown/HTML escaping, hostile names and descriptions
- [x] Implement `src/synthgen/docs/render.py`
- [x] Test (failing first): LLM context pack: Markdown blocks, join paths (declared links marked), glossary, dialect note, deterministic order, no rows/values/user/host/path, JSON validates against `schema/llm-context.schema.json`, size estimate
- [x] Implement `src/synthgen/docs/llm_context.py` and the JSON Schema (published at `schema/llm-context.schema.json`, refreshed by `synthgen config-schema --write`). The leak check of descriptions before the pack is returned is done in the endpoint task
- [x] Test (failing first): ontology: class, datatype and object properties, XSD mapping, cardinality comments, junction-table candidate flag, one-to-one subclass hint, draft flags on every inferred item, default `example.com` base IRI
- [x] Test: ontology name safety (`"VC Name"`, `Contact(s) Email Address`, unicode, injected syntax) and that the Turtle parses (add `rdflib` as a dev-only dependency)
- [x] Implement `src/synthgen/docs/ontology.py`
- [x] Leak-check descriptions on save and add the warning text; tests with a denylisted term
- [x] Add `GET /api/projects/{name}/docs` and `/docs/download` in `ui/app.py` and `ui/service.py`, using the chosen config and the user's draft; API tests (draft descriptions appear, another user's draft does not, unknown table/format gives a clear error, ASCII filename, attachment header)
- [x] Add `ui/static/docs.js` with the Documentation tab in `project.js`: scope controls, dictionary grid with editable descriptions saved to the user's draft, downloads, Turtle preview
- [x] HTML export with the rendered diagram: obtain the SVG from the existing viewer and build the file in the browser; new `scripts/check_docs_render.py` (types a description, saves the page, opens the print page and makes a PDF)
- [x] Print stylesheet and **PDF** button (opens the HTML export and calls print); headless-browser check prints it to PDF and verifies pages and a non-empty diagram; UI shows description coverage and the LLM pack size estimate, with the two LLM downloads
- [x] **Owner step:** amend CLAUDE.md so the assistant's allowed inputs include user-written table and column descriptions (wording in DESIGN.md) (done at the owner's request: see CLAUDE.md)
- [x] Test (failing first): assistant task `ontology_labels`: context holds only names, links, descriptions (masked, leak-checked); never rows, samples, pool items or credentials; absent when `assistant_enabled` is off; proposals change nothing until the user applies them to their own draft; shared/locked settings untouchable
- [x] Implement the `ontology_labels` task in `assist/`, update the assistant guide and the contents tests, and add the **Suggest names and definitions** button
- [x] Update help text, glossary, `docs/guide/USER-GUIDE.md` (with a screenshot), and the assistant guide
- [x] Run the full test suite and the code-norms-review skill on the diff (2135 passed; docstrings added, `Link.ref_columns` added so the dictionary does not look keys up again)
