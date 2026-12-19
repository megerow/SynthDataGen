"""Validation findings and report. Validators check the *finished* dataset, independently of
the engine, so a generator bug cannot hide itself."""

from __future__ import annotations

from dataclasses import dataclass, field

MAX_ROWS_LISTED = 5


@dataclass(frozen=True)
class Finding:
    validator: str
    severity: str  # "error" or "warning"
    message: str
    table: str | None = None
    column: str | None = None
    count: int = 1
    rows: tuple[int, ...] = ()  # 1-based row numbers, first few only

    def __str__(self) -> str:
        where = ".".join(x for x in (self.table, self.column) if x)
        rows = ""
        if self.rows:
            more = ", ..." if self.count > len(self.rows) else ""
            rows = f" (rows {', '.join(map(str, self.rows))}{more})"
        times = f" x{self.count}" if self.count > 1 and not self.rows else ""
        prefix = f"[{self.validator}] {self.severity}: "
        return f"{prefix}{where + ': ' if where else ''}{self.message}{rows}{times}"


@dataclass
class ValidationReport:
    findings: list[Finding] = field(default_factory=list)
    ran: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "warning"]

    @property
    def passed(self) -> bool:
        return not self.errors

    def summary(self) -> dict[str, dict[str, int]]:
        out = {name: {"errors": 0, "warnings": 0} for name in self.ran}
        for f in self.findings:
            bucket = out.setdefault(f.validator, {"errors": 0, "warnings": 0})
            bucket["errors" if f.severity == "error" else "warnings"] += 1
        return out

    def extend(self, name: str, findings: list[Finding]) -> None:
        self.ran.append(name)
        self.findings.extend(findings)


class Collector:
    """Groups repeated problems of one kind into a single finding with a count and sample rows."""

    def __init__(self, validator: str):
        self.validator = validator
        self._groups: dict[tuple, list[int]] = {}
        self._meta: dict[tuple, tuple[str, str | None, str | None, str]] = {}

    def add(self, severity: str, message: str, table: str | None = None,
            column: str | None = None, row: int | None = None) -> None:
        key = (severity, table, column, message)
        self._groups.setdefault(key, [])
        self._meta[key] = (severity, table, column, message)
        if row is not None:
            self._groups[key].append(row)
        else:
            self._groups[key].append(0)

    def findings(self) -> list[Finding]:
        out: list[Finding] = []
        for key, rows in self._groups.items():
            severity, table, column, message = self._meta[key]
            real = [r for r in rows if r > 0]
            out.append(Finding(self.validator, severity, message, table, column,
                               count=len(rows), rows=tuple(real[:MAX_ROWS_LISTED])))
        return out
