# DESIGN: Schema context accuracy (LLM context pack v2, example queries, docs export, export contract)

**PRD:** Pending — no formal PRD yet
**Branch:** feature/schema-context-accuracy (from `development`)
**Status:** Implemented (2026-12-18; merge to `development` awaits the owner)

## Problem and audience
The Documentation tab (spec `data-docs`) makes an **LLM context pack**: the schema as text and JSON that
an external LLM or MCP server uses to turn a question into SQL. A review of the pack for the legal example
found it is compact (about 1,800 tokens for 12 tables) but missing what text-to-SQL needs most:

1. **Meaning.** 0 of 76 columns have a description. The app counts coverage, but nothing asks for more.
2. **Allowed values.** The DDL's CHECK values (`status IN ('active', 'inactive', 'archived')`) are dropped,
   so an LLM guesses the literals in a `WHERE` clause.
3. **Examples.** There are no question-and-SQL pairs. The CashBot example has 35 reference queries, but the
   pack doesn't use them.
4. **Size.** There are no row counts or value ranges to help with joins and filters.
5. **A link to the ontology.** The glossary has table labels only, and the pack doesn't say which ontology
   concept a table or column is.
6. **Noise.** `generated as <generator>` comments describe how the synthetic data is made, not what the
   column means, and use tokens without helping a query.

Also, the outputs can only be downloaded from the web app. They can't be built by a script or in CI.

A later step is a **general-purpose MCP server** (its own spec) that loads exports from this app, perhaps
from several projects at once. Building that server is not part of this spec, but this spec gets the
exports ready for it. Today they have:
- no single entry point that says which files belong together
- no identity for the database or project they describe
- identifiers that change when a table is renamed
- no way to tell a person-confirmed concept from an inferred one
- no written contract an outside tool can be built against

Audience:
- **Teams building an LLM or MCP text-to-SQL tool** against the synthetic (and later the real) database.
  They load the pack.
- **Data stewards** who write the descriptions.
- **Owners** who run exports in a pipeline.

## Goals
- **CHECK values in every output.** For each column, list the values its DDL CHECK constraint allows. List
  the table's other CHECK predicates (such as `closed_on >= opened_on`) as text. Values come only from the
  DDL. Values from config `choice`, `listed` and `constant` columns and list files still never appear.
- **More facts in the pack.**
  - Unique columns.
  - Numeric and date ranges taken from generator settings (numbers already shown in the dictionary).
  - Approximate rows per table from the config's `volumes`, marked "synthetic volume".
- **Generation comments off by default.** In the pack they're shown only on request (`include_generation`).
  The dictionary, data model document and ontology are unchanged.
- **Glossary** with column labels and descriptions as well as table ones.
- **Concept links.** Each table and column in the JSON pack has a `concept` IRI that matches its class or
  property in the draft ontology built from the same dictionary. CHECK value lists also appear in the
  ontology as a draft `skos:ConceptScheme`.
- **Example queries.** Optional `queries/*.sql` files in a project, with a short comment header that
  includes `-- question:`. Each one is checked against the schema and included in the pack when all its
  tables are in scope. They travel in the project bundle.
- **Pairs in the web app.** An **Example queries** panel in the Documentation tab lets anyone who can open
  the project add, edit and delete question-and-SQL pairs, and check one without saving it. Files written
  by hand and files saved from the web app are the same format, and either kind can be edited either way.
- **Description coverage.**
  - A next-step hint when tables or columns have no description.
  - An optional minimum coverage on the command line.
  - An AI "Suggest descriptions" action that extends the existing `ontology_labels` assistant task.
- **`synthgen docs`.** A command that writes any of the Documentation tab's formats from a config, with the
  same scope filters and safety checks as the web app.
