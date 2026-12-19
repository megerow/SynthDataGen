"""Renderers for the data dictionary: Markdown, CSV, XLSX and HTML (escaping, determinism)."""

import base64
import csv
import html
import io
import re

import openpyxl

from synthgen.docs.dictionary import build_dictionary
from synthgen.docs.render import to_csv, to_html, to_markdown, to_xlsx
from synthgen.erd import build_erd
from synthgen.schema import parse_ddl
from synthgen.schema.declared import apply_declared_fks

DDL = """
CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY, Name NVARCHAR(80) NOT NULL);
CREATE TABLE PB.Deal (
    DealID INT NOT NULL PRIMARY KEY, CompanyID INT NOT NULL,
    CONSTRAINT FK_Deal_Company FOREIGN KEY (CompanyID) REFERENCES PB.Company (CompanyID));
CREATE TABLE PB.Note (NoteID INT NOT NULL PRIMARY KEY, DealID INT NULL);
"""
DECLARED = [{"table": "PB.Note", "columns": ["DealID"],
             "references": {"table": "PB.Deal", "columns": ["DealID"]}}]
DATA = {"tables": {"PB.Company": {
    "description": "A fictional company.",
    "column_docs": {"Name": {"description": "Trading name | legal name."}}},
    "PB.Deal": {"columns": {"DealID": {"generator": "sequence", "start": 100}}}}}


def schema():
    s = parse_ddl(DDL)
    apply_declared_fks(s, list(DECLARED))
    return s


def dictionary(data=None):
    return build_dictionary(schema(), DATA if data is None else data)


def erd():
    return build_erd(schema())


def test_markdown_has_tables_links_dictionary_and_diagram():
    md = to_markdown(dictionary(), erd(), title="Pitch model")
    assert md.startswith("# Pitch model")
    assert "### PB.Company" in md and "A fictional company." in md
    assert "Trading name \\| legal name." in md             # pipe escaped inside a table cell
    assert "sequence (start: 100)" in md
    assert "```mermaid\nerDiagram" in md
    assert re.search(r"PB\.Note.*PB\.Deal.*declared", md)   # declared link marked
    assert md.endswith("\n")


def test_markdown_escapes_hostile_text_and_fence_cannot_be_closed():
    nasty = {"tables": {"PB.Company": {
        "description": "<script>alert(1)</script> [x](javascript:alert(1)) *bold*\nnext line",
        "column_docs": {"Name": {"description": "a\nb | c `d`"}}}}}
    text = to_markdown(dictionary(nasty), "erDiagram\n  x[\"```\"]\n", title="T")
    assert "<script>" not in text
    assert "&lt;script&gt;" in text
    assert "\\[x\\]" in text and "\\*bold\\*" in text
    assert "next line" in text and "\nnext line" not in text   # newline folded into one line
    fence = re.search(r"^(`{4,})mermaid", text, re.M)
    assert fence, "the fence must be longer than any backtick run in the diagram text"


def test_csv_rows_header_and_formula_guard():
    formula = "=HYPERLINK(\"http://x\",\"y\")"
    nasty = {"tables": {**DATA["tables"], "PB.Company": {"column_docs": {
        "Name": {"description": formula}}}}}
    rows = list(csv.reader(io.StringIO(to_csv(dictionary(nasty)))))
    header = rows[0]
    assert header[:4] == ["Table", "Column", "Type", "Nullable"]
    by_key = {(r[0], r[1]): dict(zip(header, r, strict=False)) for r in rows[1:]}
    assert len(rows) - 1 == 2 + 2 + 2                         # every column of every table
    assert by_key[("PB.Company", "Name")]["Description"] == "'" + formula
    assert by_key[("PB.Note", "DealID")]["Links to"] == "PB.Deal.DealID"
    assert by_key[("PB.Note", "DealID")]["Link declared"] == "yes"
    assert by_key[("PB.Deal", "DealID")]["Generator"] == "sequence (start: 100)"
    assert by_key[("PB.Company", "CompanyID")]["Primary key"] == "yes"


def test_csv_guards_names_that_look_like_formulas():
    s = parse_ddl("CREATE TABLE T (id INT NOT NULL PRIMARY KEY, [@x] INT NULL, [-y] INT NULL);")
    text = to_csv(build_dictionary(s, {}))
    assert "'@x" in text and "'-y" in text


def test_xlsx_reads_back_and_formulas_stay_text():
    nasty = {"tables": {"PB.Company": {"column_docs": {"Name": {"description": "=1+1"}}}}}
    book = openpyxl.load_workbook(io.BytesIO(to_xlsx(dictionary(nasty))))
    assert book.sheetnames == ["Columns", "Tables", "Links"]
    sheet = book["Columns"]
    header = [c.value for c in sheet[1]]
    assert header[:2] == ["Table", "Column"]
    desc = header.index("Description")
    found = [r for r in sheet.iter_rows(min_row=2, values_only=True)
             if r[0] == "PB.Company" and r[1] == "Name"][0]
    assert found[desc] == "'=1+1"
    assert all(c.data_type != "f" for row in sheet.iter_rows() for c in row)
    assert book["Links"].max_row == 1 + 2


