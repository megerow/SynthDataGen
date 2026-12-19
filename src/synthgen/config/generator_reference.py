# ruff: noqa: E501  (this file is prose: one long line per sentence reads better than wrapped strings)
"""The reference text for each column generator: when to use it, what it depends on, and an example.

This is the single source for the user guide's generator section (``scripts/build_generator_reference.py``),
for the line and example shown under a generator in Settings > Columns, and for the Generator reference
page. A test fails when a generator has no entry here, or when an example is not a valid setting.

Examples are placeholders only: reserved or clearly fictional values (``example.com``, ``C-{n:06d}``,
invented names). ``needs`` is set for a generator that cannot work on its own (it reads child rows, a
parent row, sample files or a text pool); it is shown beside the example.
"""

from __future__ import annotations

from typing import Any

REFERENCE: dict[str, dict[str, Any]] = {
    "sequence": {
        "use_for": "Numbers that count up from a start (1, 2, 3, ...), such as an ID you want to be in order.",
        "example": {"generator": "sequence", "start": 1000, "step": 1},
    },
    "constant": {
        "use_for": "A column that is the same in every row, such as a status or a currency code.",
        "example": {"generator": "constant", "value": "USD"},
    },
    "int_range": {
        "use_for": "Whole numbers that vary between limits: quantities, counts, scores, ages.",
        "example": {"generator": "int_range", "min": 1, "max": 100},
    },
    "decimal_range": {
        "use_for": "Amounts, rates and measurements between limits. `scale` sets the decimal places.",
        "example": {"generator": "decimal_range", "min": 50, "max": 900, "scale": 2},
    },
    "date_range": {
        "use_for": "Dates that are not tied to another date: opened, created, signed or received dates.",
        "example": {"generator": "date_range", "start": "2020-01-01", "end": "2025-12-31"},
    },
    "date_offset": {
        "use_for": "A date that must follow (or precede) another: a closing date after an opening date, or a "
                   "date that must not come before its parent's.",
        "example": {"generator": "date_offset", "from": "opened_on", "min_days": 30, "max_days": 900},
        "needs": "The date it is measured from: another date column of this table, or `alias.column` of a "
                 "parent through `via`.",
    },
    "aggregate": {
        "use_for": "A total, count, smallest, largest or average worked out from a row's child rows, such as an "
                   "invoice total equal to the sum of its lines.",
        "example": {"generator": "aggregate", "function": "sum", "table": "invoice_lines",
                    "fk": "fk_lines_invoice", "expression": "amount"},
        "needs": "A child table with a named foreign key that points at this table.",
    },
    "choice": {
        "use_for": "A column with a short list of allowed values: statuses, categories, types, Yes/No. Give a "
                   "list for equal odds, or a map of value to weight.",
        "example": {"generator": "choice", "values": ["Open", "Pending", "Closed"]},
    },
    "listed": {
        "use_for": "Exact values in a fixed order, one per row, for a column of a lookup table: the allowed "
                   "statuses, a list of categories, template names. The table must have no more rows than there are "
                   "values. To fix whole rows at once, use `rows` on the table instead.",
        "example": {"generator": "listed", "values": ["Open", "Pending", "Closed", "On hold", "Archived"]},
    },
    "boolean": {
        "use_for": "A true/false (1/0) flag, with the chance of true you choose.",
        "example": {"generator": "boolean", "true_probability": 0.2},
    },
    "pattern": {
        "use_for": "Identifiers that follow a format: client numbers, matter numbers, reference codes. `{n}` or "
                   "`{n:06d}` is a row counter.",
        "example": {"generator": "pattern", "pattern": "C-{n:06d}"},
    },
    "foreign_key": {
        "use_for": "A column that points at a row of another table (the default for foreign-key columns). "
                   "`distribution` makes some parents get many children and others few; `match` limits which "
                   "parents can be chosen.",
        "example": {"generator": "foreign_key", "distribution": "matters_per_client"},
        "needs": "A foreign key on this column (in the DDL, or declared under Settings > Relationships), and a "
                 "distribution of that name under Settings > Distributions if you use one.",
    },
    "uuid": {
        "use_for": "A GUID or unique identifier column. The same seed always gives the same values.",
        "example": {"generator": "uuid"},
    },
    "filename": {
        "use_for": "File names with an extension, for a document or attachment table. Every name is different.",
        "example": {"generator": "filename", "extensions": ["pdf", "docx"]},
    },
    "sample_file": {
        "use_for": "The bytes of a fictional file (PDF, Word, Excel, image, ...) for a binary column. With `follow`, "
                   "the file type matches the file name in another column of the same row.",
        "example": {"generator": "sample_file", "follow": "file_name", "types": ["pdf", "docx"]},
        "needs": "A text column holding the file name (when you use `follow`), and sample files: the built-in "
                 "ones, or your own on the Samples tab.",
    },
    "person_name": {
        "use_for": "A person's name. The names are invented.",
        "example": {"generator": "person_name"},
    },
    "gender": {
        "use_for": "A gender column holding Male or Female (rename them with `male` and `female`, for example M "
                   "and F; `male_share` sets the mix). Point a `given_name` column at it so each row's name "
                   "matches. Names do not determine gender; this only keeps the fictional rows consistent. "
                   "The `edge_cases` setting can still overwrite a value, so a row may rarely not match.",
        "example": {"generator": "gender", "male_share": 0.5},
    },
    "given_name": {
        "use_for": "A first or middle name in its own column. Use `initial: true` for a middle-initial column "
                   "(one capital letter), and `null_rate` if the column can be empty. Add `gender: <column>` "
                   "(a column that uses the `gender` generator) to match each name to that row's gender.",
        "example": {"generator": "given_name"},
    },
    "last_name": {
        "use_for": "A surname in its own column. The names are invented.",
        "example": {"generator": "last_name"},
    },
    "company_name": {
        "use_for": "An organization's name. The names are invented.",
        "example": {"generator": "company_name"},
    },
    "email": {
        "use_for": "An email address in a reserved domain, so it can never reach a real person. Add `first_name` "
                   "and `last_name` (columns of the same table) to build it from the row's own names: "
                   "`first_chars` and `last_chars` keep only the first N characters (jdoe), `format` sets the "
                   "order and separator, and a repeated address gets 2, 3 and so on. The `edge_cases` setting "
                   "can still overwrite a value, so a row may rarely not match.",
        "example": {"generator": "email", "domain": "example.com"},
    },
    "phone": {
        "use_for": "A phone number in the reserved 555-01xx range, so it can never ring a real phone.",
        "example": {"generator": "phone"},
    },
    "matter_title": {
        "use_for": "The title of a legal matter. The titles are invented.",
        "example": {"generator": "matter_title"},
    },
    "billing_code": {
        "use_for": "A task or activity billing code, as on a time entry.",
        "example": {"generator": "billing_code"},
    },
    "city_name": {
        "use_for": "A city name. The cities are invented.",
        "example": {"generator": "city_name"},
    },
    "country_code": {
        "use_for": "A two-letter country code.",
        "example": {"generator": "country_code"},
    },
    "office_name": {
        "use_for": "The name of an office, such as a firm's location.",
        "example": {"generator": "office_name"},
    },
    "practice_area": {
        "use_for": "A practice area name. It comes from a fixed list, so on a UNIQUE column use it only for as "
                   "many rows as the list has.",
        "example": {"generator": "practice_area"},
    },
    "text": {
        "use_for": "Longer free text. In `template` mode (the default) it is filled from a template; the built-in "
                   "templates are `generic`, `matter_description`, `time_narrative`, `conflict_note` and "
                   "`invoice_line_description`, and packs add more. In `pool` mode it draws from an approved "
                   "AI text pool.",
        "example": {"generator": "text", "mode": "template", "template": "matter_description"},
    },
}
