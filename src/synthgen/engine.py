"""Generate a complete synthetic dataset from a validated config.

Tables are generated parents-first. For every row the engine draws values, then checks the row
against NOT NULL, length/precision limits, the DDL CHECK constraints, config rules, and
PRIMARY KEY / UNIQUE constraints. A failing row is redrawn (up to ``MAX_ATTEMPTS``); if no valid
row can be found the run fails with a message naming the table and the reason, instead of
emitting data the database would reject.

Foreign keys pick an existing parent row (a composite key picks one parent row, so all its
columns agree). A distribution on a foreign key skews which parents are popular. Self-referencing
keys only point at earlier rows of the same table (so hierarchies cannot loop); most rows are
roots unless ``null_rate`` says otherwise. Keys named in ``schema.break_fks`` are left NULL while
tables are generated and filled in afterwards.

Not modelled: relationships *between* tables beyond foreign keys (for example, an invoice line's
matter belonging to the invoice's client). Those need cross-table rules, which are a later
extension.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import accumulate
from typing import Any

import sqlglot
from sqlglot import exp

from synthgen.aggregates import AggregateError, apply_aggregates, derived_columns
from synthgen.checks import column_allowed_values
from synthgen.config import Config
from synthgen.constraints import column_problem
from synthgen.distributions import Distribution, build_distributions
from synthgen.edgecases import EdgeCaseCounts, inject_edge_cases
from synthgen.generators import Env, Generator, GeneratorError, create_generator, default_generator
from synthgen.parents import ParentLookup
from synthgen.planner import TablePlan, plan_order
from synthgen.pools.store import PoolError, load_approved_pool, lookup_approved, usage_record
from synthgen.predicates import PredicateError, compile_predicate, compile_value
from synthgen.rules import RuleSet, parent_context
from synthgen.safety import SafetySettings, safety_for
from synthgen.samples import SampleError
from synthgen.samples import load_library as load_samples
from synthgen.schema.model import Column, ForeignKey, Table
from synthgen.seeding import rng_for

MAX_ATTEMPTS = 50
SELF_REF_NULL_RATE = 0.8  # share of rows in a self-referencing table that have no parent


class GenerationError(Exception):
    """A dataset could not be generated as configured."""


@dataclass
class TableData:
    name: str
    columns: list[str]
    rows: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Dataset:
    config: Config
    plan: list[TablePlan]
    tables: dict[str, TableData]
    warnings: list[str] = field(default_factory=list)
    edge_cases: EdgeCaseCounts = field(default_factory=dict)
    pools: list[dict[str, Any]] = field(default_factory=list)  # approved pools used
    preset: dict[str, Any] | None = None  # the run preset applied, for the audit manifest

    def row_counts(self) -> dict[str, int]:
        return {name: len(t.rows) for name, t in self.tables.items()}


# --- foreign-key sampling -------------------------------------------------


class _Sampler:
    """Picks parent key tuples, optionally weighted so some parents are far more popular."""

    def __init__(self, keys: list[tuple], weights: list[float] | None):
        self.keys = keys
        self.weights = weights
        self.cum_weights = list(accumulate(weights)) if weights else None

    def pick_from(self, rng: random.Random, positions: list[int]) -> tuple | None:
        """Pick among the parents at ``positions`` (a subset), keeping popularity weights."""
        if not positions:
            return None
        if self.weights is not None:
            chosen = rng.choices(positions, weights=[self.weights[p] for p in positions])[0]
        else:
            chosen = rng.choice(positions)
        return self.keys[chosen]

    def pick(self, rng: random.Random) -> tuple | None:
        if not self.keys:
            return None
        if self.cum_weights is not None:
            return rng.choices(self.keys, cum_weights=self.cum_weights)[0]
        return rng.choice(self.keys)


def _parent_keys(parent: TableData, parent_table: Table, columns: tuple[str, ...]) -> list[tuple]:
    names = [parent_table.column(c).name for c in columns]
    return [tuple(row[n] for n in names) for row in parent.rows]


def _weights(dist: Distribution, n: int, rng: random.Random) -> list[float]:
    return [max(dist.sample(rng), 1e-9) for _ in range(n)]


@dataclass
class _FkStep:
    fk: ForeignKey
    columns: list[str]  # this table's column names, in key order
    rng: random.Random
    null_rate: float
    null_rng: random.Random
    sampler: _Sampler | None  # None for self-referencing and deferred keys
    self_ref_keys: list[tuple] | None  # growing key list for self-referencing keys
    self_ref_cols: list[str] | None
    deferred: bool
    match: _Match | None = None
    needs: frozenset[str] = frozenset()  # lower-case columns of this table to draw first

    @property
    def provided(self) -> set[str]:
        return {c.lower() for c in self.columns}


@dataclass
class _ColStep:
    column: Column
    generator: Generator
    rng: random.Random
    null_rate: float
    null_rng: random.Random
    needs: frozenset[str] = frozenset()
    aliases: dict[str, ForeignKey] = field(default_factory=dict)  # `via`: alias -> foreign key
    alias_columns: dict[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def provided(self) -> set[str]:
        return {self.column.name.lower()}


@dataclass
class _Match:
    """A foreign key's ``match`` condition, with an index when it contains equalities."""

    aliases: dict[str, ForeignKey]  # the other parents the condition reads (not `candidate`)
    alias_columns: dict[str, tuple[str, ...]]
    equalities: list[Callable[[dict[str, Any]], Any]]  # value to look for, per indexed column
    index: dict[tuple, list[int]] | None  # candidate column values -> parent positions


