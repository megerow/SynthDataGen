# PLAN: Excel tables in the Run's Excel file

Design: docs/specs/run-excel-tables/DESIGN.md

## Status
Approved

## Tasks
- [x] Shared helper `synthgen/xlsxfmt.py`: style constant, unique table names, column width, header check, table builder (with explicit columns); unit tests
- [x] Point `docs/render.py` at the shared helper without changing its output; existing dictionary tests pass
- [x] `write_xlsx`: widths before rows, table on each sheet with rows and valid headers, openpyxl write-only warning suppressed
- [x] Tests: tables cover header plus every row, style matches the dictionary, 0-row and About sheets have none, repeated headers give a plain sheet, same seed gives same bytes, values unchanged
- [x] Larger check: a few hundred thousand rows and many columns read back; time and memory noted
- [x] Guide: Run section and file-format description mention the tables
- [x] Full suite, `ruff check src tests`, norms review of the diff
