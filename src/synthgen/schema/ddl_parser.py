"""Parse T-SQL DDL text into the schema model.

Handles hand-written DDL and the output of SSMS "Generate Scripts": ``USE``/``SET`` lines,
``CLUSTERED``/``ASC`` noise, ``WITH (PAD_INDEX = ...)`` and ``ON [PRIMARY]`` clauses,
``WITH CHECK ADD CONSTRAINT``, and ``ALTER TABLE ... ADD DEFAULT ... FOR``.

Supported: CREATE TABLE (columns, inline and table-level PRIMARY KEY / UNIQUE / FOREIGN KEY /
CHECK / DEFAULT), ALTER TABLE ... ADD CONSTRAINT, and CREATE UNIQUE INDEX (a unique index
enforces uniqueness, so it becomes a unique constraint). Statements with no effect on the data
(SET, USE, ordinary indexes, enabling constraints) are ignored quietly. Everything else (views,
triggers, procedures, computed and rowversion columns, ...) is skipped **with a warning**, and a
table that cannot be read at all is named in a warning rather than left out silently.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from synthgen.fsutil import read_script
from synthgen.schema.model import (
    MAX_LENGTH,
    CheckConstraint,
    Column,
    ForeignKey,
    Schema,
    Table,
    UniqueConstraint,
)

logging.getLogger("sqlglot").setLevel(logging.ERROR)  # we report problems ourselves

_DIALECT = "tsql"
_GO_RE = re.compile(r"^\s*GO\s*;?\s*$", re.IGNORECASE | re.MULTILINE)
_DEFAULT_SCHEMA = "dbo"

_INDEX_OPTIONS = {
    "PAD_INDEX", "STATISTICS_NORECOMPUTE", "IGNORE_DUP_KEY", "ALLOW_ROW_LOCKS",
    "ALLOW_PAGE_LOCKS", "OPTIMIZE_FOR_SEQUENTIAL_KEY", "DATA_COMPRESSION", "FILLFACTOR",
    "DROP_EXISTING", "ONLINE", "SORT_IN_TEMPDB", "MAXDOP", "STATISTICS_INCREMENTAL",
    "RESUMABLE", "COMPRESSION_DELAY",
}
_WITH_OPTIONS = re.compile(r"\bWITH\s*\(([^()]*)\)", re.IGNORECASE)
_FILEGROUP = re.compile(r"\bON\s+(?:\[\w+\]|PRIMARY\b|DEFAULT\b)(?!\s*\.)", re.IGNORECASE)
_FILEGROUP_EXTRA = re.compile(r"\b(?:TEXTIMAGE_ON|FILESTREAM_ON)\s*(?:\[\w+\]|\w+)",
                              re.IGNORECASE)
_CLUSTERING = re.compile(r"\b(?:NON)?CLUSTERED\b", re.IGNORECASE)
_SORT_ORDER = re.compile(r"(\]|\w)\s+(?:ASC|DESC)\b(?=\s*[,)])", re.IGNORECASE)
_WITH_CHECK_ADD = re.compile(r"\bWITH\s+(?:NO)?CHECK\s+ADD\b", re.IGNORECASE)

_QUIET = re.compile(
    r"^\s*(?:SET\s+\w+|USE\s+\S+|(?:ENABLE|DISABLE)\s+TRIGGER\b|EXEC(?:UTE)?\s+\S+"
    r"|(?:\w+\.)?sp_\w+\s+@"       # a system procedure called without EXEC (first in batch)
    r"|ALTER\s+TABLE\s+\S+\s+(?:WITH\s+\w+\s+)?(?:NO)?CHECK\s+CONSTRAINT\b)", re.IGNORECASE)
_ADD_DEFAULT = re.compile(
    r"^\s*ALTER\s+TABLE\s+(?P<table>[\w.\[\]\"]+)\s+(?:WITH\s+\w+\s+)?ADD\s+"
    r"(?:CONSTRAINT\s+\S+\s+)?DEFAULT\s*(?P<expr>\(.*\))\s*FOR\s+(?P<col>[\w\[\]\"]+)\s*$",
    re.IGNORECASE | re.DOTALL)
_CREATE_INDEX = re.compile(
    r"^\s*CREATE\s+(?P<unique>UNIQUE\s+)?(?:(?:NON)?CLUSTERED\s+)?INDEX\s+(?P<name>[\w\[\]\"]+)"
    r"\s+ON\s+(?P<table>[\w.\[\]\"]+)\s*\((?P<cols>[^)]*)\)(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL)
_CREATE_TABLE_NAME = re.compile(r"^\s*CREATE\s+TABLE\s+(?P<name>[\w.\[\]\"]+)", re.IGNORECASE)


def parse_ddl_file(path: str | Path) -> Schema:
    return parse_ddl(read_script(Path(path)))


def split_batches(sql: str) -> list[str]:
    """Split a T-SQL script on GO separator lines, dropping empty batches."""
    return [b for b in _GO_RE.split(sql) if b.strip()]


def _split_statements(batch: str) -> list[str]:
    """Split on ``;`` outside parentheses, quotes, brackets, and comments."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    quote = ""
    i, n = 0, len(batch)
    while i < n:
        ch = batch[i]
        pair = batch[i:i + 2]
        if quote:
            if ch == quote:
                quote = ""
        elif pair == "--":  # line comment: copy through the end of the line untouched
            end = batch.find("\n", i)
            end = n if end == -1 else end
            current.append(batch[i:end])
            i = end
            continue
        elif pair == "/*":  # block comment
            end = batch.find("*/", i + 2)
            end = n if end == -1 else end + 2
            current.append(batch[i:end])
            i = end
            continue
        elif ch in "'\"":
            quote = ch
        elif ch == "[":
            quote = "]"
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == ";" and depth == 0:
            parts.append("".join(current))
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    parts.append("".join(current))
    return [p for p in parts if _has_code(p)]


