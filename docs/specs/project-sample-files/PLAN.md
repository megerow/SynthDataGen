# PLAN: Per-project sample files and sample tags

Design: docs/specs/project-sample-files/DESIGN.md

## Status
Implemented

## Tasks
- [x] Manifest: optional `tags` on every entry; validate (1 to 8 tags, `[a-z][a-z0-9-]{0,23}`);
      implicit `built-in` / `shared` / `project` tags from the source; `Sample.tags`; listing includes tags
- [x] Built-in samples: choose tags per file in `scripts/build_samples.py`, regenerate the manifest, keep every SHA-256 unchanged
- [x] Generator: `tags` parameter on `sample_file` (any-of, narrows `samples`/`types`), error when nothing is left
- [x] Config: `tags` in the generator spec; loader check for a tag no sample has; regenerate `schema/config.schema.json`
- [x] Scaffold and docs wording: starter configs unchanged (no tags), user guide and glossary describe tags
- [x] Service: shared validation routine for adding a file (type, size, content check, blocked-text scan, unique name across all places, fictional tick, tags)
- [x] Service: project add (any user of the project), caps (50 files / 50 MB per project), audit log `samples/audit.log`
- [x] Service: project remove, refused while `config.yaml` or any draft names the sample; moved to `.removed/`; logged
- [x] Routes: `POST /api/projects/{name}/samples`, `DELETE /api/projects/{name}/samples/{sample}`; listing carries tags and `can_manage_project`
- [x] UI: Samples tab in the project (list with source and tags, add form with tags and the fictional tick, remove, download)
- [x] UI: Settings > Columns tag tick boxes for `sample_file`, listing the tags in use; redraw on change
- [x] Tests: manifest and tags; generator selection and determinism; config checks; service refusals (blocked term, wrong type, size, duplicate name, no tick, caps); removal guard; non-approver can add to a project but not to the shared library; API and static JS tests
- [x] Browser check (headless Edge): add a file as a non-approver, tick a tag, build a preview
- [x] Docs: user guide, glossary, help text, e2e report entry (owner-run: open a project file in its viewer)
- [x] Full test run and ruff; commit per task on `feature/project-sample-files`; do not push
