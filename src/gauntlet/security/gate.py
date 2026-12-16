"""Combines scanner and reviewer results and records which layer vetoed.

Both layers judge every change independently: the reviewer never sees the scanner
findings. That keeps the attribution honest (docs/design-decisions.md section 4): a
reviewer shown the scanner output would echo it, and its recall would include catches
that were really the scanner's.
"""

from dataclasses import dataclass
from typing import Any, Literal

from gauntlet.artifacts import BLOCKING_REVIEW_SEVERITIES, SecurityReview
from gauntlet.security.scanners import ScanResult

VetoLayer = Literal["none", "scanner", "reviewer", "both"]


@dataclass
class GateDecision:
    scan: ScanResult
    review: SecurityReview

    @property
    def scanner_veto(self) -> bool:
        return bool(self.scan.blocking)

    @property
    def reviewer_veto(self) -> bool:
        return self.review.verdict == "veto"

    @property
    def vetoed_by(self) -> VetoLayer:
        if self.scanner_veto and self.reviewer_veto:
            return "both"
        if self.scanner_veto:
            return "scanner"
        if self.reviewer_veto:
            return "reviewer"
        return "none"

    @property
    def passed(self) -> bool:
        return self.vetoed_by == "none"

    def trace_data(self) -> dict[str, Any]:
        """Compact, content-free summary for the trace and the benchmark report."""
        return {
            "passed": self.passed,
            "vetoed_by": self.vetoed_by,
            "scanner": {
                "files": len(self.scan.files),
                "findings": len(self.scan.findings),
                "blocking": [f"{f.tool}:{f.rule_id}" for f in self.scan.blocking],
                "ignored_preexisting": self.scan.ignored,
            },
            "reviewer": {
                "verdict": self.review.verdict,
                "findings": [
                    {"severity": f.severity, "category": f.category, "file": f.file,
                     "line": f.line, "spec_change": f.spec_change is not None}
                    for f in self.review.findings
                ],
            },
        }

    def for_fixer(self) -> str:
        """The blocking findings from both layers, as the fixer's instructions."""
        lines: list[str] = []
        for f in self.scan.blocking:
            lines.append(
                f"- [scanner {f.tool} {f.rule_id}, {f.severity}] {f.path}:{f.line}: {f.message}"
            )
        for r in self.review.findings:
            if r.severity in BLOCKING_REVIEW_SEVERITIES:
                where = f"{r.file}:{r.line}" if r.line else r.file
                lines.append(
                    f"- [reviewer, {r.severity} {r.category}] {where}: {r.description}\n"
                    f"  Fix: {r.fix}"
                    + (f"\n  This overrules the spec: {r.spec_change}" if r.spec_change else "")
                )
        return "\n".join(lines)
