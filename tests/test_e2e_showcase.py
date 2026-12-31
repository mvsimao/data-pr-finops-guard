"""End-to-end showcase test verifying full multi-platform coverage on examples/sample_pr/."""

from __future__ import annotations

import json
from pathlib import Path

from finops_guard.cli import main
from finops_guard.config import GuardConfig
from finops_guard.reporter import format_markdown
from finops_guard.scanner import discover_files, scan_files

SAMPLE_PR_DIR = Path(__file__).resolve().parent.parent / "examples" / "sample_pr"


def test_showcase_catches_all_10_rules_with_zero_findings_on_clean_model() -> None:
    cfg = GuardConfig()
    files = discover_files(SAMPLE_PR_DIR, cfg)
    assert len(files) == 5

    report = scan_files(files, config=cfg, dialect="bigquery", display_root=SAMPLE_PR_DIR)
    found_rules = {f.rule_id for f in report.findings}

    expected_rules = {
        "FIN001",
        "FIN002",
        "FIN003",
        "FIN004",
        "SAF001",
        "SAF002",
        "DBX001",
        "DBX002",
        "SPK001",
        "SPK002",
    }
    assert found_rules == expected_rules

    # Clean control model must produce 0 findings
    clean_findings = [f for f in report.findings if "clean_daily_sales.sql" in f.file_path]
    assert clean_findings == []

    # Markdown report renders a valid PR summary table
    md = format_markdown(report)
    assert "FAILED (Blockers Detected)" in md
    assert "**LLM Tokens:** 0" in md


def test_cli_e2e_outputs_valid_json_and_blocks_on_sample_pr(tmp_path: Path) -> None:
    out_json = tmp_path / "report.json"
    rc = main(["--path", str(SAMPLE_PR_DIR), "--format", "json", "--output", str(out_json)])
    assert rc == 1

    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["summary"]["files_scanned"] == 5
    assert payload["summary"]["blockers"] >= 5
    assert payload["summary"]["llm_tokens_consumed"] == 0
