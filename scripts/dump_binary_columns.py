"""Write the binary (VARBINARY) values of a loaded SQL Server table out as real files, to open them.

Run (from the repository root, with the virtual environment active):

    python scripts/dump_binary_columns.py --sqlserver azwd-sb4.wsgr.com --database zippy \\
        --table Attachment --auth windows

It uses the same locked safety settings, allowlist, sign-in modes and encrypted connection as
``synthgen load``, and only ever runs a read-only SELECT. Files go to ``./check`` (change with
``--out``) as ``<row>_<column>_<name>.<ext>``. If a row has a file-name column, the name is used;
if the name has no extension (or the wrong one), the type is worked out from the first bytes of the
file and the right extension is added, so the operating system knows how to open it.

Reads only data this tool generated; nothing is written to the database.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from synthgen.loaders.auth import AUTH_MODES, AuthError, default_auth_mode, make_credential
from synthgen.loaders.sqlserver import LoadError, SqlServerTarget, open_connection
from synthgen.safety import SafetyError, load_safety
from synthgen.samples import sniff_type

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_ ]{0,127}$")
_BINARY = {"varbinary", "binary", "image"}
_TEXT = {"nvarchar", "varchar", "nchar", "char"}
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _ident(value: str, what: str) -> str:
    if not _IDENT.match(value):
        raise SystemExit(f"error: {what} {value!r} is not a plain name")
    return value


def _file_name(row_no: int, column: str, label: str | None, data: bytes) -> str:
    stem = _UNSAFE.sub("_", (label or "").strip()).strip(" .")[:80]
    kind = sniff_type(data)
    if kind and not stem.lower().endswith("." + kind):
        # a name with no extension, or with a different one, gets the type its bytes show
        known = stem.rsplit(".", 1)[-1].lower() if "." in stem else ""
        if known in {"pdf", "docx", "xlsx", "png", "jpg", "gif", "rtf", "bmp", "txt", "csv", "eml"}:
            stem = stem.rsplit(".", 1)[0]
        stem = f"{stem}.{kind}" if stem else f"file.{kind}"
    return f"{row_no}_{column}_{stem}" if stem else f"{row_no}_{column}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--sqlserver", required=True, help="server name (must be on the allowlist)")
    p.add_argument("--database", required=True)
    p.add_argument("--port", type=int, default=1433)
    p.add_argument("--table", required=True)
    p.add_argument("--schema", default="dbo")
    p.add_argument("--auth", choices=AUTH_MODES, default=default_auth_mode(os.environ))
    p.add_argument("--rows", type=int, default=10, help="how many rows to write (default 10)")
    p.add_argument("--out", type=Path, default=Path("check"))
    args = p.parse_args(argv)
    schema, table = _ident(args.schema, "schema"), _ident(args.table, "table")
    if not 1 <= args.rows <= 1000:
        raise SystemExit("error: --rows must be between 1 and 1000")

    try:
        conn = open_connection(SqlServerTarget(args.sqlserver, args.database, args.port),
                               load_safety(), make_credential(args.auth, os.environ))
    except (LoadError, AuthError, SafetyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    with conn:
        cur = conn.cursor()
        cur.execute("SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ? ORDER BY ORDINAL_POSITION",
                    schema, table)
        cols = [(name, kind.lower()) for name, kind in cur.fetchall()]
        if not cols:
            print(f"error: no table {schema}.{table} (or no permission to see it)", file=sys.stderr)
            return 1
        binary = [n for n, t in cols if t in _BINARY]
        names = [n for n, t in cols if t in _TEXT and "name" in n.lower()]
        if not binary:
            print(f"error: {schema}.{table} has no binary columns", file=sys.stderr)
            return 1
        print("binary columns:", ", ".join(binary), "| file-name columns:", ", ".join(names) or "-")
        wanted = [*names, *binary]
        cur.execute(f"SELECT TOP {args.rows} {', '.join(f'[{c}]' for c in wanted)} "
                    f"FROM [{schema}].[{table}]")
        args.out.mkdir(parents=True, exist_ok=True)
        written = 0
        for row_no, row in enumerate(cur.fetchall(), 1):
            values = dict(zip(wanted, row, strict=True))
            for column in binary:
                data = values[column]
                if data is None:
                    print(f"{row_no:3} {column}: NULL")
                    continue
                data = bytes(data)
                # the name column that goes with this binary column: same prefix, else any name
                prefix = re.sub(r"(binary|data|content|file|blob|bytes)$", "", column,
                                flags=re.IGNORECASE).lower()
                label = next((values[n] for n in names
                              if values[n] and prefix and n.lower().startswith(prefix)), None) \
                    or next((values[n] for n in names if values[n]), None)
                path = args.out / _file_name(row_no, column, label, data)
                path.write_bytes(data)
                written += 1
                print(f"{row_no:3} {column}: {path.name}  {len(data):,} bytes, "
                      f"starts {data[:4].hex()}, looks like {sniff_type(data) or 'unknown'}")
    print(f"{written} file(s) written to {args.out.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
