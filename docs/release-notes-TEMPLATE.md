# SynthDataGen {{VERSION}} — release notes

Released: {{DATE}}
Package: `{{TAR}}`
SHA-256: `{{SHA256}}`
Image ID: `{{IMAGE_ID}}`

## What changed
- (list changes users will notice; link the PLAN.md tasks or commits)

## Before you install
- Verify the checksum (see docs/docker.md, "Install").
- Anything analysts must do differently (new settings, renamed presets, projects added or changed):

## Safety and data handling
- Safety settings baked into this image: (name the safety folder version / denylist fingerprint shown on the Safety screen)
- Projects shipped in this image:
- AI text pools approved for this image (pool names, approver, date):
- Permitted SQL Servers in this image:

## Checks run for this release
- Test suite: (pass/fail, count)
- Image smoke test (ODBC driver, validate, generate, web app, read-only safety folder): (pass/fail)
- Vulnerability scan (Trivy, HIGH/CRITICAL): (result, or why skipped)

## Known issues
-

## Rollback
Keep the previous `synthgen-<version>.tar`. `docker load` it and run it exactly as before; workspaces
are not changed by the tool except by the actions analysts take, so they work with either version.
