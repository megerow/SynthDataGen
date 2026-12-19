"""Rule-based "what to do next" hints for a project. No AI: each rule reads the project's state and
says one thing, with the screen that fixes it. Pure functions, so every rule is easy to test."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from synthgen.schema.model import Schema
from synthgen.schema.report import needs_generator

SEVERITY_ORDER = {"bad": 0, "warn": 1, "info": 2}
MAX_LISTED = 4


@dataclass(frozen=True)
class Hint:
    id: str
    severity: str                 # "bad", "warn" or "info"
    text: str
    why: str = ""
    route: dict[str, str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "severity": self.severity, "text": self.text, "why": self.why,
                "route": self.route}


@dataclass
class ProjectState:
    """What the rules look at. ``schema`` is the DDL with the config's declared keys applied."""

    schema: Schema
    config: dict[str, Any]                       # plain config data (the user's draft if any)
    config_problems: list[str] = field(default_factory=list)
    pools: list[dict[str, Any]] = field(default_factory=list)      # as the Text pools tab lists
    has_draft: bool = False
    draft_base: str = "same"                     # "same", "changed" or "unknown"
    previewed: bool = False                      # has a preview been built this session?
    exported: dict[str, Any] | None = None       # the last export's IDs (docs/snapshot.py)


def _listed(items: list[str]) -> str:
    shown = ", ".join(items[:MAX_LISTED])
    return shown + (f" and {len(items) - MAX_LISTED} more" if len(items) > MAX_LISTED else "")


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def _configured(config: dict[str, Any], table) -> dict[str, Any]:
    """The columns the config already sets for ``table`` (it may be written bare or with schema)."""
    tables = config.get("tables") or {}
    if not isinstance(tables, dict):
        return {}
    for key, value in tables.items():
        if str(key).lower() in {table.full_name.lower(), table.name.lower()}:
            columns = (value or {}).get("columns") if isinstance(value, dict) else None
            found = ({str(c).lower(): v for c, v in columns.items()}
                     if isinstance(columns, dict) else {})
            rows = value.get("rows") if isinstance(value, dict) else None
            for row in rows if isinstance(rows, list) else []:   # fixed rows set these columns
                for column in row if isinstance(row, dict) else []:
                    found.setdefault(str(column).lower(), {"generator": "listed"})
            return found
    return {}


def _config_problems(state: ProjectState) -> list[Hint]:
    if not state.config_problems:
        return []
    n = len(state.config_problems)
    first = state.config_problems[0]
    return [Hint("config-problems", "bad",
                 f"Your settings have {n} {_plural(n, 'problem', 'problems')}.",
                 first if len(first) <= 200 else first[:197] + "...",
                 {"tab": "settings"})]


def _needs_generator(state: ProjectState) -> list[Hint]:
    names: list[str] = []
    blocking = False
    for table in state.schema.tables.values():
        fk_columns = {c.lower() for fk in table.foreign_keys for c in fk.columns}
        configured = _configured(state.config, table)
        for column in table.columns:
            if column.identity or column.name.lower() in fk_columns \
                    or column.name.lower() in configured or not needs_generator(column):
                continue
            names.append(f"{table.name}.{column.name}")
            blocking = blocking or not column.nullable
    if not names:
        return []
    n = len(names)
    return [Hint("needs-generator", "bad" if blocking else "warn",
                 f"{n} {_plural(n, 'column has', 'columns have')} no way to be filled.",
                 f"{_listed(names)} {_plural(n, 'needs', 'need')} a generator."
                 + ("" if blocking else " They are nullable, so they stay empty until set."),
                 {"tab": "settings", "section": "columns"})]


def _pool_uses(config: dict[str, Any]) -> list[str]:
    """Names of the text pools the config's columns draw from, in order, without repeats."""
    found: list[str] = []
    for table in (config.get("tables") or {}).values():
        columns = (table or {}).get("columns") if isinstance(table, dict) else None
        for gen in (columns or {}).values() if isinstance(columns, dict) else []:
            if (isinstance(gen, dict) and gen.get("generator") == "text"
                    and gen.get("mode") == "pool"):
                name = gen.get("pool")
                if isinstance(name, str) and name not in found:
                    found.append(name)
    return found