BINARY_NOTE_BYTES = 500 * 1024 * 1024   # warn when the files in a dataset total more than this


# --- public entry point ---------------------------------------------------


def generate_dataset(config: Config, safety: SafetySettings | None = None) -> Dataset:
    schema = config.schema
    plan = plan_order(schema, config.break_fks)
    pools, pool_records = _load_pools(config, safety or safety_for(config))
    env = Env(distributions=build_distributions(config.distributions), pools=pools,
              grammars=config.pack_grammars, patterns=config.pack_patterns,
              lists=config.lists, samples=_load_samples(config))
    rules = RuleSet.from_config(config)

    tables: dict[str, TableData] = {}
    parents = ParentLookup(schema, tables)
    derived = derived_columns(config)
    notes: list[str] = []  # things the user should know that are not errors
    for table_plan in plan:
        table = schema.tables[table_plan.table]
        _generate_table(config, table, table_plan, tables, env, rules, parents, derived, notes)
    _fill_deferred(config, plan, tables)
    if derived:
        _apply_aggregates(config, tables, rules, parents, derived)
    edge_cases = inject_edge_cases(config, tables, rules, parents)

    heavy = sum(len(v) for data in tables.values() for row in data.rows
                for v in row.values() if isinstance(v, bytes)) if env.samples is not None else 0
    if heavy > BINARY_NOTE_BYTES:
        notes.append(f"the files in binary columns add up to {heavy / 1048576:,.0f} MB; loading "
                     "them into a database will be slow and large. Use a smaller preset for "
                     "quick work.")
    warnings = [str(w) for w in schema.warnings] + rules.warnings + notes
    return Dataset(config=config, plan=plan, tables=tables, warnings=warnings,
                   edge_cases=edge_cases, pools=pool_records)


def _load_samples(config: Config):
    """The sample-file library, only when a column uses `sample_file` (a problem is reported
    as a generation error naming the library, not a crash)."""
    uses = any(gen["generator"] == "sample_file"
               for columns in config.tables.values() for gen in columns.values())
    if not uses:
        return None
    try:
        return load_samples(config.path.parent)
    except SampleError as exc:
        raise GenerationError(f"sample files: {exc}") from None


def _load_pools(config: Config, safety: SafetySettings):
    """Load every approved pool the config uses (hash and leak check re-verified)."""
    names = sorted({
        gen["pool"]
        for columns in config.tables.values() for gen in columns.values()
        if gen["generator"] == "text" and gen.get("mode") == "pool"
    })
    directory = config.path.parent / "pools"
    pools, records = {}, []
    for name in names:
        try:
            pool = load_approved_pool(directory, name, safety)
            _, entry = lookup_approved(directory, name)
        except PoolError as exc:
            raise GenerationError(f"text pool {name!r}: {exc}") from None
        pools[name] = pool
        records.append(usage_record(pool, entry))
    return pools, records


