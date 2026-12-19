# PLAN: Keep the child column in step with a declared link

Design: docs/specs/fk-column-sync/DESIGN.md

## Status
Approved

## Tasks
- [x] Test (failing first): `add_link_ops` replaces a `pattern` column with `{generator: foreign_key, null_rate: 0}` and reports `before`
- [x] Test: composite link sets every covered column; a column already `foreign_key` keeps its other settings
- [x] Test: self-referencing link sets `foreign_key` and drops `null_rate`
- [x] Test: `remove_link_ops` deletes the column setting, but not when another DDL or declared key still covers the column
- [x] Verify the config edit `set` creates missing `tables.<t>.columns` parents; adjust the ops if not
- [x] Implement `src/synthgen/ui/links.py` (`add_link_ops`, `remove_link_ops`)
- [x] Add `POST .../links` and `POST .../links/remove` in `ui/app.py` and `ui/service.py`, applied as one edit
- [x] API test: add then generate on a keyless DDL passes `validate-config` and `integrity`; remove leaves a valid config
- [x] Change `settings.js` `relationships()` to call the endpoints and show the "columns changed" notice
- [x] Update help text, the `declared_fks` glossary entry, the assistant guide and `docs/guide/USER-GUIDE.md`
- [x] Run the full test suite and the code-norms-review skill on the diff
