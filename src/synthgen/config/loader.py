"""Load and validate a YAML config. Problems are reported as ``file:line: message`` issues."""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
import sqlglot
import yaml
from sqlglot import exp
from sqlglot.errors import SqlglotError

from synthgen.config.fixedrows import FixedValueError, coerce_value
from synthgen.config.generators import GENERATORS, type_category
from synthgen.config.schema_build import build_config_schema
from synthgen.fsutil import read_script
from synthgen.planner import PlanError, plan_order
from synthgen.predicates import PredicateError, compile_predicate, compile_value
from synthgen.safety import is_reserved_domain
from synthgen.schema import Schema, parse_ddl_file
from synthgen.schema.additions import (
    Added,
    additions_tsql,
    apply_additions,
    combined_ddl,
    restrict,
)
from synthgen.schema.declared import apply_declared_fks


@dataclass(frozen=True)
class Issue:
    path: Path
    line: int | None
    message: str
    severity: str = "error"  # "error" or "warning"

    def __str__(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else str(self.path)
        return f"{where}: {self.severity}: {self.message}"


class ConfigError(Exception):
    def __init__(self, issues: list[Issue]):
        self.issues = issues
        super().__init__("\n".join(str(i) for i in issues))


@dataclass
class Config:
    path: Path
    seed: int
    ddl_path: Path
    break_fks: list[str]
    default_volume: int | None
    volumes: dict[str, int]
    tables: dict[str, dict[str, dict[str, Any]]]  # table -> column -> generator params
    rules: list[dict[str, Any]]
    distributions: dict[str, dict[str, Any]]
    edge_cases: dict[str, Any]
    safety: dict[str, Any]
    skip_tables: list[str] = field(default_factory=list)   # tables a load leaves out
    fixed_rows: dict[str, int] = field(default_factory=dict)  # tables with `rows`: row count
    presets: dict[str, dict[str, Any]] = field(default_factory=dict)
    pack_grammars: dict[str, Any] = field(default_factory=dict)  # text templates from packs
    pack_patterns: dict[str, str] = field(default_factory=dict)  # identifier formats
    pack_info: list[dict[str, Any]] = field(default_factory=list)  # for the audit manifest
    lists: dict[str, Any] = field(default_factory=dict)  # values_file path -> parsed project list
    # table -> {"description", "label", "columns": {column -> {"description", "label"}}}; docs only
    table_docs: dict[str, dict[str, Any]] = field(default_factory=dict)
    excluded_tables: list[str] = field(default_factory=list)       # tables left out of the project
    excluded_columns: list[str] = field(default_factory=list)      # "Table.Column" left out
    ignored_settings: int = 0       # settings kept in the file but unused because of exclusions
    added: Added = field(default_factory=Added)   # tables and columns the settings add to the DDL
    ddl_extra: str = ""                            # T-SQL for them, after the DDL file's text
    schema: Schema = field(repr=False, default_factory=Schema)

    def ddl_text(self) -> str:
        """The DDL file's text followed by the script for what the settings added to it."""
        return combined_ddl(read_script(self.ddl_path), self.ddl_extra)

    def volume_for(self, table: str) -> int:
        if table in self.volumes:
            return self.volumes[table]
        if self.default_volume is None:
            raise KeyError(f"no volume for table {table!r}")
        return self.default_volume


# --- public API -----------------------------------------------------------


def load_config(path: str | Path) -> Config:
    """Load a config, raising ConfigError if there are any errors (warnings are ignored)."""
    config, issues = check_config(path)
    errors = [i for i in issues if i.severity == "error"]
    if errors or config is None:
        raise ConfigError(errors or issues)
    return config


def check_config(path: str | Path) -> tuple[Config | None, list[Issue]]:
    """Validate a config file. Returns (config or None, all issues)."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as err:
        return None, [Issue(path, None, f"cannot read file: {err.strerror or err}")]

    try:
        root = yaml.compose(text)
        data = yaml.safe_load(text)
    except yaml.YAMLError as err:
        mark = getattr(err, "problem_mark", None)
        line = mark.line + 1 if mark else None
        problem = getattr(err, "problem", None) or str(err)
        return None, [Issue(path, line, f"invalid YAML: {problem}")]
    if not isinstance(data, dict):
        return None, [Issue(path, 1, "config must be a YAML mapping")]

    locate = _Locator(root).line
    issues = _schema_issues(path, data, locate)
    if any(i.severity == "error" for i in issues):
        return None, issues  # semantic checks assume a structurally valid config

    config, semantic = _semantic_issues(path, data, locate)
    return config, issues + semantic


# --- structural validation ------------------------------------------------


class _Locator:
    """Map a path of keys/indices in the parsed YAML to a 1-based line number.

    For a mapping entry the line of the key is reported; if the path runs out part-way, the
    deepest node that does exist is used.
    """

    def __init__(self, root: yaml.Node | None):
        self.root = root

    def line(self, *path: Any) -> int | None:
        node = self.root
        located = node
        for step in path:
            found = self._child(node, step)
            if found is None:
                break
            key_node, node = found
            located = key_node or node
        return located.start_mark.line + 1 if located is not None else None

    @staticmethod
    def _child(node: yaml.Node | None, step: Any):
        if isinstance(node, yaml.MappingNode):
            for key_node, value_node in node.value:
                if key_node.value == step:
                    return key_node, value_node
        elif isinstance(node, yaml.SequenceNode) and isinstance(step, int):
            if 0 <= step < len(node.value):
                return None, node.value[step]
        return None


_VALIDATOR = jsonschema.Draft202012Validator(
    build_config_schema(), format_checker=jsonschema.FormatChecker()
)
def _schema_issues(path: Path, data: dict, locate) -> list[Issue]:
    issues: list[Issue] = []
    for err in sorted(_VALIDATOR.iter_errors(data), key=lambda e: list(map(str, e.absolute_path))):
        steps = list(err.absolute_path)
        if err.validator == "additionalProperties" and isinstance(err.instance, dict):
            allowed = set(err.schema.get("properties", {}))
            where = ".".join(str(s) for s in steps)
            for name in sorted(k for k in err.instance if k not in allowed):
                message = f"unknown setting {name!r}" + (f" under {where!r}" if where else "")
                issues.append(Issue(path, locate(*steps, name), message))
            continue
        message = err.message
        if err.validator == "required":
            message = message.replace("is a required property", "is required")
        if len(message) > 200:
            message = message[:197] + "..."
        issues.append(Issue(path, locate(*steps), message))
    return issues


# --- semantic validation --------------------------------------------------


def _semantic_issues(path: Path, data: dict, locate) -> tuple[Config | None, list[Issue]]:
    issues: list[Issue] = []

    def err(message: str, *where: Any) -> None:
        issues.append(Issue(path, locate(*where), message))

    def warn(message: str, *where: Any) -> None:
        issues.append(Issue(path, locate(*where), message, "warning"))

    ddl_path = (path.parent / data["schema"]["ddl"]).resolve()
    if not ddl_path.is_file():
        err(f"DDL file not found: {ddl_path}", "schema", "ddl")
        return None, issues
    schema = parse_ddl_file(ddl_path)
    for w in schema.warnings:
        warn(f"schema: {w}", "schema", "ddl")

    added, add_problems = apply_additions(schema, data["schema"].get("added"))
    for problem in add_problems:
        err(problem.message, *problem.path)
    existing_schemas = {t.schema for k, t in schema.tables.items()
                        if t.schema and k not in added.tables}

    declared = list(data["schema"].get("declared_fks", []))
    for problem in apply_declared_fks(schema, declared):
        (err if problem.severity == "error" else warn)(
            problem.message, "schema", "declared_fks", problem.index)

    # Leave out the excluded tables and columns, so every later check sees only the project's own
    # schema. They are judged against the full schema (with declared links) first.
    from synthgen import exclusion  # lazy: avoids an import cycle through the engine
    left_out = exclusion.resolve(schema, data)
    for problem in left_out.problems:
        err(problem.message, *problem.path)
    ignored = 0
    if left_out.any:
        data, ignored = exclusion.prune(data, schema, left_out)
        schema = exclusion.apply(schema, left_out)
        added = restrict(added, schema)

    break_fks = list(data["schema"].get("break_fks", []))
    try:
        plan_order(schema, break_fks)
    except PlanError as exc:
        err(str(exc), "schema", "break_fks" if break_fks else "ddl")

    volumes = dict(data.get("volumes", {}))
    default_volume = data.get("default_volume")
    fixed_rows = {t: len(o["rows"]) for t, o in (data.get("tables") or {}).items()
                  if t in schema.tables and o.get("rows")}
    for name in volumes:
        if name not in schema.tables:
            err(f"volume given for unknown table {name!r}", "volumes", name)
        elif name in fixed_rows and volumes[name] != fixed_rows[name]:
            err(f"volume {volumes[name]} for {name!r} conflicts with its {fixed_rows[name]} fixed "
                f"rows (remove the volume, or make them equal)", "volumes", name)
    volumes.update(fixed_rows)
    if default_volume is None:
        missing = [t for t in schema.tables if t not in volumes]
        if missing:
            err("no volume for table(s): " + ", ".join(missing)
                + " (list them under `volumes` or set `default_volume`)", "volumes")

    pack_grammars, pack_patterns, pack_info = _load_packs(path, data, err)

    distributions = data.get("distributions", {})
    for dname, dist in distributions.items():
        if dist["type"] == "lognormal" and dist["p90"] <= dist["median"]:
            err("p90 must be greater than median", "distributions", dname)
        if dist["type"] == "uniform" and dist["min"] > dist["max"]:
            err("min must not exceed max", "distributions", dname)

    tables = data.get("tables", {})
    project_lists = _ListSource(path, data, err)
    expanded_tables: dict[str, dict[str, dict[str, Any]]] = {}
    table_docs: dict[str, dict[str, Any]] = {}
    pinned_tables: dict[str, str] = {}
    for tname, overlay in tables.items():
        pin = overlay.get("id") if isinstance(overlay, dict) else None
        if pin in pinned_tables:
            err(f"tables {pinned_tables[pin]!r} and {tname!r} pin the same id {pin!r}",
                "tables", tname, "id")
        elif pin:
            pinned_tables[pin] = tname
        table = schema.tables.get(tname)
        if table is None:
            err(f"unknown table {tname!r}", "tables", tname)
            continue
        fixed_columns = _check_fixed_rows(overlay, table, schema, tname, err)
        overlay = {**overlay, "columns": {**overlay.get("columns", {}), **fixed_columns}}
        expanded_tables[tname] = dict(overlay["columns"])
        docs = _table_docs(overlay, table, tname, err)
        if docs:
            table_docs[tname] = docs
        for cname, gen in overlay.get("columns", {}).items():
            where = ("tables", tname, "columns", cname)
            try:
                column = table.column(cname)
            except KeyError:
                err(f"table {tname!r} has no column {cname!r} (computed columns can't be set)",
                    *where)
                continue
            _check_generator(gen, column, distributions, where, err, path.parent,
                             set(pack_grammars), set(pack_patterns))
            _check_via_and_match(gen, column, table, schema, where, err)
            _check_date_offset(gen, column, table, schema, where, err)
            _check_aggregate(gen, column, table, schema, where, err)
            _check_sample_file(gen, column, table, overlay.get("columns", {}), where, err,
                               path.parent)
            _check_gender_link(gen, column, table, overlay.get("columns", {}), where, err)
            project_lists.check_choice(gen, column, where)
            _check_email_link(gen, column, table, overlay.get("columns", {}), where, err)

    rule_names: set[str] = set()
    for i, rule in enumerate(data.get("rules", [])):
        where = ("rules", i)
        if rule["name"] in rule_names:
            err(f"duplicate rule name {rule['name']!r}", *where, "name")
        rule_names.add(rule["name"])
        table = schema.tables.get(rule["table"])
        if table is None:
            err(f"rule {rule['name']!r} refers to unknown table {rule['table']!r}",
                *where, "table")
            continue
        _check_rule_expression(rule, table, schema, where, err)

    for pname, preset in data.get("presets", {}).items():
        for tname in preset.get("volumes", {}):
            if tname not in schema.tables:
                err(f"preset {pname!r} gives a volume for unknown table {tname!r}",
                    "presets", pname, "volumes", tname)
            elif tname in fixed_rows and preset["volumes"][tname] != fixed_rows[tname]:
                err(f"preset {pname!r} gives {tname!r} a volume, but the table has "
                    f"{fixed_rows[tname]} fixed rows", "presets", pname, "volumes", tname)

    skip_tables = list((data.get("load") or {}).get("skip_tables", []))
    if skip_tables:
        from synthgen.tableset import TableSetError, resolve_skip  # lazy: avoids an import cycle
        try:
            resolve_skip(schema, skip_tables)
        except TableSetError as exc:
            err(str(exc), "load", "skip_tables")

    safety = data.get("safety", {})
    for j, extra in enumerate(safety.get("extra_denylist_files", [])):
        if not (path.parent / extra).is_file():
            err(f"denylist file not found: {extra}", "safety", "extra_denylist_files", j)

    if any(i.severity == "error" for i in issues):
        return None, issues

    config = Config(
        path=path, seed=data["seed"], ddl_path=ddl_path, break_fks=break_fks,
        default_volume=default_volume, volumes=dict(volumes),
        tables=expanded_tables,
        rules=list(data.get("rules", [])), distributions=dict(distributions),
        edge_cases=dict(data.get("edge_cases", {})), safety=dict(safety),
        skip_tables=skip_tables, fixed_rows=fixed_rows, presets=dict(data.get("presets", {})),
        pack_grammars=pack_grammars,
        pack_patterns=pack_patterns, pack_info=pack_info, schema=schema,
        lists=dict(project_lists.loaded), table_docs=table_docs,
        excluded_tables=sorted(left_out.tables), excluded_columns=left_out.column_names(),
        ignored_settings=ignored, added=added,
        ddl_extra=additions_tsql(schema, added, existing_schemas=existing_schemas),
    )
    return config, issues


def _table_docs(overlay: dict, table, tname: str, err) -> dict[str, Any]:
    """Collect the description and label of a table and its columns (documentation only)."""
    docs: dict[str, Any] = {k: overlay[k] for k in ("description", "label", "id")
                            if k in overlay}
    columns: dict[str, dict[str, str]] = {}
    pinned: dict[str, str] = {}
    for cname, entry in (overlay.get("column_docs") or {}).items():
        try:
            table.column(cname)
        except KeyError:
            err(f"table {tname!r} has no column {cname!r}", "tables", tname, "column_docs", cname)
            continue
        if entry:
            columns[cname] = dict(entry)
            pin = entry.get("id")
            if pin in pinned:
                err(f"columns {pinned[pin]!r} and {cname!r} pin the same id {pin!r}",
                    "tables", tname, "column_docs", cname, "id")
            elif pin:
                pinned[pin] = cname
    if columns:
        docs["columns"] = columns
    return docs


class _ListSource:
    """Reads the project lists that `choice` columns name with `values_file`, once each."""

    def __init__(self, path: Path, data: dict, err):
        self.base = path.parent
        self.path = path
        self.data = data
        self.err = err
        self.loaded: dict[str, Any] = {}
        self._failed: set[str] = set()
        self._safety: Any = None

    def _safety_settings(self):
        if self._safety is None:
            from synthgen.safety import SafetyError, load_safety

            extras = [self.base / p for p in
                      self.data.get("safety", {}).get("extra_denylist_files", [])]
            try:
                self._safety = load_safety([e for e in extras if e.is_file()])
            except SafetyError as exc:
                self.err(f"cannot check lists: {exc}", "safety")
                self._safety = False
        return self._safety or None

    def check_choice(self, gen: dict, column, where: tuple) -> None:
        if gen["generator"] != "choice":
            return
        has_values, name = "values" in gen, gen.get("values_file")
        if name is None:
            if not has_values:
                self.err("choice needs `values` or `values_file`", *where)
            return
        if has_values:
            self.err("give `values` or `values_file`, not both", *where, "values_file")
            return
        if type_category(column.data_type) != "text":
            self.err(f"`values_file` is for text columns; {column.name!r} is "
                     f"{column.data_type}", *where, "values_file")
            return
        parsed = self._load(name, where)
        if parsed is None:
            return
        if column.length and column.length > 0:
            too_long = next((v for v in parsed.values if len(v) > column.length), None)
            if too_long is not None:
                self.err(f"{name}: {too_long!r} is longer than column {column.name!r} "
                         f"({column.length} characters)", *where, "values_file")

    def _load(self, name: str, where: tuple):
        from synthgen import lists

        if name in self.loaded:
            return self.loaded[name]
        if name in self._failed:
            return None
        safety = self._safety_settings()
        if safety is None:
            self._failed.add(name)
            return None
        try:
            parsed = lists.load(self.base, name, safety)
        except lists.ListError as exc:
            self._failed.add(name)
            self.err(str(exc), *where, "values_file")
            return None
        self.loaded[name] = parsed
        return parsed


def _check_fixed_rows(overlay: dict, table, schema, tname: str, err) -> dict[str, dict]:
    """Validate a table's `rows`; return the `listed` generator setting for each column it names.

    Returns {} when there are no rows, or when a problem was reported (the caller keeps going so
    every problem in the file is listed at once).
    """
    rows = overlay.get("rows")
    if not rows:
        return {}
    columns_set = {c.lower() for c in overlay.get("columns", {})}
    fk_columns = {c.lower() for fk in table.foreign_keys if fk.ref_table in schema.tables
                  for c in fk.columns}
    names: dict[str, str] = {}          # lower-case -> the column's real name
    bad = False
    for i, row in enumerate(rows):
        for key in row:
            where = ("tables", tname, "rows", i, key)
            try:
                column = table.column(key)
            except KeyError:
                err(f"table {tname!r} has no column {key!r} (computed columns can't be set)",
                    *where)
                bad = True
                continue
            if column.name.lower() in columns_set:
                err(f"column {column.name!r} of {tname!r} is set in both `rows` and `columns`; "
                    f"use one", "tables", tname, "columns", column.name)
                bad = True
            elif column.name.lower() in fk_columns:
                err(f"column {column.name!r} is part of a foreign key, so fixed rows cannot set "
                    f"it (it is filled from the parent table)", *where)
                bad = True
            else:
                names[column.name.lower()] = column.name
    if bad:
        return {}
    generators: dict[str, dict] = {}
    for lower, cname in names.items():
        column = table.column(cname)
        values = [{k.lower(): v for k, v in row.items()}.get(lower) for row in rows]
        for i, value in enumerate(values):
            try:
                coerce_value(value, column)
            except FixedValueError as exc:
                key = next((k for k in rows[i] if k.lower() == lower), cname)
                err(f"{tname!r} row {i + 1}: {exc}", "tables", tname, "rows", i, key)
                bad = True
        generators[cname] = {"generator": "listed", "values": values}
    return {} if bad else generators


def _check_generator(gen: dict, column, distributions: dict, where: tuple, err,
                     base_dir: Path, pack_templates: set[str] = frozenset(),
                     pack_patterns: set[str] = frozenset()) -> None:
    data_type = column.data_type
    name = gen["generator"]
    spec = GENERATORS[name]
    category = type_category(data_type)
    if category is None:
        err(f"column type {data_type} is not supported by generators", *where)
    elif category not in spec.categories:
        err(f"generator {name!r} cannot fill a {data_type} column "
            f"(it produces {', '.join(sorted(spec.categories))})", *where, "generator")

    if gen.get("null_rate", 0) > 0 and not column.nullable:
        err(f"null_rate is set but column {column.name!r} is NOT NULL", *where, "null_rate")

    dist = gen.get("distribution")
    if dist is not None and dist not in distributions:
        err(f"unknown distribution {dist!r}", *where, "distribution")

    if name in {"int_range", "decimal_range"} and gen["min"] > gen["max"]:
        err("min must not exceed max", *where)
    if name == "date_range":
        try:
            start, end = (dt.date.fromisoformat(gen["start"]), dt.date.fromisoformat(gen["end"]))
        except ValueError:
            err("start and end must be valid YYYY-MM-DD dates", *where)
        else:
            if start > end:
                err("start must not be after end", *where)
    if name == "choice" and isinstance(gen.get("values"), dict):
        if sum(gen["values"].values()) <= 0:
            err("choice weights must add up to more than zero", *where, "values")
    if name == "pattern":
        if ("pattern" in gen) == ("ref" in gen):
            err("give exactly one of `pattern` (a format) or `ref` (a pack's named format)", *where)
        elif "ref" in gen:
            if gen["ref"] not in pack_patterns:
                known = ", ".join(sorted(pack_patterns)) or "no pack defines any"
                err(f"unknown pattern {gen['ref']!r} ({known})", *where, "ref")
        else:
            pattern = gen["pattern"]
            try:
                formatted = pattern.format(n=1)
            except (KeyError, IndexError, ValueError) as exc:
                err(f"pattern is not a valid format ({exc!r}); use {{n}} or {{n:06d}}",
                    *where, "pattern")
            else:
                if "{n" not in pattern or pattern.format(n=2) == formatted:
                    err("pattern has no {n} counter, so every row would get the same value",
                        *where, "pattern")
    if name == "email" and not is_reserved_domain(gen.get("domain", "example.com")):
        err("email domain must be a reserved example domain (example.com/.net/.org, or a "
            ".test/.invalid/.example name)", *where, "domain")
    if name == "text":
        mode = gen.get("mode", "template")
        if mode == "pool" and "pool" not in gen:
            err("mode 'pool' needs a `pool` name", *where)
        if mode == "pool" and "pool" in gen:
            from synthgen.pools.store import PoolError, lookup_approved  # lazy: import cycle

            try:
                lookup_approved(base_dir / "pools", gen["pool"])
            except PoolError as exc:
                err(str(exc), *where, "pool")
        if mode == "template" and "pool" in gen:
            err("`pool` is only used with mode 'pool'", *where, "pool")
        from synthgen.text.templates import TEMPLATE_NAMES  # lazy: avoids an import cycle

        templates = set(TEMPLATE_NAMES) | set(pack_templates)
        if mode == "template" and gen.get("template", "generic") not in templates:
            err(f"unknown text template {gen['template']!r}; available: "
                f"{', '.join(sorted(templates))}", *where, "template")


def _load_packs(path: Path, data: dict, err):
    """Load the packs a config lists. Returns (templates, patterns, info for the manifest)."""
    from synthgen.packs import PackError, describe, load_packs
    from synthgen.safety import SafetyError, load_safety

    names = data.get("packs", [])
    if not names:
        return {}, {}, []
    extras = [path.parent / p for p in data.get("safety", {}).get("extra_denylist_files", [])]
    try:
        safety = load_safety([e for e in extras if e.is_file()])
    except SafetyError as exc:
        err(f"cannot check packs: {exc}", "packs")
        return {}, {}, []
    files: list[Path] = []
    for i, name in enumerate(names):
        pack_path = path.parent / name
        if not pack_path.is_file():
            err(f"pack file not found: {name}", "packs", i)
        else:
            files.append(pack_path)
    try:
        grammars, patterns, packs = load_packs(files, safety)
    except PackError as exc:
        err(str(exc), "packs")
        return {}, {}, []
    info = describe(packs)
    for entry, pack_file in zip(info, files, strict=True):
        entry["sha256"] = hashlib.sha256(pack_file.read_bytes()).hexdigest()
    return grammars, patterns, info


def _check_aggregate(gen: dict, column, table, schema, where: tuple, err) -> None:
    if gen["generator"] != "aggregate":
        return
    child = schema.tables.get(gen["table"])
    if child is None:
        err(f"unknown table {gen['table']!r}", *where, "table")
        return
    fk = next((f for f in child.foreign_keys if f.name == gen["fk"]), None)
    if fk is None:
        err(f"{child.full_name} has no named foreign key {gen['fk']!r}", *where, "fk")
        return
    if fk.ref_table != table.full_name:
        err(f"foreign key {gen['fk']!r} points at {fk.ref_table}, not at {table.full_name}",
            *where, "fk")
        return
    if gen.get("null_rate"):
        err("null_rate cannot be combined with aggregate (the value is computed)",
            *where, "null_rate")
    if gen.get("empty") == "null_value" and not column.nullable:
        err(f"`empty: null_value` needs a nullable column, but {column.name} is NOT NULL",
            *where, "empty")
    expression = gen.get("expression")
    if not expression:
        if gen["function"] != "count":
            err(f"{gen['function']} needs an `expression` over {child.full_name}'s columns",
                *where, "expression")
        return
    try:
        tree = sqlglot.parse_one(expression, read="tsql")
    except SqlglotError as exc:
        err(f"cannot parse expression: {str(exc).splitlines()[0]}", *where, "expression")
        return
    known = {c.lower() for c in child.column_names}
    unknown = sorted({c.name for c in tree.find_all(exp.Column)
                      if c.table or c.name.lower() not in known})
    if unknown:
        err(f"expression uses unknown column(s) of {child.full_name}: {', '.join(unknown)}",
            *where, "expression")
        return
    try:
        compile_value(expression, child.column_names)
    except PredicateError as exc:
        err(f"expression cannot be evaluated: {exc}", *where, "expression")


def _check_email_link(gen: dict, column, table, columns: dict, where: tuple, err) -> None:
    """An email column built from names: both name columns, each another text column."""
    if gen["generator"] != "email":
        return
    given = {k: gen[k] for k in ("first_name", "last_name") if k in gen}
    if not given:
        for key in ("first_chars", "last_chars", "format"):
            if key in gen:
                err(f"`{key}` needs `first_name` and `last_name`", *where, key)
        return
    if len(given) == 1:
        err("give both `first_name` and `last_name`, or neither", *where,
            next(iter(given)))
        return
    for key, link in given.items():
        if not isinstance(link, str) or not link:
            err(f"`{key}` must be the name of a column", *where, key)
            continue
        if link.lower() == column.name.lower():
            err("an email column cannot be built from itself", *where, key)
            continue
        try:
            found = table.column(link)
        except KeyError:
            err(f"`{key}` refers to unknown column {link!r}", *where, key)
            continue
        if type_category(found.data_type) != "text":
            err(f"`{key}` column {link!r} is {found.data_type}, not text", *where, key)
    if column.length and column.length > 0:
        domain = str(gen.get("domain", "example.com"))
        need = len(domain) + 1 + 6
        if column.length < need:
            err(f"column {column.name!r} ({column.length} characters) is too short for names at "
                f"{domain}; it needs at least {need}", *where)


def _check_gender_link(gen: dict, column, table, columns: dict, where: tuple, err) -> None:
    """A given_name column's `gender` must name another column that uses the gender generator."""
    link = gen.get("gender")
    if gen["generator"] != "given_name" or link is None:
        return
    if not isinstance(link, str):
        err("`gender` must be the name of a column", *where, "gender")
        return
    if link.lower() == column.name.lower():
        err("a column cannot take its gender from itself", *where, "gender")
        return
    try:
        found = table.column(link)
    except KeyError:
        err(f"`gender` refers to unknown column {link!r}", *where, "gender")
        return
    if type_category(found.data_type) != "text":
        err(f"`gender` column {link!r} is {found.data_type}, not text", *where, "gender")
        return
    other = next((c for n, c in columns.items() if n.lower() == link.lower()), None)
    if other is None or other.get("generator") != "gender":
        err(f"`gender` column {link!r} must use the `gender` generator", *where, "gender")


def _check_sample_file(gen: dict, column, table, columns: dict, where: tuple, err,
                       base_dir: Path) -> None:
    if gen["generator"] != "sample_file":
        return
    from synthgen.samples import SampleError, load_library, select  # lazy: avoids an import cycle

    try:
        library = load_library(base_dir)
    except SampleError as exc:
        err(f"sample files: {exc}", *where)
        return
    try:
        candidates = select(library, gen.get("samples"), gen.get("types"), gen.get("tags"))
    except SampleError as exc:
        err(str(exc), *where, "samples" if gen.get("samples") else "types")
        return
    follow = gen.get("follow")
    if not follow:
        return
    if follow.lower() == column.name.lower():
        err("a column cannot follow itself", *where, "follow")
        return
    try:
        found = table.column(follow)
    except KeyError:
        err(f"`follow` refers to unknown column {follow!r}", *where, "follow")
        return
    if type_category(found.data_type) != "text":
        err(f"`follow` column {follow!r} is {found.data_type}, not text", *where, "follow")
        return
    other = next((c for n, c in columns.items() if n.lower() == follow.lower()), None)
    if other is None or other["generator"] != "filename":
        return
    chosen = {s.type for s in candidates}
    made = ([other["extension"]] if "extension" in other
            else other.get("extensions", ["pdf", "docx", "xlsx", "txt"]))
    missing = sorted({str(e).lstrip(".").lower() for e in made} - chosen)
    if missing:
        err(f"column {follow!r} can produce .{', .'.join(missing)} file names, but no sample of "
            f"that type is chosen here (types: {', '.join(sorted(chosen))}). Limit the "
            f"`extensions` of {follow!r} to those types, or add the types.", *where, "follow")


def _check_date_offset(gen: dict, column, table, schema, where: tuple, err) -> None:
    if gen["generator"] != "date_offset":
        return
    if gen.get("min_days", 0) > gen.get("max_days", 365):
        err("min_days must not exceed max_days", *where)
    source = gen["from"]
    if "." in source:
        alias, source_column = source.split(".", 1)
        fk_name = gen.get("via", {}).get(alias)
        if fk_name is None:
            err(f"`from` uses alias {alias!r}, which `via` does not define", *where, "from")
            return
        fk = next((f for f in table.foreign_keys if f.name == fk_name), None)
        source_table = schema.tables.get(fk.ref_table) if fk else None
        if source_table is None:
            return  # the via check already reported the bad foreign key
    else:
        source_table, source_column = table, source
        if source_column.lower() == column.name.lower():
            err("a column cannot be offset from itself", *where, "from")
            return
    try:
        found = source_table.column(source_column)
    except KeyError:
        err(f"`from` refers to unknown column {source!r}", *where, "from")
        return
    if type_category(found.data_type) not in {"date", "datetime"}:
        err(f"`from` column {source!r} is {found.data_type}, not a date", *where, "from")


def _check_via_and_match(gen: dict, column, table, schema, where: tuple, err) -> None:
    """Validate `via` aliases and a foreign_key's `match` condition."""
    via = gen.get("via", {})
    match = gen.get("match")
    if not via and match is None:
        return
    by_name = {fk.name: fk for fk in table.foreign_keys if fk.name}
    own_fk = next((fk for fk in table.foreign_keys
                   if column.name.lower() in {c.lower() for c in fk.columns}), None)
    alias_columns: dict[str, list[str]] = {}
    broken = False
    for alias, fk_name in via.items():
        fk = by_name.get(fk_name)
        parent = schema.tables.get(fk.ref_table) if fk else None
        if alias == "candidate":
            err("'candidate' is reserved for the parent being chosen and cannot be a via alias",
                *where, "via", alias)
        elif fk is None or parent is None:
            err(f"{table.full_name} has no named foreign key {fk_name!r} (for alias {alias!r})",
                *where, "via", alias)
        elif fk is own_fk and match is not None:
            err(f"via alias {alias!r} is the foreign key being chosen; use `candidate` for it",
                *where, "via", alias)
        else:
            alias_columns[alias] = parent.column_names
            continue
        broken = True
    if match is None or broken:
        return
    if own_fk is None or own_fk.ref_table not in schema.tables:
        err("`match` needs a column that is part of a foreign key", *where, "match")
        return
    alias_columns["candidate"] = schema.tables[own_fk.ref_table].column_names
    try:
        tree = sqlglot.parse_one(match, read="tsql")
    except SqlglotError as exc:
        err(f"cannot parse match condition: {str(exc).splitlines()[0]}", *where, "match")
        return
    known = {c.lower() for c in table.column_names}
    known |= {f"{a}.{c}".lower() for a, cols in alias_columns.items() for c in cols}
    used = {(f"{c.table}.{c.name}" if c.table else c.name) for c in tree.find_all(exp.Column)}
    unknown = sorted(u for u in used if u.lower() not in known)
    if unknown:
        err(f"match condition uses unknown column(s): {', '.join(unknown)}", *where, "match")
        return
    try:
        compile_predicate(match, table.column_names, alias_columns)
    except PredicateError as exc:
        err(f"match condition cannot be enforced: {exc}", *where, "match")


def _check_rule_expression(rule: dict, table, schema, where: tuple, err) -> None:
    columns = table.column_names
    alias_columns: dict[str, list[str]] = {}
    by_name = {fk.name: fk for fk in table.foreign_keys if fk.name}
    broken = False
    for alias, fk_name in rule.get("via", {}).items():
        fk = by_name.get(fk_name)
        parent = schema.tables.get(fk.ref_table) if fk else None
        if fk is None or parent is None:
            err(f"rule {rule['name']!r}: {table.full_name} has no named foreign key "
                f"{fk_name!r} (for alias {alias!r})", *where, "via", alias)
            broken = True
            continue
        alias_columns[alias] = parent.column_names
    if broken:
        return
    try:
        tree = sqlglot.parse_one(rule["expression"], read="tsql")
    except SqlglotError as exc:
        err(f"rule {rule['name']!r}: cannot parse expression: {str(exc).splitlines()[0]}",
            *where, "expression")
        return
    known = {c.lower() for c in columns}
    known |= {f"{a}.{c}".lower() for a, cols in alias_columns.items() for c in cols}
    used = {(f"{c.table}.{c.name}" if c.table else c.name) for c in tree.find_all(exp.Column)}
    unknown = sorted(u for u in used if u.lower() not in known)
    if unknown:
        err(f"rule {rule['name']!r} uses unknown column(s): {', '.join(unknown)}",
            *where, "expression")
        return
    try:
        compile_predicate(rule["expression"], columns, alias_columns)
    except PredicateError as exc:
        err(f"rule {rule['name']!r} cannot be enforced: {exc}", *where, "expression")
