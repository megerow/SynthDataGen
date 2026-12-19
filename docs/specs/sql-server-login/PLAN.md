# PLAN: SQL Server login (user name and password) for the sandbox loader

Design: docs/specs/sql-server-login/DESIGN.md

## Status
Approved (owner, in chat)

## Tasks
- [x] Locked safety setting `sql_authentication` (default false) loaded and validated; shown on the Safety page; tests
- [x] Connection-string builder for SQL login: escaping, fixed encryption settings, credentials from `SYNTHGEN_SQL_UID` / `SYNTHGEN_SQL_PWD`; clear errors for missing values; tests
- [x] Loader: `auth` choice (entra or sql), refused unless the safety setting allows it; post-connect encryption check unchanged; tests with the fake driver
- [x] CLI: `--auth` on `load` and `check-target`; run request and Run screen option, with an "environment variables set: yes/no" indicator and no value ever shown; tests
- [x] Secret-handling tests: the password never appears in logs, run records, audit manifests, errors or API responses
- [x] Docs: user guide, docker.md (passing the variables to the container), safety docs, DESIGN update; note the owner-run real-server test in the e2e report
