# PLAN: Schema context accuracy (LLM context pack v2, example queries, docs export, export contract)

Design: docs/specs/schema-context-accuracy/DESIGN.md

## Status
Approved (owner, 2026-12-18)

## Tasks
- [x] 1. Spec: this DESIGN and PLAN. In `data-docs/DESIGN.md`, change the "no values" wording so that config
      choice values and list files stay out and DDL CHECK values are included. Owner sets Status `Approved`.
- [x] 2. Test first (`tests/test_docs_dictionary.py`), then build: `ColumnDoc.allowed_values` /
      `values_truncated` / `unique` / `range` and `TableDoc.checks` / `approx_rows`. Test the caps, and test
      that config choice values never appear.
- [x] 3. Source identity and stable IDs:
      - `source_id` in `project.yaml`, with `Workspace.set_source_id`, its format check and its default
      - `docs/ids.py` with the default ID rule, clash suffixes and link IDs
      - optional pinned `id` keys on table entries and in `column_docs`, checked by the loader for format
        and uniqueness
      - `id` on `TableDoc`, `ColumnDoc` and `LinkDoc`
      Tests in `tests/test_workspace.py`, `tests/test_config.py` and a new `tests/test_docs_ids.py`.
- [x] 4. Pack v2 (`docs/llm_context.py`):
      - new Markdown comments, generation comments optional, glossary with columns
      - JSON v2 fields, including `id`, `status` and `origin`
      - updated `LLM_CONTEXT_SCHEMA`, and a regenerated `schema/llm-context.schema.json`
      Tests in `tests/test_docs_llm_context.py`.
- [x] 5. Ontology:
      - IRIs and `dcterms:identifier` made from IDs
      - the pack's `concept` matches the ontology's IRIs
      - CHECK value lists as a draft `skos:ConceptScheme` / `owl:oneOf`
      - the `sdg:` vocabulary declared in every Turtle file
      - the `reviewed` table key (config schema and loader), with `sdg:status` and `sdg:origin`
      - default base IRI made from `source_id`
      Tests in `tests/test_docs_ontology.py` (parse with rdflib; reviewed and draft items told apart).
- [x] 6. Example queries: `docs/examples.py` (header, sqlglot parse, table check, caps, scope, IDs). Pack
      section and JSON `examples`. Add `question:` / `dialect:` lines to the CashBot queries and two or
      three queries to `examples/legal_schema/queries/`. Tests in `tests/test_docs_examples.py` and
      `tests/test_cashbot_example.py`.
- [x] 7. Bundle: `queries/<name>.sql` and `source_id` in `projectbundle.py`. Export and import run the leak
      check, and an import whose `source_id` clashes with another project is refused. Tests in
      `tests/test_projectbundle.py`.
- [x] 8. Export manifest and command line:
      - `docs/manifest.py` with `MANIFEST_SCHEMA`, published as `schema/docs-manifest.schema.json`
      - schema fingerprint (reusing the normalisation in `schema/diff.py`) and an `ids` map
      - move the core export to `docs/export.py`, leaving `ui/docs.py` as a thin wrapper
      - a `synthgen docs` command that always writes the manifest
      Tests in `tests/test_cli.py` and a new `tests/test_docs_manifest.py` (hashes match, no time, user,
      host or path, byte-identical across runs). `tests/test_ui_docs.py` must pass unchanged.
- [x] 8a. Docs export zip (`docs/archive.py`):
      - `build_archive()` with the fixed layout, bundled JSON Schemas, valid in-scope queries only, and
        size caps
      - byte-identical zip settings, and a decision on whether the XLSX can be byte-identical
      - `synthgen docs --zip FILE`, which prints the manifest's sha256
      - `GET /api/projects/{name}/docs/archive`, for the web app
      - `projectbundle.py` refuses `.sdgdocs.zip` files
      Tests in a new `tests/test_docs_archive.py`: the command line and the API give the same bytes, the
      hashes match, no project inputs are inside, a leak in any entry means no zip, entry paths are fixed,
      and import is refused.
      Decision: the XLSX is made byte-identical (fixed zip times and document dates), so it stays in
      the zip. Record this in the export contract (task 12).
