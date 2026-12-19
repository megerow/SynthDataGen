"""Example queries: question-and-SQL pairs in a project's ``queries/`` folder.

Each pair is one ``.sql`` file. It starts with comment lines that name its facts, then the SQL::

    -- question: Which clients have unpaid invoices?
    -- dialect: tsql
    -- note: Rounds without an amount are excluded.
    SELECT ...

``question`` is needed for a pair to be used. ``dialect`` is ``tsql`` (the default) or ``sqlite``.
``note`` is optional. ``proc``, ``params``, ``columns`` and ``may_be_empty`` (from the CashBot
example) are kept as they are. Other comment lines in the header are ignored.

A pair is used only when it passes every check: it is one read-only query that parses in its
dialect, every table it names is in the schema, it is within the caps, and nothing in it matches
the leak check. A pair that fails is reported, with its problem, and left out. The text of a pair
is user-written: it is never sent to the AI assistant.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from synthgen.docs import ids
from synthgen.safety import SafetySettings
from synthgen.schema.model import Schema

QUERY_DIR = "queries"
NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}")          # the file name's stem
FILE_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}\.sql")  # use fullmatch
MAX_EXAMPLES = 100
MAX_SQL_CHARS = 4000
MAX_TEXT_CHARS = 300             # question and note
MAX_FILE_BYTES = 16 * 1024
DIALECTS = {"tsql": "T-SQL", "sqlite": "SQLite"}
HEADER_KEYS = ("question", "dialect", "note", "proc", "params", "columns", "may_be_empty")
_HEADER = re.compile(r"^--\s*([a-z_]+):\s?(.*)$")


class ExampleError(ValueError):
    """A pair that cannot be used. The message never quotes the pair's text."""


@dataclass(frozen=True)
class Example:
    """One checked question-and-SQL pair."""
    name: str                    # the file name without .sql
    id: str                      # stable ID (see docs/ids.py)
    question: str
    sql: str
    dialect: str                 # a key of DIALECTS
    note: str = ""
    tables: list[str] = field(default_factory=list)      # schema full names, sorted
    extra: dict[str, str] = field(default_factory=dict)  # proc, params, columns, may_be_empty
    sha256: str = ""             # of the file's bytes


@dataclass(frozen=True)
class Problem:
    """A pair that was left out, and why."""
    name: str
    message: str


@dataclass(frozen=True)
class ExampleSet:
    examples: list[Example]
    problems: list[Problem]


def split(text: str) -> tuple[dict[str, str], str]:
    """The header fields and the SQL of a pair's text. The header is the leading run of
    ``--`` comment lines; only known keys are kept."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    fields: dict[str, str] = {}
    body_start = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            if fields:                      # a blank line ends a header that has begun
                body_start = i
                break
            continue
        if not stripped.startswith("--"):
            body_start = i
            break
        match = _HEADER.match(stripped)
        if match and match.group(1) in HEADER_KEYS and match.group(1) not in fields:
            fields[match.group(1)] = match.group(2).strip()
        body_start = i + 1
    return fields, "\n".join(lines[body_start:]).strip()


WRITE_ORDER = ("question", "dialect", "proc", "params", "columns", "note", "may_be_empty")
EXTRA_KEYS = ("proc", "params", "columns", "may_be_empty")


def render(fields: dict[str, str], sql: str) -> str:
    """A pair's text from its fields and SQL: the header lines in a fixed order (an empty question,
    dialect or note left out; an empty extra kept, as ``-- params:`` means "none"), then the
    SQL, ending in a newline. ``split`` reads it back to the same fields and SQL.

    Raises:
        ExampleError: If a field is unknown, or the text would not read back the same (for
            example, SQL that starts with a comment line that looks like a header line).
    """
    unknown = sorted(set(fields) - set(HEADER_KEYS))
    if unknown:
        raise ExampleError(f"unknown field(s): {', '.join(_safe(k) for k in unknown)}")
    clean = {k: " ".join(str(fields[k]).split()) for k in WRITE_ORDER if k in fields}
    clean = {k: v for k, v in clean.items() if v or k in EXTRA_KEYS}   # "params:" = none
    body = sql.replace("\r\n", "\n").replace("\r", "\n").strip()
    text = "".join(f"-- {k}: {v}\n" for k, v in clean.items()) + body + "\n"
    if split(text) != (clean, body):
        raise ExampleError("the SQL must not start with a comment line; put notes in the note "
                           "field")
    return text


def _schema_names(schema: Schema) -> dict[str, str]:
    """Map every way a query may name a table (lower case) to the table's full name."""
    out: dict[str, str] = {}
    for table in schema.tables.values():
        out.setdefault(table.full_name.lower(), table.full_name)
        out.setdefault(table.name.lower(), table.full_name)
        if table.schema is None:
            out.setdefault(f"dbo.{table.name}".lower(), table.full_name)
    return out


