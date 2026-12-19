# DESIGN: Export and import a project definition

**PRD:** Pending — no formal PRD yet (request from the owner, 2026-11-17)
**Branch:** feature/project-export-import
**Status:** Implemented

## Problem and audience

A project is a folder in a workspace: its DDL, its shared `config.yaml`, text pools, sample files, and
a lot of per-person state (drafts, runs, backups). There is no supported way to hand a project to
someone else, move it between workspaces (laptop to shared drive, one image version to the next), keep a
backup, or start a new project from a colleague's. People copy folders by hand and either miss files or
carry along drafts and run output that were never meant to travel.

Audience: analysts and developers working in the web app or on the command line; the owner who wants a
safe way to move definitions between environments with different locked safety settings.

## Goals

1. **Export** a project to one file (a `.zip`) holding its *definition*: everything needed to recreate
   the project, and nothing personal.
2. **Import** such a file as a **new** project, in the app or from the command line.
3. Treat the imported file as **untrusted input**: every file is validated and the leak check runs, so
   an import can never bring in something a normal project could not hold.
4. Imported text pools arrive **unapproved** and must be approved again in the new environment.

## Non-goals

- No drafts, run output, run history, backups, adoption log or other people's work in the file.
- No overwriting or merging into an existing project (an import always creates a new one).
- Not a way to move locked safety settings or denylist files; those stay deployment-controlled.
- No encryption or signing: the file holds fictional definitions only. It is an integrity-checked
  bundle, not proof of who made it.
- No import from or export to a database; DDL comes from the file as it does today.

## Constraints

- CLAUDE.md data rules: the export must not carry real data, and an import must not be able to
  smuggle some in. The leak check (locked denylist plus the built-in identifier checks) runs on every
  piece of text in the file before anything is written to the workspace.
- Credentials are never in a project and never in the file.
- Existing projects and the file layout stay unchanged; the file is built from the project folder, not
  the other way round.
- The core generator stays free of any LLM or database connection; this is workspace file handling.

## What is in the file

A zip with a fixed layout (an allow-list; anything else makes the import refuse):

| Path in the zip | What | Notes |
|---|---|---|
| `export.json` | Format version, tool version, project name, description, exported UTC time and user, and a SHA-256 for every other file | Integrity check; unknown format versions are refused |
| `project.yaml` | Name, description, DDL file name, list of configs | `created_*` fields are rewritten on import |
| `schema.sql` | The DDL, as UTF-8 | up to 5 MB, as today |
| `config.yaml` (and any other configs listed in `project.yaml`) | The shared settings | no drafts |
| `packs/*.yaml` | Domain-pack files the config lists | only files inside the project folder |
| `samples/manifest.json`, `samples/*` | The project's own sample files | not the built-in or shared ones |
| `pools/*.pool.yaml`, `pools/*.pool.json`, `pools/seeds/*` | Approved text pools and the fabricated seed files they were built from | approved pools only; unapproved or invalid pools are left out and listed in the export summary |

Never included: `drafts/`, `runs/`, `*.bak-*`, `adoptions.log`, `config.schema.json` (regenerated), `.trash`,
`samples/.removed`, `samples/audit.log`, `pools/approved.yaml`, and any `extra_denylist_files` named in the
config (denylist files hold sensitive terms; the export says the project used one).

The zip is built deterministically (sorted names, fixed timestamps), so exporting the same project twice
gives byte-identical files.

## Architecture

**New module `synthgen/projectbundle.py`** with two functions, used by the app and the CLI:

- `export_project(workspace, name, out_path)`: collects the allowed files, checks they exist and
  parse, writes the zip and `export.json`, returns a summary (files, bytes, pools included and left
  out, a warning if an `extra_denylist_files` entry was dropped).
- `import_project(workspace, zip_path, new_name=None, by=...)`: validates everything in a temporary
  folder inside the workspace, then moves it into place in one rename. On any failure nothing is left
  behind.

**Import steps, in order (the first failure stops the import and reports every problem found):**
1. **Container checks.** At most 300 entries; at most 50 MB uncompressed in total; no single entry over
   5 MB (the DDL cap) except sample files (5 MB each, existing cap); compression ratio over 100:1 is
   refused (zip bombs). Names must be on the allow-list above: relative, no `..`, no drive letters,
   no backslashes, no symlinks, no duplicates after case folding.
2. **Integrity.** `export.json` is present, its format version is known, and every file's SHA-256
   matches (a damaged or edited file is refused, and the message says which).
3. **Name.** The new name defaults to the one in the file and must pass the workspace's name rules. If
   it is taken the import refuses and says so (the app asks for another name; the command line takes
   `--name`). Nothing existing is ever overwritten.
4. **DDL.** Parsed with the normal parser; the same warnings as creating a project are shown.
5. **Config.** Loaded with the normal config check against that DDL (unknown tables, bad generators,
   rules, skip list, volumes). `schema.ddl` must be the relative file name `schema.sql`, never a path
   elsewhere; pack files must be inside the project. A config that fails is refused with its normal
   error messages.
