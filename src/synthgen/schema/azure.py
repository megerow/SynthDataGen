"""Check a T-SQL DDL script for constructs Azure SQL Database does not accept.

Deliberately conservative. *Errors* are things that cannot work in a single Azure SQL database
(switching databases with ``USE``, ``CREATE``/``ALTER DATABASE``, FILESTREAM, CLR assemblies,
cross-database references). *Warnings* are things that depend on the service tier or on how the
database is set up (memory-optimized tables, filegroups other than PRIMARY). The list is not
exhaustive: passing it does not guarantee the script runs, and the Azure documentation for the
target service tier is the authority. It only applies to ``*.database.windows.net`` targets;
Managed Instance and SQL Server on a VM accept more.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

AZURE_SQL_DB_SUFFIX = ".database.windows.net"


@dataclass(frozen=True)
class CompatIssue:
    severity: str  # "error" or "warning"
    message: str
    line: int

    def __str__(self) -> str:
        return f"line {self.line}: {self.severity}: {self.message}"


_COMMENT_BLOCK = re.compile(r"/\*.*?\*/", re.S)
_COMMENT_LINE = re.compile(r"--[^\n]*")

_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"^\s*USE\s+\S", re.I), "warning",
     "USE <database> is not supported in Azure SQL Database; the loader skips it and stays in "
     "the database it connected to"),
    (re.compile(r"\b(CREATE|ALTER|DROP)\s+DATABASE\b", re.I), "error",
     "creating or altering a database cannot be done from inside a database; do it separately"),
    (re.compile(r"\bFILESTREAM\b", re.I), "error",
     "FILESTREAM is not supported in Azure SQL Database"),
    (re.compile(r"\bCREATE\s+ASSEMBLY\b", re.I), "error",
     "CLR assemblies are not supported in Azure SQL Database"),
    (re.compile(r"\bREFERENCES\s+\[?\w+\]?\.\[?\w+\]?\.\[?\w+\]?", re.I), "error",
     "a foreign key to a table in another database (three-part name) is not supported"),
    (re.compile(r"\bMEMORY_OPTIMIZED\s*=\s*ON\b", re.I), "warning",
     "memory-optimized tables depend on the service tier; verify your tier supports them"),
    (re.compile(r"\bCREATE\s+LOGIN\b", re.I), "warning",
     "logins are managed at the server level in Azure SQL; verify this statement is allowed "
     "where you run it"),
]
_FILEGROUP = re.compile(r"\)\s*ON\s+\[?(\w+)\]?\s*(?:TEXTIMAGE_ON\s+\[?\w+\]?)?\s*;?\s*$", re.I)


def is_azure_sql_database_host(host: str) -> bool:
    return host.lower().rstrip(".").endswith(AZURE_SQL_DB_SUFFIX)


def check_azure_sql_database(ddl_text: str) -> list[CompatIssue]:
    """Issues found in the DDL, in line order. Empty means nothing known to be a problem."""
    # blank out comments but keep line numbers
    text = _COMMENT_BLOCK.sub(lambda m: "\n" * m.group(0).count("\n"), ddl_text)
    text = _COMMENT_LINE.sub("", text)
    issues: list[CompatIssue] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for pattern, severity, message in _RULES:
            if pattern.search(line):
                issues.append(CompatIssue(severity, message, number))
        match = _FILEGROUP.search(line)
        if match and match.group(1).upper() not in {"PRIMARY", "DEFAULT"}:
            issues.append(CompatIssue(
                "warning",
                f"table is placed on filegroup {match.group(1)!r}; Azure SQL Database has only "
                "the PRIMARY filegroup, so remove the clause", number))
    return issues
