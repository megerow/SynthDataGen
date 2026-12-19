"""Row-level rules: config rules plus the DDL's own CHECK constraints.

A row satisfies a rule unless the predicate is false (NULL/unknown passes, as in SQL CHECK).
Config rules that cannot be compiled are errors; a DDL CHECK the evaluator cannot handle is
reported as a warning, because the database will still enforce it at load time.

A config rule may declare ``via: {alias: foreign_key_name}`` and then refer to the parent row's
columns as ``alias.column`` (for example ``opened_on >= client.opened_on``). Evaluating such a
rule needs a ``ParentLookup``; if the foreign key is NULL the parent columns are NULL, so the rule
is unknown and passes.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from sqlglot import exp

from synthgen.config import Config
from synthgen.parents import ParentLookup
from synthgen.predicates import Predicate, PredicateError, compile_predicate
from synthgen.schema.model import ForeignKey, Table


@dataclass(frozen=True)
class CompiledRule:
    name: str
    source: str  # "config", "ddl", or "match" (a foreign_key generator's match condition)
    expression: str
    predicate: Predicate
    aliases: Mapping[str, ForeignKey] = field(default_factory=dict)
    alias_columns: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    reads: frozenset[tuple[str, str]] = frozenset()  # (table, lower-case column) it reads


def resolve_aliases(config: Config, table: Table, via: Mapping[str, str]
                    ) -> tuple[dict[str, ForeignKey], dict[str, tuple[str, ...]]]:
    """Map each alias to its foreign key and to the parent table's column names."""
    aliases: dict[str, ForeignKey] = {}
    columns: dict[str, tuple[str, ...]] = {}
    by_name = {fk.name: fk for fk in table.foreign_keys if fk.name}
    for alias, fk_name in via.items():
        fk = by_name.get(fk_name)
        if fk is None:
            raise PredicateError(f"{table.full_name} has no named foreign key {fk_name!r}")
        parent = config.schema.tables.get(fk.ref_table)
        if parent is None:
            raise PredicateError(f"foreign key {fk_name!r} points at an unknown table")
        aliases[alias] = fk
        columns[alias] = tuple(parent.column_names)
    return aliases, columns


def expression_reads(table_name: str, expression: str,
                     aliases: Mapping[str, ForeignKey]) -> frozenset[tuple[str, str]]:
    """The (table, column) pairs an expression reads, following parent aliases."""
    reads: set[tuple[str, str]] = set()
    for column in sqlglot.parse_one(expression, read="tsql").find_all(exp.Column):
        fk = aliases.get(column.table) if column.table else None
        reads.add((fk.ref_table if fk else table_name, column.name.lower()))
    return frozenset(reads)


def parent_context(rule_aliases: Mapping[str, ForeignKey],
                   alias_columns: Mapping[str, tuple[str, ...]], table_name: str,
                   row: Mapping[str, Any], parents: ParentLookup) -> dict[str, Any]:
    """The row plus ``alias.column`` entries filled from each parent row."""
    context = dict(row)
    for alias, fk in rule_aliases.items():
        parent = parents.find(table_name, fk, row)
        for column in alias_columns[alias]:
            context[f"{alias}.{column}"] = parent[column] if parent else None
    return context


