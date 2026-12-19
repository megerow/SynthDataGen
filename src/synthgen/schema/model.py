"""Dialect-neutral schema model: tables, columns, keys, and constraints."""

from __future__ import annotations

from dataclasses import dataclass, field

MAX_LENGTH = -1  # sentinel for (N)VARCHAR(MAX) and similar


@dataclass(frozen=True)
class Column:
    name: str
    data_type: str  # upper-case base type, e.g. "NVARCHAR", "DECIMAL", "INT"
    nullable: bool = True
    length: int | None = None
    precision: int | None = None
    scale: int | None = None
    default: str | None = None  # T-SQL text of the default expression, if any
    identity: bool = False  # IDENTITY column: loading needs SET IDENTITY_INSERT ON


@dataclass(frozen=True)
class ForeignKey:
    name: str | None
    columns: tuple[str, ...]
    ref_table: str
    ref_columns: tuple[str, ...]
    # Declared in the project config because the DDL has no such constraint. It steers generation
    # only: it is never written to a CREATE TABLE and never assumed to exist in a database.
    declared: bool = False

    @property
    def is_composite(self) -> bool:
        return len(self.columns) > 1


@dataclass(frozen=True)
class UniqueConstraint:
    name: str | None
    columns: tuple[str, ...]
    # A filtered unique index "WHERE col IS NOT NULL": rows with an empty key column are outside
    # the index, so only the rows that have a value must be different.
    ignore_nulls: bool = False


@dataclass(frozen=True)
class CheckConstraint:
    name: str | None
    expression: str  # T-SQL text of the predicate


@dataclass
class Table:
    name: str
    schema: str | None = None  # None means the default schema (dbo)
    columns: list[Column] = field(default_factory=list)
    primary_key: tuple[str, ...] = ()
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    uniques: list[UniqueConstraint] = field(default_factory=list)
    checks: list[CheckConstraint] = field(default_factory=list)

    @property
    def full_name(self) -> str:
        return f"{self.schema}.{self.name}" if self.schema else self.name

    def column(self, name: str) -> Column:
        for col in self.columns:
            if col.name.lower() == name.lower():
                return col
        raise KeyError(f"{self.full_name} has no column {name!r}")

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    @property
    def has_identity(self) -> bool:
        return any(c.identity for c in self.columns)


@dataclass(frozen=True)
class SchemaWarning:
    message: str
    table: str | None = None

    def __str__(self) -> str:
        return f"[{self.table}] {self.message}" if self.table else self.message


@dataclass
class Schema:
    tables: dict[str, Table] = field(default_factory=dict)
    warnings: list[SchemaWarning] = field(default_factory=list)

    def table(self, name: str) -> Table:
        return self.tables[name]

    def warn(self, message: str, table: str | None = None) -> None:
        self.warnings.append(SchemaWarning(message, table))