# --- one table ------------------------------------------------------------


def _generate_table(config: Config, table: Table, table_plan: TablePlan,
                    done: dict[str, TableData], env: Env, rules: RuleSet,
                    parents: ParentLookup, derived: set[tuple[str, str]],
                    notes: list[str]) -> TableData:
    steps = _build_steps(config, table, table_plan, done, env, rules, notes)
    uniques = _unique_keys(table, derived)
    seen: dict[tuple[str, ...], set[tuple]] = {cols: set() for cols in uniques}
    skip_empty = _empty_keys_allowed(table)
    out = TableData(table.full_name, table.column_names)
    done[table.full_name] = out  # visible to parent lookups (self-referencing keys)
    count = config.volume_for(table.full_name)

    for index in range(count):
        # Decide NULLs once per row. Redrawing a failed row must not re-roll them, or rows
        # that are more likely to pass a rule (the NULL ones) would be over-represented.
        nulls = {i for i, step in enumerate(steps)
                 if step.null_rate > 0 and step.null_rng.random() < step.null_rate}
        last_problems: list[str] = []
        for _attempt in range(MAX_ATTEMPTS):
            row = _draw_row(steps, index, table, nulls, parents)
            last_problems = _problems(table, row, rules, uniques, seen, parents, derived)
            if not last_problems:
                break
        else:
            advice = ("Check the generators and rules for this table.")
            if any(p.startswith("duplicate key") for p in last_problems):
                advice = (f"The generators cannot make {count:,} different values for that key. "
                          "Lower this table's row count (under `volumes`, or in the preset, which "
                          "can set exact counts for small tables), or give the column a generator "
                          "with more variety, such as a `pattern` with {n}.")
            raise GenerationError(
                f"{table.full_name} row {index + 1}: no valid row after {MAX_ATTEMPTS} attempts "
                f"({'; '.join(last_problems)}). {advice}"
            )
        for cols in uniques:
            key = tuple(row[c] for c in cols)
            if not (cols in skip_empty and None in key):
                seen[cols].add(key)
        for step in steps:
            if isinstance(step, _FkStep) and step.self_ref_keys is not None:
                step.self_ref_keys.append(tuple(row[c] for c in step.self_ref_cols or ()))
        out.rows.append(row)
        parents.note_row(table.full_name, row)
    return out


def _build_steps(config: Config, table: Table, table_plan: TablePlan,
                 done: dict[str, TableData], env: Env, rules: RuleSet,
                 notes: list[str]) -> list[_ColStep | _FkStep]:
    schema = config.schema
    overlay = {k.lower(): v for k, v in config.tables.get(table.full_name, {}).items()}
    deferred = set(table_plan.deferred)
    fk_by_col: dict[str, ForeignKey] = {}
    for fk in table.foreign_keys:
        if fk.ref_table in schema.tables:
            for col in fk.columns:
                fk_by_col.setdefault(col.lower(), fk)

    steps: list[_ColStep | _FkStep] = []
    fk_done: set[ForeignKey] = set()
    for column in table.columns:
        cfg = overlay.get(column.name.lower())
        fk = fk_by_col.get(column.name.lower())
        where = f"{table.full_name}.{column.name}"
        if fk is not None:
            if cfg is not None and cfg["generator"] != "foreign_key":
                raise GenerationError(
                    f"{where} is part of foreign key {fk.name or fk.columns}; its generator must "
                    f"be 'foreign_key' (or left unset), not {cfg['generator']!r}"
                )
            if fk in fk_done:
                continue
            fk_done.add(fk)
            steps.append(_fk_step(config, table, fk, cfg or {}, fk in deferred, done, env,
                                  rules))
            continue
        if cfg is not None and cfg["generator"] == "foreign_key":
            raise GenerationError(f"{where} uses 'foreign_key' but is not part of a foreign key")
        name, params = _generator_for(table, column, cfg, notes)
        if name == "given_name" and isinstance(params.get("gender"), str):
            params = _with_gender_labels(params, overlay, table)
        try:
            generator = create_generator(name, params, column, env, wrap_nulls=False)
        except GeneratorError as exc:
            raise GenerationError(f"{where}: {exc}") from None
        aliases, alias_columns, needs = _column_reads(config, table, column, params)
        steps.append(_ColStep(
            column, generator, rng_for(config.seed, table.full_name, column.name),
            float(params.get("null_rate", 0) or 0),
            rng_for(config.seed, table.full_name, column.name, "null"),
            needs, aliases, alias_columns,
        ))
    return _order_steps(steps, table)


