# PLAN: Gendered names (a `gender` generator that `given_name` follows)

Design: docs/specs/gendered-names/DESIGN.md

## Status
Approved

## Tasks
- [x] Spike: decide how `given_name` gets the gender labels (loader resolves them into params, or the generator reads them another way); note the choice in DESIGN.md
- [x] Add `MALE_NAMES` and `FEMALE_NAMES` to `src/synthgen/wordlists.py` (a few hundred real but uncommon names each, no overlap, letters only); leave `FIRST_NAMES` unchanged; add list tests
- [x] Add the `Gender` generator (`male`, `female`, `male_share` params) in `src/synthgen/generators/legal.py`
- [x] Add the `gender` param to `GivenName`: match the row's gender value; NULL or unknown falls back to `FIRST_NAMES`; `initial` uses the matched name
- [x] Register `gender` and the new `given_name` param in `src/synthgen/config/generators.py`
- [x] Make a `gender` param a dependency in `src/synthgen/engine.py` so column order in the DDL does not matter
- [x] Validate the link in `src/synthgen/config/loader.py` (exists, text, not itself, uses the `gender` generator) with clear error messages
- [x] Add reference entries in `src/synthgen/config/generator_reference.py`
- [x] Add scaffold suggestions in `src/synthgen/scaffold/heuristics.py`: `gender` for gender and sex columns, and link name columns to it
- [x] Regenerate `schema/config.schema.json`, the generator section of `docs/guide/USER-GUIDE.md`, and the assistant guide copy; add a short note on edge cases and on names not determining gender
- [x] Add tests: share of Male, every name matches the gender, first, middle and initial all match, NULL gender fallback, DDL column order, each rejected link, same-seed repeatability, unlinked output unchanged
- [x] Validate a throwaway config (first, middle, initial, last, gender) with `synthgen validate` and two same-seed runs
- [x] Run the full test suite and `ruff`
