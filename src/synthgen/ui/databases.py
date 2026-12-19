"""The Run screen's database drop-down: list the databases inside the locked prefix.

It needs the SQL login (the web app itself talks to the server here; a person cannot sign in
interactively on its behalf), so other sign-in modes get a message and an empty list, and the
person types a name as before. The login and password come from the environment and never appear
in a reply. Nothing is created or changed on the server.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI

from synthgen.loaders.auth import AuthError, make_credential, sql_login_status
from synthgen.loaders.base import LoadError
from synthgen.loaders.databases import list_databases
from synthgen.safety import host_allowed, load_safety
from synthgen.ui.service import Service, UiError

_connect = None        # tests replace this with a fake connection; None means a real one
SETUP_HINT = (" The owner may need to run the one-time set-up in docs/sql-database-picker.md "
              "(the SQL login must be able to connect to the server's master database).")


def _credential(auth: str | None) -> tuple[Any | None, str]:
    """(credential, "") when the SQL login can be used, else (None, why not)."""
    if auth != "sql":
        return None, ("Listing databases needs the SQL login sign-in. Choose it above, or type "
                      "the database name.")
    if not load_safety().sql_authentication:
        return None, "The SQL login is not enabled in the locked settings; type the database name."
    if not sql_login_status(os.environ):
        return None, "The SQL login variables are not set for the app; type the database name."
    try:
        return make_credential("sql", os.environ), ""
    except AuthError as exc:
        return None, str(exc)


def register_database_routes(app: FastAPI, service: Service) -> None:
    @app.get("/api/sqlserver/databases")
    def databases(server: str, auth: str | None = None) -> dict[str, Any]:
        safety = load_safety()
        picker = safety.db_picker
        base = {"enabled": picker.enabled, "prefix": picker.prefix, "databases": [],
                "message": ""}
        if not picker.enabled:
            return base
        if not host_allowed(server, safety):
            raise UiError(f"{server!r} is not on the list of permitted SQL Servers; that list is "
                          "locked and set by the deployment", 403)
        credential, why = _credential(auth)
        if credential is None:
            return {**base, "message": why}
        try:
            return {**base, "databases": list_databases(server, safety, credential, _connect)}
        except LoadError as exc:
            text = str(exc)
            return {**base, "message": text + (SETUP_HINT if "18456" in text else "")}
