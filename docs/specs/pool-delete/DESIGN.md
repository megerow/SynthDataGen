# DESIGN: Delete a text pool

**PRD:** Pending — no formal PRD yet
**Branch:** feature/pool-delete
**Status:** Draft

## Problem and audience
Pools (`<name>.<id>.pool.json` plus an entry in `approved.yaml`) can be built, listed, shown and
approved, but never removed. Analysts and reviewers who built a pool by mistake, or want to retire
an old version, must delete the file and edit `approved.yaml` by hand. A hand edit can leave a
stale approval entry behind or break a config that still uses the pool.

## Goals
- `synthgen pool delete <pool_file>` removes a pool file and its approval entry (when that entry
  belongs to this file).
- The web app's pools page gets a Delete action with a confirm dialog and the same rules.
- A pool that a config still uses cannot be deleted; the refusal names the configs.

## Non-goals
- Soft delete, trash or restore. Deletion is permanent; a pool can be rebuilt from its spec.
- Deleting seed files or `<name>.pool.yaml` build specs.
- Bulk or "delete all versions" operations.
- Any LLM involvement. Nothing here calls a provider or the assistant.
- Changing who can approve (the approve rules are reused as they are).

## Constraints
- CLAUDE.md data-handling rules: the delete path reads and removes local files only. It never
  sends pool items anywhere, and logs and messages name the pool and configs, never item text.
- The approval registry is keyed by pool **name**, and holds one `sha256`. Several files with the
  same name and different ids can exist, so only the entry whose `sha256` matches the deleted
  file may be removed.
- `approved.yaml` is written atomically (`_atomic_write`); deletion must use the same writer.
- Permissions: "same as approve". Today the web approve route has no extra role check, and the CLI
  `approve` has none either. Delete mirrors that: no new gate in either surface.

## Architecture
**Store (`src/synthgen/pools/store.py`)**
- `delete_pool(pool_file) -> DeleteResult`: resolves the file, loads the registry, removes the
  registry entry only if `entry["sha256"]` equals the file's recorded sha (read from the file
  document, without requiring the pool to be valid, so a corrupt pool can still be deleted),
  writes the registry atomically, then unlinks the file. Registry first, file second: a failure
  between the two leaves an unapproved file, which is the safe state.
- `pool_references(config_texts, name) -> list[str]`: pure helper. Given `{config name: yaml text}`,
  returns the config names with a `text` generator in `mode: pool` whose `pool` equals `name`.

**CLI (`cli.py`)**
- `pool delete <pool_file> [--yes] [--project-dir DIR]`. Without `--yes` it prompts `y/N` and
  refuses on a non-interactive stdin. Reference check uses config files found in
  `--project-dir` (default: the pool directory's parent), same layout as the workspace.
- Update `cmd_pool` handler table and usage string.

**Web (`ui/pools.py`, `static/pools.js`)**
- `DELETE /api/projects/{name}/pools/{pool_id}` -> `PoolService.delete`.
- Reference scan covers the project's shared configs and the current user's drafts. It does not
  read other users' drafts (see risks).
- Other versions of the same name are kept. If a config references the name and the deleted file
  is the approved version, deletion is blocked (409); if the file is an unapproved or older
  version, the reference does not matter, because the config only ever resolves the approved one.
- A build in progress for the same pool name blocks deletion.
- UI: Delete button per pool row, confirm dialog naming the pool, refresh on success, the
  refusal message shown inline.

## Key decisions and alternatives
| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Surface | CLI and web app | CLI only; web only | The web app is where most pools are built and approved |
| Pool still in use | Block and list configs | Warn then allow; no check | A deleted approved pool makes configs fail at load time |
| Permissions | Same as approve (no new gate) | Owner only; any user | Consistency; approval is already the trust step |
| Deletion | Hard delete with confirm | Soft delete / trash | Simpler; pools are reproducible from spec; matches the user's choice |
| Order of operations | Registry entry, then file | File, then registry | A crash leaves an unapproved file, never an approval pointing at nothing |
| Registry entry | Remove only if sha matches the deleted file | Always remove by name | Other versions of the same name keep their approval |

## Risks and open questions
- Other users' drafts may reference the pool and are not scanned in the web app; those drafts
  will fail validation until repointed. Accepted; stated in the confirm dialog text.
- Config directory layout for the CLI reference check is assumed to be workspace-style; if a
  standalone config references a pool outside the scan folder, the CLI cannot see it. The CLI
  help says so, and `--project-dir` lets the user point at the right folder.
- Open: should deletion also be recorded in the project's audit/adoptions history? Default: no,
  the web app logs only a count and the pool name.

## Success criteria
- Deleting an approved, unreferenced pool removes the file and its registry entry; `pool list`
  no longer shows it.
- Deleting a pool referenced by a config is refused with the config names, and nothing changes.
- Deleting one version leaves another version's approval intact.
- A corrupt or hash-mismatched pool file can be deleted.
- The web Delete action matches the CLI results; unknown ids give 404.
- No item text appears in any message or log; the full test suite passes.