def statements_of(sql: str) -> list[str]:
    """Every statement of a script, in order (GO batches, then ``;``), comments kept."""
    out: list[str] = []
    for batch in split_batches(sql):
        # A procedure, function, trigger or view must be alone in its batch and runs to the end
        # of it, so its body (full of ';') is one statement, not many fragments.
        if _PROGRAMMABLE.match(strip_comments(batch)):
            if _has_code(batch):
                out.append(batch)
        else:
            out.extend(_split_statements(batch))
    return out


_NOISE = re.compile(
    r"^\s*(?:SET\s+\w+|USE\s+\S+|(?:ENABLE|DISABLE)\s+TRIGGER\b|EXEC(?:UTE)?\s+\S+"
    r"|(?:\w+\.)?sp_\w+\s+@"       # a system procedure called without EXEC (first in batch)
    r"|ALTER\s+TABLE\s+\S+\s+(?:WITH\s+\w+\s+)?(?:NO)?CHECK\s+CONSTRAINT\b)", re.IGNORECASE)
_THREE_PART = re.compile(r"\b(?:TABLE|ON|REFERENCES)\s+(?:[\[\"]?\w+[\]\"]?\.){2}[\[\"]?\w+",
                         re.IGNORECASE)
_LOADABLE = [
    ("create_table", re.compile(r"^\s*CREATE\s+TABLE\b", re.IGNORECASE)),
    ("alter_add", re.compile(r"^\s*ALTER\s+TABLE\s+\S+\s+(?:WITH\s+\w+\s+)?ADD\b",
                             re.IGNORECASE)),
    ("index", re.compile(r"^\s*CREATE\s+(?:UNIQUE\s+)?(?:(?:NON)?CLUSTERED\s+)?INDEX\b",
                         re.IGNORECASE)),
    ("schema", re.compile(r"^\s*CREATE\s+SCHEMA\b", re.IGNORECASE)),
]
# What SSMS writes at the top of a "script database" file. These are never run (the data goes
# into the database the user chose), so skipping them is as safe as refusing the script.
_SETUP = re.compile(r"^\s*(?:CREATE\s+DATABASE\b|ALTER\s+DATABASE\b|(?:CREATE|ALTER)\s+USER\b"
                    r"|ALTER\s+ROLE\b)", re.IGNORECASE)
