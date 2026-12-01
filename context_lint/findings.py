"""Findings and the report every run returns."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

SEVERITIES = ("info", "warning", "error")
SEVERITY_RANK = {name: rank for rank, name in enumerate(SEVERITIES)}


@dataclass(frozen=True)
class Finding:
    file: str
    rule: str
    severity: str
    message: str
    line: Optional[int] = None

    def to_dict(self) -> dict:
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass
class Report:
    files_checked: int = 0
    counts: dict = field(default_factory=lambda: {name: 0 for name in SEVERITIES})
    findings: list = field(default_factory=list)  # filtered by severity and truncated to the limit
    total_findings: int = 0
    truncated: bool = False
    notes: list = field(default_factory=list)
    error: Optional[str] = None

    def to_dict(self) -> dict:
        data = {
            "files_checked": self.files_checked,
            "summary": dict(self.counts),
            "total_findings": self.total_findings,
            "truncated": self.truncated,
            "findings": [finding.to_dict() for finding in self.findings],
        }
        if self.notes:
            data["notes"] = list(self.notes)
        if self.error:
            data["error"] = self.error
        return data
