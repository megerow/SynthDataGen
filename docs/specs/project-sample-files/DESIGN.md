# DESIGN: Per-project sample files and sample tags

**PRD:** Pending — no formal PRD yet (request from the owner, 2026-11-13)
**Branch:** feature/project-sample-files
**Status:** Implemented

## Problem and audience

A `sample_file` column draws from one pool: the built-in samples plus the shared library. A team
working on one project (for example MessageProcessor) wants its own fictional documents that match
that project, and wants a column to use only some of the samples (only memos, only spreadsheets of
matters, only the project's own files).

Today the loader already reads `<project>/samples/`, but a person can only use it by placing files and
a hand-written `manifest.json` there. The app has no way to add, view or remove them, and the shared
library can be changed only by named approvers. There is also no way to select a subset other than
listing every sample name or choosing by file type.

Audience: analysts and developers using the web app; the owner who sets the locked safety settings.

## Goals

1. Any user of a project can add, view, download and remove that project's sample files in the app.
2. Every sample (built-in, shared, project) can carry tags. A `sample_file` column can say
   `tags: [memo]` and draw only from samples having one of those tags.
3. The origin of a sample is also usable as a tag without any extra work: `built-in`, `shared`,
   `project`. So `tags: [project]` means "only this project's own files".
4. The Settings column editor offers tags the way it offers file types (tick boxes).
5. Project files get the same content checks as the shared library, and an audit trail.

## Non-goals

- No change to the shared library rules (approvers only) and no way for a project to override or
  hide a shared or built-in sample.
- No sharing of a project's files with other projects (copy by hand, or an approver adds it to the
  shared library).
- No automatic checking of images (still cannot be read; the page still tells the person to look).
- Not a login system: the user name remains the operating-system name (a guardrail and record).
- No tags set by the owner in the locked settings (decided: free-text tags).

## Constraints

- CLAUDE.md data rules: fictional content only, nothing real. Files are checked for real type and
  scanned against the blocked-text list; the person must tick that the file is fictional.
- The core generator needs no LLM or database; sample selection stays deterministic: the same seed
  and the same files give the same output, and tags choose from a name-sorted list.
- Existing configs must keep working unchanged (`tags` is optional).
- 5 MB per file (existing cap). A project may hold at most 50 files and 50 MB of samples (new cap,
  so a project folder cannot grow without bound).

## Architecture

**Storage.** `<project>/samples/` holds the files and a `manifest.json` in the existing format
(name, type, file, sha256, bytes, added_by, added_utc) with one new optional field `tags`
(list of strings). The loader already reads this folder; it also reads `tags` from every
manifest, including the built-in and shared ones. Built-in files get tags (by kind and subject, e.g.
`memo`, `notice`, `matters`, `rates`) by regenerating their manifest with `scripts/build_samples.py`.

**Tag rules.** 1 to 8 tags per sample. A tag is lower case letters, digits and `-`, starting with a
letter, at most 24 characters. The implicit tags `built-in`, `shared`, `project` are added from where
the file lives and cannot be set by hand.

**Selection.** The `sample_file` generator gets an optional `tags: [..]` list. Candidates are chosen
by the existing rule, then narrowed: `samples` (explicit names) first, else `types`, else everything;
then `tags` keeps only samples with at least one listed tag. `follow` still requires a sample of the
type each name implies. Config loading reports a tag no sample has, and a combination that leaves
nothing, with the same style of message as today.

**Service and routes.** `SampleService` gains a project scope: `POST /api/projects/{name}/samples`
(multipart: name, file, tags, confirm_fictional) and `DELETE /api/projects/{name}/samples/{sample}`.
The listing already exists (`GET /api/projects/{name}/samples`); each entry gains `tags` and the
response states `can_manage_project: true` for any user who can open the project. The shared-library
routes keep their approver check. All additions share one validation routine (type, size, content
check, blocked-text scan, name clash across built-in, shared and project, fictional tick).

**Removal.** Allowed only if no `config.yaml` and no draft names the sample in `samples:`; otherwise
the response lists where it is used. The file moves to `samples/.removed/` (same as the shared
library), and the action is logged.

**Audit.** `<project>/samples/audit.log` (JSON lines: action, name, user, UTC time, bytes, sha256),
append-only from the app.

**UI.** The existing Samples page gets a project context: from a project, a Samples tab lists all
samples visible to that project (source and tags shown), and offers "Add a file to this project" for
any user. Settings > Columns shows tag tick boxes beside the type boxes for a `sample_file` column,
listing the tags in use.

## Key decisions and alternatives

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Who may change project files | Any user of the project | Approvers only (as for the shared library) | Owner's choice; the files are visible only to that project; checks, tick box and audit log still apply. |
| How to pick a subset | Free-text tags on every sample | One "project" column only; tags from a fixed owner list | Owner's choice; one mechanism covers per-project, per-topic and per-kind selection. |
| Where project files live | `<project>/samples/` (already read by the loader) | A separate per-project database; the shared folder with a project field | Needs no new loader path; travels with the project folder; matches the existing manifest. |
| Source as implicit tags | `built-in`, `shared`, `project` | A separate `source:` setting | Same mechanism, one setting to learn. |
| Remove while referenced | Refuse and say where | Allow and let validation fail later | The config would otherwise break for other users with no explanation. |
| Name clashes | Refuse (a name is unique across all three places) | Let project override shared | The loader already refuses duplicates; overriding would let a project silently change what a shared name means. |
| Tags on built-in files | Add to their manifest and rebuild | Hard-code in code | Keeps one rule: tags live in manifests. |

## Risks and open questions

- **Any user can add a file.** A real document could be uploaded by mistake. Mitigations: the
  fictional tick box, the blocked-text scan, the type check, the audit log. Images and anything with
  no readable text cannot be scanned (the page says so). The owner can still restrict this later by
  switching the route to approvers only (one-line change).
- **Draft versus shared state.** Project files take effect for everyone at once, while setting
  changes stay in each person's draft until adopted. A config adopted later that names a removed
  sample is caught by validation; removal is refused while any draft or config names it.
- **Rebuilding the built-in manifest** changes `manifest.json` but not the files, so every built-in
  SHA-256 stays the same; the unit test that pins them must keep passing.
- **Project footprint cap** (50 files, 50 MB): the figures are a guess. Open for the owner to change.
- **Deleted or renamed projects** take their samples with them (they are inside the folder).
- Open: should the Preview page show which sample each cell came from? Not in this feature.

## Success criteria

1. A non-approver can add a PDF to a project in the app; it appears with source `project`, can be
   chosen in a `sample_file` column, and appears in the preview as a placeholder.
2. A file containing a blocked term, a wrong-type file, an oversized file, a name that already exists
   anywhere, or a missing fictional tick is refused and nothing is saved.
3. `tags: [memo]` draws only from memo-tagged samples; `tags: [project]` draws only from the
   project's files; a tag that no sample has is reported when the config is validated.
4. Removing a sample named in the config or a draft is refused with the places listed.
5. Existing configs, tests and the shared-library approver rules are unchanged.
6. Same seed and same files give byte-identical output.
