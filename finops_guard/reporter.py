"""Report formatters for Markdown PR comments, JSON, and terminal output."""

from __future__ import annotations

import json

from finops_guard.models import ScanReport, Severity


def format_json(report: ScanReport) -> str:
    return json.dumps(report.to_dict(), indent=2)


def format_markdown(report: ScanReport) -> str:
    status = "FAILED (Blockers Detected)" if report.blockers else ("PASSED WITH WARNINGS" if report.warnings else "PASSED")
    lines = [
        f"## FinOps & Data Safety Gate — {status}",
        "",
        (
            f"**Files scanned:** {report.files_scanned} | "
            f"**Blockers:** {len(report.blockers)} | "
            f"**Warnings:** {len(report.warnings)} | "
            f"**Suppressed:** {report.suppressed_count} | "
            f"**Time:** {report.elapsed_ms:.1f} ms | "
            f"**LLM Tokens:** 0"
        ),
        "",
    ]

    if not report.findings:
        lines.append("No FinOps or data safety regressions detected.")
        return "\n".join(lines)

    lines.extend(
        [
            "| Severity | Rule | Location | Finding | Recommended Fix |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for f in report.findings:
        sev = f"**{f.severity.value}**" if f.severity == Severity.BLOCKER else f.severity.value
        lines.append(
            f"| {sev} | `{f.rule_id}` | `{f.file_path}:{f.line}` | {f.message} | {f.recommendation} |"
        )
    return "\n".join(lines)


def format_text(report: ScanReport) -> str:
    lines = [
        f"Scanned {report.files_scanned} file(s) in {report.elapsed_ms:.1f} ms "
        f"(blockers={len(report.blockers)}, warnings={len(report.warnings)}, suppressed={report.suppressed_count}, llm_tokens=0)"
    ]
    for f in report.findings:
        lines.append(f"[{f.severity.value}] {f.rule_id} {f.file_path}:{f.line} — {f.message}")
        lines.append(f"  Fix: {f.recommendation}")
    return "\n".join(lines)
