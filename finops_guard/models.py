"""Data models for FinOps & data safety findings and scan reports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List


class Severity(str, Enum):
    BLOCKER = "BLOCKER"
    WARNING = "WARNING"


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: Severity
    category: str  # "FinOps" | "Safety" | "Performance"
    file_path: str
    line: int
    message: str
    recommendation: str

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["severity"] = self.severity.value
        return data


@dataclass
class ScanReport:
    files_scanned: int = 0
    findings: List[Finding] = field(default_factory=list)
    suppressed_count: int = 0
    elapsed_ms: float = 0.0

    @property
    def blockers(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == Severity.BLOCKER]

    @property
    def warnings(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == Severity.WARNING]

    def should_fail(self, fail_on: str = "blocker") -> bool:
        if fail_on == "none":
            return False
        if fail_on == "warning":
            return len(self.findings) > 0
        return len(self.blockers) > 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "summary": {
                "files_scanned": self.files_scanned,
                "total_findings": len(self.findings),
                "blockers": len(self.blockers),
                "warnings": len(self.warnings),
                "suppressed": self.suppressed_count,
                "elapsed_ms": round(self.elapsed_ms, 2),
                "llm_tokens_consumed": 0,
            },
            "findings": [f.to_dict() for f in self.findings],
        }
