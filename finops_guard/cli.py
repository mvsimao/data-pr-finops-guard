"""CLI entrypoint for data-pr-finops-guard."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from finops_guard.config import GuardConfig
from finops_guard.reporter import format_json, format_markdown, format_text
from finops_guard.scanner import discover_files, discover_git_diff_files, scan_files


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="finops-guard",
        description="Shift-Left FinOps and Data Safety guardrail for data engineering Pull Requests.",
    )
    parser.add_argument(
        "--path",
        type=str,
        default=".",
        help="File or directory to scan (default: current directory).",
    )
    parser.add_argument(
        "--git-diff",
        type=str,
        default=None,
        help="Scan only files modified compared to this git ref (e.g. origin/main).",
    )
    parser.add_argument(
        "--dialect",
        type=str,
        default=None,
        help="SQL dialect for sqlglot (bigquery, snowflake, databricks, spark, postgres).",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to .finopsguard.yml configuration file.",
    )
    parser.add_argument(
        "--format",
        choices=["text", "markdown", "json"],
        default="text",
        help="Output format (default: text).",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Optional file path to write the rendered report.",
    )
    parser.add_argument(
        "--fail-on",
        choices=["blocker", "warning", "none"],
        default=None,
        help="Exit with code 1 when findings reach this severity (default: blocker).",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    target = Path(args.path).resolve()
    if not target.exists():
        print(f"Error: target path does not exist: {args.path}", file=sys.stderr)
        return 2

    cfg_path = Path(args.config) if args.config else (target / ".finopsguard.yml" if target.is_dir() else target.parent / ".finopsguard.yml")
    try:
        config = GuardConfig.load(cfg_path)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    try:
        if args.git_diff:
            root = target if target.is_dir() else target.parent
            files = discover_git_diff_files(root, args.git_diff, config)
            display_root = root
        else:
            files = discover_files(target, config)
            display_root = target if target.is_dir() else target.parent
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    report = scan_files(files, config=config, dialect=args.dialect, display_root=display_root)

    if args.format == "json":
        rendered = format_json(report)
    elif args.format == "markdown":
        rendered = format_markdown(report)
    else:
        rendered = format_text(report)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)

    fail_on = args.fail_on or config.fail_on
    return 1 if report.should_fail(fail_on) else 0


if __name__ == "__main__":
    raise SystemExit(main())
