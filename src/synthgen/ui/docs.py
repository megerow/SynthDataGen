"""The Documentation tab's server side. The files themselves are made by ``synthgen.docs.export``
(shared with ``synthgen docs``); this adds the overview the tab shows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from synthgen.docs.dictionary import build_dictionary, marked_reviewed
from synthgen.docs.examples import Example
from synthgen.docs.export import (  # noqa: F401  (the tab's server side, re-exported)
    FORMATS,
    MAX_SVG,
    DocsError,
    check_descriptions,
    coverage,
    description_leaks,
    fact_leaks,
    make_file,
    scope,
)
from synthgen.docs.llm_context import estimate_size, to_llm_json, to_llm_markdown
from synthgen.docs.ontology import build_ontology
from synthgen.erd import MAX_ENTITIES, build_erd
from synthgen.schema.model import Schema


def overview(schema: Schema, data: dict, project: str, chosen: list[str], *,
             adopted: dict | None = None, source_id: str = "",
             examples: Sequence[Example] = ()) -> dict[str, Any]:
    """The JSON the Documentation tab shows."""
    d = build_dictionary(schema, data, tables=chosen, adopted=adopted)
    turtle = build_ontology(d, project=project, source_id=source_id)
    pack = to_llm_markdown(d, project=project, source_id=source_id, examples=examples)
    too_many = len(chosen) > MAX_ENTITIES
    wanted = set(chosen)
    marked = sorted(t.full_name for t in schema.tables.values()
                    if t.full_name in wanted and marked_reviewed(data, t))
    return {
        "source_id": source_id, "examples": len(examples), "marked_reviewed": marked,
        "dictionary": asdict(d), "coverage": coverage(d), "ontology": turtle,
        "pack_size": estimate_size(pack),
        "pack_json_size": estimate_size(to_llm_json(d, project=project, source_id=source_id,
                                                    examples=examples)),
        "erd": "" if too_many else build_erd(schema, tables=chosen),
        "erd_truncated": too_many, "tables": chosen,
        "all_tables": sorted(t.full_name for t in schema.tables.values()),
        "schemas": sorted({t.schema or "dbo" for t in schema.tables.values()}),
    }
