# DESIGN: `values_file` for the `choice` generator (project lists)

**PRD:** Pending — no formal PRD yet (request from the owner, 2026-12-16)
**Branch:** feature/choice-values-file (cut from feature/gendered-names, which is cut from feature/name-generators; none of the three is merged yet)
**Status:** Implemented (2026-12-16)

## Problem and audience

`choice` takes its values inline in the config. A column such as a job title can have 100 to 200 values.
Pasted into the config, that list makes the config long, cannot be shared between columns or configs, and is
awkward to edit in the app. The owner wants to pull the values from a list they create.

Audience: analysts and developers who need a long, project-specific vocabulary (job titles first;
departments, practice areas, and similar lists later); the SynthDataGen owner.

## Goals

1. `choice` accepts `values_file: lists/<name>.txt` instead of `values`.
2. A list file is plain text: one value per line, optional weight, comments allowed. The same list can be
   used by several columns and configs of the project.
3. Lists live in the project's `lists/` folder, and users can **upload, view, download and delete them in
   the app** (a "Lists" panel modelled on the project's sample files).
4. Every value is leak-checked when the config loads, like pack vocabulary.
5. Project export and import carry the lists, with checksums and an import-time leak check, like packs.
6. A run's manifest records each list used and its SHA-256, so a run can be reproduced.
7. Deterministic per seed. Documented where generators are documented.

## Non-goals

- No numeric lists in this change: `values_file` is for text columns. (`values` still works for numbers.)
- No CSV or multi-column files, no Excel lists, no lists outside the project's `lists/` folder.
- No shared, workspace-wide list library (a project's lists belong to the project).
- No change to `listed`, `rows:`, packs, or the sample-file library.
- No list editing inside the app beyond upload, view, download and delete (replace by uploading again).
- The AI assistant is not given list contents and gets no new way to read or change lists (see Constraints).

## Constraints

- CLAUDE.md data-handling rules: lists must hold fictional values only; no real client, matter or personnel
  data. An upload therefore needs the same "I confirm this is fictional" confirmation the sample files use,
  and the leak check runs on every value.
- **Assistant rule:** the AI assistant may be sent only the question, help text, table and column names,
  and config settings without data values. A `values_file` path is a setting; the file's contents are data
  and must never be sent. The assistant cannot upload, read or delete lists.
- **Path safety:** `values_file` must match `lists/<name>.txt` (letters, digits, `_`, `.`, `-`; at most 64
  characters), be resolved inside the project's `lists/` folder, and never follow a link out of it. No
  absolute paths, no `..`. This is what lets users edit the setting in the app while the DDL, packs and
  safety settings stay locked.
- Same size discipline as other project files: limits on file size, number of values, value length, and
  lists per project (numbers set in the plan, in line with the sample-file limits).
- Config files are UTF-8; list files are UTF-8 (BOM tolerated).
- Existing seeds: `choice` with inline `values` is unchanged.

## Architecture

### The setting

`choice` takes exactly one of `values` or `values_file`. With `values_file`, the loader reads the file once,
parses it, leak-checks each value, and gives the generator the values as if they had been written inline
(a list, or a value-to-weight map when any line has a weight). The generator itself is unchanged.

### File format (`lists/<name>.txt`)

- UTF-8, one value per line; surrounding spaces trimmed.
- Blank lines and lines starting with `#` are ignored.
- Optional weight: a line ends with a weight when the text after its **last tab or last comma** is a
  positive number. Otherwise the whole line is the value, so "Vice President, Sales" works. A line with no
  weight counts as 1.
- Duplicate values (ignoring case) are an error that names both lines.
- Errors name the file and line: empty file, too many values, a value that is too long, a bad weight, a
  value longer than the column when the column has a length (same rule as inline `choice` values; the first
  plan task checks what that rule is today).

### Where the loader reads from

Like packs, the path is relative to the config's folder. Spike result: the web app writes a draft or a run's
config to a scratch file inside the project folder before checking or running it ("checked where it would
live so relative paths resolve"), and the command line uses the config's own folder, so in every case the
config's folder is the project folder and `lists/...` resolves exactly as `packs/...` does.

Spike results and limits: inline `choice` does no length check (an over-long value fails later in the row
checks), so a list value longer than its column is reported at load time with the file name. Limits:
256 KB per file, 5,000 values, 200 characters per value, 50 lists per project (the same 50 as the project
sample-file limit).

### Files and code

- `src/synthgen/lists.py` (new): parse, validate and leak-check a list; the path rule; limits.
- `src/synthgen/config/loader.py`: resolve `values_file`, report errors with the config location; reject
  both `values` and `values_file`, and `values_file` on a non-text column.
- `src/synthgen/config/generators.py`, `generator_reference.py`, `schema/config.schema.json` (regenerate),
  `docs/guide/USER-GUIDE.md` (regenerate and add a "Lists" section), `src/synthgen/assist/guide.md` (sync).
- `src/synthgen/engine.py`, `generators/base.py` (`Env.lists`) and `audit.py`: the loader keeps each parsed
  list on the `Config`; `Choice` reads it from `Env`; the run manifest records each list's name, value count
  and SHA-256 (as pack info is). `summary.py` and `validators/distribution.py` read the values through
  `lists.configured_values`.
- `src/synthgen/projectbundle.py`: export the project's `lists/<name>.txt` files (all of them, not only the
  ones a config names, so an uploaded list is not lost; a list a config uses must be present; allow-listed
  name pattern, size limits, SHA-256 in `export.json`); on import, re-check name, size, parse, and leak check before writing.
- `src/synthgen/ui/lists.py` (new), `static/lists.js` and a list drop-down for `values_file` in
  `static/settings.js`: list, upload (with the fictional
  confirmation), view the first lines and the count, download, delete (refused while a config or draft
  uses it, as for samples); an audit log line per change with name, size and count only, never values.
- `src/synthgen/assist/`: tests that list contents never enter the assistant's context.

## Key decisions and alternatives

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Location | Project `lists/` folder with UI upload (owner, 2026-12-16) | Hand-placed files only; reuse `packs/` | Analysts need to add lists without folder access, and packs are locked in the app |
| Format | Text, one per line, optional weight (owner) | Titles only; CSV with a column name | Easy to paste from a spreadsheet; weights match the inline map |
| Weight parsing | A trailing number after the last tab or comma | Tab only; a separate weights column | Titles often hold commas; the numeric-tail rule keeps them intact |
| Scope | Export/import and per-value leak check included (owner) | Skip export; check only on upload | A project that loses its lists on export is broken; the check belongs at the point values are used |
| Assistant | No list access, no new features (owner left it out) | Let the assistant suggest lists | Contents are data and must never go to the AI assistant |
| Types | Text columns only | Numbers too | Not needed for job titles; avoids number parsing rules |
| Branch | Stacked on feature/gendered-names (owner) | Branch from development | Three features regenerate the same schema and guide files; stacking avoids conflicts |

## Risks and open questions

1. **Path traversal and links.** Mitigation: strict name pattern, resolve and confirm the file is inside
   `lists/`, refuse links, tests for `..`, absolute paths and symlinks.
2. **Draft and run resolution.** Settled by the spike (see Architecture): the config's folder is always the
   project folder.
3. **Real data in a list.** A user could paste real names or titles of real people. Mitigation: the
   fictional confirmation, the leak check against the blocked-terms list, and the audit log. A job title
   list is low risk, but the tool cannot know a value is real; say so in the guide.
4. **Import trust.** An imported list is untrusted. It follows the packs path: name allow-list, size limits,
   checksum, leak check, nothing written before all checks pass.
5. **Reproducibility.** Editing a list changes output for the same seed. The manifest records the list
   checksum so a difference is explainable.
6. **UI scope.** The Lists panel is the largest part of this feature; it follows the existing sample-file
   code closely to keep it small.

## Success criteria

- A config with `values_file: lists/job_titles.txt` on a text column generates only values from that file,
  with weights honoured, and is identical for the same seed.
- A 200-line list works; a title with a comma ("Vice President, Sales") is kept whole; a weighted line
  (`Associate, 30`) is read as a weight.
- Rejected with a clear message naming file and line: missing file, empty file, duplicate value, bad
  weight, too long, blocked term, both `values` and `values_file`, a numeric column, a path outside
  `lists/`.
- The Lists panel uploads (with confirmation), shows count and first lines, downloads, and deletes; delete
  is refused while a config or draft uses the list.
- Export then import of a project with a list gives the same list, checked against its checksum; a
  tampered or blocked-term list is refused on import.
- The run manifest records each list's checksum.
- No test or code path sends list contents to the assistant.
- Full test suite and `ruff` pass (no new `ruff` errors); schema and guides regenerated.
