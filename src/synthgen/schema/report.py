"""A plain-language compatibility report for a schema, for analysts as well as developers.

It answers: what did the tool read, what will it skip, and what do I need to decide or fix
before generating? Items are grouped by how much they matter:

* **problem**: data would be missing or generation/loading is likely to fail; fix first.
* **attention**: the tool can proceed but needs your input, or something is not enforced.
* **note**: for information; no action needed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from synthgen.checks import column_allowed_values
from synthgen.config.generators import type_category
from synthgen.generators import GeneratorError, default_generator
from synthgen.planner import CycleError, PlanError, plan_order
from synthgen.predicates import PredicateError, compile_predicate
from synthgen.schema.azure import check_azure_sql_database
from synthgen.schema.model import Schema, SchemaWarning
from synthgen.schema.sqlite import emit_sqlite

LEVELS = ("problem", "attention", "note")
# types for which a placeholder value would be wrong, so a real generator is needed
_NEEDS_REAL_GENERATOR = {"XML", "HIERARCHYID", "GEOGRAPHY", "GEOMETRY", "SQL_VARIANT"}


@dataclass(frozen=True)
class ReportItem:
    level: str
    topic: str
    message: str
    table: str | None = None
    advice: str = ""

    def to_dict(self) -> dict[str, str | None]:
        return {"level": self.level, "topic": self.topic, "table": self.table,
                "message": self.message, "advice": self.advice}


@dataclass
class SchemaReport:
    tables: int
    columns: int
    items: list[ReportItem] = field(default_factory=list)

    def of_level(self, level: str) -> list[ReportItem]:
        return [i for i in self.items if i.level == level]

    @property
    def has_problems(self) -> bool:
        return bool(self.of_level("problem"))

    def to_dict(self) -> dict:
        return {"tables": self.tables, "columns": self.columns,
                "items": [i.to_dict() for i in self.items]}


# An SSMS script is full of statements that say nothing about the data: database settings, SET
# lines, users, indexes, and the bodies of stored procedures (which split into odd fragments).
# They are summarised in a few quiet notes so a real problem is not buried under dozens of lines.
_OBJECT = re.compile(r"Object:\s+(\w+)")
_SETTINGS_START = re.compile(r"^(ALTER\s+DATABASE|SET\s|USE\s|GRANT\s|DENY\s|REVOKE\s)", re.I)
_CODE_START = re.compile(r"^(END|IF|WITH|UPDATE|SELECT|INSERT|DELETE|DECLARE|BEGIN|RETURN|EXEC|"
                         r"EXECUTE|WHILE|PRINT|RAISERROR|THROW)\b", re.I)
_CODE_OBJECTS = {"storedprocedure", "trigger", "view", "function", "userdefinedfunction"}


_ACCESS = re.compile(r"\b(sp_addrolemember|sp_addlogin|sp_grantdbaccess|CREATE\s+(USER|LOGIN|ROLE)|"
                     r"ALTER\s+(ROLE|USER|LOGIN))\b", re.I)


def _skipped_category(message: str) -> str | None:
    """settings / code / access / indexes for a skipped statement that cannot affect the data."""
    unparsed = message.startswith("could not parse statement, skipped")
    if not (unparsed or message.startswith("unsupported statement skipped")):
        return None
    text = message.split(":", 1)[-1].strip()
    found = _OBJECT.search(text)
    kind = found.group(1).lower() if found else ""
    if unparsed:
        # A statement the parser choked on is only set aside quietly when it is clearly not a table.
        if kind == "database" or re.search(r"\bCREATE\s+DATABASE\b", text, re.I):
            return "settings"
        return "access" if _ACCESS.search(text) else None
    if _SETTINGS_START.match(text):
        return "settings"          # includes "SET ANSI_NULLS ON /* Object: Table ... */"
    if _ACCESS.search(text):
        return "access"
    if kind in _CODE_OBJECTS or _CODE_START.match(text):
        return "code"
    if kind in {"user", "role", "login"}:
        return "access"
    if kind in {"index", "statistics"}:
        return "indexes"
    return None


def _grouped_note(category: str, warnings: list[SchemaWarning]) -> ReportItem:
    n = len(warnings)
    if category == "settings":
        return ReportItem(
            "note", "database settings ignored",
            f"{n} database-level or session setting statement(s) were ignored "
            "(ALTER DATABASE ... SET, SET ANSI_NULLS, and similar).",
            advice="These describe how the original database was configured, not its tables, "
                   "so no table or column is lost.")
    if category == "code":
        procedures = sum("StoredProcedure" in w.message for w in warnings)
        detail = f" ({procedures} stored procedure(s))" if procedures else ""
        return ReportItem(
            "note", "not created",
            f"{n} piece(s) of stored procedure, function, view or trigger code were not read "
            f"or created{detail}.",
            advice="Views, triggers, procedures, and functions are not read or created. A "
                   "trigger in the real database will not exist in the generated one.")
    if category == "access":
        return ReportItem(
            "note", "users and permissions not created",
            f"{n} database user or role statement(s) were ignored.",
            advice="Generated databases have no users or permissions of their own.")
    return ReportItem(
        "note", "indexes not created",
        f"{n} index statement(s) were ignored.",
        advice="Indexes change speed, not the data. Unique indexes that limit which values are "
               "allowed are read separately and listed on their own.")


def _from_warning(warning: SchemaWarning) -> ReportItem:
    msg, table = warning.message, warning.table
    if "LEFT OUT" in msg:
        return ReportItem(
            "problem", "table not read", msg, table,
            "Tables that point at it will have no parent rows. Simplify its definition (drop "
            "clauses this tool does not understand) or describe it in a separate DDL file.")
    if "references unknown table" in msg:
        return ReportItem("problem", "missing table", msg, table,
                          "Add the referenced table to the DDL, or the key cannot be filled.")
    if "IDENTITY" in msg:
        return ReportItem("note", "identity column", msg, table,
                          "Key values are supplied explicitly and loaded with IDENTITY_INSERT; "
                          "the database's counter continues after the highest value.")
    if "computed column" in msg or "rowversion" in msg:
        return ReportItem("note", "column left out", msg, table,
                          "The database fills this column itself, so nothing is generated for "
                          "it and rules cannot read it.")
    if "unsupported statement skipped" in msg:
        what = msg.split(":", 1)[-1].strip().split()[:2]
        programmable = any(w.upper() in {"VIEW", "TRIGGER", "PROCEDURE", "PROC", "FUNCTION"}
                           for w in what)
        if programmable:
            return ReportItem(
                "note", "not created", msg, table,
                "Views, triggers, procedures, and functions are not read or created. A trigger "
                "in the real database will not exist in the generated one.")
        return ReportItem("attention", "statement skipped", msg, table,
                          "This statement was not understood and is ignored.")
    if "is not a SQL Server type; treated as" in msg:
        return ReportItem(
            "note", "type treated as another", msg, table,
            "Generated values fit the SQL Server type named here. If you load into SQL Server, the "
            "DDL itself must use a type SQL Server accepts, or the tables cannot be created.")
    if "filtered" in msg and "unique index" in msg:
        return ReportItem("attention", "partial uniqueness", msg, table,
                          "Uniqueness is only enforced for some rows, so generated duplicates "
                          "in those rows could make the load fail.")
    return ReportItem("attention", "needs a look", msg, table)


_CREATE_CODE = re.compile(r"^CREATE\s+(OR\s+ALTER\s+)?(PROCEDURE|PROC|FUNCTION|VIEW|TRIGGER)", re.I)


def condense_warnings(warnings: list[str]) -> list[str]:
    """The same quiet grouping as the schema report, for plain warning strings (the preview page).

    A script from SSMS yields dozens of lines about settings, users, indexes, procedure code and
    IDENTITY columns; they become one sentence each, and every other warning is kept as written.
    """
    kept: list[str] = []
    grouped: dict[str, list[SchemaWarning]] = {}
    identity = 0
    for text in warnings:
        category = _skipped_category(text)
        if category is None and _CREATE_CODE.search(text.split(":", 1)[-1].strip()[:80]):
            category = "code"
        if category is not None:
            grouped.setdefault(category, []).append(SchemaWarning(text))
        elif "is IDENTITY; explicit key values" in text:
            identity += 1
        else:
            kept.append(text)
    notes = [_grouped_note(category, items).message for category, items in grouped.items()]
    if identity:
        notes.append(f"{identity} identity column(s): key values are supplied explicitly "
                     "(loading uses IDENTITY_INSERT).")
    return kept + notes


def build_report(schema: Schema, *, ddl_text: str | None = None, azure: bool = False
                 ) -> SchemaReport:
    columns = sum(len(t.columns) for t in schema.tables.values())
    report = SchemaReport(len(schema.tables), columns)
    add = report.items.append

    add(ReportItem("note", "read", f"Read {len(schema.tables)} table(s) and {columns} column(s)."))
    grouped: dict[str, list[SchemaWarning]] = {}
    for warning in schema.warnings:
        category = _skipped_category(warning.message)
        if category is None:
            add(_from_warning(warning))
        else:
            grouped.setdefault(category, []).append(warning)
    for category, items in grouped.items():
        add(_grouped_note(category, items))

    _check_cycles(schema, add)
    _check_names(schema, add)
    _check_generators(schema, add)
    _check_constraints(schema, add)
    for message in emit_sqlite(schema).warnings:
        add(ReportItem("note", "SQLite", message,
                       advice="Only matters if you load into SQLite."))
    if azure and ddl_text is not None:
        for issue in check_azure_sql_database(ddl_text):
            add(ReportItem("problem" if issue.severity == "error" else "attention",
                           "Azure SQL Database", str(issue)))
    report.items.sort(key=lambda i: LEVELS.index(i.level))
    return report


def _check_cycles(schema: Schema, add) -> None:
    try:
        plan_order(schema)
    except CycleError as exc:
        if exc.fk_names:
            add(ReportItem(
                "attention", "cycle between tables", str(exc),
                advice="Add one of the named keys (its columns must allow NULL) to "
                       "schema.break_fks in the config."))
        else:
            add(ReportItem(
                "problem", "cycle between tables", str(exc),
                advice="Give the foreign keys in the cycle a name in the DDL "
                       "(CONSTRAINT fk_x FOREIGN KEY ...) so one can be broken."))
    except PlanError as exc:
        add(ReportItem("problem", "key cannot be filled in", str(exc)))


def _check_names(schema: Schema, add) -> None:
    for table in schema.tables.values():
        unnamed = [fk for fk in table.foreign_keys if not fk.name]
        if unnamed:
            add(ReportItem(
                "note", "unnamed foreign keys",
                f"{len(unnamed)} foreign key(s) have no name.", table.full_name,
                "Name them in the DDL if you want to use them in rules (`via`), `match`, or "
                "`break_fks`."))


def needs_generator(column) -> bool:
    """True when the tool cannot choose a sensible way to fill this column by itself."""
    if column.data_type in _NEEDS_REAL_GENERATOR:
        return True
    try:
        default_generator(column)
    except GeneratorError:
        return True
    return False


def _check_generators(schema: Schema, add) -> None:
    for table in schema.tables.values():
        fk_columns = {c.lower() for fk in table.foreign_keys for c in fk.columns}
        needs: list[str] = []
        placeholder: list[str] = []
        for column in table.columns:
            if column.name.lower() in fk_columns or column.identity:
                continue
            if needs_generator(column):
                needs.append(f"{column.name} ({column.data_type})")
                continue
            name, _ = default_generator(column)
            if name == "pattern" and type_category(column.data_type) == "text" \
                    and not _has_check_list(table, column.name):
                placeholder.append(column.name)
        if needs:
            blocking = [n for n in needs
                        if not table.column(n.split(" ")[0]).nullable]
            level = "problem" if blocking else "attention"
            add(ReportItem(
                level, "needs a generator",
                "no sensible default for: " + ", ".join(needs) + ".", table.full_name,
                "Assign a generator to each. NOT NULL columns cannot be left empty; nullable "
                "ones are left NULL until you do." if not blocking else
                "NOT NULL columns of these types need a generator before data can be made; "
                "nullable ones are left NULL." + (
                    " For a file column (VARBINARY), use the sample_file generator in "
                    "Settings > Columns." if any("BINARY" in n or "IMAGE" in n for n in needs)
                    else "")))
        if placeholder:
            add(ReportItem(
                "note", "placeholder text",
                f"{len(placeholder)} text column(s) will get placeholder values like "
                f"'{placeholder[0]}-1': " + ", ".join(placeholder[:8])
                + ("..." if len(placeholder) > 8 else "") + ".", table.full_name,
                "Assign generators (names, emails, narratives) for realistic text."))


def _has_check_list(table, column_name: str) -> bool:
    return bool(column_allowed_values(table.checks, column_name))


def _check_constraints(schema: Schema, add) -> None:
    for table in schema.tables.values():
        for check in table.checks:
            try:
                compile_predicate(check.expression, table.column_names)
            except PredicateError as exc:
                add(ReportItem(
                    "attention", "check not enforced while generating",
                    f"CHECK {check.name or check.expression!r}: {exc}", table.full_name,
                    "The database will still enforce it, so a violating row would fail the "
                    "load. Add a rule that expresses the same condition."))