def _with_gender_labels(params: dict[str, Any], overlay: dict[str, Any],
                        table: Table) -> dict[str, Any]:
    """Give a gender-linked given_name the male and female labels of the column it follows.

    The labels are cut to the gender column's length, as its values are (a CHAR(1) column holds
    M and F), so they match what is in the row.
    """
    from synthgen.generators.base import fit
    from synthgen.generators.legal import gender_labels

    linked = overlay.get(params["gender"].lower()) or {}
    if linked.get("generator") != "gender":
        return params
    column = table.column(params["gender"])
    return {**params, "_gender_labels": tuple(fit(v, column) for v in gender_labels(linked))}


def _column_reads(config: Config, table: Table, column: Column, params: dict[str, Any]
                  ) -> tuple[dict[str, ForeignKey], dict[str, tuple[str, ...]], frozenset[str]]:
    """Parent rows (via aliases) and own columns that a column's generator reads."""
    schema = config.schema
    by_name = {f.name: f for f in table.foreign_keys if f.name}
    aliases: dict[str, ForeignKey] = {}
    alias_columns: dict[str, tuple[str, ...]] = {}
    needs: set[str] = set()
    for alias, fk_name in params.get("via", {}).items():
        fk = by_name.get(fk_name)
        if fk is None or fk.ref_table not in schema.tables:
            raise GenerationError(f"{table.full_name}.{column.name}: via alias {alias!r} names "
                                  f"unknown foreign key {fk_name!r}")
        aliases[alias] = fk
        alias_columns[alias] = tuple(schema.tables[fk.ref_table].column_names)
        needs.update(c.lower() for c in fk.columns)
    source = params.get("from")
    if isinstance(source, str) and "." not in source:
        needs.add(source.lower())  # an own column this one is computed from
    follow = params.get("follow")
    if isinstance(follow, str):
        needs.add(follow.lower())  # a sample_file column waits for the file name it matches
    gender = params.get("gender")
    if isinstance(gender, str):
        needs.add(gender.lower())  # a given_name column waits for the gender it matches
    for name_key in ("first_name", "last_name"):
        name_col = params.get(name_key)
        if isinstance(name_col, str):
            needs.add(name_col.lower())  # an email column waits for the names it is built from
    needs.discard(column.name.lower())
    return aliases, alias_columns, frozenset(needs)


def _order_steps(steps: list[_ColStep | _FkStep],
                 table: Table) -> list[_ColStep | _FkStep]:
    """Draw a column only after the columns it reads (stable: original order otherwise)."""
    owner = {col: i for i, step in enumerate(steps) for col in step.provided}
    deps = [{owner[n] for n in step.needs if n in owner and owner[n] != i}
            for i, step in enumerate(steps)]
    done: list[int] = []
    remaining = set(range(len(steps)))
    while remaining:
        ready = [i for i in sorted(remaining) if deps[i] <= set(done)]
        if not ready:
            names = ", ".join(sorted(next(iter(steps[i].provided)) for i in remaining))
            raise GenerationError(f"{table.full_name}: columns read each other in a cycle "
                                  f"({names}); check `match`/`via` conditions")
        done.append(ready[0])
        remaining.discard(ready[0])
    return [steps[i] for i in done]


def _generator_for(table: Table, column: Column, cfg: dict[str, Any] | None,
                   notes: list[str]) -> tuple[str, dict[str, Any]]:
    if cfg is not None:
        params = {k: v for k, v in cfg.items() if k != "generator"}
        return cfg["generator"], params
    allowed = _values_from_checks(table, column.name)
    if allowed:
        return "choice", {"values": allowed}
    if len(table.primary_key) == 1 and table.primary_key[0].lower() == column.name.lower() \
            and column.data_type in {"INT", "BIGINT", "SMALLINT", "TINYINT"}:
        return "sequence", {}
    try:
        return default_generator(column)
    except GeneratorError as exc:
        if column.nullable:  # nothing sensible to invent: leave it NULL rather than refuse
            notes.append(f"[{table.full_name}] column {column.name!r} ({column.data_type}) has "
                         "no default generator; it is left NULL")
            return "constant", {"value": None}
        raise GenerationError(f"{table.full_name}.{column.name}: {exc}") from None