_PROGRAMMABLE = re.compile(
    r"^\s*(?:CREATE\s+(?:OR\s+ALTER\s+)?|ALTER\s+)(?:VIEW|TRIGGER|PROCEDURE|PROC|FUNCTION)\b",
    re.IGNORECASE)


def strip_comments(text: str) -> str:
    no_block = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", "", no_block).strip()


def classify_statement(statement: str) -> str:
    """What a loader may do with a DDL statement.

    ``create_table``, ``alter_add``, ``index``, ``schema``: safe to run. ``noise``: no effect on
    the data, skip. ``setup``: database and user setup from an SSMS script (CREATE/ALTER DATABASE,
    CREATE/ALTER USER, ALTER ROLE); skipped, never run. ``programmable``: a view, trigger,
    procedure, or function; skipped, never run.
    ``forbidden``: anything else (DROP, TRUNCATE, ALTER DATABASE, DML, cross-database names, ...).
    """
    text = strip_comments(statement)
    if _NOISE.match(text):
        return "noise"
    if _SETUP.match(text):
        return "setup"
    if _THREE_PART.search(text):
        return "forbidden"
    for kind, pattern in _LOADABLE:
        if pattern.match(text):
            return kind
    if _PROGRAMMABLE.match(text):
        return "programmable"
    return "forbidden"


_ALTER_TARGET = re.compile(r"^\s*ALTER\s+TABLE\s+(?P<table>[\w.\[\]\"]+)", re.IGNORECASE)


def statement_table(statement: str) -> str | None:
    """The table a CREATE TABLE, ALTER TABLE, or CREATE INDEX statement is about, written the way
    the parsed schema names it (``Name`` for dbo, else ``schema.Name``). None for anything else."""
    text = strip_comments(statement)
    for pattern, group in ((_CREATE_TABLE_NAME, "name"), (_ALTER_TARGET, "table"),
                           (_CREATE_INDEX, "table")):
        match = pattern.match(text)
        if match:
            return _full_name(match.group(group))
    return None


def _has_code(text: str) -> bool:
    no_block = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return bool(re.sub(r"--[^\n]*", "", no_block).strip())


def _clean(statement: str) -> str:
    """Remove SSMS noise that does not change the meaning for data generation."""
    def drop_index_options(match: re.Match[str]) -> str:
        names = {part.split("=")[0].strip().upper() for part in match.group(1).split(",")}
        return "" if names and names <= _INDEX_OPTIONS else match.group(0)

    text = _WITH_OPTIONS.sub(drop_index_options, statement)
    text = _FILEGROUP.sub("", text)
    text = _FILEGROUP_EXTRA.sub("", text)
    text = _CLUSTERING.sub("", text)
    text = _SORT_ORDER.sub(r"\1", text)
    return _WITH_CHECK_ADD.sub("ADD", text)


def _name_parts(token: str) -> tuple[str | None, str]:
    parts = [p.strip('[]"') for p in token.split(".")]
    name = parts[-1]
    owner = parts[-2] if len(parts) > 1 else None
    return (None if not owner or owner.lower() == _DEFAULT_SCHEMA else owner), name


def _full_name(token: str) -> str:
    owner, name = _name_parts(token)
    return f"{owner}.{name}" if owner else name


def parse_ddl(sql: str) -> Schema:
    schema = Schema()
    later: list[Callable[[], None]] = []
    for batch in split_batches(sql):
        for text in _split_statements(batch):
            # SSMS puts an "/* Object: ... */" comment in front of each statement; the special
            # statements (indexes, defaults, EXEC...) are recognised without it.
            if _handle_special(strip_comments(text), schema, later):
                continue
            try:
                stmt = sqlglot.parse_one(_clean(text), read=_DIALECT)
            except SqlglotError as err:
                _warn_unreadable(text, schema, _first_line(str(err)))
                continue
            if stmt is not None:
                _handle_statement(stmt, schema, text)
    for action in later:
        action()
    _resolve_foreign_keys(schema)
    return schema


