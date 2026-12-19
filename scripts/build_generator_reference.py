"""Write the user guide's generator section from the code.

The section between the markers in docs/guide/USER-GUIDE.md is generated from ``GENERATORS``
(src/synthgen/config/generators.py and generator_reference.py): an overview table, the settings every
generator accepts, and one entry per generator. Edit the code, then run this and
``python scripts/sync_assist_guide.py``. A test fails when the guide differs from what this writes.

    python scripts/build_generator_reference.py          # write the guide
    python scripts/build_generator_reference.py --check  # exit 1 if the guide is out of date
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from synthgen.config.generators import COMMON_PARAMS, GENERATORS, GeneratorSpec  # noqa: E402

GUIDE = ROOT / "docs" / "guide" / "USER-GUIDE.md"
START = "<!-- generators:start (written by scripts/build_generator_reference.py from the code; do not edit by hand) -->"
END = "<!-- generators:end -->"
ALL_TYPES = {"integer", "decimal", "float", "text", "date", "datetime", "bool", "guid", "binary"}


def fills(spec: GeneratorSpec) -> str:
    return "any" if set(spec.categories) >= ALL_TYPES else ", ".join(sorted(spec.categories))


def cell(text: str) -> str:
    return text.replace("|", "\\|")


def scalar(value: Any) -> str:
    return yaml.safe_dump(value, default_flow_style=True, allow_unicode=True).replace("\n...", "").strip()


def example_yaml(example: dict[str, Any]) -> str:
    """A column setting as a few readable lines: one key per line, lists in square brackets."""
    return "\n".join(f"{key}: {scalar(value)}" if not isinstance(value, (list, dict))
                     else f"{key}: {yaml.safe_dump(value, default_flow_style=True).strip()}"
                     for key, value in example.items())


def setting_line(param) -> str:
    schema = param.schema
    notes = ["required"] if param.required else []
    if "default" in schema:
        notes.append(f"default {scalar(schema['default'])}")
    if "enum" in schema:
        notes.append("one of " + ", ".join(f"`{v}`" for v in schema["enum"]))
    head = f"`{param.name}`" + (f" ({'; '.join(notes)})" if notes else "")
    description = schema.get("description", "")
    return f"- {head}" + (f": {description}" if description else "")


def entry(spec: GeneratorSpec) -> str:
    lines = [f"##### `{spec.name}`", "", f"Fills: **{fills(spec)}**. {spec.description}", ""]
    if spec.use_for:
        lines += [f"**Use it for:** {spec.use_for}", ""]
    lines += ["**Settings:**", ""]
    lines += [setting_line(p) for p in spec.params] or ["- None."]
    lines.append("")
    if spec.needs:
        lines += [f"**Needs:** {spec.needs}", ""]
    if spec.example:
        lines += ["**Example:**", "", "```yaml", example_yaml(spec.example), "```", ""]
    return "\n".join(lines)


def render_section() -> str:
    common = "; ".join(f"`{p.name}` ({p.schema.get('description', '').rstrip('.')})" for p in COMMON_PARAMS)
    rows = ["| Generator | Fills | What it does |", "|---|---|---|"]
    rows += [f"| [`{s.name}`](#{s.name}) | {fills(s)} | {cell(s.description)} |" for s in GENERATORS.values()]
    parts = [START, "",
             f"There are {len(GENERATORS)} generators. Every generator also accepts {common}. "
             "In Settings > Columns each one shows when to use it and an example you can apply with "
             "**Use this example**; the same text is on the **Generator reference** page (Help).", "",
             *rows, ""]
    parts += [entry(s) for s in GENERATORS.values()]
    parts.append(END)
    return "\n".join(parts)


def current_section(text: str) -> str:
    a = text.index(START)
    b = text.index(END) + len(END)
    return text[a:b]


def main(argv: list[str]) -> int:
    raw = GUIDE.read_bytes().decode("utf-8")
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n")
    new = render_section()
    if START not in text:
        print("the guide has no generated-section markers yet", file=sys.stderr)
        return 2
    updated = text.replace(current_section(text), new, 1)
    if "--check" in argv:
        if updated != text:
            print("the guide's generator section is out of date: run scripts/build_generator_reference.py")
            return 1
        return 0
    GUIDE.write_bytes((updated.replace("\n", "\r\n") if crlf else updated).encode("utf-8"))
    print(f"wrote the generator section ({len(GENERATORS)} generators) to {GUIDE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
