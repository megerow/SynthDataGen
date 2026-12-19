"""Build the JSON Schema for config files. ``synthgen config-schema --write`` refreshes the
published copy at schema/config.schema.json."""

from __future__ import annotations

import json
from pathlib import Path

from synthgen.config.generators import COMMON_PARAMS, GENERATORS
from synthgen.docs.ids import COLUMN_PART, TABLE_ID

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schema" / "config.schema.json"
# "null_value", not "null": an unquoted null in YAML parses as None, not the string.
EDGE_CASE_KINDS = ["null_value", "long_string", "unicode", "boundary_date", "boundary_number"]
DOC_TEXT_MAX = 2000   # longest description of a table or column
DOC_LABEL_MAX = 120   # longest label (a short concept name)
# Stable IDs: a table ID may carry one schema part, a column ID is one part (synthgen/docs/ids.py).
TABLE_ID_PATTERN = TABLE_ID.pattern
COLUMN_ID_PATTERN = COLUMN_PART.pattern
DISTRIBUTION_TYPES = {
    "lognormal": {"median": {"type": "number", "exclusiveMinimum": 0},
                  "p90": {"type": "number", "exclusiveMinimum": 0}},
    "uniform": {"min": {"type": "number"}, "max": {"type": "number"}},
    "normal": {"mean": {"type": "number"}, "stddev": {"type": "number", "exclusiveMinimum": 0}},
}


def _generator_branch(name: str) -> dict:
    spec = GENERATORS[name]
    properties = {"generator": {"const": name}}
    properties.update({p.name: p.schema for p in (*COMMON_PARAMS, *spec.params)})
    then: dict = {"properties": properties, "additionalProperties": False}
    required = [p.name for p in spec.params if p.required]
    if required:
        then["required"] = required
    return {"if": {"properties": {"generator": {"const": name}}, "required": ["generator"]},
            "then": then}


def _distribution_branch(kind: str, params: dict) -> dict:
    properties = {"type": {"const": kind}, **params}
    return {"if": {"properties": {"type": {"const": kind}}, "required": ["type"]},
            "then": {"properties": properties, "required": [*params],
                     "additionalProperties": False}}


def _added_schema() -> dict:
    """The ``schema.added`` section: tables and columns added on top of the DDL file."""
    from synthgen.schema.additions import TYPES

    name = {"type": "string", "pattern": "^[A-Za-z_][A-Za-z0-9_]{0,127}$"}
    column = {
        "type": "object", "required": ["name", "type"], "additionalProperties": False,
        "properties": {
            "name": {**name, "description": "Column name: letters, digits and underscores."},
            "type": {"enum": list(TYPES), "description": "A SQL type the generators understand."},
            "length": {"oneOf": [{"type": "integer", "minimum": 1, "maximum": 4000},
                                 {"const": "MAX"}],
                       "description": "Size of a text column (default 50), or MAX."},
            "precision": {"type": "integer", "minimum": 1, "maximum": 38,
                          "description": "Digits of a DECIMAL or NUMERIC column (default 18)."},
            "scale": {"type": "integer", "minimum": 0, "maximum": 38,
                      "description": "Digits after the point (default 2; 0 if only a precision)."},
            "nullable": {"type": "boolean", "description": "May be empty (default true)."},
            "default": {"type": "string",
                        "description": ("A number, a quoted string, NULL, GETDATE(), GETUTCDATE(), "
                                        "SYSDATETIME(), SYSUTCDATETIME() or NEWID().")},
            "identity": {"type": "boolean",
                         "description": "A counting whole-number column (new tables only)."},
        },
    }
    link = {
        "type": "object", "required": ["columns", "references"], "additionalProperties": False,
        "properties": {
            "columns": {"type": "array", "minItems": 1, "items": {"type": "string"}},
            "references": {
                "type": "object", "required": ["table", "columns"], "additionalProperties": False,
                "properties": {"table": {"type": "string"},
                               "columns": {"type": "array", "minItems": 1,
                                           "items": {"type": "string"}}},
            },
        },
    }
    table = {
        "type": "object", "required": ["columns"], "additionalProperties": False,
        "properties": {
            "columns": {"type": "array", "minItems": 1, "items": column},
            "primary_key": {"type": "array", "items": {"type": "string"}},
            "unique": {"type": "array",
                       "items": {"type": "array", "minItems": 1, "items": {"type": "string"}}},
            "links": {"type": "array", "items": link,
                      "description": "Foreign keys, written to the script like any other."},
        },
    }
    return {
        "type": "object", "additionalProperties": False,
        "description": ("Tables and columns added in the settings, on top of the DDL file (or "
                        "instead of it, in a project that starts blank). They behave like any "
                        "other table or column, and are written out by Download DDL."),
        "properties": {
            "tables": {"type": "object", "additionalProperties": table,
                       "description": "New tables, keyed by Name or schema.Name."},
            "columns": {"type": "object",
                        "additionalProperties": {"type": "array", "items": column},
                        "description": ("Extra columns for tables the DDL defines, keyed by table. "
                                        "Each must be nullable or have a default.")},
        },
    }


