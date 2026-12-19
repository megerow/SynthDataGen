"""Turn a Dictionary into Markdown, CSV, XLSX or a self-contained HTML page.

Every piece of text that came from a schema or from a person goes through an escaping step for the
format it lands in: Markdown and HTML escape markup, CSV and XLSX defuse spreadsheet formulas
(a cell that starts with ``= + - @`` gets a leading apostrophe). The HTML page holds no script and
no outside address; the diagram, if given, is embedded as an image (which cannot run script).
"""

from __future__ import annotations

import base64
import csv
import html
import io
import re
import zipfile

import openpyxl
from openpyxl.styles import Alignment

from synthgen import xlsxfmt
from synthgen.docs.dictionary import ColumnDoc, Dictionary, LinkDoc, TableDoc, allowed_text

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
# Fixed times so the same dictionary always gives the same XLSX bytes (exports are fingerprinted).
XLSX_TIME = "2026-01-01T00:00:00Z"
_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
_CORE_TIME = re.compile(r"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:)")
_MD_SPECIAL = re.compile(r"([\\`*_\[\]|~#])")
COLUMN_HEADER = ["Table", "Column", "Type", "Nullable", "Primary key", "Identity", "Links to",
                 "Link declared", "Generator", "Label", "Description", "Unique",
                 "Allowed values"]


def _one_line(text: str) -> str:
    """Collapse all whitespace in ``text`` to single spaces."""
    return " ".join(text.split())


def _yes(flag: bool) -> str:
    """Return "yes" or "no" for a flag."""
    return "yes" if flag else "no"


def _generator_text(col: ColumnDoc) -> str:
    """Return a column's generator and its settings as one line, or '' for the default."""
    if not col.generator:
        return ""
    if not col.settings:
        return col.generator
    return f"{col.generator} ({', '.join(f'{k}: {v}' for k, v in col.settings.items())})"


def _key(col: ColumnDoc) -> str:
    """Return "PK", "unique" or '' for a column."""
    return "PK" if col.primary_key else "unique" if col.unique else ""


def _table_facts(table: TableDoc) -> list[str]:
    """Lines about a table that the DDL and config state: its size and its CHECK predicates."""
    out = []
    if table.approx_rows is not None:
        out.append(f"About {table.approx_rows} rows (synthetic volume).")
    out += [f"Check: {c}" for c in table.checks]
    return out


def _cardinality(link: LinkDoc) -> str:
    """Return a sentence-like description of how many parents and children a link allows."""
    parent = "zero or one" if link.optional else "exactly one"
    child = "zero or one" if link.one_to_one else "zero or more"
    return f"{parent} {link.parent} to {child} {link.child}"


def _sheet_safe(text: str) -> str:
    """Defuse a spreadsheet formula: such a cell is shown as text with a leading apostrophe."""
    return "'" + text if text.startswith(_FORMULA_START) else text


def _column_row(table: str, col: ColumnDoc) -> list[str]:
    """Return the cells of one dictionary row (the order of COLUMN_HEADER)."""
    return [table, col.name, col.data_type, _yes(col.nullable), _yes(col.primary_key),
            _yes(col.identity), ", ".join(col.links_to), _yes(col.link_declared) if col.links_to
            else "", _generator_text(col), col.label, _one_line(col.description), _yes(col.unique),
            allowed_text(col)]


def _column_rows(d: Dictionary) -> list[list[str]]:
    """Return one row per column of every table in the dictionary."""
    return [_column_row(t.name, c) for t in d.tables for c in t.columns]


# --- Markdown ----------------------------------------------------------------


def _md(text: str) -> str:
    """Text placed in Markdown (inline or in a table cell) as plain characters."""
    text = html.escape(_one_line(text), quote=False)
    return _MD_SPECIAL.sub(r"\\\1", text)


