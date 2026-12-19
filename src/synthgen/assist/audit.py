"""A counts-only record of assistant calls: when, who, which project, model and task, how many
tokens. Never any message text, so nothing a user pasted is kept. The same file gives the
per-user daily count the locked limit is checked against."""

from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path
from typing import Any

ALLOWED_KEYS = ("utc", "user", "project", "model", "task", "prompt_version", "input_tokens",
                "output_tokens", "outcome")


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def append(self, **entry: Any) -> None:
        line = {"utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
        line.update({k: v for k, v in entry.items() if k in ALLOWED_KEYS and k != "utc"})
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(line, sort_keys=True) + "\n")

    def count_today(self, user: str, now: dt.datetime | None = None) -> int:
        """Calls this user made today (UTC) that reached the service, whether or not they worked."""
        today = (now or dt.datetime.now(dt.UTC)).strftime("%Y-%m-%d")
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return 0
        count = 0
        for raw in lines:
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            if (isinstance(entry, dict) and entry.get("user") == user
                    and str(entry.get("utc", "")).startswith(today)
                    and entry.get("outcome") in ("ok", "error")):
                count += 1
        return count