def build_config_schema() -> dict:
    column = {
        "type": "object",
        "description": "How to generate one column.",
        "required": ["generator"],
        "properties": {"generator": {"enum": sorted(GENERATORS)}},
        "allOf": [_generator_branch(n) for n in sorted(GENERATORS)],
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://synthdatagen.invalid/config.schema.json",
        "title": "SynthDataGen config",
        "description": "Configuration for one synthetic dataset. Contains no real data.",
        "type": "object",
        "required": ["version", "seed", "schema", "volumes"],
        "additionalProperties": False,
        "properties": {
            "version": {"const": 1, "description": "Config format version."},
            "seed": {"type": "integer",
                     "description": "Master seed. Same seed + config = same dataset."},
            "schema": {
                "type": "object",
                "description": "Where the database structure comes from.",
                "required": ["ddl"],
                "additionalProperties": False,
                "properties": {
                    "ddl": {"type": "string",
                            "description": "T-SQL DDL file, relative to this config."},
                    "added": _added_schema(),
                    "break_fks": {
                        "type": "array", "items": {"type": "string"},
                        "description": "Foreign-key names to fill in a second pass; use to "
                                       "break a cycle between tables. Columns must be nullable.",
                    },
                    "declared_fks": {
                        "type": "array",
                        "description": ("Parent/child links the DDL does not state as FOREIGN KEY "
                                        "constraints. They steer generation only: parents are "
                                        "generated first and each child picks an existing "
                                        "parent. They are never written to a CREATE TABLE."),
                        "items": {
                            "type": "object",
                            "required": ["table", "columns", "references"],
                            "additionalProperties": False,
                            "properties": {
                                "table": {"type": "string",
                                          "description": "The child table (Name or schema.Name)."},
                                "columns": {"type": "array", "minItems": 1,
                                            "items": {"type": "string"},
                                            "description": "Child columns holding the link."},
                                "references": {
                                    "type": "object",
                                    "required": ["table", "columns"],
                                    "additionalProperties": False,
                                    "properties": {
                                        "table": {"type": "string",
                                                  "description": "The parent table."},
                                        "columns": {"type": "array", "minItems": 1,
                                                    "items": {"type": "string"},
                                                    "description": "Parent columns, in order."},
                                    },
                                },
                                "name": {"type": "string",
                                         "description": "Optional name, for break_fks, via and "
                                                        "aggregate. Generated when absent."},
                            },
                        },
                        "examples": [[{"table": "company_contact", "columns": ["company_id"],
                                       "references": {"table": "company",
                                                      "columns": ["company_id"]}}]],
                    },
                },
            },
            "exclude_tables": {
                "type": "array", "items": {"type": "string"},
                "description": ("Tables to leave out of the project: not generated, not loaded, "
                                "not documented or drawn. Use Name or schema.Name. A table other "
                                "included tables point to can only be left out together with "
                                "those tables. The DDL is not changed, and settings kept for "
                                "an excluded table are ignored, not deleted."),
                "examples": [["RequestType_backup_2026_09_24"]],
            },
            "default_volume": {"type": "integer", "minimum": 0,
                               "description": "Row count for tables not listed in `volumes`."},
            "volumes": {
                "type": "object",
                "description": "Rows to generate per table.",
                "additionalProperties": {"type": "integer", "minimum": 0},
            },
            "load": {
                "type": "object",
                "description": "Settings for loading into a database.",
                "additionalProperties": False,
                "properties": {
                    "skip_tables": {
                        "type": "array", "items": {"type": "string"},
                        "description": ("Tables a load leaves out entirely: not created, not "
                                        "emptied, not loaded. Use Name or schema.Name. A table "
                                        "other loaded tables point to can only be skipped "
                                        "together with those tables."),
                        "examples": [["RequestType_backup_2026_09_24"]],
                    },
                },
            },
            "packs": {
                "type": "array",
                "items": {"type": "string"},
                "description": ("Domain packs: YAML files of this project's own fictional "
                                "vocabulary, text templates, and identifier formats."),
            },
            "presets": {
                "type": "object",
                "description": ("Named run settings, e.g. a small demo set. Choose one "
                                "with --preset NAME; nothing else in this file changes."),
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "description": {"type": "string"},
                        "seed": {"type": "integer",
                                 "description": "Use this seed instead of the config's."},
                        "volume_scale": {"type": "number", "exclusiveMinimum": 0,
                                         "description": "Multiply every table's row count."},
                        "volumes": {"type": "object",
                                    "description": "Exact row counts for some tables "
                                                   "(applied after volume_scale).",
                                    "additionalProperties": {"type": "integer", "minimum": 0}},
                        "edge_rate": {"type": "number", "minimum": 0, "maximum": 1,
                                      "description": "Use this edge-case rate."},
                    },
                },
            },
            "tables": {
                "type": "object",
                "description": "Per-table overrides, keyed by table name.",
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "description": {
                            "type": "string", "maxLength": DOC_TEXT_MAX,
                            "description": ("What this table holds, in plain words (fictional "
                                            "wording only, never real client or matter text). "
                                            "Used in the data dictionary and ontology."),
                        },
                        "label": {
                            "type": "string", "maxLength": DOC_LABEL_MAX,
                            "description": "Short concept name for the table, e.g. Company.",
                        },
                        "id": {
                            "type": "string", "pattern": TABLE_ID_PATTERN,
                            "description": ("Pins the table's stable ID in documentation "
                                            "exports, so it stays the same after a rename. "
                                            "Without it the ID is made from the name."),
                            "examples": ["pb.company"],
                        },
                        "reviewed": {
                            "type": "boolean",
                            "description": ("A person checked this table's concept, label, "
                                            "definition and links. Counts in documentation "
                                            "exports once an owner adopts the settings."),
                        },
                        "exclude_columns": {
                            "type": "array", "items": {"type": "string"},
                            "description": ("Columns of this table to leave out of the project: "
                                            "not generated, not written, not documented or "
                                            "drawn. Only columns the database can fill itself "
                                            "(empty or with a default) and that no key, "
                                            "constraint or rule uses. Settings for them are "
                                            "kept and ignored."),
                            "examples": [["LastModifiedBy"]],
                        },
                        "column_docs": {
                            "type": "object",
                            "description": ("Plain-word description and label per column, keyed "
                                            "by column name. Documentation only: it changes "
                                            "nothing about generation."),
                            "additionalProperties": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "description": {"type": "string", "maxLength": DOC_TEXT_MAX},
                                    "label": {"type": "string", "maxLength": DOC_LABEL_MAX},
                                    "id": {"type": "string", "pattern": COLUMN_ID_PATTERN,
                                           "description": ("Pins the column part of its stable "
                                                           "ID, kept across a rename.")},
                                },
                            },
                        },
                        "columns": {
                            "type": "object",
                            "description": "Generator per column, keyed by column name.",
                            "additionalProperties": column,
                        },
                        "rows": {
                            "type": "array",
                            "minItems": 1,
                            "description": "Fixed rows: exactly these rows, in this order, each a "
                                           "map of column to value. The table's row count is the "
                                           "length of this list (it ignores volume_scale and "
                                           "presets). Columns you leave out are generated as "
                                           "usual. Use for lookup tables.",
                            "items": {
                                "type": "object",
                                "additionalProperties": {
                                    "type": ["string", "number", "boolean", "null"]},
                            },
                        },
                    },
                },
            },
            "distributions": {
                "type": "object",
                "description": "Named distributions, referenced from generators. Use cleared, "
                               "aggregate figures only (ranges, medians, percentiles).",
                "additionalProperties": {
                    "type": "object",
                    "required": ["type"],
                    "properties": {"type": {"enum": sorted(DISTRIBUTION_TYPES)}},
                    "allOf": [_distribution_branch(k, v)
                              for k, v in sorted(DISTRIBUTION_TYPES.items())],
                },
            },
            "rules": {
                "type": "array",
                "description": "Row-level business rules every generated row must satisfy.",
                "items": {
                    "type": "object",
                    "required": ["name", "table", "expression"],
                    "additionalProperties": False,
                    "properties": {
                        "name": {"type": "string", "description": "Unique rule name."},
                        "table": {"type": "string"},
                        "expression": {
                            "type": "string",
                            "description": "T-SQL predicate over this table's columns, as in a "
                                           "CHECK constraint.",
                            "examples": ["closed_on IS NULL OR closed_on >= opened_on"],
                        },
                        "description": {"type": "string"},
                        "via": {
                            "type": "object",
                            "description": (
                                "Parent rows this rule can read: alias -> name of a foreign "
                                "key on `table`. The expression then uses `alias.column`."
                            ),
                            "additionalProperties": {"type": "string"},
                        },
                    },
                },
            },
            "edge_cases": {
                "type": "object",
                "description": "Deliberately awkward values injected into a share of rows.",
                "additionalProperties": False,
                "properties": {
                    "rate": {"type": "number", "minimum": 0, "maximum": 1,
                             "description": "Share of eligible values replaced."},
                    "kinds": {"type": "array", "uniqueItems": True,
                              "items": {"enum": EDGE_CASE_KINDS}},
                },
            },
            "safety": {
                "type": "object",
                "description": "Additive only. Built-in safety settings cannot be changed here.",
                "additionalProperties": False,
                "properties": {
                    "extra_denylist_files": {
                        "type": "array", "items": {"type": "string"},
                        "description": "Extra files of terms that must never appear in output.",
                    }
                },
            },
        },
    }


def render() -> str:
    return json.dumps(build_config_schema(), indent=2, sort_keys=False) + "\n"


def write_published_schema() -> Path:
    SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCHEMA_PATH.write_text(render(), encoding="utf-8", newline="\n")
    return SCHEMA_PATH