def to_markdown(d: Dictionary, erd_text: str = "", *, title: str = "Data model") -> str:
    """The data model document: tables with their columns, the links, then the diagram text."""
    out = [f"# {_md(title)}", "", f"{len(d.tables)} table(s), {len(d.links)} link(s).", ""]
    out += ["## Tables", ""]
    for table in d.tables:
        out += [f"### {_md(table.name)}", ""]
        if table.label:
            out += [f"Label: {_md(table.label)}", ""]
        if table.description:
            out += [_md(table.description), ""]
        facts = _table_facts(table)
        if facts:
            out += [f"- {_md(f)}" for f in facts] + [""]
        out += ["| Column | Type | Null | Key | Links to | Allowed values | Generator "
                "| Description |", "|---|---|---|---|---|---|---|---|"]
        for col in table.columns:
            links = ", ".join(col.links_to)
            if links and col.link_declared:
                links += " (declared)"
            out.append("| " + " | ".join(_md(v) for v in (
                col.name, col.data_type, "yes" if col.nullable else "no", _key(col), links,
                allowed_text(col), _generator_text(col), col.description)) + " |")
        out.append("")
    if d.links:
        out += ["## Links", ""]
        for link in d.links:
            kind = "declared" if link.declared else "from the DDL"
            out.append(f"- {_md(link.child)} ({_md(', '.join(link.columns))}) → "
                       f"{_md(link.parent)} ({_md(', '.join(link.ref_columns))}): "
                       f"{_md(_cardinality(link))}; {kind}")
        out += ["", "Cardinality is inferred from nullability and keys, not measured from data.",
                ""]
    if erd_text.strip():
        longest = max((len(m) for m in re.findall(r"`+", erd_text)), default=0)
        fence = "`" * max(3, longest + 1)
        out += ["## Diagram", "", f"{fence}mermaid", erd_text.rstrip("\n"), fence, ""]
    return "\n".join(out)


# --- CSV and XLSX --------------------------------------------------------------