def test_xlsx_sheets_are_excel_tables_over_the_whole_data_range():
    book = openpyxl.load_workbook(io.BytesIO(to_xlsx(dictionary())))
    for name in ("Columns", "Tables", "Links"):
        sheet = book[name]
        assert list(sheet.tables) == [f"tbl{name}"]
        table = sheet.tables[f"tbl{name}"]
        last = openpyxl.utils.get_column_letter(sheet.max_column)
        assert table.ref == f"A1:{last}{sheet.max_row}"
        assert table.tableStyleInfo.name == "TableStyleMedium2"
        assert sheet.freeze_panes == "A2"
    columns = book["Columns"]
    assert columns.column_dimensions["B"].width > 8
    assert all(cell.alignment.wrap_text for cell in columns["K"][1:])


def test_xlsx_sheet_without_rows_has_no_table_object_but_keeps_its_header():
    book = openpyxl.load_workbook(io.BytesIO(to_xlsx(build_dictionary(
        parse_ddl("CREATE TABLE T (id INT NOT NULL PRIMARY KEY);"), {}))))
    assert book["Links"].max_row == 1 and not book["Links"].tables
    assert list(book["Columns"].tables) == ["tblColumns"]


def test_html_is_self_contained_escaped_and_has_no_script():
    nasty = {"tables": {"PB.Company": {"description": "<img src=x onerror=alert(1)>"}}}
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    html = to_html(dictionary(nasty), svg=svg, title="A & B")
    assert "<script" not in html.lower().replace("&lt;script", "")
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "<title>A &amp; B</title>" in html
    assert "Content-Security-Policy" in html and "default-src 'none'" in html
    assert "@media print" in html
    m = re.search(r'<img [^>]*src="data:image/svg\+xml;base64,([^"]+)"', html)
    assert m and base64.b64decode(m.group(1)).decode() == svg
    assert "http://" not in re.sub(r'src="data:[^"]*"', "", html)   # nothing fetched from outside


def test_html_without_a_diagram_still_renders():
    html = to_html(dictionary(), svg=None)
    assert "PB.Company" in html and "<img" not in html


def test_outputs_are_deterministic():
    d = dictionary()
    assert to_markdown(d, erd()) == to_markdown(dictionary(), erd())
    assert to_csv(d) == to_csv(dictionary())
    assert to_html(d) == to_html(dictionary())


def test_the_print_stylesheet_file_matches_the_one_in_the_saved_page():
    from pathlib import Path

    import synthgen
    from synthgen.docs.render import CSS

    css = Path(synthgen.__file__).parent / "ui" / "static" / "docs-print.css"
    assert css.read_text(encoding="utf-8").strip() == CSS


# --- schema-context-accuracy: DDL facts in every format ------------------------------------------

FACTS_DDL = """
CREATE TABLE PB.Account (
    AccountID INT NOT NULL PRIMARY KEY, Code VARCHAR(12) NOT NULL UNIQUE,
    Status VARCHAR(20) NOT NULL CHECK (Status IN ('active', 'on hold', '=1+1')),
    OpenedOn DATE NOT NULL, ClosedOn DATE NULL,
    CONSTRAINT ck_dates CHECK (ClosedOn IS NULL OR ClosedOn >= OpenedOn));
"""


def facts():
    return build_dictionary(parse_ddl(FACTS_DDL), {"volumes": {"PB.Account": 25}})


def test_allowed_values_unique_rows_and_checks_reach_every_format():
    d = facts()
    for text in (to_markdown(d), to_html(d)):
        text = html.unescape(text)
        assert "'active', 'on hold'" in text
        assert "About 25 rows (synthetic volume)" in text
        assert "ClosedOn >= OpenedOn" in text
        assert "unique" in text
    rows = list(csv.DictReader(io.StringIO(to_csv(d))))
    status = next(r for r in rows if r["Column"] == "Status")
    assert status["Allowed values"].startswith("'active'")
    assert next(r for r in rows if r["Column"] == "Code")["Unique"] == "yes"
    book = openpyxl.load_workbook(io.BytesIO(to_xlsx(d)))
    tables = list(book["Tables"].iter_rows(values_only=True))
    assert tables[0][-2:] == ("Approx rows", "Checks")
    assert tables[1][-2] == "25" and "OpenedOn" in tables[1][-1]


def test_hostile_check_values_are_escaped():
    ddl = ("CREATE TABLE PB.X (ID INT NOT NULL PRIMARY KEY, "
           "S VARCHAR(40) NULL CHECK (S IN ('<script>', '=cmd|x')));")
    d = build_dictionary(parse_ddl(ddl), {})
    assert "<script>" not in to_html(d) and "<script>" not in to_markdown(d)
    rows = list(csv.DictReader(io.StringIO(to_csv(d))))
    cell = next(r for r in rows if r["Column"] == "S")["Allowed values"]
    assert cell.startswith("'<script>'")          # starts with a quote, so it is not a formula
