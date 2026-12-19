"""Sample files for binary columns.

``sample_file`` fills a BINARY/VARBINARY column with the bytes of a fictional sample file. With
``follow`` it matches the file name in another column of the same row: a name ending in ``.pdf``
gets PDF bytes. Every row shares the sample's bytes (no copies), so memory depends on the number of
distinct samples, not on the number of rows.
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from typing import Any

from synthgen.generators.base import Generator, GeneratorError, register
from synthgen.samples import SampleError, SampleLibrary, load_library, select

_ALIASES = {"jpeg": "jpg", "text": "txt", "htm": "html"}


def extension_of(name: str) -> str:
    """Lower-case extension of a file name, without the dot ('' if there is none)."""
    tail = name.strip().rsplit(".", 1)
    ext = tail[1].lower() if len(tail) == 2 else ""
    return _ALIASES.get(ext, ext)


@register("sample_file")
class SampleFile(Generator):
    def __init__(self, params: Mapping[str, Any], column, env):
        super().__init__(params, column, env)
        library: SampleLibrary = env.samples if env.samples is not None else load_library(None)
        try:
            candidates = select(library, params.get("samples"), params.get("types"),
                                params.get("tags"))
        except SampleError as exc:
            raise GeneratorError(str(exc)) from None
        limit = column.length if column.length and column.length > 0 else None
        if limit is not None:
            too_big = [s.name for s in candidates if s.size > limit]
            if too_big:
                raise GeneratorError(
                    f"sample(s) {', '.join(too_big)} are larger than this column holds "
                    f"({limit:,} bytes); choose smaller samples or a VARBINARY(MAX) column")
        self.candidates = candidates
        self.follow: str | None = params.get("follow")
        self.by_type: dict[str, list] = {}
        for sample in candidates:
            self.by_type.setdefault(sample.type, []).append(sample)

    def generate(self, rng: random.Random, index: int, row: Mapping[str, Any]) -> bytes | None:
        if not self.follow:
            return rng.choice(self.candidates).data
        wanted = self.follow.lower()
        value = next((v for k, v in row.items() if k.lower() == wanted), None)
        if value is None:
            return None                       # no file name in this row, so no file
        kind = extension_of(str(value))
        options = self.by_type.get(kind)
        if not options:
            have = ", ".join(sorted(self.by_type))
            raise GeneratorError(
                f"{self.follow} is {str(value)!r} but there is no {kind or 'extension-less'} "
                f"sample to match it. Samples available: {have}. Use a `filename` generator "
                "limited to those types, or add a sample of that type.")
        return rng.choice(options).data