- **Pack JSON `schema_version` 2**, with its JSON Schema republished in `schema/llm-context.schema.json`.
- **Exports ready for an MCP server:**
  - **One file for MCP servers.** A byte-identical `<source_id>.sdgdocs.zip` with every format, the valid
    example queries, the JSON Schemas and a manifest. It is made by `synthgen docs --zip` or the
    Documentation tab's **Download for MCP** button, and both give the same bytes.
  - **Export manifest.** Every `synthgen docs` run, and every zip, has a `manifest.json`. It lists each file's path, format, format version, sha256 and size, plus the
    source identity, the scope, and a schema fingerprint. It has its own published JSON Schema.
  - **Source identity.** A project-level `source_id` (for example `legal-billing`) names what an export
    describes. It is the namespace for every identifier in the export, and the default ontology base IRI
    is built from it.
  - **Stable identifiers.** Every table, column, link and example query has an `id` that stays the same
    when only its name changes. A pinned `id` in the config keeps it across a rename, and a hint points
    out likely renames after a DDL change.
  - **Reviewed versus inferred.** A person can mark a table as reviewed in their draft. Once the draft is
    adopted, the ontology states that table's class and properties as reviewed instead of draft. Every
    label and definition is marked as written by a person or inferred.
  - **Export contract.** A reference page (`docs/export-contract.md`) describes the file layout, manifest,
    pack, ontology conventions, query file format, identifier rules and versioning policy, so a tool can
    be built without reading this app's code.

## Non-goals
- No MCP server, and no natural-language-to-SQL in the app. That needs its own spec. This spec only fixes
  the contract such a server reads.
- No publishing or hosting of exports (no registry, no upload, no endpoint for other tools). Exports are
  files.
- No timestamp, user name, host name or file path in the manifest. Fingerprints show what changed, and the
  files stay byte-identical.
- No rows, preview data, sample-file contents or pool items in any output, and no running of example
  queries against data in the pack.
- No new assistant task, and no new kind of data sent to the AI. CHECK values and example query text are
  never sent. The assistant can't propose, create or change example queries.
- Example queries are not per-user drafts. Like lists, they are project files, and they have no effect on
  generation.
- No running of example queries from the web app. The check is a parse and table check, not an execution.
- No new runtime dependency (sqlglot, jsonschema and openpyxl are already used).
- No change to how data is generated or validated.

## Constraints
- **CLAUDE.md hard rules.**
  - Outputs hold DDL facts, names, config numbers and user-written descriptions only.
  - The core export needs no LLM and no database.
  - The AI part goes through the owner-gated `ontology_labels` task. That is the only task allowed to send
    descriptions.
- **CHECK values are part of the DDL**, which CLAUDE.md allows. They are still user-supplied text, so every
  pack, ontology and dictionary file that holds them runs the locked leak check before it is made. On a
  match the export is refused.
- **Example queries are user-written text.** They are leak-checked when imported, and when a pack is made.
  They are never sent to the AI.
- **Output is deterministic.** The same inputs give byte-identical files.
- **Escaping rules stay as in `data-docs`:** Markdown and HTML escaping, the CSV formula guard, and Turtle
  literal and IRI escaping. They apply to the new fields too.
- **The command line must not import the web framework.** The core export moves out of `ui/`.

## Architecture
**Dictionary (`src/synthgen/docs/dictionary.py`).** Every output is built from this one object.
- `ColumnDoc` gains:
  - `allowed_values: list[str]`, from `checks.column_allowed_values`, capped at 50 values of 120 characters,
    with a `values_truncated` flag
  - `unique: bool`, from a single-column `UniqueConstraint`
  - `range: dict[str, str]`, the `min`/`max`/`start`/`end` settings when present
- `TableDoc` gains:
  - `checks: list[str]`, the CHECK expressions that don't list values for one column
  - `approx_rows: int | None`, from `volumes`
- The existing rule that never copies config value lists (`_COUNTED`) is unchanged.

