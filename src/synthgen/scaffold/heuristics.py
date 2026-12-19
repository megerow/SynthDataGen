"""Guess a generator for a column from its name and type.

These are suggestions for a starter config, not facts: the report says which columns were guessed,
and the user is expected to read and adjust the result. A guess must always be *valid* (suit the
column type and length) even when it is not the best choice.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from synthgen.config.generators import type_category
from synthgen.schema.model import MAX_LENGTH, Column, Table

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def words(name: str) -> list[str]:
    """``AccountName`` / ``account_name`` / ``account-name`` -> ['account', 'name']."""
    return [w.lower() for w in re.split(r"[^A-Za-z0-9]+", _CAMEL.sub("_", name)) if w]


def _gender_labels_for(length: int | None) -> dict[str, Any]:
    """A column too short for Male and Female gets the one-letter labels M and F."""
    return {"male": "M", "female": "F"} if length is not None and length < 6 else {}


def _gender_param(table: Table, column: Column) -> dict[str, Any]:
    """``gender: <column>`` when the table has a text gender or sex column other than this one."""
    for other in table.columns:
        words_ = words(other.name)
        if (other.name != column.name and words_ and words_[-1] in {"gender", "sex"}
                and type_category(other.data_type) == "text"):
            return {"gender": other.name}
    return {}


def _name_params(table: Table, column: Column) -> dict[str, Any]:
    """``first_name`` and ``last_name`` settings when the table has both kinds of text column."""
    found: dict[str, str] = {}
    for other in table.columns:
        ws = words(other.name)
        wset = set(ws)
        if (other.name == column.name or type_category(other.data_type) != "text"
                or "middle" in wset or not ws):
            continue
        if wset & {"firstname", "forename", "givenname"} or (
                ws[-1] == "name" and wset & {"first", "given", "forename"}):
            found.setdefault("first_name", other.name)
        elif wset & {"lastname", "surname", "familyname"} or (
                ws[-1] == "name" and wset & {"last", "family", "surname"}):
            found.setdefault("last_name", other.name)
    return found if len(found) == 2 else {}


def snake(name: str) -> str:
    return "_".join(words(name))


@dataclass(frozen=True)
class Suggestion:
    generator: str
    params: dict[str, Any]
    reason: str


_PERSON_TABLES = {"contact", "person", "employee", "user", "timekeeper", "attorney", "lawyer",
                  "inventor", "author", "staff", "member", "customer"}
_START = {"created", "opened", "start", "started", "begin", "effective", "issued", "hired",
          "posted", "work", "checked", "assigned", "filed", "ordered", "registered", "date"}
_END = {"closed", "end", "ended", "left", "due", "expired", "terminated", "completed", "finished"}
_TEXT_LONG = {"description", "notes", "note", "comment", "comments", "narrative", "summary",
              "details", "detail", "remarks", "remark", "abstract", "text", "body", "content",
              "message"}


def _length(column: Column) -> int | None:
    if column.length is None:
        return None
    return None if column.length == MAX_LENGTH else column.length


def _pattern(column: Column) -> Suggestion | None:
    letters = "".join(w[0] for w in words(column.name))[:3].upper() or "ID"
    prefix = letters + "-"
    room = _length(column)
    width = 6 if room is None else min(6, room - len(prefix))
    if width < 3:
        return None
    return Suggestion("pattern", {"pattern": f"{prefix}{{n:0{width}d}}"},
                      "identifier-style column: counter with a prefix")


_BINARY_WORDS = {"binary", "data", "content", "file", "blob", "bytes", "body", "document"}


def _binary_columns(table: Table) -> list[Column]:
    return [c for c in table.columns if type_category(c.data_type) == "binary"]


def _pairs_with_binary(table: Table, prefix: list[str]) -> bool:
    """Is there a binary column named like ``<prefix> binary``? (ProcessedBinary / ProcessedName)"""
    for column in _binary_columns(table):
        ws = words(column.name)
        if ws[:-1] == prefix and ws[-1:] and ws[-1] in _BINARY_WORDS:
            return True
    return False


def _file_name_column(table: Table, ws: list[str]) -> str | None:
    """The text column that names the file a binary column holds, if the table has one."""
    texts = [c for c in table.columns if type_category(c.data_type) == "text"]
    same = [c for c in texts
            if words(c.name)[-1:] == ["name"] and words(c.name)[:-1] == ws[:-1]]
    named = [c for c in texts
             if "file" in words(c.name) and words(c.name)[-1] in {"name", "filename"}]
    found = same or named
    return found[0].name if found else None


def suggest(table: Table, column: Column, *, is_key: bool, start_column: str | None
            ) -> Suggestion | None:
    """A generator for ``column``, or None to leave the engine's default."""
    ws = words(column.name)
    wset = set(ws)
    last = ws[-1] if ws else ""
    category = type_category(column.data_type)
    table_words = set(words(table.name))

    if category == "binary":
        if _length(column) is not None:
            return None                  # a small fixed size: the samples would not fit
        follow = _file_name_column(table, ws)
        params = {"follow": follow} if follow else {}
        why = (f"a file column; each row gets a sample file matching the name in {follow}" if follow
               else "a file column; each row gets a sample file")
        return Suggestion("sample_file", params, why)

    if category == "text":
        length = _length(column)
        if last == "name" and _pairs_with_binary(table, ws[:-1]):
            return Suggestion("filename", {}, "the name of the file held in the column next to it")
        if "email" in wset or "mail" in wset:
            linked = _name_params(table, column)
            why = ("name suggests an email address, built from the row's first and last name"
                   if linked else "name suggests an email address")
            return Suggestion("email", linked, why)
        if wset & {"phone", "fax", "mobile", "tel", "telephone"}:
            return Suggestion("phone", {}, "name suggests a phone number")
        if wset & {"city", "town"}:
            return Suggestion("city_name", {}, "name suggests a city")
        if "country" in wset and length is not None and length <= 3:
            return Suggestion("country_code", {}, "name suggests a country code")
        if wset & {"billing", "task", "activity"} and last == "code":
            return Suggestion("billing_code", {}, "name suggests a billing/task code")
        if "filename" in wset or ("file" in wset and last in {"name", "filename"}):
            return Suggestion("filename", {}, "name suggests a file name")
        if last in {"gender", "sex"}:
            return Suggestion("gender", _gender_labels_for(length), "name suggests a gender")
        linked = _gender_param(table, column)
        if "middle" in wset and last in {"initial", "init", "mi"}:
            return Suggestion("given_name", {"initial": True, **linked},
                              "name suggests a middle initial")
        if wset & {"firstname", "forename", "givenname", "middlename"} or (
                last == "name" and wset & {"first", "middle", "given", "forename"}):
            return Suggestion("given_name", dict(linked), "name suggests a first or middle name")
        if wset & {"lastname", "surname", "familyname"} or (
                last == "name" and wset & {"last", "family", "surname"}):
            return Suggestion("last_name", {}, "name suggests a surname")
        if last == "name":
            if wset & {"company", "organization", "organisation", "org", "firm", "employer",
                       "vendor", "supplier", "client", "customer", "account", "business"} \
                    and not table_words & _PERSON_TABLES:
                return Suggestion("company_name", {}, "name suggests an organization")
            if wset & {"full", "contact", "person", "employee", "user", "owner", "author",
                       "inventor", "attorney", "lawyer", "timekeeper"} \
                    or table_words & _PERSON_TABLES:
                return Suggestion("person_name", {}, "name suggests a person")
            return Suggestion("company_name", {}, "a generic 'name' column; organization guessed")
        if (last in {"title", "subject"}) and (length is None or length >= 20):
            return Suggestion("matter_title", {}, "name suggests a short title")
        if wset & _TEXT_LONG and (length is None or length >= 80):
            return Suggestion("text", {"template": "generic"}, "long free-text column")
        if is_key or last in {"code", "number", "no", "ref", "reference", "id", "key"}:
            return _pattern(column)
        return None

    if category in {"decimal", "float"}:
        scale = column.scale if column.scale is not None else 2
        if "hours" in wset or "hrs" in wset:
            return Suggestion("decimal_range", {"min": 0.1, "max": 10, "scale": min(scale, 1)},
                              "name suggests hours")
        if wset & {"percent", "pct", "ratio", "share"}:
            return Suggestion("decimal_range", {"min": 0, "max": 1, "scale": scale},
                              "name suggests a ratio")
        if wset & {"amount", "total", "balance", "price", "rate", "fee", "cost", "salary",
                   "value", "charge"}:
            return Suggestion("decimal_range", {"min": 10, "max": 10000, "scale": scale},
                              "name suggests a money amount")
        return None

    if category in {"date", "datetime"}:
        if wset & _END and start_column:
            return Suggestion("date_offset", {"from": start_column, "min_days": 1,
                                              "max_days": 730},
                              f"ends some time after {start_column}")
        return Suggestion("date_range", {"start": "2018-01-01", "end": "2025-06-30"},
                          "a date within the last several years")

    if category == "integer":
        if wset & {"count", "qty", "quantity"} or "number" in wset and "of" in wset:
            return Suggestion("int_range", {"min": 1, "max": 20}, "name suggests a count")
        if "year" in wset:
            return Suggestion("int_range", {"min": 2000, "max": 2025}, "name suggests a year")
        return None

    if category == "bool":
        return Suggestion("boolean", {"true_probability": 0.5}, "yes/no column")
    return None


def start_date_column(table: Table) -> str | None:
    """The column other dates in this table should come after, if there is an obvious one."""
    dates = [c for c in table.columns if type_category(c.data_type) in {"date", "datetime"}]
    named = [c for c in dates if set(words(c.name)) & _START and not set(words(c.name)) & _END]
    if named:
        return named[0].name
    # otherwise the first date that does not itself look like an end date
    plain = [c for c in dates if not set(words(c.name)) & _END]
    return plain[0].name if plain else None