def _values_from_checks(table: Table, column_name: str) -> list[Any]:
    """Allowed values from a CHECK that lists them (``IN (...)`` or an OR chain of equalities)."""
    return column_allowed_values(table.checks, column_name)


def _fk_step(config: Config, table: Table, fk: ForeignKey, cfg: dict[str, Any],
             is_deferred: bool, done: dict[str, TableData], env: Env,
             rules: RuleSet) -> _FkStep:
    schema = config.schema
    columns = [table.column(c).name for c in fk.columns]
    is_self = fk.ref_table == table.full_name
    label = fk.name or "_".join(columns)
    rng = rng_for(config.seed, table.full_name, "fk", label)

    default_null = SELF_REF_NULL_RATE if is_self else 0.0
    null_rate = float(cfg.get("null_rate", default_null))
    if null_rate > 0 and any(not table.column(c).nullable for c in columns):
        raise GenerationError(
            f"{table.full_name}: foreign key {label!r} has null_rate {null_rate} but "
            "its columns are NOT NULL"
        )

    sampler: _Sampler | None = None
    self_keys: list[tuple] | None = None
    self_cols: list[str] | None = None
    if is_self:
        ref_cols = [table.column(c).name for c in fk.ref_columns]
        self_keys, self_cols = [], ref_cols
    elif not is_deferred:
        parent = done.get(fk.ref_table)
        if parent is None:  # planner guarantees parents first; guard against misuse
            raise GenerationError(f"{table.full_name}: parent {fk.ref_table} not generated yet")
        keys = _parent_keys(parent, schema.tables[fk.ref_table], fk.ref_columns)
        sampler = _Sampler(keys, _fk_weights(config, cfg, table, label, len(keys), env))
        if not keys and null_rate < 1.0 and any(not table.column(c).nullable for c in columns):
            if config.volume_for(table.full_name) > 0:
                raise GenerationError(
                    f"{table.full_name}: foreign key {label!r} needs rows in {fk.ref_table}, "
                    "which has none"
                )
    null_rng = rng_for(config.seed, table.full_name, "fk-null", label)
    match, needs = None, frozenset()
    if cfg.get("match"):
        match, needs = _build_match(config, table, fk, cfg, columns, sampler is not None,
                                    done, rules)
    return _FkStep(fk, columns, rng, null_rate, null_rng, sampler, self_keys, self_cols,
                   is_deferred, match, needs)


def _fk_weights(config: Config, cfg: dict[str, Any], table: Table, label: str, n: int,
                env: Env) -> list[float] | None:
    name = cfg.get("distribution")
    if name is None:
        return None
    dist = env.distributions.get(name)
    if dist is None:
        raise GenerationError(f"{table.full_name}: unknown distribution {name!r}")
    return _weights(dist, n, rng_for(config.seed, table.full_name, "fk-weights", label))