**Pack (`src/synthgen/docs/llm_context.py`).**
- **Markdown:**
  - column comments gain `allowed: 'a', 'b'`, `unique` and `range a..b`
  - each table block starts with `-- about N rows (synthetic volume)` and ends with its CHECK predicates
    as comments
  - generation comments appear only when `include_generation=True`
  - new `## Example queries` section: the question, then the SQL in a fenced block
- **JSON v2:** new fields `allowed_values`, `values_truncated`, `unique`, `range`, `checks`,
  `approx_rows`, `concept` and a top-level `examples` list, with `generator` optional. The JSON Schema
  in `LLM_CONTEXT_SCHEMA` is updated and published with the existing `write_published_schema()`.

**Concept identifiers.** The naming rules in `ontology.py` (camel-casing and the unique-name taker) move
into a `concept_ids(dictionary, base_iri) -> dict` that both the ontology and the pack call, so the IRIs
always match. The ontology adds, for each column with allowed values, a `skos:ConceptScheme` and an
`owl:oneOf` datatype, flagged `draft` like every other inferred item.

**Example queries (`src/synthgen/docs/examples.py`).**
- `load_examples(project_dir, schema) -> (list[Example], list[Issue])`.
- **Header:** the comment lines CashBot already uses (`proc`, `params`, `columns`, `note`,
  `may_be_empty`), plus `question` and `dialect`. The default dialect is T-SQL; CashBot's files say
  `sqlite`.
- **Checks:** the SQL must parse with sqlglot in the stated dialect, and every table it names must be in
  the schema. Otherwise the file is reported and left out.
- **Caps:** 100 files, and 4,000 characters per query.
- **Scope:** an example is in the pack only when all its tables are in scope.
- **Bundle:** `projectbundle.py` accepts `queries/<name>.sql` (same name pattern as `lists/`) and leak-checks
  them on import.

**Example queries in the web app (`src/synthgen/ui/examples.py`).** An `ExampleService` and
`register_example_routes` follow the pattern of `ui/lists.py` (`ListService`):
- **Who:** anyone who can open the project can add, edit and delete, as with lists and sample files.
- **Routes** (under `/api/projects/{project}/queries`):
  - `GET` lists the pairs: name, question, tables used, dialect, problem, sha256
  - `GET /{name}` returns one pair as fields
  - `POST /check` checks a pair without saving it
  - `POST` creates a pair, and `PUT /{name}` replaces one
  - `DELETE /{name}` removes one
  Everything goes through the existing security middleware (same-origin and CSRF checks).
