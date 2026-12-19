# PLAN: Delete a text pool

Design: docs/specs/pool-delete/DESIGN.md

## Status
Approved

## Tasks
- [x] Store: add `delete_pool` in `pools/store.py` (registry entry removed only on sha match, atomic write, then unlink)
- [x] Store: add `pool_references` helper (configs using a name in `mode: pool`)
- [x] Tests (store): delete approved, delete unapproved, delete one of two versions, corrupt file, missing file
- [x] Tests (store): `pool_references` finds, ignores template-mode and other names
- [x] CLI: `pool delete <pool_file> [--yes] [--project-dir]` with confirm prompt, reference block, usage text
- [x] Tests (CLI): confirm yes/no, `--yes`, non-interactive refusal, blocked by reference, exit codes
- [x] Web service: `PoolService.delete` with reference scan (shared configs + current user's drafts) and build-in-progress guard
- [x] Web route: `DELETE /api/projects/{name}/pools/{pool_id}`; 404 for unknown or malformed id, 409 when blocked
- [x] Tests (web): delete ok, 404, 409 with config names, other version keeps approval, no item text in responses
- [x] Web UI: Delete button, confirm dialog, inline refusal message in `static/pools.js`
- [x] Docs: user guide section for deleting a pool (CLI and web) and CLI help text
- [x] Run the full test suite and the data-handling leak tests; fix any failures