def _pools(state: ProjectState) -> list[Hint]:
    by_name = {p.get("name"): p for p in state.pools if p.get("valid", True)}
    hints: list[Hint] = []
    for name in _pool_uses(state.config):
        pool = by_name.get(name)
        if pool is None:
            hints.append(Hint(f"pool-missing-{name}", "warn",
                              f"The text pool {name} does not exist yet.",
                              "A column uses it, but no pool of that name has been built.",
                              {"tab": "pools"}))
        elif not pool.get("approved"):
            hints.append(Hint(f"pool-not-approved-{name}", "warn",
                              f"The text pool {name} has not been approved.",
                              "A column that uses it will not validate until an approver "
                              "approves it.",
                              {"tab": "pools"}))
    return hints


@dataclass(frozen=True)
class LinkCandidate:
    """A column that looks like a link to another table's key but has no foreign key."""

    table: str
    column: str
    parent: str            # the table it probably points to
    parent_column: str
    reason: str

    def __str__(self) -> str:
        return f"{self.table}.{self.column} → {self.parent}"


MIN_KEY_NAME = 4           # shorter key names ("id") are too common to match as a suffix


def link_candidates(schema: Schema) -> list[LinkCandidate]:
    """Columns whose name and type match another table's single-column key (exactly, or ending with
    it, as ``ParentCompanyID`` ends with ``CompanyID``), with no foreign key and not a key
    themselves.
    A name that fits more than one table is left out: it would be a guess between them."""
    owners: dict[str, list[tuple[str, str, str]]] = {}      # key name -> (table, key, type)
    for table in schema.tables.values():
        if len(table.primary_key) == 1:
            key = table.primary_key[0]
            owners.setdefault(key.lower(), []).append(
                (table.full_name, key, table.column(key).data_type))
    found: list[LinkCandidate] = []
    for table in schema.tables.values():
        linked = {c.lower() for fk in table.foreign_keys for c in fk.columns}
        keys = {c.lower() for c in table.primary_key}
        for column in table.columns:
            lowered = column.name.lower()
            if lowered in linked or lowered in keys or not lowered.endswith("id"):
                continue
            exact = [o for o in owners.get(lowered, []) if o[0] != table.full_name]
            if exact:
                matches, how = exact, "has the same name as"
            else:
                matches = [o for name, group in owners.items()
                           if len(name) >= MIN_KEY_NAME and lowered != name
                           and lowered.endswith(name)
                           for o in group if o[0] != table.full_name]
                how = "ends with the name of"
            tables = {m[0] for m in matches}
            if len(tables) != 1 or matches[0][2] != column.data_type:
                continue
            parent, key, kind = matches[0]
            found.append(LinkCandidate(
                table.name, column.name, parent.split(".")[-1], key,
                f"{column.name} {how} {key}, the key of {parent.split('.')[-1]}, and has the "
                f"same type ({kind})."))
    return found


def _link_candidates(schema: Schema) -> list[str]:
    return [str(c) for c in link_candidates(schema)]


def _links(state: ProjectState) -> list[Hint]:
    found = _link_candidates(state.schema)
    if not found:
        return []
    n = len(found)
    return [Hint("link-candidates", "info",
                 f"{_plural(n, 'A column looks', f'{n} columns look')} like "
                 f"{_plural(n, 'a link', 'links')} to another table.",
                 f"{_listed(found)}. The DDL has no foreign key for "
                 f"{_plural(n, 'it', 'them')}. Declare the link so child rows get real parents.",
                 {"tab": "settings", "section": "relationships"})]


def _draft(state: ProjectState) -> list[Hint]:
    if not state.has_draft:
        return []
    why = ("The shared settings changed since you started, so check your changes before "
           "sharing them."
           if state.draft_base == "changed"
           else "Only you can see them until you export them for review.")
    return [Hint("draft", "info", "You have changes of your own (a draft).", why,
                 {"tab": "drafts"})]


def _preview(state: ProjectState) -> list[Hint]:
    if state.previewed:
        return []
    return [Hint("no-preview", "info", "You have not built a preview yet.",
                 "A preview shows a small sample and runs the checks.", {"tab": "preview"})]


DESCRIBED_ENOUGH = 0.8          # the share of described columns at which the hint stops


def _descriptions(state: ProjectState) -> list[Hint]:
    """Few columns described: an LLM writing SQL guesses more. Keys, links and coded columns
    first."""
    from synthgen.docs.dictionary import build_dictionary

    d = build_dictionary(state.schema, state.config)
    columns = [(t, c) for t in d.tables for c in t.columns]
    described = sum(1 for _, c in columns if c.description)
    if not columns or described / len(columns) >= DESCRIBED_ENOUGH:
        return []
    first = [f"{t.name}.{c.name}" for t, c in columns if not c.description
             and (c.primary_key or c.links_to or c.allowed_values or c.unique)]
    rest = [f"{t.name}.{c.name}" for t, c in columns if not c.description
            and f"{t.name}.{c.name}" not in first]
    return [Hint("descriptions", "info",
                 f"{described} of {len(columns)} columns have a description.",
                 "An LLM or MCP server writing SQL from the documentation guesses less when the "
                 "columns are described. Start with the keys, links and coded columns: "
                 f"{_listed(first + rest)}.", {"tab": "docs"})]


