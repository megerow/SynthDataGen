"""Rule validator: re-checks every config rule (including cross-table ones) on the finished data."""

from __future__ import annotations

from synthgen.engine import Dataset
from synthgen.parents import ParentLookup
from synthgen.rules import RuleSet
from synthgen.validators.base import Collector, Finding

NAME = "rules"


def validate_rules(dataset: Dataset) -> list[Finding]:
    config = dataset.config
    found = Collector(NAME)
    parents = ParentLookup(config.schema, dataset.tables)
    rules = RuleSet.from_config(config)
    for table_name, data in dataset.tables.items():
        config_rules = [r for r in rules.for_table(table_name) if r.source in {"config", "match"}]
        if not config_rules:
            continue
        for i, row in enumerate(data.rows, start=1):
            for rule in config_rules:
                failed = rules.failures_for(rule, table_name, row, parents)
                if failed:
                    label = "rule" if rule.source == "config" else "match condition"
                    found.add("error", f"violates {label} {rule.name!r}", table_name, None, i)
    return found.findings()
