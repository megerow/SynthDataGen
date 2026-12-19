"""Tables and columns a project adds in its settings, on top of (or instead of) its DDL file.

``schema.added`` in a config holds new tables and extra columns for tables the DDL already
defines. They are validated here, merged into the parsed schema so that everything downstream
treats them like any other table or column, and written back out as T-SQL for a script to give a
database team or to create the tables a load fills.

Rules, chosen so that every script written from the model runs on a table that already holds rows
and quotes nothing surprising: plain identifiers, a fixed list of types the generators understand,
a small set of safe defaults, and added columns on existing tables that are empty-able or have a
default.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from synthgen.config.generators import type_category
from synthgen.planner import PlanError, plan_order
from synthgen.schema.model import MAX_LENGTH, Column, ForeignKey, Schema, Table, UniqueConstraint
from synthgen.schema.tsql import _column_sql, _q, _qualified, _table_sql

NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
LENGTH_TYPES = ("CHAR", "VARCHAR", "NCHAR", "NVARCHAR")
PRECISION_TYPES = ("DECIMAL", "NUMERIC")
INTEGER_TYPES = ("INT", "BIGINT", "SMALLINT", "TINYINT")
TYPES = (*INTEGER_TYPES, "BIT", *PRECISION_TYPES, "MONEY", "FLOAT", "REAL", *LENGTH_TYPES,
         "DATE", "DATETIME", "DATETIME2", "SMALLDATETIME", "TIME", "UNIQUEIDENTIFIER")
DEFAULT_LENGTH = 50
DEFAULT_PRECISION, DEFAULT_SCALE = 18, 2
# A default is written into a script a person may run, so only these forms are accepted.
SAFE_DEFAULT = re.compile(
    r"^(NULL|-?\d+(\.\d+)?|N?'([^']|'')*'|GETDATE\(\)|GETUTCDATE\(\)|SYSDATETIME\(\)|"
    r"SYSUTCDATETIME\(\)|NEWID\(\))$", re.IGNORECASE)


@dataclass(frozen=True)
class AddProblem:
    """A setting that cannot be used: where it is (a config path) and what is wrong."""
    path: tuple[Any, ...]
    message: str


@dataclass
class Added:
    """What was added to the schema: new table keys in order, and new columns per existing table."""
    tables: list[str] = field(default_factory=list)
    columns: dict[str, list[str]] = field(default_factory=dict)

    @property
    def any(self) -> bool:
        return bool(self.tables or self.columns)


def _split(name: str) -> tuple[str | None, str]:
    schema, _, bare = name.rpartition(".")
    return (schema or None), bare


def _valid_table_name(name: str) -> bool:
    schema, bare = _split(name)
    return bool(NAME.match(bare)) and (schema is None or bool(NAME.match(schema)))


def _find(schema: Schema, name: str) -> Table | None:
    """The table called ``name`` (Name or schema.Name, ignoring case), or None."""
    lowered = name.lower()
    exact = [t for key, t in schema.tables.items() if key.lower() == lowered]
    if len(exact) == 1:
        return exact[0]
    bare = [t for t in schema.tables.values() if t.name.lower() == lowered]
    return bare[0] if len(bare) == 1 else None


def _column(spec: dict, where: tuple, problems: list[AddProblem], *, key_names: set[str]
            ) -> Column | None:
    """Build one column from its settings, or report why not."""
    name = str(spec.get("name", ""))
    if not NAME.match(name):
        problems.append(AddProblem((*where, "name"),
                                   f"{name!r} is not a usable column name: use letters, digits and "
                                   "underscores, starting with a letter or underscore"))
        return None
    dtype = str(spec.get("type", "")).upper()
    if dtype not in TYPES:
        problems.append(AddProblem((*where, "type"),
                                   f"column {name!r}: type {spec.get('type')!r} is not one of "
                                   + ", ".join(TYPES)))
        return None
    length = precision = scale = None
    if dtype in LENGTH_TYPES:
        raw = spec.get("length", DEFAULT_LENGTH)
        length = MAX_LENGTH if str(raw).upper() == "MAX" else int(raw)
    elif "length" in spec:
        problems.append(AddProblem((*where, "length"), f"column {name!r}: {dtype} has no length"))
    if dtype in PRECISION_TYPES:
        precision = int(spec.get("precision", DEFAULT_PRECISION))
        scale = int(spec.get("scale", DEFAULT_SCALE if "precision" not in spec else 0))
        if scale > precision:
            problems.append(AddProblem((*where, "scale"),
                                       f"column {name!r}: the scale cannot exceed the precision"))
    elif "precision" in spec or "scale" in spec:
        problems.append(AddProblem((*where, "precision"),
                                   f"column {name!r}: {dtype} has no precision or scale"))
    identity = bool(spec.get("identity", False))
    if identity and dtype not in INTEGER_TYPES:
        problems.append(AddProblem((*where, "identity"),
                                   f"column {name!r}: only a whole-number column can be an "
                                   "identity column"))
    default = spec.get("default")
    if default is not None:
        default = str(default).strip()
        if not SAFE_DEFAULT.match(default):
            problems.append(AddProblem(
                (*where, "default"),
                f"column {name!r}: the default must be a number, a quoted string, NULL, GETDATE(), "
                "GETUTCDATE(), SYSDATETIME(), SYSUTCDATETIME() or NEWID()"))
            default = None
        elif identity:
            problems.append(AddProblem((*where, "default"),
                                       f"column {name!r}: an identity column has no default"))
    nullable = bool(spec.get("nullable", True)) and not identity and name.lower() not in key_names
    return Column(name=name, data_type=dtype, nullable=nullable, length=length, precision=precision,
                  scale=scale, default=default, identity=identity)


def _columns(specs: list, where: tuple, problems: list[AddProblem], key_names: set[str]
             ) -> list[Column]:
    columns: list[Column] = []
    seen: set[str] = set()
    for index, spec in enumerate(specs):
        column = _column(spec, (*where, index), problems, key_names=key_names)
        if column is None:
            continue
        if column.name.lower() in seen:
            problems.append(AddProblem((*where, index, "name"),
                                       f"column {column.name!r} appears twice"))
            continue
        seen.add(column.name.lower())
        columns.append(column)
    return columns


def _names_in(table: Table, wanted: list, where: tuple, problems: list[AddProblem], what: str
              ) -> tuple[str, ...] | None:
    """The real spelling of the columns named, or None (after reporting) when one is missing."""
    found: list[str] = []
    for index, name in enumerate(wanted):
        try:
            found.append(table.column(str(name)).name)
        except KeyError:
            problems.append(AddProblem((*where, index),
                                       f"{what}: table {table.full_name!r} has no column {name!r}"))
            return None
    return tuple(found)


def apply_additions(schema: Schema, added: dict | None) -> tuple[Added, list[AddProblem]]:
    """Merge ``schema.added`` into ``schema`` (in place). Returns what was added and any problems.

    Items with a problem are left out, so the rest of the checks can still run."""
    result = Added()
    problems: list[AddProblem] = []
    added = added if isinstance(added, dict) else {}
    base = ("schema", "added")

    # new tables: names and columns first, links after (they may point at each other)
    pending: list[tuple[Table, dict, tuple]] = []
    for tname, spec in (added.get("tables") or {}).items():
        where = (*base, "tables", tname)
        spec = spec if isinstance(spec, dict) else {}
        if not _valid_table_name(tname):
            problems.append(AddProblem(where, f"{tname!r} is not a usable table name: use letters, "
                                              "digits and underscores (and an optional schema "
                                              "prefix)"))
            continue
        if _find_exact(schema, tname):
            problems.append(AddProblem(where, f"table {tname!r} already exists"))
            continue
        pk = [str(c) for c in spec.get("primary_key") or []]
        columns = _columns(spec.get("columns") or [], (*where, "columns"), problems,
                           {c.lower() for c in pk})
        if not columns:
            problems.append(AddProblem((*where, "columns"),
                                       f"table {tname!r} needs at least one column"))
            continue
        sch, bare = _split(tname)
        table = Table(name=bare, schema=sch, columns=columns)
        keys = _names_in(table, pk, (*where, "primary_key"), problems, "primary key")
        if keys is None:
            continue
        table.primary_key = keys
        for u, cols in enumerate(spec.get("unique") or []):
            names = _names_in(table, list(cols), (*where, "unique", u), problems, "unique key")
            if names:
                table.uniques.append(UniqueConstraint(name=None, columns=names))
        identities = [c.name for c in columns if c.identity]
        if len(identities) > 1:
            problems.append(AddProblem((*where, "columns"),
                                       f"table {tname!r} has more than one identity column"))
            continue
        schema.tables[table.full_name] = table
        result.tables.append(table.full_name)
        pending.append((table, spec, where))

    for table, spec, where in pending:
        for index, link in enumerate(spec.get("links") or []):
            _add_link(schema, table, link, (*where, "links", index), problems)

    # extra columns on tables the DDL already defines
    for tname, specs in (added.get("columns") or {}).items():
        where = (*base, "columns", tname)
        table = _find(schema, tname)
        if table is None or table.full_name in result.tables:
            problems.append(AddProblem(where, f"no table {tname!r} in the DDL to add columns to"
                                       if table is None else
                                       f"{tname!r} is a new table: list its columns there"))
            continue
        names = {c.name.lower() for c in table.columns}
        for index, column in enumerate(_columns(specs or [], where, problems, set())):
            spot = (*where, index)
            if column.name.lower() in names:
                problems.append(AddProblem((*spot, "name"),
                                           f"table {table.full_name!r} already has a column "
                                           f"{column.name!r}"))
            elif column.identity:
                problems.append(AddProblem((*spot, "identity"),
                                           f"column {column.name!r}: an identity column cannot "
                                           "be added to an existing table"))
            elif not column.nullable and column.default is None:
                problems.append(AddProblem(
                    (*spot, "nullable"),
                    f"column {column.name!r} is added to {table.full_name!r}, which already "
                    "holds rows in a real database: make it nullable or give it a default"))
            else:
                table.columns.append(column)
                names.add(column.name.lower())
                result.columns.setdefault(table.full_name, []).append(column.name)
    return result, problems


def _find_exact(schema: Schema, name: str) -> bool:
    lowered = name.lower()
    return any(key.lower() == lowered for key in schema.tables)


def _is_key(parent: Table, columns: tuple[str, ...]) -> bool:
    wanted = {c.lower() for c in columns}
    keys = [parent.primary_key] + [u.columns for u in parent.uniques if not u.ignore_nulls]
    return any(k and {c.lower() for c in k} == wanted for k in keys)


def _add_link(schema: Schema, table: Table, link: Any, where: tuple,
              problems: list[AddProblem]) -> None:
    """Add one real foreign key from a new table, or report why it cannot be."""
    link = link if isinstance(link, dict) else {}
    own = _names_in(table, list(link.get("columns") or []), (*where, "columns"), problems, "link")
    ref = link.get("references") if isinstance(link.get("references"), dict) else {}
    parent = _find(schema, str(ref.get("table", "")))
    if own is None:
        return
    if not own or parent is None:
        problems.append(AddProblem((*where, "references", "table"),
                                   f"link from {table.full_name!r}: no table "
                                   f"{ref.get('table')!r} to point to" if own else
                                   f"link from {table.full_name!r} needs its columns"))
        return
    theirs = _names_in(parent, list(ref.get("columns") or []), (*where, "references", "columns"),
                       problems, "link")
    if theirs is None:
        return
    if len(own) != len(theirs):
        problems.append(AddProblem((*where, "columns"), "a link needs the same number of columns "
                                                        "on both sides"))
        return
    for mine, other in zip(own, theirs, strict=True):
        a, b = type_category(table.column(mine).data_type), type_category(
            parent.column(other).data_type)
        if a != b:
            problems.append(AddProblem(
                (*where, "columns"), f"link column {mine!r} and {parent.full_name}.{other} "
                                     "have different kinds of type"))
            return
    if not _is_key(parent, theirs):
        problems.append(AddProblem((*where, "references", "columns"),
                                   f"{parent.full_name} does not have a primary key or unique key "
                                   f"on {', '.join(theirs)} to point to"))
        return
    table.foreign_keys.append(ForeignKey(name=None, columns=own, ref_table=parent.full_name,
                                         ref_columns=theirs))


def restrict(added: Added, schema: Schema) -> Added:
    """``added`` without the tables and columns that ``schema`` no longer holds (left out of the
    project by the settings)."""
    return Added(
        tables=[t for t in added.tables if t in schema.tables],
        columns={k: [c for c in cols
                     if c.lower() in {x.name.lower() for x in schema.tables[k].columns}]
                 for k, cols in added.columns.items() if k in schema.tables})


def add_from_settings(schema: Schema, data: Any) -> Added:
    """Merge the additions in a settings mapping into ``schema`` for a screen: anything that is not
    allowed is left out quietly (the config check is what reports it)."""
    section = (data.get("schema") or {}).get("added") if isinstance(data, dict) else None
    if not isinstance(section, dict):
        return Added()
    return apply_additions(schema, section)[0]


# --- writing the model back out as T-SQL -----------------------------------------------


def additions_tsql(schema: Schema, added: Added, *,
                   existing_schemas: set[str] | None = None) -> str:
    """The T-SQL for what was added: new schemas, extra columns, then new tables (parents first).

    ``existing_schemas`` are schema names the DDL already creates; ``dbo`` always exists."""
    if not added.any:
        return ""
    known = {"dbo"} | {s.lower() for s in (existing_schemas or set())}
    blocks: list[str] = []
    new_tables = [schema.tables[k] for k in added.tables]
    fresh = {t.schema for t in new_tables if t.schema and t.schema.lower() not in known}
    for name in sorted(fresh):
        blocks.append(f"CREATE SCHEMA {_q(name)};\nGO")
    for key, names in added.columns.items():
        table = schema.tables[key]
        for name in names:
            column = table.column(name)
            blocks.append(f"ALTER TABLE {_qualified(table)} ADD {_column_sql(column)};\nGO")
    sub = Schema(tables={t.full_name: t for t in new_tables})
    try:
        order = [p.table for p in plan_order(sub)]
    except PlanError:
        order = list(sub.tables)
    for name in order:
        blocks.append(_table_sql(sub.tables[name]) + "\nGO")
    return "\n\n".join(blocks) + "\n"


def combined_ddl(ddl_text: str, script: str) -> str:
    """The DDL file's text followed by the script for what the settings added (see
    :func:`additions_tsql`)."""
    if not script:
        return ddl_text
    header = "-- Added in the project settings (not in the original DDL file):\n"
    return ddl_text.rstrip("\n") + "\nGO\n\n" + header + script