def tables_used(sql: str, dialect: str, schema: Schema) -> list[str]:
    """The schema tables a query reads, sorted.

    Raises:
        ExampleError: If the SQL is not one read-only query that parses, or names a table the
            schema does not have.
    """
    try:
        trees = [t for t in sqlglot.parse(sql, read=dialect) if t is not None]
    except SqlglotError:
        raise ExampleError(f"the SQL does not parse as {DIALECTS[dialect]}") from None
    if len(trees) != 1:
        raise ExampleError("a pair holds exactly one query")
    tree = trees[0]
    if not isinstance(tree, exp.Query) or any(
            isinstance(n, (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop,
                           exp.Alter, exp.Command, exp.Into)) for n in tree.walk()):
        raise ExampleError("the SQL must be one read-only query (SELECT or WITH)")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    known = _schema_names(schema)
    found: set[str] = set()
    for table in tree.find_all(exp.Table):
        if not table.name or isinstance(table.this, exp.Func):
            continue                                    # a table-valued function
        name = table.name.lower()
        if not table.db and name in ctes:
            continue
        key = f"{table.db}.{name}".lower() if table.db else name
        if key not in known:
            raise ExampleError(f"it names a table the schema does not have ({_safe(key)})")
        found.add(known[key])
    return sorted(found, key=lambda n: (n.casefold(), n))


def _safe(name: str) -> str:
    """A table name for a message: letters, digits and . _ only (it is shown back)."""
    return re.sub(r"[^A-Za-z0-9_.]", "?", name)[:80]


def check(name: str, text: str, schema: Schema, settings: SafetySettings | None = None,
          *, ident: str = "", sha256: str = "") -> Example:
    """Check one pair and return it.

    Raises:
        ExampleError: For the first problem found. The message names the problem, never the
            pair's text.
    """
    if not NAME_PATTERN.fullmatch(name or ""):
        raise ExampleError("a pair's name starts with a letter or digit and uses letters, digits, "
                           "'-' and '_' (at most 60 characters)")
    fields, sql = split(text)
    question = " ".join(fields.get("question", "").split())
    note = " ".join(fields.get("note", "").split())
    dialect = (fields.get("dialect") or "tsql").lower()
    if not question:
        raise ExampleError("it has no question (a '-- question:' line)")
    if len(question) > MAX_TEXT_CHARS or len(note) > MAX_TEXT_CHARS:
        raise ExampleError(f"the question and the note are limited to {MAX_TEXT_CHARS} characters")
    if dialect not in DIALECTS:
        raise ExampleError(f"the dialect must be one of: {', '.join(DIALECTS)}")
    if not sql:
        raise ExampleError("it has no SQL")
    if len(sql) > MAX_SQL_CHARS:
        raise ExampleError(f"the SQL is limited to {MAX_SQL_CHARS} characters")
    if settings is not None and settings.find("\n".join((question, note, sql))):
        raise ExampleError("it matches the blocked-terms list or looks like a real identifier")
    tables = tables_used(sql, dialect, schema)
    extra = {k: " ".join(fields[k].split())[:MAX_TEXT_CHARS]
             for k in ("proc", "params", "columns", "may_be_empty") if k in fields}
    return Example(name=name, id=ident or ids.part(name), question=question, sql=sql,
                   dialect=dialect, note=note, tables=tables, extra=extra, sha256=sha256)


def files(project_dir: Path) -> list[Path]:
    """The pair files of a project, sorted by name (links and odd names are skipped)."""
    folder = project_dir / QUERY_DIR
    if not folder.is_dir() or folder.is_symlink():
        return []
    return sorted((p for p in folder.iterdir()
                   if p.is_file() and not p.is_symlink() and FILE_NAME_PATTERN.fullmatch(p.name)),
                  key=lambda p: (p.name.casefold(), p.name))


def example_ids(names: Iterable[str]) -> dict[str, str]:
    """Each pair's stable ID: its name as an ID part, with ``~n`` when two would clash."""
    return ids.assign(names, {}, ids.part)


def load(project_dir: Path, schema: Schema, settings: SafetySettings | None = None
         ) -> ExampleSet:
    """Every pair of a project, checked. Pairs past ``MAX_EXAMPLES`` are left out."""
    paths = files(project_dir)
    idents = example_ids(p.stem for p in paths)
    examples: list[Example] = []
    problems: list[Problem] = []
    for index, path in enumerate(paths):
        name = path.stem
        if index >= MAX_EXAMPLES:
            problems.append(Problem(name, f"a project uses at most {MAX_EXAMPLES} pairs"))
            continue
        try:
            data = path.read_bytes()
            if len(data) > MAX_FILE_BYTES:
                raise ExampleError(f"the file is over {MAX_FILE_BYTES // 1024} KB")
            text = data.decode("utf-8-sig")
            examples.append(check(name, text, schema, settings, ident=idents[name],
                                  sha256=hashlib.sha256(data).hexdigest()))
        except UnicodeDecodeError:
            problems.append(Problem(name, "the file is not UTF-8 text"))
        except OSError:
            problems.append(Problem(name, "the file cannot be read"))
        except ExampleError as exc:
            problems.append(Problem(name, str(exc)))
    return ExampleSet(examples, problems)


def in_scope(examples: Iterable[Example], tables: Iterable[str]) -> list[Example]:
    """The pairs whose tables are all in ``tables``."""
    chosen = set(tables)
    return [e for e in examples if set(e.tables) <= chosen]
