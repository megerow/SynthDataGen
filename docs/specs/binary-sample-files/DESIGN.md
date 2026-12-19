# DESIGN: Sample files for binary (VARBINARY) columns

**PRD:** Pending — no formal PRD yet (request from the owner, Mark Gerow)
**Branch:** feature/binary-sample-files (branched from feature/synthetic-data-generator)
**Status:** Implemented

## Problem and audience
Columns such as `Attachment.OriginalBinary` and `ProcessedBinary` (VARBINARY) have no generator, so they are left NULL and an application that opens the attachment has nothing to open. Analysts want realistic, openable files in those columns, of chosen types, matching the file name stored in the same row.

## Goals
- A new `sample_file` generator for binary columns that fills each row with the bytes of a fictional sample file.
- Choose the types: an explicit list (`["pdf","xlsx"]`), or tick boxes in the UI from the types that exist.
- **Sync with another column:** `follow: FileName` picks, for each row, a sample whose type matches the extension of that row's file name, so a `.pdf` name always has PDF bytes.
- A set of built-in fictional samples ships with the tool, and an owner-approved shared library lets approvers add more.
- Clear previews, exports and errors even though the values are large.

## Non-goals
- Analysts uploading files of their own (decided with the owner: built-in plus approver-managed library only).
- Generating new document content per row (every row of a type reuses one of that type's samples; a type may have several samples, chosen by seeded random).
- Writing the files out as separate files on disk (possible later, driven by the same file-name column).
- Rewriting the bytes to contain the row's own data.

## Constraints
- CLAUDE.md: no real client, matter or personnel data anywhere. A sample file is data, so every sample must be demonstrably fictional (see Risks).
- The core generator needs no LLM and no database; samples are static files.
- Determinism: the same seed gives the same sample choice for every row.
- Size: the owner chose the **larger cap** (up to 5 MB per sample), so memory and output size need guards.

## Architecture
- **Samples.** A built-in set under the package (`samples/`, with a manifest listing name, type, size, SHA-256), produced by a script from fictional text: pdf, docx, xlsx, txt, csv, png, jpg, rtf, eml. Tests assert each file parses and matches its manifest hash. The workspace may add `<workspace>/samples/` (shared library, same manifest format), added through the app by approvers (feature `ui-approval`) or by hand by whoever controls the folder.
- **Generator `sample_file`** (binary-category columns only: BINARY, VARBINARY, IMAGE). Params: `types` (list), `samples` (explicit names, optional), `follow` (a column in the same table, optional). There is deliberately no fallback: a name whose extension has no sample is an error, as chosen. The engine's within-row ordering (as for `date_offset`'s `from`) makes the followed column generate first.
- **Config validation:** unknown types, a `follow` column that does not exist or is not text, and, when the followed column uses the `filename` generator, extensions with no sample are rejected at load, naming the file and line.
- **Values** are shared `bytes` objects (not copied per row), so memory is the number of distinct samples, not rows.
- **Output:** the SQL Server and SQLite loaders bind the real bytes. CSV, Excel and JSON write a text placeholder such as `<pdf, 48,213 bytes>`, because cells have size limits and hex of a 5 MB file is useless. The SQL-script writer emits hex literals only when the total is under a cap, and otherwise refuses with advice to load directly. The preview grid shows type and size; Excel/CSV downloads use the placeholder.
- **Preview guard:** a preview estimates total bytes (rows x average sample size) and refuses above a cap, naming the column and suggesting a smaller preset.
- **UI:** Settings, Columns shows for a binary column a multi-select of file types (built-in plus library), an optional "match the file name in column ___" picker, and a note on what a preview or export will show. Help, glossary and tooltips explain it.
- **Library management (approvers only):** upload endpoint with checks: size cap, allowed type list, magic-number check that the content matches the type, a required "these are fictional" confirmation, text extracted from txt/csv/docx/xlsx/pdf run through the leak check, and an audit line (who, when, hash).

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Source of files | Built-in samples plus approver-managed library | Analyst uploads | Chosen by the owner; analyst uploads risk real documents entering the tool. |
| Sync rule | Follow the extension, error if no sample | Fallback sample or NULL | Chosen by the owner; silent fallbacks hide mismatches. |
| Size cap | Larger (5 MB per sample) | 256 KB | Chosen by the owner; guards added for preview and script output. |
| Value representation | Shared bytes per sample | Copy per row | Rows x size would exhaust memory. |
| Flat-file output | Placeholder text in CSV/Excel/JSON | Hex or base64 | Excel's 32,767-character cell limit; unreadable anyway. |
| Dependency on approvals | Library upload uses the approver list from `ui-approval` | A separate permission | One notion of "approver". Build `ui-approval` first. |

## Risks and open questions
- **Real data in a sample.** The largest risk: a library file might contain real content. Mitigations: approvers only; confirmation; leak check on extractable text; audit log; documented procedure. Images and PDFs of scanned text cannot be checked automatically, so reviewers must look. The owner should confirm this level of control is acceptable.
- **Large outputs.** 5 MB per row in a database is heavy even when the bytes are shared in memory; document it and warn on the Run screen.
- **Formats.** pdf and eml must be hand-built small valid files; tests check structure but not that every viewer opens them. A manual check in Word, Excel and a PDF viewer is needed.
- **Loader support.** Binding bytes for SQL Server and SQLite is simple, but the SQL Server leg has only been tested with fakes so far (existing limitation).
- Open: should a column's value (a code naming the sample) be able to choose the sample per row? Not in this version.

## Success criteria
- A `sample_file` column with `types: [pdf, xlsx]` yields only those types, deterministically.
- With `follow: FileName`, every row's bytes match its name's extension; a missing type fails with a message naming the available ones.
- Built-in samples open in Word, Excel, a PDF viewer and an image viewer (manual check recorded in docs/e2e-report.md).
- A SQLite load stores exact bytes (round-trip test); previews and Excel/CSV show placeholders; oversize previews are refused.
- Non-approvers cannot add to the library (server-side 403); an upload with a wrong magic number, oversize, or text matching the leak list is refused.