def _warn_unreadable(text: str, schema: Schema, reason: str) -> None:
    named = _CREATE_TABLE_NAME.match(text)
    if named:
        schema.warn(f"table {named.group('name')} could not be read and is LEFT OUT: {reason}")
    else:
        schema.warn(f"could not parse statement, skipped: {reason} "
                    f"(the statement starts: {_first_line(text)[:70]})")


def _handle_special(text: str, schema: Schema, later: list[Callable[[], None]]) -> bool:
    """Statements sqlglot cannot (or need not) model. Returns True if the text was consumed."""
    if _QUIET.match(text):
        return True
    default = _ADD_DEFAULT.match(text)
    if default:
        later.append(lambda m=default: _apply_default(schema, m))
        return True
    index = _CREATE_INDEX.match(text)
    if index:
        if index.group("unique"):
            later.append(lambda m=index: _apply_unique_index(schema, m))
        return True  # an ordinary index has no effect on generated data
    return False


def _apply_default(schema: Schema, match: re.Match[str]) -> None:
    table = schema.tables.get(_full_name(match.group("table")))
    if table is None:
        schema.warn(f"DEFAULT for {match.group('table')} skipped: table not defined",
                    None)
        return
    column = match.group("col").strip('[]"')
    for i, col in enumerate(table.columns):
        if col.name.lower() == column.lower():
            table.columns[i] = replace(col, default=match.group("expr").strip())
            return


def _apply_unique_index(schema: Schema, match: re.Match[str]) -> None:
    full = _full_name(match.group("table"))
    table = schema.tables.get(full)
    name = match.group("name").strip('[]"')
    if table is None:
        schema.warn(f"unique index {name} skipped: table {match.group('table')} not defined")
        return
    columns = tuple(c.strip().strip('[]"') for c in re.sub(
        r"\b(?:ASC|DESC)\b", "", match.group("cols"), flags=re.IGNORECASE).split(","))
    ignore_nulls = False
    if re.search(r"\bWHERE\b", match.group("rest"), re.IGNORECASE):
        if not _only_not_null_filter(match.group("rest"), columns):
            schema.warn(f"unique index {name} is filtered (WHERE ...); it is not enforced while "
                        "generating, so duplicates in the filtered rows could fail the load",
                        full)
            return
        ignore_nulls = True      # "WHERE col IS NOT NULL": unique among the rows that have a value
    if not any(tuple(c.lower() for c in u.columns) == tuple(c.lower() for c in columns)
               for u in table.uniques):
        table.uniques.append(UniqueConstraint(name, columns, ignore_nulls))


def _only_not_null_filter(rest: str, columns: tuple[str, ...]) -> bool:
    """Is the index filter nothing but "every key column is not NULL"? (either spelling)"""
    where = re.search(r"\bWHERE\b(.*)$", rest, re.IGNORECASE | re.DOTALL)
    if not where:
        return False
    condition = re.split(r"\bWITH\s*\(|\bON\s+[\[\w]", where.group(1), maxsplit=1,
                         flags=re.IGNORECASE)[0]       # SSMS adds "WITH (...) ON [PRIMARY]"
    text = re.sub(r"[()\[\]\"\s;]+", " ", condition).strip().upper()
    wanted = {c.upper() for c in columns}
    found: set[str] = set()
    for part in re.split(r"\s+AND\s+", text):
        part = part.strip()
        m = re.fullmatch(r"(\w+) IS NOT NULL", part) or re.fullmatch(r"NOT (\w+) IS NULL", part)
        if not m:
            return False
        found.add(m.group(1))
    return found == wanted


def _handle_statement(stmt: exp.Expression, schema: Schema, text: str = "") -> None:
    kind = (stmt.args.get("kind") or "").upper() if isinstance(stmt, exp.Create | exp.Alter) \
        else ""
    if isinstance(stmt, exp.Create) and kind == "TABLE":
        _handle_create_table(stmt, schema)
    elif isinstance(stmt, exp.Alter) and kind == "TABLE":
        _handle_alter_table(stmt, schema)
    elif isinstance(stmt, exp.Create) and kind == "SCHEMA":
        return  # schemas are implied by the qualified table names that use them
    elif _CREATE_TABLE_NAME.match(text or stmt.sql(dialect=_DIALECT)):
        _warn_unreadable(text or stmt.sql(dialect=_DIALECT), schema,
                         "unsupported syntax in the table definition")
    else:
        schema.warn(f"unsupported statement skipped: {_first_line(stmt.sql(dialect=_DIALECT))}")