def _renames(state: ProjectState) -> list[Hint]:
    """Tables or columns whose stable ID changed since the last export for MCP (renamed in the DDL,
    or removed), with the pin that keeps the old ID."""
    from synthgen.docs.snapshot import make_snapshot

    old = (state.exported or {}).get("tables")
    if not isinstance(old, dict) or not old:
        return []
    now = make_snapshot(state.schema, state.config, "")["tables"]
    new_ids = [i for i in now if i not in old]
    by_shape: dict[str, list[str]] = {}
    for i in new_ids:
        by_shape.setdefault(now[i]["shape"], []).append(i)
    pins: list[str] = []
    gone: list[str] = []
    for old_id, before in old.items():
        if not isinstance(before, dict):
            continue
        if old_id not in now:
            same = by_shape.get(before.get("shape"), [])
            if len(same) == 1:
                pins.append(f"{now[same[0]]['name']} looks like {before.get('name')} renamed: set "
                            f"tables.{now[same[0]]['name']}.id to {old_id}")
            else:
                gone.append(str(before.get("name")))
            continue
        cols_before = before.get("columns") if isinstance(before.get("columns"), dict) else {}
        cols_now = now[old_id]["columns"]
        lost = [c for c in cols_before if c not in cols_now]
        added = [c for c in cols_now if c not in cols_before]
        if len(lost) == 1 and len(added) == 1 and \
                (cols_before[lost[0]] or {}).get("type") == cols_now[added[0]]["type"]:
            table = now[old_id]["name"]
            pins.append(f"{table}.{cols_now[added[0]]['name']} looks like "
                        f"{(cols_before[lost[0]] or {}).get('name')} renamed: set "
                        f"tables.{table}.column_docs.{cols_now[added[0]]['name']}.id to "
                        f"{lost[0].rsplit('.', 1)[-1]}")
        else:
            gone += [f"{now[old_id]['name']}.{(cols_before[c] or {}).get('name')}" for c in lost]
    if not pins and not gone:
        return []
    why = "A tool that loaded the last export for MCP knows them by their old IDs. "
    if pins:
        why += "To keep the old ID, pin it in Settings: " + "; ".join(pins[:MAX_LISTED]) + ". "
    if gone:
        why += f"Gone, or renamed beyond recognition: {_listed(gone)}. "
    n = len(pins) + len(gone)
    return [Hint("renamed-since-export", "warn",
                 f"{n} {_plural(n, 'table or column has', 'tables or columns have')} a different "
                 "ID than in the last export for MCP.", why.strip(), {"tab": "docs"})]


def _review_stale(state: ProjectState) -> list[Hint]:
    """Tables still marked reviewed whose structure changed since the last export for MCP."""
    from synthgen.docs.dictionary import marked_reviewed
    from synthgen.docs.snapshot import make_snapshot

    old = (state.exported or {}).get("tables")
    if not isinstance(old, dict) or not old:
        return []
    now = make_snapshot(state.schema, state.config, "")["tables"]
    by_name = {t.full_name: t for t in state.schema.tables.values()}
    stale = [now[i]["name"] for i in now if i in old and isinstance(old[i], dict)
             and old[i].get("shape") != now[i]["shape"]
             and marked_reviewed(state.config, by_name[now[i]["name"]])]
    if not stale:
        return []
    n = len(stale)
    return [Hint("review-stale", "warn",
                 f"{n} {_plural(n, 'table', 'tables')} changed since the last export for MCP but "
                 f"{_plural(n, 'is', 'are')} still marked reviewed.",
                 f"{_listed(stale)}. Check {_plural(n, 'it', 'them')} again on the Documentation "
                 "tab, then keep or clear the mark.", {"tab": "docs"})]


RULES = (_config_problems, _needs_generator, _pools, _links, _renames, _review_stale,
         _descriptions, _draft, _preview)


def build_hints(state: ProjectState) -> list[Hint]:
    hints = [h for rule in RULES for h in rule(state)]
    return sorted(hints, key=lambda h: SEVERITY_ORDER[h.severity])      # stable within a severity