def to_csv(d: Dictionary) -> str:
    """One row per column, formulas defused, Windows line endings (what Excel expects)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(COLUMN_HEADER)
    for row in _column_rows(d):
        writer.writerow([_sheet_safe(cell) for cell in row])
    return buffer.getvalue()


# Columns whose text may be long.
_WIDE = {"Generator", "Label", "Description", "Links to", "Allowed values", "Checks"}


def _format_sheet(sheet, header: list[str], rows: list[list[str]], table_name: str) -> None:
    """Make the sheet open as an Excel Table: sized columns, wrapped long text, a frozen header.

    A sheet with no data rows keeps its header but gets no table object, which some Excel versions
    refuse to open."""
    for index, title in enumerate(header, start=1):
        letter = xlsxfmt.get_column_letter(index)
        sheet.column_dimensions[letter].width = xlsxfmt.column_width(
            title, (row[index - 1] for row in rows))
        if title in _WIDE:
            for cell in sheet[letter][1:]:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    xlsxfmt.add_table(sheet, table_name, header, len(rows))
    sheet.freeze_panes = "A2"


def to_xlsx(d: Dictionary) -> bytes:
    """A workbook with sheets Columns, Tables and Links, each an Excel Table; every cell is text."""
    book = openpyxl.Workbook()
    sheets = [
        ("Columns", COLUMN_HEADER, _column_rows(d)),
        ("Tables", ["Table", "Label", "Primary key", "Columns", "Description", "Approx rows",
                    "Checks"],
         [[t.name, t.label, ", ".join(t.primary_key), str(len(t.columns)),
           _one_line(t.description), "" if t.approx_rows is None else str(t.approx_rows),
           "; ".join(t.checks)] for t in d.tables]),
        ("Links", ["Child", "Child columns", "Parent", "Parent columns", "Declared",
                   "Cardinality"],
         [[k.child, ", ".join(k.columns), k.parent, ", ".join(k.ref_columns),
           _yes(k.declared), _cardinality(k)] for k in d.links]),
    ]
    book.remove(book.active)
    for name, header, rows in sheets:
        sheet = book.create_sheet(name)
        for row in [header, *rows]:
            sheet.append([_sheet_safe(cell) for cell in row])
        for row in sheet.iter_rows():
            for cell in row:
                cell.data_type = "s"            # text, never a formula
        _format_sheet(sheet, header, rows, f"tbl{name}")
    out = io.BytesIO()
    book.save(out)
    return _stable_zip(out.getvalue())


def _stable_zip(data: bytes) -> bytes:
    """The same workbook with fixed document times and fixed entry times, in the same order."""
    source = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for info in source.infolist():
            payload = source.read(info)
            if info.filename == "docProps/core.xml":
                payload = _CORE_TIME.sub(rf"\g<1>{XLSX_TIME}\g<2>",
                                         payload.decode("utf-8")).encode("utf-8")
            entry = zipfile.ZipInfo(info.filename, date_time=_ZIP_TIME)
            entry.compress_type = info.compress_type
            entry.external_attr = 0o600 << 16
            target.writestr(entry, payload)
    return out.getvalue()


# --- HTML ------------------------------------------------------------------------

CSS = """
body{font:14px/1.4 system-ui,Segoe UI,Arial,sans-serif;margin:2rem auto;max-width:72rem;
padding:0 1rem;color:#1b1f23}
h1{font-size:1.6rem}h2{margin-top:2rem}h3{margin:1.5rem 0 .3rem}
table{border-collapse:collapse;width:100%;margin:.5rem 0}
th,td{border:1px solid #c9d1d9;padding:.25rem .5rem;text-align:left;vertical-align:top}
th{background:#f1f3f5}.muted{color:#57606a}.diagram img{max-width:100%;height:auto}
@media print{body{margin:0;max-width:none;font-size:10pt}h3,table{break-inside:avoid}
h2{break-before:page}.diagram img{max-width:100%}@page{margin:15mm}}
""".strip()


def _h(text: str) -> str:
    """Return ``text`` on one line with HTML special characters escaped."""
    return html.escape(_one_line(text))


def to_html(d: Dictionary, svg: str | None = None, *, title: str = "Data model",
            css_href: str | None = None) -> str:
    """A single HTML file: tables, links and (when ``svg`` is given) the diagram as an image.

    With ``css_href`` the page links that stylesheet instead of carrying its own style, for a page
    opened from the app (which allows only this server's own stylesheets) to be printed."""
    body = [f"<h1>{_h(title)}</h1>",
            f'<p class="muted">{len(d.tables)} table(s), {len(d.links)} link(s).</p>']
    if svg:
        encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
        body += ["<h2>Diagram</h2>", '<div class="diagram"><img alt="Entity-relationship '
                 f'diagram" src="data:image/svg+xml;base64,{encoded}"></div>']
    body.append("<h2>Tables</h2>")
    for table in d.tables:
        body.append(f"<h3>{_h(table.name)}</h3>")
        if table.label:
            body.append(f'<p class="muted">Label: {_h(table.label)}</p>')
        if table.description:
            body.append(f"<p>{_h(table.description)}</p>")
        facts = _table_facts(table)
        if facts:
            body.append('<ul class="muted">' + "".join(f"<li>{_h(f)}</li>" for f in facts)
                        + "</ul>")
        body.append("<table><tr><th>Column</th><th>Type</th><th>Null</th><th>Key</th>"
                    "<th>Links to</th><th>Allowed values</th><th>Generator</th>"
                    "<th>Description</th></tr>")
        for col in table.columns:
            links = ", ".join(col.links_to) + (" (declared)" if col.links_to and col.link_declared
                                               else "")
            cells = (col.name, col.data_type, _yes(col.nullable), _key(col), links,
                     allowed_text(col), _generator_text(col), col.description)
            body.append("<tr>" + "".join(f"<td>{_h(c)}</td>" for c in cells) + "</tr>")
        body.append("</table>")
    if d.links:
        body.append("<h2>Links</h2><ul>")
        for link in d.links:
            kind = "declared" if link.declared else "from the DDL"
            body.append(f"<li>{_h(link.child)} ({_h(', '.join(link.columns))}) &rarr; "
                        f"{_h(link.parent)} ({_h(', '.join(link.ref_columns))}): "
                        f"{_h(_cardinality(link))}; {kind}</li>")
        body.append('</ul><p class="muted">Cardinality is inferred from nullability and keys, '
                    "not measured from data.</p>")
    if css_href:
        style = f'<link rel="stylesheet" href="{html.escape(css_href)}">'
        policy = ""
    else:
        style = f"<style>{CSS}</style>"
        policy = ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; "
                  "style-src 'unsafe-inline'; img-src data:\">")
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">" + policy
            + f"<title>{_h(title)}</title>{style}</head><body>\n"
            + "\n".join(body) + "\n</body></html>\n")