- **Saving:**
  - The body is JSON (`question`, `sql`, `dialect`, `note`, `confirm_fictional`, and `base_sha256` on
    `PUT`). The server writes the file and its comment header, so the user never types header lines.
    Opening a hand-written file reads its header back into the fields.
  - A save is refused, and nothing is written, when:
    - the fictional box isn't ticked
    - the leak check matches the question, note or SQL
    - the SQL doesn't parse in its dialect
    - it names a table the schema doesn't have
    - it is over a cap
  - On `PUT`, a `base_sha256` that no longer matches the file returns 409 ("someone else changed this
    pair; reload it"), so two people in a hosted copy can't overwrite each other without knowing.
- **Names:** a plain file name (same pattern as lists, at most 60 characters). The web app suggests one
  made from the question, and the user can change it. A rename is a delete plus a create.
- **Delete:** the file moves to `queries/.removed/<name>.<utc>` as lists do, so a mistake can be undone by
  hand.
- **Audit:** `queries-audit.log` records the action, name, sha256, character count, user and time. It never
  records the question or SQL text.
- **Afterwards:** a pair that becomes invalid after a schema change stays saved. The list shows it with its
  problem, and it is left out of the pack until it is fixed.

**UI (`ui/static/docs.js`).** The Example queries panel shows a table (question, tables, status) with
**Add**, **Edit** and **Delete** buttons. The dialog has:
- the question
- the SQL (a monospace text area)
- the dialect (T-SQL or SQLite)
- a note
- the fictional box
- **Check** and **Save** buttons

Problems are shown inline and nothing is saved until they're fixed. Delete asks for confirmation. All
text is shown escaped, as the rest of the tab already does.

**Core export (`src/synthgen/docs/export.py`).** `make_file`, `scope`, `coverage` and the description and
leak checks move here from `ui/docs.py`, which becomes a thin wrapper, so the web API is unchanged.
`synthgen docs`:
- arguments: `<config> --format … --out DIR [--schema S | --around T --depth N] [--include-generation]
  [--min-coverage F] [--force]`
- it uses `safety.load_safety()`
- it exits 1 when an output is refused, coverage is below `--min-coverage`, or an example query fails
  its checks

**Export manifest (`src/synthgen/docs/manifest.py`).**
- `build_manifest(files, *, source, scope, schema) -> str`, with `MANIFEST_SCHEMA` published as
  `schema/docs-manifest.schema.json` by `synthgen config-schema --write`, like the pack schema.
- **Fields:**
  - `manifest_version: 1`, `kind: "synthgen-docs-export"`
  - `contract_version`, a whole number that goes up whenever any format in the export changes in a way
    an existing reader would reject
  - `source`: `id`, `name`, `dialect`
  - `tool`: `name`, `version`
  - `schema_fingerprint`: the sha256 of the parsed schema model, written out in a fixed order so a change
    of whitespace or comments in the DDL doesn't change it (reuses the normalisation in `schema/diff.py`)
  - `scope`: the filter used and the table IDs in scope
  - `files`: for each one `path`, `format`, `format_version`, `media_type`, `sha256` and `bytes`
  - `ids`: a map from each ID to its current name, so a server can follow renames between exports
- **Files:** `synthgen docs --out DIR` writes it beside the files it made.

**Docs export zip: the single file for MCP servers (`src/synthgen/docs/archive.py`).**
- **What it is:** the standard way to hand an export to an MCP server or any other consumer. It is one
  file, `<source_id>.sdgdocs.zip`.
- **Two routes, the same bytes:** `synthgen docs <config> --zip FILE` and the Documentation tab's
  **Download for MCP** button both call `build_archive()`, so the same project, draft and scope give the
  same bytes.
- **Layout:**
  - `manifest.json` at the root
  - `pack/schema-context.json` and `pack/schema-context.md`
  - `dictionary/data-dictionary.csv` and `dictionary/data-dictionary.xlsx`
  - `model/data-model.md` and `model/data-model.html`
  - `ontology/ontology.ttl`
  - `queries/<name>.sql`, the valid example queries in scope only
  - `schemas/llm-context.schema.json` and `schemas/docs-manifest.schema.json`, so a consumer can check
    the files offline
- **Byte-identical zips:**
  - entries in sorted path order, with a fixed timestamp of 1980-01-01 00:00:00
  - fixed file permissions and the deflate method at one fixed level
  - no extra fields and no comment
  - the XLSX is built with fixed document properties so it is byte-identical too, or it is left out of
    the zip if that can't be guaranteed; decided during task 8 and recorded in the contract page
- **Self-checking:** the manifest lists every other entry with its sha256. The manifest's own hash is not
  in it, and the command line prints it, so a pipeline can record it. A consumer checks the entries against
  the manifest when it loads the zip.
- **Not a project export:** it holds outputs only, never configs, drafts, lists, pools, sample files or
  `project.yaml`. Its `.sdgdocs.zip` name and its manifest (`"kind": "synthgen-docs-export"`) set it apart.
  Project import (`projectbundle.py`) refuses it with "this is a documentation export for other tools, not
  a project".
- **Safety:** every text entry passes the same leak check as the separate downloads before the zip is
  built. If any one is refused, no zip is made. Entry names come from fixed paths and checked query names,
  never from user text, so no entry can escape its folder.
- **Size caps:** the zip is refused above 50 MB, and a query that would push it over the cap is left out
  with a message.
- **Checks:** the manifest is leak-checked like the pack, and it holds no descriptions.

**Source identity.**
- `source_id` lives in `project.yaml`, beside `name` and `description`. It is set in project settings by
  whoever can change the description (`Workspace.set_source_id`, following `set_description`).
- **Format:** `^[a-z][a-z0-9-]{2,62}$`.
- **Default:** made from the project name when none is set, so an export never lacks one. Changing it after
  an export warns that consumers will see a new source.
- **Default ontology base IRI:** `https://example.com/ontology/<source_id>#`. It is reserved and fictional
  per CLAUDE.md, and the user can still change it.
- **Bundle:** exported and imported with the project. On import, an ID that clashes with another project's
  `source_id` in the workspace is refused with a prompt to choose another.

**Stable identifiers (`src/synthgen/docs/ids.py`).**
- **Default ID:** made from the name by one documented rule:
  - lower-case
  - each run of characters other than letters and digits becomes `_`
  - a column ID is its table ID plus `.` plus the column part
  - a link ID is `child>parent:col` (child table, parent table, then the child's columns)
  - a clash gets `~2`, `~3` in sorted order
- **Pinning:** an optional `id` key on a table entry and in `column_docs` pins an ID. The loader checks the
  format and that pinned IDs are unique.
- **Where IDs appear:** the pack (`id` on every table, column, join and example), the ontology (each item
  gets `dcterms:identifier`, and its IRI is built from the ID, so the concept IRIs from task 4 come from IDs
  rather than names), the manifest's `ids` map, and the dictionary CSV and XLSX (a new `id` column).
- **Rename hint:** a hint rule uses `schema/diff.py` between the adopted config's DDL and a newly imported
  one. When a table or column disappears and one with a similar name and the same columns or type appears,
  it suggests pinning the old ID. It never pins one itself.

**Reviewed versus inferred (`docs/ontology.py`).**
- **Marking a table reviewed:** a new optional `reviewed: true` key on a table entry, set with a **Mark
  reviewed** button in the Documentation tab. It goes into the user's draft and follows the usual
  draft-and-adopt process, so marking only counts once an owner adopts the draft.
- **What changes in the Turtle:**
  - A reviewed table's class and its datatype and object properties drop the `draft` note and get
    `sdg:status "reviewed"`. Everything else gets `sdg:status "draft"` as well as the existing note.
  - Each item states who wrote its label and definition: `sdg:labelOrigin "person"` (written in
    the config) or `"inferred"` (made from the name), and `sdg:definitionOrigin "person"` when it
    has a definition (`rdfs:comment`, as before). As built (task 5): plain annotation properties on
    the item rather than RDF reification, which would double the file's size for no gain to a
    reader; the standard annotation properties stay plain either way.
- **Vocabulary:** `sdg:` is a small fixed vocabulary, `https://synthdatagen.invalid/vocab#`, under the
  reserved `.invalid` domain already used by the pack schema's `$id`. It is described in the contract
  page and declared in every Turtle file.
- **The pack** carries the same facts as `status` and `origin` fields.
- **Suggestions:** an assistant suggestion counts as `person` once the user applies it, because the user
  accepted it. The proposal flow is unchanged.

**Export contract (`docs/export-contract.md`).**
- **Contents:** the export layout, every file and its format, the manifest and pack JSON Schemas (linked,
  not copied), the ontology conventions (class and property patterns, `dcterms:source` for the physical
  table and column, `dcterms:identifier`, the `sdg:` vocabulary, draft and reviewed), the query file
  header, the ID rules, and the versioning policy.
- **Versioning policy:** any change an existing reader would reject raises that format's version and
  `contract_version`. Changes are listed in the release notes.
- **Kept in step:** a test (`tests/test_export_contract.py`) checks that every example in the page
  validates against the published schemas and that the page names every manifest and pack field, so the
  page can't drift from the code.

**Descriptions.**
- **Hint:** a rule `_descriptions` in `assist/hints.py` ("N of M columns have no description; start with
  keys and status columns"). It names tables only and uses no AI.
- **AI:**
  - `assist/prompts/ontology_labels.md` (version 2) handles "describe the columns of <table>": blank
    column descriptions first, up to 10 changes per call.
  - The Documentation tab gets a **Suggest descriptions** button beside each table, shown only when the
    assistant and the `ontology_labels` task are on and `descriptions` is an allowed data class.
  - The context the task gets is unchanged: names, links and existing descriptions. Proposals are applied
    by the user to their own draft, as today.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| CHECK values | Always included, leak-checked | Owner-gated setting; leave out | Owner's choice; they come from the DDL, which CLAUDE.md allows, and literals are the commonest text-to-SQL error |
| Config choice values | Still never included | Include with the CHECK values | They live in config and list files, which the data-docs rules keep out |
| Generation comments | Off in the pack by default, option to include | Always on; removed | They describe synthetic generation, not meaning; still useful when the pack is used against synthetic data |
| AI descriptions | Extend the `ontology_labels` task | New task | CLAUDE.md lets descriptions be sent to the AI only for that task; no rule change needed |
| Example source | `queries/*.sql` with a comment header | YAML list in config | Reuses the CashBot format; real SQL files can be edited and run in normal tools |
| Editing pairs | Add, edit and delete in the Documentation tab; the server writes the file | Read-only list, files edited by hand | Owner's choice; stewards shouldn't need file access, and a server-written header can't be malformed |
| Where pairs live | Project files, like lists | Per-user draft config | They don't change generation, and project files keep one shared set that travels with the bundle |
| Concurrent edits | `base_sha256` check, 409 on mismatch | Last write wins | Hosted copies have several users |
| Concept IRIs | Shared naming helper | Look them up in the Turtle text | One rule, so the pack and ontology can't disagree |
| Command-line export | Move the core out of `ui/` | Call the web API | The command line must not need FastAPI or a running server |
| MCP server | Not in this spec | Build now | Owner's choice; it is a separate security surface |
| Entry point for consumers | `manifest.json` with fingerprints, no timestamp | No manifest; a manifest with a time and user | One file names the set; no timestamp keeps output byte-identical, and no user or host keeps identities out |
| Handover to MCP | One byte-identical `.sdgdocs.zip` from both the command line and the web app | Loose files only; reuse the project export zip | One file is easy to move and fingerprint; the project export carries inputs that consumers must not get |
| Source identity | `source_id` in `project.yaml` | The project name; a UUID | Readable and stable; a display name can change, and a UUID means nothing to a person |
| Stable IDs | Made from names by a fixed rule, with an optional pinned `id` | A random ID stored for every item | No config churn on every export; a pin is needed only on a rename, and a hint suggests it |
| Reviewed marking | A per-table `reviewed` key that counts once the draft is adopted | Per item; a separate review store | Fits the existing draft-and-adopt approval; per item is too fine for the reviews people actually do |
| Contract page | A hand-written page plus a test that checks it against the schemas | Generated docs | Readable for outside teams; the test stops drift |

## Risks and open questions
- **CHECK values could hold sensitive words** in a badly written DDL. The leak check runs on every output
  that holds them. A match refuses the export and names the cause.
- **Example queries are free text.** They could carry real identifiers in literals. They are leak-checked on
  import and on export, and never sent to the AI.
- **Pack v2 breaks consumers that use `additionalProperties: false`** against v1. `schema_version` changes,
  and the release notes say so.
- **Approximate rows describe the synthetic volume**, which may not match production. They are labelled
  "synthetic volume" in both forms.
- Open: should `--min-coverage` count tables, columns or both? (Assumed: columns. Table coverage is
  reported.)
- **IDs made from names change on a rename** unless someone pins the old ID. The rename hint covers the
  common case. The manifest's `ids` map lets a consumer notice what disappeared.
- **Reviewed could be read as "approved for production".** The contract page says it means only that a
  person checked the concept's name, definition and links in this app.
- **Changing `source_id` after exports exist** makes consumers see a new source. The web app warns before
  saving the change.
- **The contract becomes a promise.** Later changes to pack, manifest or ontology formats must follow the
  versioning policy, which adds a small cost to every future docs feature.
- Open: should `reviewed` be cleared automatically when a reviewed table's columns change in the DDL?
  (Assumed: yes. The rename and drift check clears it and says so in the hint.)
- **A new place to type free text.** The question and SQL could carry real names in literals. Mitigation:
  the fictional box, the leak check on every save, check and export, an audit log without the text, and a
  rule that the assistant never sees them.
- Open: should deleting a pair be limited to owners in hosted copies? (Assumed: no, same as lists. A removed
  file is kept aside.)

## Success criteria
- **Legal example:**
  - the pack shows `allowed: 'active', 'inactive', 'archived'` on `clients.status`
  - `closed_on IS NULL OR closed_on >= opened_on` appears as a CHECK on `clients`
  - no `generated as` text appears by default
  - the JSON validates against the published v2 schema
- **No config choice values** appear in any output (asserted in the tests).
- **CashBot example:** `synthgen docs` writes a pack whose example queries each carry a question, and none
  is included when `--around` leaves its tables out of scope.
- **Concept IRIs:** every `concept` IRI in the JSON exists in the Turtle file built in the same run.
- **Leak checks:** a denylisted term in a CHECK value or a query file refuses the export, from both the
  command line and the web app.
- **Pairs in the web app:**
  - a pair added in the Documentation tab appears in the next pack
  - editing it changes the pack, and deleting it removes it from the pack and keeps the file aside
  - a pair naming an unknown table, or matching the denylist, is refused and nothing is written
  - a `PUT` with a stale `base_sha256` returns 409
  - the audit log has no question or SQL text
  - a hand-written CashBot query opens in the dialog with its fields filled in
- **AI action:** with the assistant on and a fake provider, "Suggest descriptions" yields a proposal that
  changes nothing until the user applies it. The request holds no CHECK values, rows or query text.
- **Manifest:**
  - `synthgen docs` writes a `manifest.json` that validates against `schema/docs-manifest.schema.json`
  - its sha256 values match the files beside it
  - it holds no timestamp, user, host or path
- **Zip:**
  - `synthgen docs --zip` and **Download for MCP** give byte-identical zips for the same project, draft
    and scope, and two runs give the same bytes
  - every entry's sha256 matches the manifest
  - the zip holds no config, draft, list, pool, sample file or `project.yaml`
  - project import refuses a `.sdgdocs.zip`
  - a denylisted term in any entry means no zip is made
  - a reader written only from `docs/export-contract.md` (a test helper that doesn't import `synthgen`)
    opens the zip, checks the hashes and validates the JSON files against the bundled schemas
- **IDs:**
  - renaming a table in the DDL without a pin changes its ID and the rename hint appears
  - with the old ID pinned, the pack, ontology and manifest keep the old ID under the new name
  - two pinned IDs that clash are refused by the config check
- **Reviewed:** after an owner adopts a draft with `reviewed: true` on `clients`, the Turtle gives
  `sdg:status "reviewed"` and no draft note for `clients` and its properties, and leaves the rest as
  draft. The Turtle still parses with rdflib.
- **Contract page:** `tests/test_export_contract.py` passes, and fails if a pack or manifest field is
  added without the page being updated.
- **Determinism:** two runs give byte-identical files.
- **Regression:** the existing web API returns the same responses (`tests/test_ui_docs.py` unchanged), and
  `pytest` and `ruff` pass.
