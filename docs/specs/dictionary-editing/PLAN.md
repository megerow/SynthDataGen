# PLAN: Dictionary editing — larger description fields, column dialog, Excel tables

Design: docs/specs/dictionary-editing/DESIGN.md

## Status
Approved

## Tasks
- [x] Excel: Table object on each non-empty sheet (unique names, TableStyleMedium2, banded rows), column widths, wrapped long text; keep text cells and freeze panes
- [x] Excel tests: tables cover header plus all rows, empty project has no table object, formula guard still holds, sheet reads back
- [x] Table block: full-width description textarea with counter, plus a table label input; saves through `save()`, coverage kept in step
- [x] Grid: read-only description preview with an Edit button (row click too) and a Label column; CSS for the clipped preview
- [x] Column dialog: shared `<dialog>` with read-only facts, Label and Description fields, counter, Save and Cancel; one edit request with up to two ops; error shown in the dialog
- [x] Column dialog: Previous and Next through the table's columns (save first when changed), focus handling, Esc cancels, focus returns to the row
- [x] Preview and coverage update after a save, including AI-applied suggestions
- [x] Browser check: extend `scripts/check_docs_render.py` for dialog open, save, Previous/Next, Esc, blocked term
- [x] Tests: static page checks in `tests/test_ui_docs.py`
- [x] Documentation: USER-GUIDE and `assist/guide.md` Documentation section, screenshot refresh
- [x] Full suite, `ruff check src tests`, norms review of the diff
