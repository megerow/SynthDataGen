"""Deterministic, order-independent random streams.

Every table/column gets its own ``random.Random`` derived from the master seed and its
name, so adding a table or column never changes the data generated for the others, and
the result does not depend on Python's per-process hash randomization.
"""

from __future__ import annotations

import hashlib
import random


def derive_seed(master_seed: int, *parts: str) -> int:
    """Stable 64-bit seed from the master seed and a path such as (table, column)."""
    material = "\x1f".join([str(master_seed), *parts]).encode("utf-8")
    return int.from_bytes(hashlib.sha256(material).digest()[:8], "big")


def rng_for(master_seed: int, *parts: str) -> random.Random:
    return random.Random(derive_seed(master_seed, *parts))
