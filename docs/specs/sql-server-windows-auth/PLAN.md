# PLAN: Windows sign-in and a locked certificate exception for the SQL Server loader

Design: docs/specs/sql-server-windows-auth/DESIGN.md

## Status
Approved (owner, in chat)

## Tasks
- [x] Locked settings `windows_authentication` and `trust_server_certificate_hosts` (no wildcards), loaded and validated; tests
- [x] `windows` auth mode: `Trusted_Connection=yes`, refused unless allowed and inside Docker; tests with the fake driver
- [x] Connection string: `TrustServerCertificate=yes` only for listed hosts, encryption unchanged; note in run output and `check-target`; tests
- [x] CLI `--auth windows`; Run screen option and Safety page rows; tests
- [x] Docs: user guide, docker.md, README, DESIGN note, e2e report
