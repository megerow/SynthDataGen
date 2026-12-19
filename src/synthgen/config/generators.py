"""Catalogue of column generators available in config files.

This is the single source of truth for the published JSON Schema (editor autocomplete) and
for semantic validation (parameter checks, type compatibility). Implementations are added in
the generator tasks; a name listed here means the config format accepts it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Param:
    name: str
    schema: dict  # JSON Schema fragment for the value
    required: bool = False


@dataclass(frozen=True)
class GeneratorSpec:
    name: str
    description: str
    categories: frozenset[str]  # column type categories the generator can fill
    params: tuple[Param, ...] = ()
    use_for: str = ""                      # when to use it (see generator_reference.py)
    needs: str = ""                        # what it depends on, if it cannot work alone
    example: dict[str, Any] | None = None  # a complete column setting that is valid as it stands


_ALL = frozenset({"integer", "decimal", "float", "text", "date", "datetime", "bool",
                  "guid", "binary"})
_TEXT = frozenset({"text"})
_DIST = Param("distribution", {"type": "string",
                               "description": "Name of an entry under `distributions`."})


# Accepted by every generator.
COMMON_PARAMS: tuple[Param, ...] = (
    Param("null_rate", {"type": "number", "minimum": 0, "maximum": 1, "default": 0,
                        "description": "Share of rows set to NULL. Only for nullable columns."}),
    Param("via", {"type": "object", "additionalProperties": {"type": "string"},
                  "description": "Parent rows this generator can read: alias -> name of a foreign "
                                 "key on this table (used by `match` and parent-relative dates)."}),
)


def _num(description: str) -> dict:
    return {"type": "number", "description": description}


_SPECS: dict[str, GeneratorSpec] = {
    spec.name: spec
    for spec in [
        GeneratorSpec("sequence", "Increasing integers: start, start+step, ...",
                      frozenset({"integer"}), (
            Param("start", {"type": "integer", "default": 1, "description": "The first number."}),
            Param("step", {"type": "integer", "default": 1,
                           "description": "How much each row adds to the one before."}),
        )),
        GeneratorSpec("constant", "The same value in every row.", _ALL, (
            Param("value", {"description": "The constant value."}, required=True),
        )),
        GeneratorSpec("int_range", "Random integer between min and max (inclusive).",
                      frozenset({"integer"}), (
            Param("min", {"type": "integer", "description": "Lowest value."}, required=True),
            Param("max", {"type": "integer", "description": "Highest value (included)."},
                  required=True),
            _DIST,
        )),
        GeneratorSpec("decimal_range", "Random decimal between min and max.",
                      frozenset({"decimal", "float"}), (
            Param("min", _num("Lowest value."), required=True),
            Param("max", _num("Highest value."), required=True),
            Param("scale", {"type": "integer", "minimum": 0, "maximum": 10, "default": 2,
                            "description": "Digits after the decimal point."}),
            _DIST,
        )),
        GeneratorSpec("date_range", "Random date between start and end (YYYY-MM-DD).",
                      frozenset({"date", "datetime"}), (
            Param("start", {"type": "string", "format": "date",
                            "description": "The earliest date (YYYY-MM-DD)."}, required=True),
            Param("end", {"type": "string", "format": "date",
                          "description": "The latest date (YYYY-MM-DD)."}, required=True),
        )),
        GeneratorSpec("date_offset", "A date some days after (or before) another date: a column "
                      "of this table, or a parent's column through a `via` alias.",
                      frozenset({"date", "datetime"}), (
            Param("from", {"type": "string",
                           "description": "Source date: a column name, or alias.column.",
                           "examples": ["opened_on", "client.opened_on"]}, required=True),
            Param("min_days", {"type": "integer", "default": 0,
                               "description": "Fewest days after the source date "
                                              "(negative for before)."}),
            Param("max_days", {"type": "integer", "default": 365,
                               "description": "Most days after the source date."}),
            Param("not_after", {"type": "string", "format": "date",
                                "description": "Latest allowed date (e.g. today)."}),
            _DIST,
        )),
        GeneratorSpec("aggregate", "A value computed from this row's child rows once they "
                      "exist, e.g. an invoice total equal to the sum of its lines.",
                      frozenset({"integer", "decimal", "float"}), (
            Param("function", {"enum": ["sum", "count", "min", "max", "avg"],
                               "description": "How to combine the child rows."}, required=True),
            Param("table", {"type": "string", "description": "The child table."}, required=True),
            Param("fk", {"type": "string",
                         "description": "Name of the foreign key on the child table that points "
                                        "at this table."}, required=True),
            Param("expression", {"type": "string",
                                 "description": "What to aggregate, over the child's columns "
                                                "(e.g. hours * rate). Not needed for count.",
                                 "examples": ["amount", "hours * rate"]}),
            Param("empty", {"enum": ["zero", "null_value"], "default": "zero",
                            "description": "Value for a row with no children."}),
        )),
        GeneratorSpec("choice", "Pick from a list of values, or from a map of value to weight.",
                      frozenset({"text", "integer", "decimal"}), (
            Param("values", {
                "description": "A list of values (equal odds) or a map of value to positive "
                               "weight. Give this or `values_file`.",
                "anyOf": [
                    {"type": "array", "minItems": 1},
                    {"type": "object", "minProperties": 1,
                     "additionalProperties": {"type": "number", "exclusiveMinimum": 0}},
                ],
            }),
            Param("values_file", {
                "type": "string", "pattern": r"^lists/[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.txt$",
                "description": "A text file in the project's lists folder, one value per line "
                               "(a trailing number after a tab or comma is a weight). For a text "
                               "column. Give this or `values`.",
                "examples": ["lists/job_titles.txt"]}),
        )),
        GeneratorSpec("listed", "Fixed values: row 1 gets the first value, row 2 the second, "
                      "and so on.",
                      frozenset({"integer", "decimal", "float", "text", "date", "datetime", "bool",
                                 "guid"}), (
            Param("values", {"type": "array", "minItems": 1,
                             "description": "The values, one per row, in order. The table needs "
                                            "no more rows than there are values. Dates are "
                                            "written YYYY-MM-DD."}, required=True),
        )),
        GeneratorSpec("boolean", "True/false (1/0) with a given probability of true.",
                      frozenset({"bool", "integer"}), (
            Param("true_probability", {"type": "number", "minimum": 0, "maximum": 1,
                                       "default": 0.5,
                                       "description": "The chance of true, from 0 to 1."}),
        )),
        GeneratorSpec("pattern", "Identifier from a format (`pattern`) or a pack's named format "
                      "(`ref`); {n} or {n:06d} is a row counter.",
                      _TEXT, (
            Param("pattern", {"type": "string", "examples": ["C-{n:06d}"]}),
            Param("ref", {"type": "string",
                          "description": "Name of an identifier pattern defined by a pack."}),
        )),
        GeneratorSpec("foreign_key", "Pick an existing parent row (default for FK columns).",
                      _ALL, (
            _DIST,
            Param("match", {"type": "string",
                            "description": "Only pick parents satisfying this condition. The "
                                           "candidate parent is `candidate`; other parents come "
                                           "from `via` aliases; bare names are this table's "
                                           "columns.",
                            "examples": ["candidate.client_id = invoice.client_id"]}),
        )),
        GeneratorSpec("uuid", "Random-looking GUID (deterministic for a given seed).",
                      frozenset({"guid", "text"})),
        GeneratorSpec("filename", "Fictional file name with an extension, e.g. "
                      "Corvan-Biologics_Agreement_000012.pdf (every name is different).", _TEXT, (
            Param("extension", {"type": "string", "examples": ["pdf"],
                                "description": "Use this one file type for every name, e.g. "
                                               "pdf (no dot)."}),
            Param("extensions", {"type": "array", "items": {"type": "string"}, "minItems": 1,
                                 "description": "Several file types, picked at random, without "
                                                "the dot. Default: pdf, docx, xlsx, txt.",
                                 "examples": [["pdf", "docx"]]}),
        )),
        GeneratorSpec("sample_file", "Bytes of a fictional sample file (PDF, Word, Excel, "
                      "image...) for a binary column. With `follow`, the type matches the file "
                      "name in "
                      "another column of the same row.", frozenset({"binary"}), (
            Param("types", {"type": "array", "minItems": 1,
                            "items": {"enum": ["pdf", "docx", "xlsx", "txt", "csv", "rtf", "eml",
                                               "png", "jpg", "gif", "bmp"]},
                            "description": "File types to use, picked at random (for example "
                                           "[\"pdf\", \"xlsx\"]). Default: every sample.",
                            "examples": [["pdf", "xlsx"]]}),
            Param("samples", {"type": "array", "minItems": 1, "items": {"type": "string"},
                              "description": "Use these named samples instead of choosing by "
                                             "type."}),
            Param("tags", {"type": "array", "minItems": 1, "items": {"type": "string"},
                           "description": "Use only samples that have at least one of these tags "
                                          "(for example [\"memo\"], or [\"project\"] for this "
                                          "project's own files). Tags are set when a sample is "
                                          "added; built-in, shared and project also work as tags.",
                           "examples": [["memo"], ["project"]]}),
            Param("follow", {"type": "string",
                             "description": "A text column of the same table holding a file name. "
                                            "Each row gets a sample of the type its extension "
                                            "names, so a .pdf name always gets PDF bytes."}),
        )),
        GeneratorSpec("person_name", "Fictional person name.", _TEXT),
        GeneratorSpec("gender", "Male or Female (labels settable). A given_name column can follow "
                      "it, so a row's name matches its gender.", _TEXT, (
            Param("male", {"type": "string", "default": "Male",
                           "description": "Label for male rows, for example M."}),
            Param("female", {"type": "string", "default": "Female",
                             "description": "Label for female rows, for example F."}),
            Param("male_share", {"type": "number", "minimum": 0, "maximum": 1, "default": 0.5,
                                 "description": "Share of rows that are male (0 to 1)."}),
        )),
        GeneratorSpec("given_name", "One fictional given name, for a first-name or middle-name "
                      "column.", _TEXT, (
            Param("gender", {"type": "string",
                             "description": "A column of this table that uses the `gender` "
                                            "generator. The name then matches that column's "
                                            "value in the same row.",
                             "examples": ["gender"]}),
            Param("initial", {"type": "boolean", "default": False,
                              "description": "Return only the first letter, as one capital "
                                             "letter (for a middle-initial column)."}),
        )),
        GeneratorSpec("last_name", "One fictional surname.", _TEXT),
        GeneratorSpec("company_name", "Fictional organization name.", _TEXT),
        GeneratorSpec("email", "Email address in a reserved domain, optionally built from the "
                      "row's first and last name columns.", _TEXT, (
            Param("domain", {"type": "string", "default": "example.com",
                             "description": "The domain after the @. Keep it a reserved one."}),
            Param("first_name", {"type": "string",
                                 "description": "A text column of this table holding the first "
                                                "name. Give this and `last_name` to build the "
                                                "address from the row's own names.",
                                 "examples": ["first_name"]}),
            Param("last_name", {"type": "string",
                                "description": "A text column of this table holding the last "
                                               "name. Give this and `first_name` together.",
                                "examples": ["last_name"]}),
            Param("first_chars", {"type": "integer", "minimum": 1,
                                  "description": "Use only the first N characters of the first "
                                                 "name (1 gives j). Default: all of it."}),
            Param("last_chars", {"type": "integer", "minimum": 1,
                                 "description": "Use only the first N characters of the last "
                                                "name. Default: all of it."}),
            Param("format", {"enum": ["first.last", "first_last", "first-last", "firstlast",
                                      "last.first", "last_first", "lastfirst"],
                             "default": "first.last",
                             "description": "The order and separator of the two name parts."}),
        )),
        GeneratorSpec("phone", "Phone number in the reserved 555-01xx range.", _TEXT),
        GeneratorSpec("matter_title", "Fictional matter title.", _TEXT),
        GeneratorSpec("billing_code", "Task/activity billing code.", _TEXT),
        GeneratorSpec("city_name", "Fictional city name.", _TEXT),
        GeneratorSpec("country_code", "Two-letter country code.", _TEXT),
        GeneratorSpec("office_name", "Fictional office name, e.g. '<city> Office'.", _TEXT),
        GeneratorSpec("practice_area", "Practice area name (a fixed list; use with UNIQUE "
                                       "columns only up to the list size).", _TEXT),
        GeneratorSpec("text", "Free text from a template or an AI text pool.", _TEXT, (
            Param("mode", {"enum": ["template", "pool"], "default": "template",
                           "description": "template (the default) or pool (an approved AI "
                                          "text pool)."}),
            Param("template", {"type": "string",
                               "description": "Template name (mode: template)."}),
            Param("pool", {"type": "string",
                           "description": "Text pool name (mode: pool)."}),
        )),
    ]
}

def _with_reference(specs: dict[str, GeneratorSpec]) -> dict[str, GeneratorSpec]:
    from dataclasses import replace

    from synthgen.config.generator_reference import REFERENCE

    return {name: replace(spec, **REFERENCE.get(name, {})) for name, spec in specs.items()}


GENERATORS: dict[str, GeneratorSpec] = _with_reference(_SPECS)

_TYPE_CATEGORY = {
    **dict.fromkeys(["INT", "BIGINT", "SMALLINT", "TINYINT"], "integer"),
    "BIT": "bool",
    **dict.fromkeys(["DECIMAL", "NUMERIC", "MONEY", "SMALLMONEY"], "decimal"),
    **dict.fromkeys(["FLOAT", "REAL", "DOUBLE"], "float"),
    **dict.fromkeys(["CHAR", "VARCHAR", "NCHAR", "NVARCHAR", "TEXT", "NTEXT", "XML"], "text"),
    "DATE": "date",
    **dict.fromkeys(["DATETIME", "DATETIME2", "SMALLDATETIME", "DATETIMEOFFSET",
                     "TIMESTAMP", "TIMESTAMPTZ", "TIME"], "datetime"),
    **dict.fromkeys(["UNIQUEIDENTIFIER", "UUID"], "guid"),
    **dict.fromkeys(["BINARY", "VARBINARY", "IMAGE", "BLOB"], "binary"),
}


def type_category(data_type: str) -> str | None:
    """Coarse category for a SQL type, or None if unrecognized."""
    return _TYPE_CATEGORY.get(data_type.upper())