def _build_match(config: Config, table: Table, fk: ForeignKey, cfg: dict[str, Any],
                 columns: list[str], can_index: bool, done: dict[str, TableData],
                 rules: RuleSet) -> tuple[_Match, frozenset[str]]:
    """Compile a ``match`` condition: register it as a rule, and index its equalities."""
    schema = config.schema
    label = f"{table.full_name}.{columns[0]}"
    expression = cfg["match"]
    via = dict(cfg.get("via", {}))
    if "candidate" in via:
        raise GenerationError(f"{label}: 'candidate' is reserved and cannot be a via alias")
    by_name = {f.name: f for f in table.foreign_keys if f.name}
    parent_table = schema.tables[fk.ref_table]

    aliases: dict[str, ForeignKey] = {}
    alias_columns: dict[str, tuple[str, ...]] = {}
    for alias, fk_name in via.items():
        other = by_name.get(fk_name)
        if other is None or other.ref_table not in schema.tables:
            raise GenerationError(f"{label}: via alias {alias!r} names unknown foreign key "
                                  f"{fk_name!r}")
        aliases[alias] = other
        alias_columns[alias] = tuple(schema.tables[other.ref_table].column_names)

    all_columns = {**alias_columns, "candidate": tuple(parent_table.column_names)}
    try:
        compile_predicate(expression, table.column_names, all_columns)  # fail early
        tree = sqlglot.parse_one(expression, read="tsql")
    except (PredicateError, sqlglot.errors.SqlglotError) as exc:
        raise GenerationError(f"{label}: match condition {expression!r}: {exc}") from None


    # own columns the condition reads must be drawn first
    own = {c.name.lower() for c in table.columns}
    needs = {c.name.lower() for c in tree.find_all(exp.Column) if not c.table
             and c.name.lower() in own}
    for other in aliases.values():
        needs.update(c.lower() for c in other.columns)
    needs.difference_update(c.lower() for c in columns)

    equalities: list[tuple[str, Callable]] = []
    for conjunct in _conjuncts(tree):
        if not isinstance(conjunct, exp.EQ):
            continue
        for candidate_side, other_side in ((conjunct.this, conjunct.expression),
                                           (conjunct.expression, conjunct.this)):
            if (isinstance(candidate_side, exp.Column) and candidate_side.table == "candidate"
                    and not any(c.table == "candidate" for c in other_side.find_all(exp.Column))):
                try:
                    value = compile_value(other_side.sql(dialect="tsql"), table.column_names,
                                          alias_columns)
                    column = parent_table.column(candidate_side.name).name
                except (PredicateError, KeyError):
                    break
                equalities.append((column, value))
                break

    index = None
    if equalities and can_index:
        parent = done[fk.ref_table]
        cols = [name for name, _ in equalities]
        index = defaultdict(list)
        for position, prow in enumerate(parent.rows):
            key = tuple(prow[c] for c in cols)
            if all(v is not None for v in key):
                index[key].append(position)
    return (_Match(aliases, alias_columns, [value for _, value in equalities],
                   dict(index) if index is not None else None),
            frozenset(needs))


def _conjuncts(node: exp.Expression) -> list[exp.Expression]:
    while isinstance(node, exp.Paren):
        node = node.this
    if isinstance(node, exp.And):
        return _conjuncts(node.this) + _conjuncts(node.expression)
    return [node]


# --- drawing and checking rows -------------------------------------------


def _draw_row(steps: list[_ColStep | _FkStep], index: int, table: Table,
              nulls: set[int], parents: ParentLookup) -> dict[str, Any]:
    row: dict[str, Any] = {}
    for i, step in enumerate(steps):
        if isinstance(step, _ColStep):
            if i in nulls:
                row[step.column.name] = None
                continue
            context = row
            if step.aliases:
                context = parent_context(step.aliases, step.alias_columns, table.full_name,
                                         row, parents)
            try:
                row[step.column.name] = step.generator.generate(step.rng, index, context)
            except GeneratorError as exc:
                raise GenerationError(f"{table.full_name}.{step.column.name} row {index + 1}: "
                                      f"{exc}") from None
            continue
        values = ((None,) * len(step.columns) if i in nulls
                  else _draw_fk(step, row, table.full_name, parents))
        for name, value in zip(step.columns, values, strict=True):
            row[name] = value
    return {name: row[name] for name in table.column_names}


def _draw_fk(step: _FkStep, row: dict[str, Any], table_name: str,
             parents: ParentLookup) -> tuple:
    empty = (None,) * len(step.columns)
    if step.deferred and step.self_ref_keys is None:
        return empty
    if step.self_ref_keys is not None:
        keys = step.self_ref_keys
        return step.rng.choice(keys) if keys else empty
    assert step.sampler is not None
    match = step.match
    if match is not None and match.index is not None:
        context = parent_context(match.aliases, match.alias_columns, table_name, row, parents)
        target = tuple(value(context) for value in match.equalities)
        if any(v is None for v in target):
            return empty
        return step.sampler.pick_from(step.rng, match.index.get(target, [])) or empty
    return step.sampler.pick(step.rng) or empty


