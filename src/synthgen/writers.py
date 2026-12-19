"""Write a dataset to files: CSV, JSON, and a SQL Server INSERT script.

Output is deterministic: no timestamps inside data files, stable column and row order, ``\\n``
line endings, UTF-8 without BOM. Reproducibility is therefore a byte comparison.

CSV convention: NULL is an *unquoted empty field*; an empty string is ``""``.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from synthgen.config.generators import type_category
from synthgen.engine import Dataset
from synthgen.loadplan import InsertStep, UpdateStep, plan_load
from synthgen.samples import describe_bytes
from synthgen.schema.deploy_script import deployable_ddl
from synthgen.schema.sqlite import emit_sqlite

FORMATS = ("csv", "json", "sql", "xlsx")
SQL_BATCH = 500  # rows per INSERT; SQL Server allows at most 1000 per VALUES list


SQL_SCRIPT_MAX_BINARY = 20 * 1024 * 1024   # most binary data a .sql script will carry (as hex)


def format_value(value: Any) -> str:
    """Text form of a non-NULL value, as used in CSV."""
    if isinstance(value, bytes):
        return describe_bytes(value)       # "<pdf, 1,042 bytes>", not the bytes
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def _csv_field(value: Any) -> str:
    if value is None:
        return ""
    text = format_value(value)
    if text == "" or any(c in text for c in ',"\r\n'):
        return '"' + text.replace('"', '""') + '"'
    return text


def write_csv(dataset: Dataset, directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for plan in dataset.plan:
        data = dataset.tables[plan.table]
        path = directory / f"{_file_stem(plan.table)}.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(",".join(_csv_field(c) for c in data.columns) + "\n")
            for row in data.rows:
                handle.write(",".join(_csv_field(row[c]) for c in data.columns) + "\n")
        paths.append(path)
    return paths


def _json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return describe_bytes(value)
    if isinstance(value, Decimal):
        return format(value, "f")  # a string, so no precision is lost
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def write_json(dataset: Dataset, directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for plan in dataset.plan:
        data = dataset.tables[plan.table]
        path = directory / f"{_file_stem(plan.table)}.json"
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write("[\n")
            lines = (json.dumps({c: _json_value(row[c]) for c in data.columns},
                                ensure_ascii=False, separators=(",", ":"))
                     for row in data.rows)
            handle.write(",\n".join(lines))
            handle.write("\n]\n" if data.rows else "]\n")
        paths.append(path)
    return paths


def sql_literal(value: Any, data_type: str) -> str:
    """T-SQL literal for a value of the given column type."""
    if value is None:
        return "NULL"
    category = type_category(data_type)
    if category in {"integer", "bool"}:
        return str(int(value))
    if category in {"decimal", "float"}:
        return format(value, "f") if isinstance(value, Decimal) else repr(float(value))
    if category == "date":
        return f"'{value.isoformat()}'"
    if category == "datetime":
        return f"'{value.isoformat(sep='T')}'"
    if isinstance(value, bytes):
        return "0x" + value.hex() if value else "0x"
    text = str(value).replace("'", "''")
    return f"N'{text}'" if category == "text" else f"'{text}'"


def _qualified(name: str) -> str:
    return ".".join(f"[{part}]" for part in name.split("."))


def write_sql(dataset: Dataset, path: Path) -> Path:
    """One T-SQL script of INSERTs (and UPDATEs for deferred keys), in load order."""
    schema = dataset.config.schema
    binary = sum(len(v) for data in dataset.tables.values() for row in data.rows
                 for v in row.values() if isinstance(v, bytes))
    if binary > SQL_SCRIPT_MAX_BINARY:
        raise ValueError(
            f"the data holds {binary / 1048576:,.0f} MB of binary values, too much for a .sql "
            f"script (limit {SQL_SCRIPT_MAX_BINARY // 1048576} MB, as hex it would be twice "
            "that). Load it straight into SQLite or SQL Server instead, or use fewer rows.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as out:
        out.write("-- Synthetic data. Every value is fictional.\n")
        out.write("SET NOCOUNT ON;\n\n")
        identity_on: str | None = None
        for step in plan_load(dataset, SQL_BATCH):
            table = schema.tables[step.table]
            types = {c.name: c.data_type for c in table.columns}
            wanted = _qualified(step.table) if isinstance(step, InsertStep) \
                and table.has_identity else None
            if identity_on != wanted:
                if identity_on is not None:
                    out.write(f"SET IDENTITY_INSERT {identity_on} OFF;\n\n")
                if wanted is not None:
                    out.write(f"SET IDENTITY_INSERT {wanted} ON;\n\n")
                identity_on = wanted
            if isinstance(step, InsertStep):
                cols = ", ".join(f"[{c}]" for c in step.columns)
                out.write(f"INSERT INTO {_qualified(step.table)} ({cols}) VALUES\n")
                out.write(",\n".join(
                    "(" + ", ".join(sql_literal(v, types[c]) for c, v in zip(step.columns, row,
                                                                              strict=True)) + ")"
                    for row in step.rows) + ";\n\n")
            else:
                _write_updates(out, step, types)
        if identity_on is not None:
            out.write(f"SET IDENTITY_INSERT {identity_on} OFF;\n")
    return path


def _write_updates(out, step: UpdateStep, types: dict[str, str]) -> None:
    nkey = len(step.key_columns)
    for row in step.rows:
        sets = ", ".join(f"[{c}] = {sql_literal(v, types[c])}"
                         for c, v in zip(step.set_columns, row[nkey:], strict=True))
        where = " AND ".join(f"[{c}] = {sql_literal(v, types[c])}"
                             for c, v in zip(step.key_columns, row[:nkey], strict=True))
        out.write(f"UPDATE {_qualified(step.table)} SET {sets} WHERE {where};\n")
    out.write("\n")


def export_dataset(dataset: Dataset, directory: str | Path,
                   formats: tuple[str, ...] = ("csv",)) -> list[Path]:
    """Write the requested formats plus the schema DDL files. Returns every file written."""
    unknown = [f for f in formats if f not in FORMATS]
    if unknown:
        raise ValueError(f"unknown format(s): {', '.join(unknown)}; "
                         f"choose from {', '.join(FORMATS)}")
    directory = Path(directory)
    written: list[Path] = []
    if "csv" in formats:
        written += write_csv(dataset, directory / "csv")
    if "json" in formats:
        written += write_json(dataset, directory / "json")
    if "sql" in formats:
        written.append(write_sql(dataset, directory / "data.sql"))
    if "xlsx" in formats:
        written.append(write_xlsx(dataset, directory / "dataset.xlsx"))
    written += write_schema_files(dataset, directory)
    return written


def write_schema_files(dataset: Dataset, directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    tsql = directory / "schema.sqlserver.sql"
    script, _ = deployable_ddl(dataset.config.ddl_text())
    tsql.write_text(script, encoding="utf-8", newline="\n")
    sqlite = directory / "schema.sqlite.sql"
    sqlite.write_text(emit_sqlite(dataset.config.schema).sql, encoding="utf-8", newline="\n")
    return [tsql, sqlite]


def _file_stem(table_name: str) -> str:
    return table_name.replace(".", "__")


XLSX_MAX_ROWS = 1_048_575  # one row of each sheet holds the headings
_SHEET_ILLEGAL = re.compile(r"[\[\]:*?/\\]")


def sheet_names(names: list[str]) -> dict[str, str]:
    """Excel sheet names: at most 31 characters, no brackets, colon, star, ?, or slashes."""
    used: set[str] = {"About"}
    result: dict[str, str] = {}
    for name in names:
        base = _SHEET_ILLEGAL.sub("_", name)[:31] or "sheet"
        candidate, n = base, 1
        while candidate.lower() in {u.lower() for u in used}:
            n += 1
            suffix = f"_{n}"
            candidate = base[: 31 - len(suffix)] + suffix
        used.add(candidate)
        result[name] = candidate
    return result


def write_xlsx(dataset: Dataset, path: Path) -> Path:
    """One sheet per table, plus an About sheet. Text is always stored as text, never a formula."""
    try:
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter

        from synthgen.xlsxfmt import add_table, column_width, headers_ok, table_name
    except ImportError:
        raise RuntimeError("Excel export needs openpyxl (pip install 'synthgen[excel]')") from None

    too_big = [f"{n} ({len(t.rows)} rows)" for n, t in dataset.tables.items()
               if len(t.rows) > XLSX_MAX_ROWS]
    if too_big:
        raise ValueError("Excel sheets hold at most 1,048,575 rows; use CSV for "
                         + ", ".join(too_big))
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook(write_only=True)
    names = sheet_names([p.table for p in dataset.plan])
    bold = Font(bold=True)
    used_tables: set[str] = set()

    about = workbook.create_sheet("About")
    about.append(["Synthetic data. Every value in this workbook is fictional."])
    about.append(["Seed", dataset.config.seed])
    about.append([])
    about.append(["Sheet", "Table", "Rows"])
    for plan in dataset.plan:
        about.append([names[plan.table], plan.table, len(dataset.tables[plan.table].rows)])

    for plan in dataset.plan:
        data = dataset.tables[plan.table]
        sheet = workbook.create_sheet(names[plan.table])
        sheet.freeze_panes = "A2"
        for index, column in enumerate(data.columns, start=1):   # widths go before the first row
            sheet.column_dimensions[get_column_letter(index)].width = column_width(
                column, (row[column] for row in data.rows))
        header = []
        tabular = bool(data.rows) and headers_ok(list(data.columns))
        for column in data.columns:
            cell = WriteOnlyCell(sheet, value=column)
            if not tabular:
                cell.font = bold    # an Excel Table styles its own heading (white on blue)
            header.append(cell)
        sheet.append(header)
        for row in data.rows:
            sheet.append([_xlsx_cell(sheet, row[c]) for c in data.columns])
        add_table(sheet, table_name(names[plan.table], used_tables), list(data.columns),
                  len(data.rows))
    # Same seed, same bytes: openpyxl stamps "now" into the document dates and the zip headers.
    workbook.properties.created = workbook.properties.modified = _FIXED_DATE
    workbook.properties.creator = "SynthDataGen"
    workbook.save(path)
    _make_reproducible(path)
    return path


_FIXED_DATE = dt.datetime(2000, 1, 1)


def _make_reproducible(path: Path) -> None:
    """Rewrite the workbook with fixed document dates and zip entry times."""
    import zipfile

    temp = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as out:
        for item in source.infolist():
            clean = zipfile.ZipInfo(item.filename, date_time=(2000, 1, 1, 0, 0, 0))
            clean.compress_type = zipfile.ZIP_DEFLATED
            clean.external_attr = item.external_attr
            content = source.read(item.filename)
            if item.filename == "docProps/core.xml":   # save() sets "modified" to now, last
                content = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)",
                                 rb"\g<1>2000-01-01T00:00:00Z\g<2>", content)
            out.writestr(clean, content)
    temp.replace(path)


def _xlsx_cell(sheet, value: Any):
    from openpyxl.cell import WriteOnlyCell

    if isinstance(value, bytes):
        value = describe_bytes(value)       # a cell holds text, not a file
    if isinstance(value, str):
        cell = WriteOnlyCell(sheet, value=value)
        cell.data_type = "s"  # a string that starts with "=" must stay text, not become a formula
        return cell
    if isinstance(value, Decimal):
        return float(value)  # Excel stores numbers as binary floating point
    return value
