# PLAN: Native Windows hosting (no Docker)

Design: docs/specs/native-hosting/DESIGN.md

## Status
Approved

Scope: documentation and sample scripts only; nothing is built or packaged.
The API key decision is made: a machine-wide `ANTHROPIC_API_KEY` environment variable.

## Tasks

### A. Sample scripts (`docs/native-windows/`)
- [x] `start.sample.ps1`: settings block, reads the machine-wide `ANTHROPIC_API_KEY` (never printed), log rotation, runs the app
- [x] `install.sample.ps1`: settings block; checks; copy Python home; venv; offline install; permissions;
      warns if `ANTHROPIC_API_KEY` is not set (never prints it); Scheduled Task; start; verify on loopback; safe to re-run
- [x] `update.sample.ps1` (plus `lib.sample.ps1`, shared helpers)
- [x] `uninstall.sample.ps1` (supports `-WhatIf`; never touches the workspace)

### B. Guide
- [x] `docs/native-windows.md`: prerequisites and why the Python installer is not used; building the
      wheelhouse by hand; install; verify; reboot test; update; rollback; uninstall; the proxy entry;
      troubleshooting (the errors met on the first install)
- [x] Pointer from `docs/docker.md`

### C. Tests
- [x] Every sample parses with the PowerShell parser (skipped when PowerShell is absent)
- [x] Static checks: no sample runs a Python installer or `msiexec`; none prints the key; no real
      host, user or group names or secrets in the samples or the guide

### D. Review and merge
- [ ] Norms review on the samples and tests; fix Blockers and Should Fix
- [ ] Full test run and `ruff` clean
- [ ] Merge into `development` and push `development` (the owner has asked for the push; I will confirm before pushing)
