# DESIGN: Excel tables in the Run's Excel file

**PRD:** Pending — no formal PRD yet
**Branch:** feature/run-excel-tables (from `development`)
**Status:** Draft

## Problem and audience
The Excel file a Run writes (`dataset.xlsx`) has one plain sheet per table: a bold header and rows. The
Documentation tab's Excel dictionary already opens as real Excel Tables (blue banded style, filter buttons,
sized columns, frozen header). People who open the run output to look through the data want the same, without
applying "Format as Table" to every sheet by hand.

## Goals
- Every table sheet in `dataset.xlsx` that has rows is an Excel Table covering the header and all rows, in the
  same style as the dictionary (`TableStyleMedium2`, banded rows, filter buttons).
- Column widths sized from the content (capped), and a frozen header row, as in the dictionary file.
- Same rules as before: text is stored as text (never a formula), same seed gives the same bytes, and nothing
  about the generated values changes.

## Non-goals
- No change to CSV, JSON or SQL outputs, or to what the workbook contains (values, sheet names, About sheet content).
- No wrapping of long text in the data cells (it would make very tall rows); the dictionary wraps only its
  description-like columns.
- No number-format, date-format or per-column styling changes.
- The About sheet stays a plain block, not a table (it has a title and a seed line above its small list).

## Constraints
- The writer streams (`Workbook(write_only=True)`) so large runs (up to 1,048,575 rows per sheet) do not need
  the whole workbook in memory; the table must be added in that mode.
- Reproducible output: table names, ids and widths must be deterministic. `_make_reproducible` already fixes dates.
- Excel refuses or repairs a file whose table headers are empty, not text, or repeat (ignoring case). Such a sheet
  gets no table object (it stays a plain sheet) rather than a file Excel complains about.
- Table names must be unique in the workbook, start with a letter or underscore, and contain no spaces.
- No new dependency; formatting code is shared with the dictionary writer so the two stay the same.

## Architecture
- **Shared helper (`synthgen/xlsxfmt.py`, new)**: `TABLE_STYLE = "TableStyleMedium2"`, `table_name(sheet, used)`
  (sanitises a sheet name to `tbl_<name>`, unique), `column_width(title, values)` (longest of the title and the
  first 1,000 values, plus padding, clamped to 8–60), `headers_ok(headers)` (non-empty strings, unique ignoring
  case), `build_table(name, ref, headers)` (a `Table` with the style and, for write-only sheets, explicit
  `TableColumn`s). `docs/render.py` uses the same constants and helper so the two files cannot drift.
- **`writers.write_xlsx`**: for each table sheet, set `column_dimensions[...].width` before the first row is
  appended (write-only sheets need widths first), append the header and rows as now, then, if the table has at
  least one row and the headers are valid, `sheet.add_table(...)` with `ref = A1:<last column><rows + 1>`.
  openpyxl warns "you must add table columns manually" in write-only mode: the columns are supplied and that
  one warning is suppressed around the call.
- **Cost**: widths scan at most 1,000 rows per sheet; no extra pass over the data.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Same style as the dictionary | `TableStyleMedium2`, banded, via one shared helper | Copy the code | One definition keeps the two files identical |
| Header-only (0-row) sheets | Plain sheet, no table object | Table over the header | Some Excel versions reject a header-only table; the dictionary does the same |
| Wrap long text | No | Wrap all text columns | Wrapping thousands of long cells makes the sheet hard to scroll; the user did not ask |
| Widths | Sampled from the first 1,000 rows, capped at 60 | Scan every row; fixed width | Cheap and good enough; never a huge column |
| About sheet | Unchanged | Make it a table | It is a note plus a small list, not a data table |
| Odd headers | Skip the table, keep the sheet | Rename headers | Never alter column names in the data |

## Risks and open questions
- Write-only tables rely on explicit `TableColumn`s; verify a large workbook (many columns, 100k rows) opens in
  Excel without a repair prompt. I can read it back with openpyxl but cannot open Excel myself, so a manual check
  by the user is needed.
- Reproducibility test (same seed, same bytes) must still pass with the table parts in the file.
- Table filters over 1M rows are slow to open in Excel regardless; nothing new.
- A column name Excel treats specially in table headers (a leading `=` or a line break) is already stored as text;
  confirm it does not break the table.

## Success criteria
- A Run's `dataset.xlsx` read back has a table on each sheet with rows, covering the header and every row, with the
  dictionary's style; 0-row sheets have none; About has none.
- Widths are set and the header is frozen; values and sheet order are unchanged (existing tests pass).
- Two runs with the same seed give identical bytes.
- Header names that repeat ignoring case produce a plain sheet, not a broken file.
- Full suite and ruff clean; guide mentions the formatting.
