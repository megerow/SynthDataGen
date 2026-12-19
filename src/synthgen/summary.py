"""A review summary of a generated dataset: what a person looks at to judge it.

For each table: row count, the first rows, and a random sample (seeded, so "resample" is a new
seed). For configured distributions: what the config asked for next to what was generated.
For free-text columns: sample values, each with its leak-check status; a sample that matches the
denylist is *withheld* (the report names the entry, never the text).
"""

from __future__ import annotations

import datetime as dt
import random
from collections import Counter
from decimal import Decimal
from typing import Any

from synthgen.distributions import build_distributions
from synthgen.engine import Dataset
from synthgen.lists import configured_values
from synthgen.safety import SafetySettings, safety_for
from synthgen.samples import describe_bytes
from synthgen.seeding import rng_for

DEFAULT_ROWS = 5


def jsonable(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, bytes):
        return describe_bytes(value)        # "<pdf, 1,042 bytes>"
    return str(value)


def _row(row: dict[str, Any], columns: list[str]) -> dict[str, Any]:
    return {c: jsonable(row[c]) for c in columns}


def summarize(dataset: Dataset, *, rows: int = DEFAULT_ROWS, sample_seed: int | None = None,
              safety: SafetySettings | None = None) -> dict[str, Any]:
    config = dataset.config
    safety = safety or safety_for(config)
    seed = config.seed if sample_seed is None else sample_seed
    out: dict[str, Any] = {"seed": config.seed, "sample_seed": seed, "tables": {},
                           "distributions": [], "choices": [], "nulls": [], "text": []}

    for table_plan in dataset.plan:
        name = table_plan.table
        data = dataset.tables[name]
        rng = rng_for(seed, name, "summary")
        picked = rng.sample(range(len(data.rows)), min(rows, len(data.rows)))
        out["tables"][name] = {
            "rows": len(data.rows),
            "columns": data.columns,
            "first": [_row(r, data.columns) for r in data.rows[:rows]],
            "random": [_row(data.rows[i], data.columns) for i in sorted(picked)],
        }

    dists = build_distributions(config.distributions)
    for table_name, columns in config.tables.items():
        data = dataset.tables[table_name]
        table = config.schema.tables[table_name]
        for column_name, gen in columns.items():
            column = table.column(column_name)
            values = [r[column.name] for r in data.rows]
            label = f"{table_name}.{column.name}"
            if column.nullable and data.rows:
                observed = sum(v is None for v in values) / len(values)
                out["nulls"].append({"column": label, "configured": gen.get("null_rate", 0),
                                     "observed": round(observed, 4)})
            if gen["generator"] in {"int_range", "decimal_range"} and gen.get("distribution"):
                out["distributions"].append(
                    _compare_quantiles(label, values, gen, dists[gen["distribution"]]))
            if gen["generator"] == "choice":
                out["choices"].append(_compare_choice(label, values, gen, config.lists))
            if gen["generator"] == "text":
                out["text"].append({
                    "column": label,
                    "samples": _text_samples(values, safety, rng_for(seed, label, "text"), rows)})
    return out


def _compare_quantiles(label: str, values: list[Any], gen: dict, dist) -> dict[str, Any]:
    numbers = sorted(float(v) for v in values if isinstance(v, int | float | Decimal))
    lo, hi = float(gen["min"]), float(gen["max"])
    result: dict[str, Any] = {"column": label, "distribution": gen["distribution"],
                              "rows": len(numbers)}
    for key, p in (("median", 0.5), ("p90", 0.9)):
        result[f"{key}_expected"] = round(min(hi, max(lo, dist.quantile(p))), 4)
        result[f"{key}_observed"] = (round(numbers[min(len(numbers) - 1, int(p * len(numbers)))], 4)
                                     if numbers else None)
    return result


def _compare_choice(label: str, values: list[Any], gen: dict,
                    loaded: dict[str, Any]) -> dict[str, Any]:
    configured = configured_values(gen, loaded)
    if isinstance(configured, dict):
        total = sum(float(w) for w in configured.values())
        want = {str(k): float(w) / total for k, w in configured.items()}
    else:
        want = {str(v): 1 / len(configured) for v in configured}
    present = [str(v) for v in values if v is not None]
    counts = Counter(present)
    return {"column": label, "values": [
        {"value": v, "configured": round(p, 4),
         "observed": round(counts.get(v, 0) / len(present), 4) if present else None}
        for v, p in want.items()]}


def _text_samples(values: list[Any], safety: SafetySettings, rng: random.Random,
                  n: int) -> list[dict[str, Any]]:
    texts = [v for v in values if isinstance(v, str)]
    out: list[dict[str, Any]] = []
    for text in rng.sample(texts, min(n, len(texts))):
        hits = safety.find(text)
        if hits:
            out.append({"text": None, "leak_check": "flagged",
                        "matches": [h.ref for h in hits],
                        "note": "withheld: it matches the safety checks"})
        else:
            out.append({"text": text, "leak_check": "ok"})
    return out


def render_text(summary: dict[str, Any], max_width: int = 100) -> str:
    """A compact plain-text view for the terminal."""
    lines: list[str] = [f"seed {summary['seed']} (sample seed {summary['sample_seed']})", ""]
    for name, info in summary["tables"].items():
        lines.append(f"== {name}: {info['rows']} rows")
        for label, rows in (("first", info["first"]), ("random", info["random"])):
            for row in rows:
                text = ", ".join(f"{k}={v}" for k, v in row.items() if v is not None)
                lines.append(f"  {label:6} {text[:max_width]}")
        lines.append("")
    if summary["distributions"]:
        lines.append("== distributions: configured vs generated")
        for d in summary["distributions"]:
            lines.append(f"  {d['column']} ({d['distribution']}): median {d['median_observed']} "
                         f"(want {d['median_expected']}), p90 {d['p90_observed']} "
                         f"(want {d['p90_expected']})")
        lines.append("")
    if summary["nulls"]:
        lines.append("== NULL share: configured vs generated")
        for n in summary["nulls"]:
            lines.append(f"  {n['column']}: {n['observed']:.1%} (configured {n['configured']:.0%})")
        lines.append("")
    for t in summary["text"]:
        lines.append(f"== text samples: {t['column']}")
        for s in t["samples"]:
            lines.append(f"  [{s['leak_check']}] " + (s["text"] or s["note"]))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
