"""List the databases on an Azure SQL server for the Run screen, inside a locked name prefix.

This only reads: it connects to ``master`` with the same sign-in a load would use, reads
``sys.databases``, and keeps the names that start with the locked prefix. Nothing is created,
altered or dropped. A load whose database is outside the prefix is refused
(``require_database_allowed``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from synthgen.loaders.base import LoadError
from synthgen.loaders.sqlserver import (
    SqlServerTarget,
    _driver_message,
    open_connection,
    require_allowed,
)
from synthgen.safety import RESERVED_DATABASES, SafetySettings


def database_problem(name: str, safety: SafetySettings) -> str | None:
    """Why ``name`` cannot be used as a load target under the locked prefix, or None."""
    prefix = safety.db_picker.prefix
    if not name:
        return "choose a database name"
    if name.lower() in RESERVED_DATABASES:
        return f"{name!r} is a system database"
    if prefix and not name.lower().startswith(prefix.lower()):
        return f"the database name must start with {prefix!r} (a locked setting)"
    return None


def require_database_allowed(database: str, safety: SafetySettings) -> None:
    """Refuse a load target outside the prefix. Does nothing while no prefix is set."""
    if safety.db_picker.prefix and (problem := database_problem(database, safety)):
        raise LoadError(problem)


def list_databases(server: str, safety: SafetySettings, credential: Any,
                   connect: Callable[..., Any] | None = None) -> list[str]:
    """Databases on ``server`` whose name starts with the locked prefix, sorted."""
    if not safety.db_picker.enabled:
        raise LoadError("the database list is not enabled: the locked settings have no "
                        "sql_database_prefix")
    target = SqlServerTarget(server, "master")
    require_allowed(target, safety)
    try:
        conn = open_connection(target, safety, credential, connect)
    except LoadError as exc:
        raise LoadError(f"could not list databases on {target.host}: {exc}") from None
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sys.databases")
        names = [str(row[0]) for row in cur.fetchall()]
    except Exception as exc:  # noqa: BLE001  (driver errors vary)
        raise LoadError(f"could not list databases on {server}: "
                        f"{_driver_message(exc, credential)}") from None
    finally:
        conn.close()
    prefix = safety.db_picker.prefix.lower()
    return sorted((n for n in names if n.lower().startswith(prefix)), key=str.lower)
