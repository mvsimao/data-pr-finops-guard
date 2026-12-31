"""File discovery, git-diff scoping, inline suppression, and orchestration."""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Iterable, List, Optional, Set

from finops_guard.config import GuardConfig
from finops_guard.models import Finding, ScanReport
from finops_guard.spark_yaml_rules import analyze_databricks_yaml, analyze_pyspark_python
from finops_guard.sql_rules import analyze_sql_content

SUPPORTED_EXTENSIONS = {".sql", ".sqlx", ".yml", ".yaml", ".py"}
_IGNORE_RE = re.compile(r"finops-guard\s*:\s*ignore\s*=\s*([A-Za-z0-9_,\s]+)", re.IGNORECASE)


def _is_excluded(path_str: str, exclude_patterns: List[str]) -> bool:
    normalized = path_str.replace("\\", "/")
    return any(pat.strip("/") in normalized.split("/") or pat in normalized for pat in exclude_patterns)


def _ignored_rules_for_line(lines: List[str], line_no: int) -> Set[str]:
    """Reads inline `finops-guard: ignore=RULE1,RULE2` on the target line or line above."""
    ignored: Set[str] = set()
    for check_line in (line_no, line_no - 1):
        if 1 <= check_line <= len(lines):
            m = _IGNORE_RE.search(lines[check_line - 1])
            if m:
                for token in m.group(1).split(","):
                    cleaned = token.strip().upper()
                    if cleaned:
                        ignored.add(cleaned)
    return ignored


def discover_files(target: Path, config: GuardConfig) -> List[Path]:
    if target.is_file():
        return [target] if target.suffix.lower() in SUPPORTED_EXTENSIONS else []

    files: List[Path] = []
    for p in sorted(target.rglob("*")):
        if not p.is_file():
            continue
        if p.name.startswith("."):
            continue
        if p.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        rel = str(p.relative_to(target))
        if _is_excluded(rel, config.exclude_paths):
            continue
        files.append(p)
    return files


def discover_git_diff_files(repo_root: Path, base_ref: str, config: GuardConfig) -> List[Path]:
    """Returns modified/added supported files compared to `base_ref`."""
    proc = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=ACMR", base_ref],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git diff failed against '{base_ref}': {proc.stderr.strip()}")

    files: List[Path] = []
    for rel in proc.stdout.splitlines():
        rel = rel.strip()
        if not rel or _is_excluded(rel, config.exclude_paths):
            continue
        full = repo_root / rel
        if full.is_file() and full.suffix.lower() in SUPPORTED_EXTENSIONS:
            files.append(full)
    return sorted(files)


def scan_files(
    files: Iterable[Path],
    config: Optional[GuardConfig] = None,
    dialect: Optional[str] = None,
    display_root: Optional[Path] = None,
) -> ScanReport:
    """Runs all applicable deterministic FinOps & Safety rules over `files`."""
    cfg = config or GuardConfig()
    active_dialect = (dialect or cfg.default_dialect).lower()
    report = ScanReport()
    t0 = time.perf_counter()

    for file_path in files:
        report.files_scanned += 1
        content = file_path.read_text(encoding="utf-8", errors="replace")
        lines = content.splitlines()
        rel_display = (
            str(file_path.relative_to(display_root))
            if display_root and file_path.is_relative_to(display_root)
            else str(file_path)
        )

        ext = file_path.suffix.lower()
        raw_findings: List[Finding] = []

        if ext in {".sql", ".sqlx"}:
            raw_findings = analyze_sql_content(
                content,
                file_path=rel_display,
                dialect=active_dialect,
                partition_columns=cfg.partition_columns,
            )
        elif ext in {".yml", ".yaml"}:
            raw_findings = analyze_databricks_yaml(content, file_path=rel_display)
        elif ext == ".py":
            raw_findings = analyze_pyspark_python(content, file_path=rel_display)

        for finding in raw_findings:
            if finding.rule_id in cfg.disabled_rules:
                report.suppressed_count += 1
                continue
            ignored = _ignored_rules_for_line(lines, finding.line)
            if "ALL" in ignored or finding.rule_id in ignored:
                report.suppressed_count += 1
                continue
            report.findings.append(finding)

    report.elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return report
