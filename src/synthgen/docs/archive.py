"""The documentation export as one file, ``<source_id>.sdgdocs.zip``, for other tools such as an
MCP server.

It holds exactly what `synthgen docs --out` writes (see ``export.LAYOUT``): the LLM pack, the data
dictionary, the data model, the ontology, the checked example queries in scope, both JSON Schemas
and ``manifest.json``. It never holds project inputs (configs, DDL, lists, samples, pools).

The zip is byte-identical for the same inputs: entries in sorted order, a fixed time and fixed
permissions, deflate at level 9, and no comment or extra fields. ``manifest.json`` lists every
other entry with its sha256, so a reader can check the zip without trusting it.
"""

from __future__ import annotations

import io
import zipfile

from synthgen.docs.export import DocsError, Export

SUFFIX = ".sdgdocs.zip"
MEDIA = "application/zip"
ZIP_TIME = (1980, 1, 1, 0, 0, 0)
MAX_BYTES = 50 * 1024 * 1024          # all entries together, before compression
_UNIX = 3                              # "made on Unix", whatever the platform


def archive_name(source_id: str) -> str:
    """The file name of a project's documentation export."""
    return f"{source_id}{SUFFIX}"


def build_archive(made: Export) -> bytes:
    """The export as one deterministic zip.

    Raises:
        DocsError: If the export is larger than ``MAX_BYTES``.
    """
    total = sum(len(data) for data in made.files.values())
    if total > MAX_BYTES:
        raise DocsError(f"the documentation export would hold {total // (1024 * 1024)} MB, over "
                        f"the {MAX_BYTES // (1024 * 1024)} MB limit; choose fewer tables")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for path in sorted(made.files):
            info = zipfile.ZipInfo(path, ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = _UNIX
            info.external_attr = 0o644 << 16
            zf.writestr(info, made.files[path], compresslevel=9)
    return buffer.getvalue()
