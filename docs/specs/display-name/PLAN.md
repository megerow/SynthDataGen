# PLAN: Show a person's name in the top bar (app side)

Design: docs/specs/display-name/DESIGN.md
Companion plan: LocalAppProxy `docs/specs/display-name/PLAN.md`

## Status
Approved

## Tasks

### A. Option and parsing
- [x] `--display-name-header` (env `SYNTHGEN_DISPLAY_NAME_HEADER`), rejected without `--hosted`, validated as a header name different from the user and groups headers (tests: valid, invalid, default, rejected when not hosted)
- [x] `parse_display_name(raw)`: percent-decode UTF-8, drop control characters, collapse whitespace, 100 characters, bad or empty means none (tests: plain, accented, bad encoding, control characters, too long, empty)
- [x] Middleware: per-request variable beside the user and groups; not part of the session token (tests: set when hosted with the option, ignored when not hosted, ignored when the option is absent, forged value on a non-hosted run)

### B. Session and page
- [x] `/api/session` returns `display_name` (string or null); `user` unchanged (tests through the API)
- [x] Top bar shows `display_name || user`, account name in the tooltip when a name is shown, set with `textContent`; the base-path and URL guard tests still pass

### C. Proof tests
- [x] The name appears in no log, run record, session token, audit entry, or assistant request; the assistant and settings editor cannot change the option
- [x] Approvals, drafts and workspace folders still use the account name

### D. Docs and review
- [x] `docker.md` (option in the proxy run command), user guide, assistant `guide.md`; keep CRLF line endings
- [x] Run the `code-norms-review` skill on the Python changes and apply Blockers and Should Fix items
- [x] Full Python suite green, ruff clean

### F. Show the image version (added at the owner's request)
- [x] `/api/session` returns `image_version` (from `SYNTHGEN_IMAGE_VERSION`, null when not in an image); the top bar shows it instead of the package version when present (`v1.3.0`, or the bare word for a non-numeric tag such as `dev`); test through the API

### E. Deploy (after both sides are ready; needs your say-so)
- [x] Owner decision for this build: **SQL Server loading is off.** The safety folder passed to the build has `sql_server_allowlist: []` (and `sql_database_prefix: ""`), so no server is permitted. Check on the Safety screen and the Run screen that no server is offered and a load is refused
- [x] (Requested by the owner) hide the "Load into a sandbox SQL Server" action on the Run screen when no server is permitted, instead of leaving it in the list with a note (small front-end change and test)
- [x] Build a new image version (the release script needs the owner's `-SafetyDir`; if you want me to export a local build instead, say so, knowing it skips the release script's checks) and place the tar and checksum in `\\azwd-sb4\e\apps\SynthDataGen\dist`
- [ ] Owner on AZWD-SB4: verify the checksum, `docker load`, recreate the container with `-e SYNTHGEN_DISPLAY_NAME_HEADER=X-Remote-Display-Name` (and the other options as before)
- [ ] Owner walkthrough behind the proxy: name shown for a person with a directory row, account name for one without; direct access to the container port still refused
