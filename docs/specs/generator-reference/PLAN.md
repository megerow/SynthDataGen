# PLAN: Generator reference

Design: docs/specs/generator-reference/DESIGN.md

## Status
Implemented

## Tasks
- [x] `GeneratorSpec` gains `use_for`, `needs` (added: the generators that cannot work alone) and `example`; the catalogue endpoint returns them; existing behaviour unchanged
- [x] Write `use_for` and `example` for all 25 generators (placeholder values only); compare with the hand-written guide table first and move any detail it has that the code lacks into the description or note
- [x] Tests: every generator has a description, note and example; each example passes the config schema; self-contained examples generate data and pass the checks; the list of generators that need other context (pool, samples, parent rows) is explicit, with the reason; examples hold only reserved or fictional values
- [x] `scripts/build_generator_reference.py`: generates the overview table, the settings every generator accepts, and one `#####` entry per generator between markers in the user guide; replaces the hand-written table
- [x] Test that the guide's generated section equals what the script produces, and that the package's copy of the guide is in sync (re-run the sync script)
- [x] Guide splitter reads headings to level five (entries inherit the Columns route); search tests: each generator's name finds its own entry first; add questions to the golden set
- [x] Settings > Columns: the note, the example (as text), the **Use this example** button (replaces the column's settings in the draft, and says so) and a link to the entry; static test and browser check
- [x] Generator reference page `#/generators` and `#/generators/<name>`: all generators, filter by column type and text, scrolls to the named one; linked from the Columns tab and the Help page; browser check
- [x] Docs: user guide intro to the reference, Help page Q&A, glossary, a pointer from the rules authoring guide, `docs/e2e-report.md`
- [x] Full test run and ruff; commit per task on `feature/generator-reference`; do not push