- [x] 9. Pair writer in `docs/examples.py`: build the header from fields and read it back into fields,
      round-trip tested on every CashBot query. Then the `ui/examples.py` service and routes, following
      `ui/lists.py`: list, get, check, create, replace with `base_sha256`, delete to `.removed/`, and an
      audit log without text. Tests in a new `tests/test_ui_examples.py`: refusals write nothing, 409 on a
      stale sha, the log holds no text, invalid saved pairs are shown with their problem.
- [x] 10. Documentation tab and project settings:
      - the Example queries panel (table, Add / Edit / Delete, dialog with Check and Save, fictional box,
        confirm on delete)
      - the pack's generation-comments option, and the coverage shown
      - a Mark reviewed button for each table, and a Download for MCP button (the zip)
      - the `source_id` field in project settings, with a warning when it changes after an export
      Update the static and render tests (`tests/test_ui_docs.py` static checks,
      `scripts/check_docs_render.py`).
- [x] 11. Hints and AI:
      - a description-coverage hint
      - a rename hint (diff between the adopted DDL and a newly imported one), which suggests pinning the
        old ID and clears `reviewed` on changed tables
      - version 2 of the `ontology_labels` prompt, and a "Suggest descriptions" button
      Tests in `tests/test_assist_hints.py`, `tests/test_assist_ontology_labels.py` and
      `tests/test_ui_assist.py`, including that no CHECK values, query text or IDs beyond names are sent.
      Decisions made while building it: the app has no flow for importing a new DDL into an
      existing project, so the rename hint compares the schema with a snapshot of IDs and table shapes
      (`docs-export-ids.json`) written at each Download for MCP. It also suggests the pin to set. A
      `reviewed` mark on a changed table is not cleared automatically, because that would change the
      user's settings unasked. A `review-stale` hint names those tables, and the user clears or keeps
      the mark. The assistant may never propose `reviewed` or a pinned `id`.
- [x] 12. Export contract: write `docs/export-contract.md` (layout, manifest, pack, ontology conventions,
      `sdg:` vocabulary, query header, ID rules, versioning policy, and a worked example from the legal
      example and the zip layout). Add `tests/test_export_contract.py`: the page's examples validate against the published
      schemas, every manifest and pack field is named in the page, and a reader that does not import
      `synthgen` opens a zip, checks its hashes and validates its JSON with the bundled schemas.
- [x] 13. Docs: `docs/guide/USER-GUIDE.md` and `docs/user-guide.md` (Example queries panel, Mark
      reviewed, Download for MCP, `source_id`, `synthgen docs --zip`). Release notes saying pack v2 breaks v1
      consumers and introducing contract version 1. Run `scripts/sync_assist_guide.py`.
      The repo keeps only a template (`docs/release-notes-TEMPLATE.md`), so the lines to paste under
      "What changed" when the next release notes are written are these:
      - **Breaking for LLM-pack readers:** the JSON pack is now `schema_version` 2. It adds stable
        `id`s, `source_id`, `concept` IRIs, allowed values from DDL CHECKs, `checks`, `unique`,
        `range`, `approx_rows`, review `status` and `origin`, and `examples`. `generator` is now
        optional (only with *also say how each column is generated* / `--include-generation`). A reader
        written for version 1 rejects version 2; see `docs/export-contract.md`.
      - New: **Download for MCP** and `synthgen docs --zip`, which write one deterministic
        `<source ID>.sdgdocs.zip` with a manifest of hashes. This introduces documentation export
        contract version 1 (`docs/export-contract.md`).
      - New: example queries (Documentation tab, `queries/*.sql`), Mark reviewed, a source ID per
        project, and hints for few descriptions, changed IDs and stale review marks.
      - The ontology's IRIs are now built from stable IDs (`table:`, `column:`, `link:`…), so IRIs
        from earlier drafts do not match.
      - Projects exported from this version include `queries/` and `source_id`.
- [x] 14. Final review against the DESIGN success criteria. Full `pytest` and `ruff check .`. Set DESIGN
      Status `Implemented`. Merge to `development` only with the owner's go-ahead.
      Done 2026-12-18:
      - Every success criterion was checked: by the tests, by a script against the legal and CashBot
        examples, and by the browser check in headless Chrome.
      - `pytest`: 2390 passed and 6 skipped. 4 tests fail, the same 4 that failed before this work:
        `test_samples` rebuilds the docx sample with a different hash here, and three
        `test_sqlserver_loader` tests need the `azure` package, which is not installed.
      - `ruff check .`: `src` and `tests` are clean. The 47 long-line errors in `scripts/` were
        already there.
      - Not merged yet.