# --- CREATE TABLE ---------------------------------------------------------


def _handle_create_table(stmt: exp.Create, schema: Schema) -> None:
    target = stmt.this
    if not isinstance(target, exp.Schema) or not isinstance(target.this, exp.Table):
        schema.warn(f"CREATE TABLE without a column list skipped: {stmt.sql(dialect=_DIALECT)}")
        return
    table = Table(name=target.this.name, schema=_schema_of(target.this))
    pk_columns: list[str] = []

    for item in target.expressions:
        if isinstance(item, exp.ColumnDef):
            _add_column(table, item, pk_columns, schema)
        elif isinstance(item, exp.Constraint):
            _add_named_constraint(table, item, pk_columns, schema)
        elif isinstance(item, (exp.PrimaryKey, exp.ForeignKey, exp.UniqueColumnConstraint)):
            _add_constraint_kind(table, None, item, pk_columns, schema)
        elif isinstance(item, exp.CheckColumnConstraint):
            _add_constraint_kind(table, None, item, pk_columns, schema)
        else:
            schema.warn(f"unsupported table element skipped: {item.sql(dialect=_DIALECT)}",
                        table.full_name)

    _finish_primary_key(table, pk_columns)
    if table.full_name in schema.tables:
        schema.warn("table defined more than once; later definition wins", table.full_name)
    schema.tables[table.full_name] = table


def _add_column(table: Table, col_def: exp.ColumnDef, pk_columns: list[str],
                schema: Schema) -> None:
    name = col_def.name
    kind = col_def.args.get("kind")
    if not isinstance(kind, exp.DataType):
        is_computed = any(
            isinstance(c.args.get("kind"), exp.ComputedColumnConstraint)
            for c in col_def.args.get("constraints") or []
        )
        reason = (
            "is a computed column; the database derives its value, so no value is generated"
            if is_computed
            else "has no recognizable data type; skipped"
        )
        schema.warn(f"column {name!r} {reason}", table.full_name)
        return

    if _type_name(kind) in {"TIMESTAMP", "ROWVERSION"}:
        schema.warn(f"column {name!r} is a rowversion; the database generates it, so no value "
                    "is generated", table.full_name)
        return

    nullable = True
    default: str | None = None
    is_pk = False
    identity = False
    for constraint in col_def.args.get("constraints") or []:
        ckind = constraint.args.get("kind")
        cname = constraint.name or None
        if isinstance(ckind, exp.NotNullColumnConstraint):
            nullable = bool(ckind.args.get("allow_null"))
        elif isinstance(ckind, exp.PrimaryKeyColumnConstraint):
            is_pk = True
        elif isinstance(ckind, exp.UniqueColumnConstraint):
            table.uniques.append(UniqueConstraint(cname, (name,)))
        elif isinstance(ckind, exp.CheckColumnConstraint):
            table.checks.append(CheckConstraint(cname, ckind.this.sql(dialect=_DIALECT)))
        elif isinstance(ckind, exp.DefaultColumnConstraint):
            default = ckind.this.sql(dialect=_DIALECT)
        elif isinstance(ckind, exp.Reference):
            table.foreign_keys.append(_foreign_key(cname, (name,), ckind))
        elif isinstance(ckind, exp.AutoIncrementColumnConstraint):
            identity = True
            schema.warn(f"column {name!r} is IDENTITY; explicit key values are supplied "
                        "(loading uses IDENTITY_INSERT)", table.full_name)
        elif isinstance(ckind, exp.ComputedColumnConstraint):
            schema.warn(f"column {name!r} is a computed column; it will be generated like a "
                        "plain column and may not match the expression", table.full_name)
        elif "IDENTITY" in constraint.sql(dialect=_DIALECT).upper():
            identity = True
            schema.warn(f"column {name!r} is IDENTITY; explicit key values are supplied "
                        "(loading uses IDENTITY_INSERT)", table.full_name)
        else:
            schema.warn(f"unsupported constraint on column {name!r} ignored: "
                        f"{constraint.sql(dialect=_DIALECT)}", table.full_name)

    if is_pk:
        pk_columns.append(name)
        nullable = False

    length, precision, scale = _type_params(kind)
    declared = _declared_type_name(kind)
    if declared in TYPE_ALIASES:
        schema.warn(f"column {name!r}: type {declared} is not a SQL Server type; treated as "
                    f"{TYPE_ALIASES[declared]}", table.full_name)
    table.columns.append(Column(
        name=name,
        data_type=_type_name(kind),
        nullable=nullable,
        length=length,
        precision=precision,
        scale=scale,
        default=default,
        identity=identity,
    ))


