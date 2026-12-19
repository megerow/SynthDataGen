# PLAN: Running SynthDataGen behind LocalAppProxy (base path and group approvers)

Design: docs/specs/windows-shim/DESIGN.md
Proxy (separate repo, its own plan): `C:\Users\m020682\source\repos\LocalAppProxy`, docs/specs/local-app-proxy/

## Status
Approved

## Tasks

### A. Base path
- [x] `synthgen ui --base-path` (env `SYNTHGEN_BASE_PATH`, default empty), validation (empty or `/segment[/segment]`, safe characters, no trailing slash), passed to `create_app` (tests: valid, invalid, default)
- [x] Index page: substitute the base path into the `/static/...` links and a `<meta name="synthgen-base">` (tests: with and without a base path; default output unchanged)
- [x] `util.js`: one `url(path)` helper; use it in `api()`, `download()`, and the direct links and fetches in `run.js`, `preview.js`, `samples.js`, `drafts.js`; check `app.css` for `url(/...)` (no other behavior change)
- [x] Assistant `localStorage` key includes the base path only when one is set
- [x] Guard test: scan `src/synthgen/ui/static` for root-absolute URL literals (`'/api`, `` `/api ``, `"/static`) outside the helper, so a new one fails the build
- [ ] Check behind a prefix-stripping test proxy: page load, an API call, a download, an upload (scripted or manual, recorded in the PR)

### B. Group approvers
- [x] Safety settings: `approver_groups` field, validation (list of non-empty strings, exact, no `*?%`), default empty, shipped default file and a fictional example (tests: valid, invalid, default)
- [x] `is_approver(user, settings, groups=())` with user-or-group rule (tests: user only, group only, both, neither, case, empty groups)
- [x] `--groups-header` (env `SYNTHGEN_GROUPS_HEADER`), rejected without `--hosted`; parse in the middleware (trim, lower-case, drop empties, 50 groups, 256 characters); per-request variable beside the current user; not part of the session token (tests: parsing, limits, ignored when not hosted, ignored when the option is absent, forged value on a non-hosted run)
- [x] Pass the request's groups at the three call sites (`app.py` session, `review.py`, `samples.py`); the session info and the "only approvers can..." messages also list the approver groups (tests through the API; front end text)
- [x] Proof tests: the assistant and the settings editor cannot change `approver_groups`; no group name reaches logs, run records, tokens, or assistant requests
- [x] Docs: assistant help `guide.md` (approvers section and settings table), user guide, `docker.md` (new options, how to write a Windows group in YAML, groups taking effect at next sign-in, the trust note); keep CRLF line endings

### C. Review and walkthrough
- [ ] Run the `code-norms-review` skill on the Python changes and apply Blockers and Should Fix items
- [ ] Full Python suite green, ruff clean
- [ ] Walkthrough behind the real gateway on AZWD-SB4 (owner-run, after the gateway plan's walkthrough): an approver-group member adopts a draft, a non-member cannot