def _empty_keys_allowed(table: Table) -> set[tuple[str, ...]]:
    """Keys of filtered unique indexes (WHERE col IS NOT NULL): rows with an empty key column
    are outside the index, so they are neither remembered nor compared."""
    return {tuple(table.column(c).name for c in u.columns)
            for u in table.uniques if u.ignore_nulls}


def _unique_keys(table: Table,
                 derived: set[tuple[str, str]] = frozenset()) -> list[tuple[str, ...]]:
    """Key column sets to keep unique while drawing (keys with derived columns wait)."""
    keys: list[tuple[str, ...]] = []
    if table.primary_key:
        keys.append(tuple(table.column(c).name for c in table.primary_key))
    for unique in table.uniques:
        cols = tuple(table.column(c).name for c in unique.columns)
        if cols not in keys:
            keys.append(cols)
    return [k for k in keys
            if not any((table.full_name, c.lower()) in derived for c in k)]


def _problems(table: Table, row: dict[str, Any], rules: RuleSet,
              uniques: list[tuple[str, ...]], seen: dict[tuple[str, ...], set[tuple]],
              parents: ParentLookup,
              derived: set[tuple[str, str]] = frozenset()) -> list[str]:
    problems: list[str] = []
    for column in table.columns:
        problem = column_problem(column, row[column.name])
        if problem:
            problems.append(problem)
    problems.extend(f"violates {name}"
                    for name in rules.failures(table.full_name, row, parents, derived))
    for cols in uniques:
        if tuple(row[c] for c in cols) in seen[cols]:
            problems.append(f"duplicate key ({', '.join(cols)})")
    return problems


def _apply_aggregates(config: Config, tables: dict[str, TableData], rules: RuleSet,
                      parents: ParentLookup, derived: set[tuple[str, str]]) -> None:
    """Compute derived columns, then check the tables they affect against every constraint."""
    try:
        specs = apply_aggregates(config, tables)
    except AggregateError as exc:
        raise GenerationError(str(exc)) from None
    schema = config.schema
    affected = {s.table for s in specs}
    to_check = affected | {t for t in tables if rules.reads_any(t, derived)}
    for name in sorted(to_check):
        table = schema.tables[name]
        uniques = _unique_keys(table)
        seen: dict[tuple[str, ...], set[tuple]] = {cols: set() for cols in uniques}
        skip_empty = _empty_keys_allowed(table)
        for index, row in enumerate(tables[name].rows, start=1):
            problems = _problems(table, row, rules, uniques, seen, parents)
            if problems:
                raise GenerationError(
                    f"{name} row {index}: a derived value breaks a constraint "
                    f"({'; '.join(problems)}). Adjust the aggregate, the rule, or the data "
                    "that feeds it.")
            for cols in uniques:
                key = tuple(row[c] for c in cols)
                if not (cols in skip_empty and None in key):
                    seen[cols].add(key)


# --- deferred foreign keys ------------------------------------------------


def _fill_deferred(config: Config, plan: list[TablePlan], tables: dict[str, TableData]) -> None:
    """Fill cross-table keys named in break_fks now that every table exists."""
    schema = config.schema
    for table_plan in plan:
        table = schema.tables[table_plan.table]
        for fk in table_plan.deferred:
            if fk.ref_table == table.full_name:
                continue  # self-references are filled while generating
            columns = [table.column(c).name for c in fk.columns]
            overlay = {k.lower(): v for k, v in config.tables.get(table.full_name, {}).items()}
            cfg = overlay.get(columns[0].lower()) or {}
            label = fk.name or "_".join(columns)
            rng = rng_for(config.seed, table.full_name, "deferred-fk", label)
            keys = _parent_keys(tables[fk.ref_table], schema.tables[fk.ref_table], fk.ref_columns)
            sampler = _Sampler(keys, None)
            null_rate = float(cfg.get("null_rate", 0.0))
            for row in tables[table.full_name].rows:
                if null_rate > 0 and rng.random() < null_rate:
                    continue
                picked = sampler.pick(rng)
                if picked is not None:
                    for name, value in zip(columns, picked, strict=True):
                        row[name] = value