def _add_named_constraint(table: Table, node: exp.Constraint, pk_columns: list[str],
                          schema: Schema) -> None:
    name = node.name or None
    for inner in node.expressions:
        _add_constraint_kind(table, name, inner, pk_columns, schema)


def _add_constraint_kind(table: Table, name: str | None, node: exp.Expression,
                         pk_columns: list[str], schema: Schema) -> None:
    if isinstance(node, exp.PrimaryKey):
        pk_columns.extend(_ordered_names(node.expressions))
    elif isinstance(node, exp.UniqueColumnConstraint):
        table.uniques.append(UniqueConstraint(name, _schema_names(node.this)))
    elif isinstance(node, exp.ForeignKey):
        ref = node.args["reference"]
        cols = tuple(i.name for i in node.expressions)
        table.foreign_keys.append(_foreign_key(name, cols, ref))
    elif isinstance(node, exp.CheckColumnConstraint):
        table.checks.append(CheckConstraint(name, node.this.sql(dialect=_DIALECT)))
    else:
        schema.warn(f"unsupported constraint ignored: {node.sql(dialect=_DIALECT)}",
                    table.full_name)


def _finish_primary_key(table: Table, pk_columns: list[str]) -> None:
    table.primary_key = tuple(pk_columns)
    pk_set = {c.lower() for c in pk_columns}
    table.columns = [
        Column(**{**c.__dict__, "nullable": False}) if c.name.lower() in pk_set else c
        for c in table.columns
    ]


# --- ALTER TABLE ----------------------------------------------------------


def _handle_alter_table(stmt: exp.Alter, schema: Schema) -> None:
    target = stmt.this
    if not isinstance(target, exp.Table):
        schema.warn(f"unsupported ALTER TABLE skipped: {_first_line(stmt.sql(dialect=_DIALECT))}")
        return
    full_name = Table(name=target.name, schema=_schema_of(target)).full_name
    table = schema.tables.get(full_name)
    if table is None:
        schema.warn("ALTER TABLE refers to a table not defined earlier; skipped", full_name)
        return
    handled = False
    for action in stmt.args.get("actions") or []:
        if isinstance(action, exp.ColumnDef):          # ALTER TABLE t ADD column type ...
            pk_columns = list(table.primary_key)
            _add_column(table, action, pk_columns, schema)
            _finish_primary_key(table, pk_columns)
            handled = True
            continue
        items = action.args.get("expressions") if isinstance(action, exp.AddConstraint) else None
        if items is None:
            schema.warn(f"unsupported ALTER TABLE action skipped: "
                        f"{_first_line(action.sql(dialect=_DIALECT))}", full_name)
            continue
        pk_columns = list(table.primary_key)
        for item in items:
            if isinstance(item, exp.Constraint):
                _add_named_constraint(table, item, pk_columns, schema)
            else:
                _add_constraint_kind(table, None, item, pk_columns, schema)
        _finish_primary_key(table, pk_columns)
        handled = True
    if not handled and not stmt.args.get("actions"):
        schema.warn(f"unsupported ALTER TABLE skipped: {_first_line(stmt.sql(dialect=_DIALECT))}",
                    full_name)


