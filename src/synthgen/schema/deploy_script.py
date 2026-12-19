"""The schema script that is written next to exported data.

An SSMS "script database" file starts with ``CREATE DATABASE``, ``ALTER DATABASE ... SET``,
``USE [name]`` and user/role setup, and ends with views, procedures and triggers. None of that
belongs next to a data export: the person running it will usually load a *different* database from
the one the schema was scripted from, so the original database name must not appear, and only the
tables, their keys and indexes are needed to receive the data.

This keeps the same statements the loader would run (tables, ``ALTER TABLE ... ADD`` constraints,
indexes, schemas) plus the ``SET`` lines and constraint re-enabling SSMS writes around them, and
leaves out the rest. Each statement is followed by ``GO`` so ``CREATE SCHEMA`` is alone in its batch
and the script runs in SSMS or ``sqlcmd``. Nothing in it names a database.
"""

from __future__ import annotations

import re

from synthgen.schema.ddl_parser import classify_statement, statements_of, strip_comments

_SET = re.compile(r"^\s*SET\s+\w+", re.IGNORECASE)
_CHECK = re.compile(r"^\s*ALTER\s+TABLE\s+\S+\s+(?:WITH\s+\w+\s+)?(?:NO)?CHECK\s+CONSTRAINT\b",
                    re.IGNORECASE)
_RUN = {"create_table", "alter_add", "index", "schema"}


def deployable_ddl(text: str) -> tuple[str, dict[str, int]]:
    """The script to run before loading the data, and how many statements of each kind it left out
    (``database_setup``, ``views_procedures_triggers``, ``other``)."""
    kept: list[str] = []
    left_out = {"database_setup": 0, "views_procedures_triggers": 0, "other": 0}
    for statement in statements_of(text):
        kind = classify_statement(statement)
        code = strip_comments(statement)
        if kind in _RUN or (kind == "noise" and (_SET.match(code) or _CHECK.match(code))):
            kept.append(statement.strip())
        elif kind == "setup":
            left_out["database_setup"] += 1
        elif kind == "programmable":
            left_out["views_procedures_triggers"] += 1
        else:
            left_out["other"] += 1          # USE, EXEC, trigger switches, and anything refused
    notes = [f"{n} {what}" for what, n in (
        ("database, user and role setup statement(s)",
         left_out["database_setup"]),
        ("view/procedure/function/trigger definition(s)", left_out["views_procedures_triggers"]),
        ("other statement(s) (USE, EXEC, and similar)", left_out["other"])) if n]
    header = ["-- Schema for the synthetic data: tables, keys and indexes only.",
              "-- There is no USE statement: run this in the database you want to load into."]
    if notes:
        header.append("-- Left out of the original script: " + "; ".join(notes) + ".")
    body = "\nGO\n\n".join(kept)
    return "\n".join(header) + "\n\n" + (body + "\nGO\n" if kept else ""), left_out