6. **Samples.** Each file goes through the same checks as an upload: real type, size, name rules,
   blocked-text scan, and the file must be listed in the manifest with a matching hash. Tags are
   validated. The 50-file / 50 MB per-project cap applies.
7. **Pools.** Each pool file is checked against its spec and its content hash, and every item is run
   through the leak check. Pools are written **without** an approval record.
8. **Leak check.** The locked denylist and built-in identifier checks run over the config text, the
   description, pack files, pool items, seed files and any text readable from samples. A hit refuses
   the whole import and reports the file and entry reference, never the term (same as everywhere else).
9. **Write.** Everything is staged in `.import-<id>/` inside the workspace, the project is created by
   renaming that folder, and an `imported` record (by, UTC, source file SHA-256, tool version) is added to
   `project.yaml`. One line goes to `<workspace>/imports.log`.

**Pools after import.** They appear on the Text pools tab marked *imported, needs approval*. Approval
uses the existing flow (read at least 20 items, tick the box) and the locked approver list, so the
people who accept text into this environment are the ones named in this environment's settings, checked
against this environment's denylist. Until then a config that uses a pool fails validation with the
existing "pool is not approved" message.

**Command line.**
- `synthgen workspace export PROJECT --out FILE.zip`
- `synthgen workspace import FILE.zip [--name NAME]`

**Web app.**
- Overview tab: **Export this project** downloads the zip and shows the summary (including what was
  left out). Any user who can open the project may export it.
- Projects page: **Import a project** (file picker, optional new name) shows every problem found or
  the result: new project name, warnings, and the pools that need approval. Any user may import.
- Routes: `GET /api/projects/{name}/export`, `POST /api/projects/import` (multipart), both behind the
  existing local-only and session-token protections; uploads are read with a size cap.

## Key decisions and alternatives

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| What travels | Definition plus approved pools (owner's choice) | Definition only; everything but runs | Pools are part of what makes a project work; drafts and runs are personal. |
| Pool approval on import | Pools arrive unapproved and are approved again | Keep the recorded approval if the hash matches | An approval record in a file can be forged, and approval is tied to this environment's denylist and approver list. Re-approval is one click-through per pool. |
| Name clash | Refuse; choose another name (owner's choice) | Replace with backup; import as a draft | Never overwrites anything; the simplest rule to explain and test. |
| Who may import | Any user, full checks (owner's choice) | Approvers only | The checks, not the person, are the safeguard; matches how sample files and uploads of DDL already work. |
| Where | App and command line (owner's choice) | One of them | Same module underneath, so no extra rules to keep in step. |
| File format | Zip with `export.json` and an allow-list | A folder; a tar; YAML bundle | Everyone can open and inspect a zip; the allow-list and hashes make validation simple. |
| Denylist files | Never exported; the import notes their absence | Export them | Denylist files hold sensitive terms and must stay in controlled locations. |
| Version compatibility | Format version in the file; refuse unknown versions | Best-effort import | A silent partial import is worse than a clear refusal. |

## Risks and open questions

- **The file can contain real names the denylist does not know.** The leak check only knows the
  denylist and the built-in patterns. The export screen reminds people that the file leaves their
  machine; the same is true of copying a project folder today.
- **Zip handling is the attack surface.** Mitigated by the allow-list, size and ratio caps, no symlinks,
  streaming reads with a hard limit (never `extractall`), and staging in a private folder that is
  deleted on failure. Tests include crafted archives (path traversal, absolute names, zip bomb, symlink
  entry, duplicate names, oversized entry, bad hash).
- **A dropped `extra_denylist_files` entry weakens that project's leak check** (the locked denylist
  still applies). The import reports it prominently and the owner can re-add the file.
- **Pools approved in one environment need re-approval in another.** Intended, but it costs a review
  step; if that proves annoying a later feature could trust a signed bundle.
- **Different tool versions.** The file records the tool version; a config using a generator the
  importing version does not have is refused by the normal config check, with its normal message.
- **Imported samples may use names that already exist** (built-in or shared). The import refuses and
  names the clash; renaming is a manual step.
- **Open question for the owner:** should the exported file carry a reminder banner inside `export.json`
  (for example "fictional data only; do not add real client data")? Proposed: yes, as a plain field.

## Success criteria

1. Exporting a project and importing the file under a new name gives a project whose config validates,
   whose preview matches the original (same seed, same config), and whose own sample files are present.
2. The export contains none of: drafts, runs, backups, adoption log, denylist files, unapproved pools.
   Exporting twice produces identical bytes.
3. Every crafted bad archive in the test list is refused with a clear message and leaves the workspace
   exactly as it was.
4. A file whose text hits the denylist is refused and no term is shown.
5. Imported pools are unapproved until an approver approves them; the config that uses them fails
   validation until then.
6. A name clash is refused without touching the existing project.
7. Works from the app and the command line with the same results; existing tests still pass.