# --- helpers --------------------------------------------------------------


def _foreign_key(name: str | None, columns: tuple[str, ...], ref: exp.Reference) -> ForeignKey:
    ref_schema = ref.this
    ref_table_node = ref_schema.this if isinstance(ref_schema, exp.Schema) else ref_schema
    ref_cols = (
        tuple(i.name for i in ref_schema.expressions) if isinstance(ref_schema, exp.Schema) else ()
    )
    ref_name = Table(name=ref_table_node.name, schema=_schema_of(ref_table_node)).full_name
    return ForeignKey(name, columns, ref_name, ref_cols)


def _resolve_foreign_keys(schema: Schema) -> None:
    """Fill in omitted referenced columns (defaults to the target's PK) and flag dangling refs."""
    for table in schema.tables.values():
        resolved: list[ForeignKey] = []
        for fk in table.foreign_keys:
            target = schema.tables.get(fk.ref_table)
            if target is None:
                schema.warn(f"foreign key {fk.name or fk.columns} references unknown table "
                            f"{fk.ref_table!r}", table.full_name)
                resolved.append(fk)
                continue
            ref_cols = fk.ref_columns or target.primary_key
            if len(ref_cols) != len(fk.columns):
                schema.warn(f"foreign key {fk.name or fk.columns} column count does not match "
                            f"{fk.ref_table!r}", table.full_name)
            resolved.append(ForeignKey(fk.name, fk.columns, fk.ref_table, tuple(ref_cols)))
        table.foreign_keys = resolved


def _schema_of(table_node: exp.Table) -> str | None:
    db = table_node.args.get("db")
    name = db.name if db is not None else None
    if not name or name.lower() == _DEFAULT_SCHEMA:
        return None
    return name


# Type names other databases use, read as the SQL Server type that holds the same values. The
# schema check says when this happened, so nobody is surprised. (USMALLINT/UINT need the next
# size up because SQL Server has no unsigned types beyond TINYINT.)
TYPE_ALIASES = {
    "UTINYINT": "TINYINT", "USMALLINT": "INT", "UINT": "BIGINT", "UBIGINT": "BIGINT",
    "MEDIUMINT": "INT", "BOOLEAN": "BIT",
}


def _declared_type_name(kind: exp.DataType) -> str:
    this = kind.this
    if this == exp.DType.USERDEFINED:  # e.g. HIERARCHYID: keep the name the DDL used
        return str(kind.args.get("kind") or "USERDEFINED").upper()
    name = (this.name if hasattr(this, "name") else str(this)).upper()
    return {"VARIANT": "SQL_VARIANT"}.get(name, name)


def _type_name(kind: exp.DataType) -> str:
    declared = _declared_type_name(kind)
    return TYPE_ALIASES.get(declared, declared)


def _type_params(kind: exp.DataType) -> tuple[int | None, int | None, int | None]:
    values: list[int] = []
    for param in kind.expressions:
        inner = param.this if isinstance(param, exp.DataTypeParam) else param
        text = inner.name if hasattr(inner, "name") else str(inner)
        if text.upper() == "MAX":
            values.append(MAX_LENGTH)
        elif text.lstrip("-").isdigit():
            values.append(int(text))
    if not values:
        return None, None, None
    base = _type_name(kind)
    if base in {"DECIMAL", "NUMERIC"}:
        return None, values[0], values[1] if len(values) > 1 else 0
    if base in {"CHAR", "VARCHAR", "NCHAR", "NVARCHAR", "BINARY", "VARBINARY"}:
        return values[0], None, None
    return None, None, None  # e.g. datetime2(7): fractional-second precision is not a length


def _ordered_names(items: list[exp.Expression]) -> list[str]:
    names: list[str] = []
    for item in items:
        node = item.this if isinstance(item, exp.Ordered) else item
        names.append(node.name)
    return names


def _schema_names(node: exp.Expression | None) -> tuple[str, ...]:
    if isinstance(node, exp.Schema):
        return tuple(i.name for i in node.expressions)
    return ()


def _first_line(text: str) -> str:
    return text.strip().splitlines()[0] if text.strip() else text
