# PLAN: SQL database drop-down and create-on-the-fly

Design: docs/specs/sql-database-picker/DESIGN.md

## Status
Approved

## Tasks
> Scope change by the owner: creation was dropped and listing kept; tasks below that mention creating were done and then removed (see DESIGN.md).

- [x] Check Microsoft's documentation for `CREATE DATABASE` on Azure SQL Database and record the findings in DESIGN.md (done; what `sys.databases` lists for the role is still to be proved in the manual check)
- [x] Locked settings in `safety.py` and the shipped `safety.yaml`: `sql_database_prefix` (empty = off), `sql_database_create`, `sql_database_service_objective`, `sql_database_max_count`; validation and tests
- [x] Database-name rules in one place: allowed characters, prefix, length; tests including refused names
- [x] List databases: connect to `master` with the same credential, read `sys.databases`, return only prefixed names; clear fallback message when the login cannot read `master`; test with a fake connection
- [x] Create a database: checks (allowlist, prefix, name, not present, count below maximum), the single `CREATE DATABASE` statement, wait until online with a timeout; test that no other statement is ever issued
- [x] Web endpoints for list and create, with the allowlist check and the per-user token; server-side prefix enforcement on loads when a prefix is set; tests
- [x] Run screen: the database field becomes a combobox with a "New database…" action; keeps typing a name when the feature is off; static page tests
- [x] Audit entry for a created database (who, server, name; no secrets)
- [x] SQL set-up for the widened login (login in `master`, `##MS_DatabaseManager##`, a user per database), in docs/sql-database-picker.md (the deployment guide is on the other feature branch; link them when both are merged); how to replace today's contained `synthapp` user
- [x] Update USER-GUIDE and docs/docker.md (the drop-down, creating a database, the prefix); resync the bundled guide
- [x] Full test suite green (1692 passed)
- [ ] Manual check against the Azure SQL server: list, create, load into the new database, refuse an outside name
