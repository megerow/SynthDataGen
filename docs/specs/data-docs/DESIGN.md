# DESIGN: Data documentation (data dictionary, data model, draft ontology)

**PRD:** Pending — no formal PRD yet
**Branch:** feature/data-docs
**Status:** Draft

## Problem and audience
A project's structure is visible only as tables on the Overview and Settings screens, plus the Diagram tab.
There is no document to hand to someone else. Two audiences:
- **Reviewers and approvers** of a synthetic dataset need a readable description of what it contains and how
  it is built (tables, columns, keys, links, how each column is generated).
- **Data and ontology modellers** need files they can load into other tools (CSV/XLSX for governance
  tools, OWL/Turtle for modelling tools).
- **LLMs and MCP servers** that turn natural-language questions into SQL against the (synthetic) database. They
  need a compact, unambiguous description of tables, columns, types, keys, join paths and plain-language
  meaning, which the dictionary and ontology already hold, in a form that fits a prompt or a tool response.

## Goals
- A new **Documentation** tab on the project screen with three outputs, built from the chosen configuration
  (including the user's draft), with the same table filter as the Diagram tab (all, one schema, neighbourhood):
  1. **Data dictionary**: per table and column: SQL type, nullability, PK/FK and linked parent, and how the
     column is generated (kind, pool or list name, range, choice-value file *name*; never data values), plus a
     **Description** for every table and column.
  2. **Data model document**: one document with the ERD (the Diagram tab's text, reused), the table list, the
     links with inferred cardinality, and the dictionary.
  3. **Draft ontology**: OWL in Turtle, rule-based, every inferred item tagged as draft needing review.
- Downloads: Markdown (full data model document), CSV (dictionary), XLSX (dictionary), self-contained HTML
  (data model document with the rendered diagram, printable, offline), **PDF** (the data model document, made
  by the browser's print-to-PDF from the HTML export, see Architecture), and an **LLM context pack** (below).
- **LLM context pack** for text-to-SQL: a deterministic, token-economical export in two forms:
  1. `schema-context.md`: per table a `CREATE TABLE`-style block (names, types, PK, FK) with the description as
     a comment, then a **join paths** section (every link as `child.col = parent.col`, with cardinality, and
     declared links marked), a short **glossary** from the ontology labels, and a fixed **SQL dialect note**
     (T-SQL, schema-qualified, bracket-quoted names where needed).
  2. `schema-context.json`: the same facts as structured data (tables, columns, links, descriptions, labels),
     validated against a published JSON Schema, for tools and MCP servers to load.
  Scope filter applies, so a large schema can be sent as the relevant subset. Never any rows, sample values,
  pool items or choice values: names, types, keys, descriptions only.
- **Descriptions** are written in the UI and kept in the project config per draft (new optional keys), so they
  follow the draft/adopted rules, are exported with the project, and survive regeneration.
- **Optional AI wording** for the ontology (owner-enabled assistant only): suggests concept names and
  definitions, which the user accepts into their own draft.

## Non-goals
- No second diagram: the data model document reuses `erd.build_erd`; the Diagram tab is unchanged.
- No ontology reasoning, no import of existing ontologies, no SHACL, no SPARQL endpoint.
- No generated or preview rows, sample-file contents or pool items in any output.
- No guessing of links (unchanged), no database connection, no LLM in the core output paths.
- The AI never writes shared or locked settings, never saves anything itself.
- No MCP server and no natural-language-to-SQL feature in this version: the context pack is a file or API
  response that an external LLM or MCP server consumes. Running such an LLM is outside this app (and outside
  the CLAUDE.md allowed LLM paths). An MCP server is a possible follow-up feature with its own spec.
- No server-side PDF engine (no new dependency): see Architecture, PDF.

## Constraints
- CLAUDE.md hard rules: core generation of all three outputs is deterministic and needs no LLM and no
  database; outputs hold names, types, keys, settings and user-written descriptions only.
- Deterministic text: same schema and config give byte-identical Markdown, CSV and Turtle (sorted tables,
  columns in DDL order).
- All identifiers and IRIs come from the schema; the ontology base IRI defaults to a reserved fictional
  namespace (`https://example.com/ontology/<project-slug>#`), editable by the user.
- Output must never carry injected markup: Markdown/HTML escaping, CSV formula injection guard
  (cells starting `= + - @` prefixed), Turtle string and IRI escaping.
- The HTML export is one file with inline style (viewed from disk, not under the app's CSP) and an inline
  SVG made by the Diagram viewer; no script in the file.
- `openpyxl` is already in the `ui` extra; no new dependency. The XLSX is built in memory.
- **CLAUDE.md must be amended** for the AI option (see Architecture, AI wording) before that task is built.

## Architecture
**Model layer (server, Python, tested).** New module `src/synthgen/docs/` (package):
- `dictionary.py`: `build_dictionary(schema, cfg, *, tables=None) -> Dictionary`, a plain dataclass tree
  (tables → columns) holding schema facts, generator summary (from the column's config entry; names of pools,
  lists and files only), and descriptions. Everything else renders from this one object.
- `render.py`: `to_markdown`, `to_csv`, `to_xlsx`, `to_html` from `Dictionary` + the ERD text.
- `ontology.py`: `build_ontology(dictionary, *, base_iri, labels=None) -> str` (Turtle).

**Descriptions in the config.** New optional keys under the existing table and column entries:
`description` and `label` (strings, length-capped) on a table, and a `column_docs` map (column → `description`,
`label`) beside `columns`, because most columns have no generator entry to hang a description on; schema and loader updated; unknown-key
behaviour unchanged. Descriptions are user text, so the leak checker runs over them when they are saved
and again before they go to the assistant.

**Ontology rules (conservative, every inferred item flagged).**
- Table → `owl:Class`; label from the table name, split on case and underscores; `rdfs:comment` from the
  description if present.
- Non-key, non-link column → `owl:DatatypeProperty`, `rdfs:domain` the table class, `rdfs:range` an XSD type
  from the SQL type.
- Link (DDL key or declared) → `owl:ObjectProperty` from child class to parent class, named `has<Parent>`
  by default, `rdfs:comment` carrying the cardinality (from nullability, as in the ERD).
- **Junction tables** (exactly two links, the link columns make up the key, at most 2 other columns) are
  flagged as a *candidate relationship* and also described as a class, since the schema cannot say which.
- **Subclass hint** only where a child's whole primary key is its link to the parent (one-to-one).
- Every inferred triple gets `skos:note "draft: inferred from schema, needs review"` or an
  `a :DraftItem` marker, so reviewers can find what is guessed; the header says it is a draft.
- Choice-value columns are *not* turned into enumerations in this version (value files hold data).
  Amended by `schema-context-accuracy`: values listed in a DDL CHECK constraint are schema, not data, and
  are included (leak-checked) as allowed values and as draft enumerations. Config `choice`/`listed`/`constant`
  values and list files are still never included.

**AI wording (optional, owner-enabled).** A new assistant task `ontology_labels`, Claude API only, available
only when `assistant_enabled` is set. It is sent: table names, column names, link pairs, and user-written
descriptions (masked and leak-checked like all assistant context). It returns proposed class labels and
definitions as an *edit proposal for the user's own draft descriptions/labels*, applied only when the user
accepts, like the existing `propose_edit` flow. It is never sent rows, samples, pool items or credentials,
and cannot change shared or locked settings. **CLAUDE.md change** (approved in discovery): the assistant's
allowed-input list adds "user-written table and column descriptions". Ontology labels accepted by the user
are stored as config `label` keys beside `description`. As built: descriptions are their own locked data class,
`descriptions` (not in the default list, so an owner must list it), used only by the `ontology_labels` task; the ordinary
`settings` part of every other task leaves descriptions and labels out; a proposed description is leak-checked when the
proposal is vetted and again when the user applies it; the task is given names and descriptions only (no guide, settings,
findings or run output) and may only call `propose_edit`.

**LLM context pack.** `docs/llm_context.py`: `to_llm_markdown(dictionary, links)` and `to_llm_json(...)` from the
same `Dictionary`. Rules: stable order; types written as T-SQL types; descriptions truncated to a cap; join
paths derived from the same link list as the ERD (so declared links are included, marked `declared`); a
`generated_by` header with project name and date but no user name, host or path; a header line stating the
content is names and descriptions only. The JSON has a `schema_version` and ships with its JSON Schema
(`schema/llm-context.schema.json`), tested against the output. A size estimate (characters and rough tokens)
is shown in the UI so users can pick a scope that fits their model's window. Because descriptions are user
text, the pack applies the same leak check as the assistant context before download.

**PDF.** No PDF library is added. The HTML export carries a print stylesheet (page size, margins, page breaks
between tables, diagram scaled to the page) and the Documentation tab's **PDF** button opens that document in
a new tab and calls the browser's print dialog ("Save as PDF"). A tested server-side PDF would need a new
dependency (for example reportlab plus an SVG converter, or a headless browser), which is not allowed to be
added without an allowlist decision; if you want a one-click `.pdf` file, that is the follow-up.

**Endpoints.** `GET /api/projects/{name}/docs?config=&tables=&schema=&around=&depth=` returns JSON
(`dictionary`, `links`, `erd`, `ontology_preview`); `GET .../docs/download?format=md|csv|xlsx|html|ttl|llm-md|llm-json&...`
returns the file with `Content-Disposition: attachment` and an ASCII filename. Both reuse the schema with
declared links applied (as `UiService.tables` does) and the user's draft. Descriptions are saved through the
existing draft-edit path (`configedit.py`); no new write endpoint for config.

**UI.** New `ui/static/docs.js` (`docsTab`), added to `TABS` in `project.js`: scope controls (as Diagram), a
dictionary grid with an editable Description column for the user's own draft, download buttons, a Turtle
preview, and, when the assistant is on, a **Suggest names and definitions** button. The HTML export embeds
the SVG obtained from the existing sandboxed viewer (browser side), then is downloaded by the parent, as the
Diagram tab does for SVG.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Data model | ERD + dictionary in one document, ERD reused | ERD only; separate pieces | Owner's choice; the ERD alone has no definitions and hides most columns |
| Rendering code | Python, one `Dictionary` object feeds every format | Per-format builders; build in JavaScript | Testable with pytest, one source of truth, identical text from API and any later CLI command |
| Descriptions | Config keys per draft | Export-only blank column; DDL comments | Survive regeneration, follow draft/adopted rules, travel with the project bundle |
| Ontology | Rule-based OWL/Turtle, flagged draft | Richer inference; JSON-LD | Deterministic and reviewable; Turtle loads in common tools; richer inference over-claims |
| AI wording | Optional assistant task, user applies suggestions | None; AI in the core builder | Core stays LLM-free; assistant is already the single approved path |
| XLSX | openpyxl (already a `ui` dependency) | Hand-built XML | No new dependency |
| HTML export | Static file with inline SVG | Needs the app to view | Offline, printable, shareable |
| PDF | Browser print-to-PDF of the HTML export | Server-side PDF library; headless browser | No new dependency or allowlist decision; diagram already renders in the browser |
| LLM audience | Context pack (Markdown + JSON with schema), no MCP server yet | Build an MCP server now | Pack is testable and useful immediately; an MCP server is a separate security surface (auth, hosting) that needs its own spec |

## Risks and open questions
- **Descriptions as a new data-entry surface.** Users could paste real client or matter text. Mitigation:
  leak-check on save, a visible warning ("fictional descriptions only"), and masking before any assistant call.
- **Turtle/IRI correctness.** Names with spaces, quotes and unicode (`"VC Name"`, `Contact(s) Email Address`) must
  produce valid IRIs and literals; test with a Turtle parser. Is `rdflib` acceptable as a **dev-only** test
  dependency? (Assumed yes; not a runtime dependency.)
- **Draft being mistaken for a finished ontology.** Header, per-item flags and UI wording must say draft.
- **Config schema growth:** `description` and `label` keys must round-trip through export/import and the
  loader; check the bundle format version.
- **Assistant rule change** needs the owner's explicit CLAUDE.md edit (a task below) and an update to the
  assistant guide and the leak/contents tests so the new input kind is covered.
- **Large schemas:** same cap as the Diagram tab for the ERD part; dictionary and ontology are not capped but
  the on-screen grid pages.
- **The pack leaves the app.** Once downloaded and pasted into an external LLM, it is outside our controls.
  Mitigation: the pack holds only names, types, keys and fictional descriptions (leak-checked), and the
  header says so. Does the owner want the pack download limited to owners and drafters, or logged in the
  audit trail (counts only)? (Assumed: allowed to every role that can open the project, with a count-only log line.)
- **Text-to-SQL quality** depends on good descriptions; blank descriptions give a weak pack. The UI shows
  how many tables and columns have none.
- **PDF via print** gives less control (headers, fonts) than a server PDF and depends on the user's browser.
- Open: should the pack include the generator kinds (for example "email address", "date between ...")? They help
  an LLM pick sensible filters, but reveal generation settings. (Assumed: include the kind only, not ranges.)
- Open: should the Documentation tab be visible to every role? (Assumed: everyone who can open the project, as
  with Diagram.)
- Open: the generator summary of a column: only the kind and names, or also numeric ranges and weights? (Assumed:
  kind, named pool/list/file, numeric ranges; never choice values themselves. DDL CHECK values are
  included since `schema-context-accuracy`.)

## Success criteria
- On the Pitchbook project, the Documentation tab produces a dictionary for all 28 tables, with generator
  settings and no data values; the Markdown, CSV, XLSX and HTML downloads open without error.
- A description entered in the user's draft appears in all four formats and in the ontology; it is not in
  another user's output.
- The Turtle file parses with a standard parser, uses only `example.com` IRIs by default, and every inferred
  item carries the draft flag; a junction table is flagged as a candidate relationship.
- The LLM context pack for Pitchbook lists every table with `CREATE TABLE`-style blocks, a join-paths section
  that includes declared links, and a JSON file that validates against its JSON Schema; no value from any
  data file appears in it.
- The PDF button produces a paginated PDF of the data model document with the diagram legible (checked
  manually in Edge and by the headless-browser script printing to PDF).
- Same schema and config give identical output on every call; hostile names and descriptions (`=cmd|...`,
  `<script>`, quotes) are escaped in every format.
- With the assistant off, no button and no assistant call; with it on, only names, links and descriptions
  (masked, leak-checked) are sent, and suggestions change nothing until the user accepts.
