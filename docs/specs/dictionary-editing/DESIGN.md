# DESIGN: Dictionary editing — larger description fields, column dialog, Excel tables

**PRD:** Pending — no formal PRD yet
**Branch:** feature/dictionary-editing (from `development`)
**Status:** Draft

## Problem and audience
In the Documentation tab the table description is a narrow one-line input, and each column description is a
small input squeezed into the grid, so a real definition cannot be read or written comfortably. The Excel
dictionary opens as plain sheets; reviewers apply "Format as Table" by hand every time. Audience: people who
write and review the dictionary (data stewards, ontology modellers).

## Goals
- Table description: a multi-line box the full width of the dictionary panel (plus the table's label, which
  has no place to be edited today).
- Column description and label: edited in a dialog opened from the row, with the column's facts shown read-only.
- The grid shows a read-only preview of each description; clicking the row (or an Edit button) opens the dialog.
- The Excel file opens with a real Excel Table on each sheet, sized columns, wrapped long text, frozen header.

## Non-goals
- No change to what is stored (`description`, `label`, `column_docs` in the config), the limits (2000 / 120
  characters), or the other formats (Markdown, CSV, HTML, Turtle, LLM pack).
- No rich text or Markdown in descriptions. No bulk edit or import from Excel.
- No change to the AI suggestion flow, except that its applied suggestions now show in the new preview.

## Constraints
- Same data rules: descriptions are fictional words only; the existing leak check on save still runs and its
  errors are shown in the dialog next to the field, naming the place and never the term.
- Strict CSP (no inline script or style); the dialog is a native `<dialog>` element with classes from `app.css`.
- Keyboard and screen readers: focus moves into the dialog, Esc cancels, focus returns to the row's button;
  labels on every field.
- Excel cells stay text (formula guard), and table headers must be unique non-empty text.

## Architecture
- **Table block (`docs.js`)**: the one-line input becomes a `<textarea rows=4>` at 100% width with a counter
  (`n / 2000`), and a Table label input (max 120) above it. Both save on change through the existing `save()`
  helper (set, or delete when emptied), so coverage counts keep working.
- **Column dialog (`docs.js`, `app.css`)**: one shared `<dialog>` per tab. Opened with a column's table and
  name. Shows read-only: column, type, key, links, how it is generated. Editable: Label (input, 120) and
  Description (textarea, 2000, counter). Buttons: Save, Cancel, Previous, Next. Previous/Next move through the
  table's columns, saving first when the text changed (a failed save stays on the column and shows the error).
  Save sends one `/config/{config}/edit` request with up to two ops (label, description).
- **Grid**: the Description cell becomes a read-only preview (first line, clipped by CSS, faint "Add a
  description" when empty) with an Edit button; the row is also clickable. Label is shown in a narrow column.
- **Excel (`render.py`)**: for each sheet add an `openpyxl.worksheet.table.Table` over the data range with
  `TableStyleMedium2` and banded rows; set column widths from content (capped), wrap text on Description,
  Generator and Label, keep `freeze_panes`. With no data rows, skip the table object (Excel rejects a table
  with only a header row in some versions) and keep the header styled. Cells remain `data_type = "s"`.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Column editor | Dialog with Save/Cancel and Previous/Next | Bigger inline textarea; side drawer | Requested; the dialog gives room for a long definition and the read-only facts to write it from |
| Grid description cell | Read-only preview, click to edit | Keep small input plus a dialog button | One way to edit; no cramped inputs; chosen with the user |
| Saving | Explicit Save in the dialog (auto on Previous/Next), on change for table fields | Autosave everything | Matches a dialog's Cancel; table fields keep today's behaviour |
| Excel tables | Real Excel Tables via openpyxl on all three sheets | Autofilter only; styling without Table objects | Gives filter, banding and structured references; chosen with the user |
| Native `<dialog>` | `showModal()` | Bootstrap modal JS | No extra script, focus trap and Esc built in |

## Risks and open questions
- Excel Table names must be unique, start with a letter, and no spaces; use fixed names (`Columns`, `Tables`,
  `Links` become `tblColumns` etc.). Verify the file opens in Excel without a repair prompt (openpyxl output is
  read back in tests; Excel itself is checked by hand).
- An Excel table over a range containing an empty header cell is invalid; headers are fixed and non-empty.
- Very long descriptions make tall rows in Excel; wrap is on but row height is left to Excel.
- Previous/Next while a save fails: the dialog stays put with the error; confirm this is not confusing.
- A `<dialog>` in a page under the strict CSP: `::backdrop` styling must come from `app.css`.

## Success criteria
- Table description box spans the panel; label and description save and update the coverage line.
- In a real browser (extend `scripts/check_docs_render.py`): open the dialog from a row, type a label and
  description, Save, and see the preview update; Previous/Next change the column; Esc cancels without saving;
  a blocked term shows the error in the dialog and nothing is saved.
- Excel: the workbook read back has a Table on each non-empty sheet covering header plus all rows; the file
  still has text cells only; existing formula-guard tests pass; opens in Excel as a table (manual check).
- Full suite and ruff clean; guide updated.
