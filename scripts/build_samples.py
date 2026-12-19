"""Build the built-in sample files (src/synthgen/samples/builtin) from invented text.

Run:  python scripts/build_samples.py

Everything here is fictional: invented firms, invented people, reserved example.com addresses.
The files use only the standard library, are small, and are rebuilt byte-for-byte the same
(fixed timestamps), so the committed copies can be reproduced and reviewed. A manifest lists each
file with its SHA-256; the library refuses a file that no longer matches.
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
import zipfile
import zlib
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parent.parent / "src" / "synthgen" / "samples" / "builtin"
ZIP_TIME = (2026, 1, 1, 0, 0, 0)

MEMO = [
    "Memo: Supply agreement renewal",
    "To: Corvan Biologics procurement team (fictional)",
    "From: Alder Pembry, Brindlemoor Legal (fictional)",
    "Re: Renewal of the supply agreement dated 1 March 2024",
    "The agreement renews for twelve months unless either party gives notice.",
    "Pricing is unchanged. Delivery windows move to the first week of each quarter.",
    "Please confirm the renewal by replying to alder.pembry@example.com.",
]
NOTICE = [
    "Notice of change to engagement terms",
    "Client: Oakhaven Robotics (fictional)",
    "Matter reference: EX-000123",
    "This notice confirms updated hourly rates effective the first of next month.",
    "No other terms of the engagement letter have changed.",
    "Questions may be sent to billing@example.org.",
]


# --- text formats ---------------------------------------------------------------------------


def txt(lines: list[str]) -> bytes:
    return ("\n".join(lines) + "\n").encode("utf-8")


def csv_file() -> bytes:
    rows = ["matter_ref,client,status,opened", "EX-000123,Oakhaven Robotics,open,2025-03-14",
            "EX-000124,Corvan Biologics,open,2025-04-02", "EX-000125,Tarnwick Foods,closed,2024-11-30"]
    return ("\n".join(rows) + "\n").encode("utf-8")


def rtf(lines: list[str]) -> bytes:
    body = "".join(f"{line}\\par\n" for line in lines)
    return ("{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Arial;}}\\f0\\fs22\n" + body + "}\n").encode("ascii")


def eml() -> bytes:
    text = ("From: Alder Pembry <alder.pembry@example.com>\r\n"
            "To: Hollis Rand <hollis.rand@example.org>\r\n"
            "Subject: Status of the supply agreement (fictional example)\r\n"
            "Date: Thu, 01 Jan 2026 09:00:00 +0000\r\n"
            "MIME-Version: 1.0\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
            "Hello Hollis,\r\n\r\nThis is an invented message used as a sample file. "
            "Nothing in it refers to a real person or matter.\r\n\r\nRegards,\r\nAlder\r\n")
    return text.encode("utf-8")


# --- PDF ------------------------------------------------------------------------------------


def pdf(lines: list[str]) -> bytes:
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream = "BT /F1 12 Tf 72 740 Td 16 TL\n" + "".join(f"({esc(line)}) Tj T*\n" for line in lines) + "ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)


# --- Office documents (zip of XML) ----------------------------------------------------------


def _zip(files: dict[str, str]) -> bytes:
    import io

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            info = zipfile.ZipInfo(name, ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)
    return buffer.getvalue()


def docx(lines: list[str]) -> bytes:
    paragraphs = "".join(f"<w:p><w:r><w:t>{escape(line)}</w:t></w:r></w:p>" for line in lines)
    return _zip({
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{paragraphs}</w:body></w:document>',
    })


def xlsx(rows: list[list[str]]) -> bytes:
    def cell(ref: str, value: str) -> str:
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'

    sheet_rows = "".join(
        f'<row r="{r}">' + "".join(cell(f"{chr(65 + c)}{r}", v) for c, v in enumerate(row)) + "</row>"
        for r, row in enumerate(rows, start=1))
    return _zip({
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sample" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{sheet_rows}</sheetData></worksheet>',
    })


# --- images ---------------------------------------------------------------------------------


def png(size: int = 48) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + b"".join(bytes((x * 255 // (size - 1), y * 255 // (size - 1), 160))
                                      for x in range(size)) for y in range(size))
    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def bmp(size: int = 32) -> bytes:
    row = b"".join(bytes((200, y * 255 // (size - 1), x * 255 // (size - 1)))
                   for y in range(1) for x in range(size))
    rows = b""
    for y in range(size):
        pixels = b"".join(bytes((200, y * 255 // (size - 1), x * 255 // (size - 1))) for x in range(size))
        rows += pixels + b"\x00" * ((4 - len(pixels) % 4) % 4)
    del row
    header = b"BM" + struct.pack("<IHHI", 54 + len(rows), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, size, size, 1, 24, 0, len(rows), 2835, 2835, 0, 0)
    return header + info + rows


# Tags let a column draw from a subset ("tags: [memo]"). Where a sample lives is also a tag
# (built-in, shared, project), added automatically, so it is not listed here.
TAGS = {
    "pdf-memo": ["memo", "document"], "pdf-notice": ["notice", "document"],
    "docx-memo": ["memo", "document"], "docx-notice": ["notice", "document"],
    "xlsx-matters": ["matters", "spreadsheet"], "xlsx-rates": ["rates", "spreadsheet"],
    "txt-memo": ["memo", "text"], "txt-notice": ["notice", "text"],
    "csv-matters": ["matters", "spreadsheet"], "rtf-memo": ["memo", "document"],
    "eml-status": ["email", "status"], "png-gradient": ["image"], "bmp-gradient": ["image"],
}


# --- build ----------------------------------------------------------------------------------


def samples() -> list[tuple[str, str, bytes]]:
    return [
        ("pdf-memo", "pdf", pdf(MEMO)),
        ("pdf-notice", "pdf", pdf(NOTICE)),
        ("docx-memo", "docx", docx(MEMO)),
        ("docx-notice", "docx", docx(NOTICE)),
        ("xlsx-matters", "xlsx", xlsx([["Matter", "Client", "Status"], ["EX-000123", "Oakhaven Robotics", "open"],
                                       ["EX-000124", "Corvan Biologics", "open"]])),
        ("xlsx-rates", "xlsx", xlsx([["Role", "Rate"], ["Partner", "900"], ["Associate", "450"]])),
        ("txt-memo", "txt", txt(MEMO)),
        ("txt-notice", "txt", txt(NOTICE)),
        ("csv-matters", "csv", csv_file()),
        ("rtf-memo", "rtf", rtf(MEMO)),
        ("eml-status", "eml", eml()),
        ("png-gradient", "png", png()),
        ("bmp-gradient", "bmp", bmp()),
    ]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.iterdir():
        old.unlink()
    entries = []
    for name, kind, data in samples():
        file = f"{name}.{kind}"
        (OUT / file).write_bytes(data)
        entries.append({"name": name, "type": kind, "file": file, "bytes": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(), "tags": TAGS[name]})
    (OUT / "manifest.json").write_text(json.dumps({"samples": entries}, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(entries)} samples to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