class RuleSet:
    def __init__(self) -> None:
        self._by_table: dict[str, list[CompiledRule]] = {}
        self.warnings: list[str] = []
        # (table, lower-case column) pairs that other tables' cross-table logic reads, so
        # edge-case injection must leave them alone
        self.protected: set[tuple[str, str]] = set()

    @classmethod
    def from_config(cls, config: Config) -> RuleSet:
        rules = cls()
        for table in config.schema.tables.values():
            columns = table.column_names
            for i, check in enumerate(table.checks, start=1):
                label = check.name or f"check_{i}"
                try:
                    predicate = compile_predicate(check.expression, columns)
                except PredicateError as exc:
                    rules.warnings.append(
                        f"[{table.full_name}] DDL check {label!r} is not enforced during "
                        f"generation ({exc}); the database will still enforce it on load"
                    )
                    continue
                rules._add(table.full_name,
                           CompiledRule(f"{table.full_name}.{label}", "ddl",
                                        check.expression, predicate,
                                        reads=expression_reads(table.full_name,
                                                               check.expression, {})))
        for rule in config.rules:
            table = config.schema.tables[rule["table"]]
            aliases, alias_columns = resolve_aliases(config, table, rule.get("via", {}))
            predicate = compile_predicate(rule["expression"], table.column_names, alias_columns)
            rules.protect_reads(rule["expression"], aliases)
            rules._add(table.full_name,
                       CompiledRule(rule["name"], "config", rule["expression"], predicate,
                                    aliases, alias_columns,
                                    expression_reads(table.full_name, rule["expression"],
                                                     aliases)))
        rules._add_match_rules(config)
        rules._add_generator_protections(config)
        return rules

    def _add_generator_protections(self, config: Config) -> None:
        """Columns that other values are computed from must not be edge-case targets."""
        for table_name, columns in config.tables.items():
            table = config.schema.tables[table_name]
            by_name = {fk.name: fk for fk in table.foreign_keys if fk.name}
            for column_name, gen in columns.items():
                if gen["generator"] == "aggregate":
                    self._protect_aggregate(config, table_name, column_name, gen)
                    continue
                if gen["generator"] != "date_offset":
                    continue
                self.protect(table_name, column_name)  # the offset itself must hold
                source = gen["from"]
                if "." in source:
                    alias, column = source.split(".", 1)
                    fk = by_name.get(gen.get("via", {}).get(alias, ""))
                    if fk is not None:
                        self.protect(fk.ref_table, column)
                else:
                    self.protect(table_name, source)

    def _add_match_rules(self, config: Config) -> None:
        """A foreign_key generator's `match` is a rule too: `candidate` is its own parent."""
        for table_name, columns in config.tables.items():
            table = config.schema.tables[table_name]
            for column_name, gen in columns.items():
                if gen["generator"] != "foreign_key" or not gen.get("match"):
                    continue
                column = table.column(column_name)
                own_fk = next((fk for fk in table.foreign_keys
                               if column.name.lower() in {c.lower() for c in fk.columns}),
                              None)
                if own_fk is None or own_fk.ref_table not in config.schema.tables:
                    continue  # the engine reports a column that is not a foreign key
                aliases, alias_columns = resolve_aliases(config, table, gen.get("via", {}))
                aliases["candidate"] = own_fk
                alias_columns["candidate"] = tuple(
                    config.schema.tables[own_fk.ref_table].column_names)
                predicate = compile_predicate(gen["match"], table.column_names, alias_columns)
                self._add(table.full_name, CompiledRule(
                    f"{table.full_name}.{column.name}.match", "match", gen["match"],
                    predicate, aliases, alias_columns,
                    expression_reads(table.full_name, gen["match"], aliases)))
                self.protect_reads(gen["match"], aliases)

    def _protect_aggregate(self, config: Config, table_name: str, column_name: str,
                           gen: Mapping[str, Any]) -> None:
        """The derived column and the child columns it is computed from must stay as generated."""
        self.protect(table_name, column_name)
        if gen.get("expression"):
            for column in sqlglot.parse_one(gen["expression"], read="tsql").find_all(exp.Column):
                self.protect(gen["table"], column.name)

    def protect(self, table: str, column: str) -> None:
        self.protected.add((table, column.lower()))

    def protect_reads(self, expression: str, aliases: Mapping[str, ForeignKey]) -> None:
        """Protect every parent column a cross-table expression reads."""
        for column in sqlglot.parse_one(expression, read="tsql").find_all(exp.Column):
            fk = aliases.get(column.table) if column.table else None
            if fk is not None:
                self.protect(fk.ref_table, column.name)

    def _add(self, table: str, rule: CompiledRule) -> None:
        self._by_table.setdefault(table, []).append(rule)

    def add_rule(self, table: str, rule: CompiledRule) -> None:
        self._add(table, rule)

    def for_table(self, table: str) -> list[CompiledRule]:
        return self._by_table.get(table, [])

    def failures_for(self, rule: CompiledRule, table: str, row: Mapping[str, Any],
                     parents: ParentLookup | None,
                     skip: frozenset[tuple[str, str]] | set[tuple[str, str]] = frozenset()
                     ) -> bool:
        """True if ``row`` violates this one rule (False if it passes or cannot be checked).

        Rules that read a column in ``skip`` (derived values not computed yet) are not checked."""
        if rule.reads & skip:
            return False
        if rule.aliases:
            if parents is None:
                return False
            context = parent_context(rule.aliases, rule.alias_columns, table, row, parents)
        else:
            context = row
        return rule.predicate(context) is False

    def failures(self, table: str, row: Mapping[str, Any],
                 parents: ParentLookup | None = None,
                 skip: frozenset[tuple[str, str]] | set[tuple[str, str]] = frozenset()
                 ) -> list[str]:
        """Names of the rules this row violates (empty if it satisfies all of them).

        Rules that need parent rows are skipped when no ``ParentLookup`` is given, and rules
        that read a column in ``skip`` (a derived value not computed yet) are not checked."""
        return [rule.name for rule in self.for_table(table)
                if (not rule.aliases or parents is not None)
                and self.failures_for(rule, table, row, parents, skip)]

    def reads_any(self, table: str, columns: set[tuple[str, str]]) -> bool:
        return any(rule.reads & columns for rule in self.for_table(table))
