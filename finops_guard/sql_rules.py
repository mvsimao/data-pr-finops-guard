"""Deterministic SQL, dbt, and Dataform AST rules powered by sqlglot."""

from __future__ import annotations

import re
from typing import List, Optional, Set, Tuple

import sqlglot
from sqlglot import exp

from finops_guard.models import Finding, Severity

_ROLLING_WINDOW_RE = re.compile(r"\bINTERVAL\s+(?:[1-9]|1[0-4])\s+DAY\b", re.IGNORECASE)
_DATAFORM_CONFIG_RE = re.compile(r"config\s*\{(.*?)\}", re.DOTALL)
_DATAFORM_OPS_RE = re.compile(r"(?:pre_operations|post_operations|js)\s*\{.*?\}", re.DOTALL)
_DBT_CONFIG_RE = re.compile(r"\{\{\s*config\s*\((.*?)\)\s*\}\}", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"--[^\n]*")


def _blank_preserving_lines(text: str) -> str:
    """Replaces matched text with spaces while preserving exact newline positions."""
    return re.sub(r"[^\n]", " ", text)


def _extract_model_metadata(raw_sql: str, is_sqlx: bool) -> Tuple[Optional[str], bool, bool]:
    """
    Returns (materialization_type, has_unique_key, has_incremental_guard)
    extracted from dbt {{ config(...) }} or Dataform config { ... }.
    """
    mat_type: Optional[str] = None
    has_unique_key = False

    if is_sqlx:
        m = _DATAFORM_CONFIG_RE.search(raw_sql)
        if m:
            cfg = m.group(1)
            tm = re.search(r'\btype\s*:\s*["\']([^"\']+)["\']', cfg)
            if tm:
                mat_type = tm.group(1).lower()
            has_unique_key = bool(re.search(r"\buniqueKey\s*:", cfg))
    else:
        m = _DBT_CONFIG_RE.search(raw_sql)
        if m:
            cfg = m.group(1)
            tm = re.search(r"""materialized\s*=\s*['"]([^'"]+)['"]""", cfg)
            if tm:
                mat_type = tm.group(1).lower()
            has_unique_key = bool(re.search(r"\bunique_key\s*=", cfg))

    lower_sql = raw_sql.lower()
    has_incremental_guard = any(
        token in lower_sql
        for token in (
            "is_incremental()",
            "when(incremental()",
            "whenincremental",
            "${self()}",
            "updatepartitionfilter",
            "incremental_strategy",
        )
    )
    return mat_type, has_unique_key, has_incremental_guard


def _sanitize_template_sql(raw_sql: str, is_sqlx: bool) -> str:
    """
    Replaces dbt Jinja and Dataform JS blocks with valid SQL placeholders while
    preserving exact line numbers for AST parsing via sqlglot.
    """
    cleaned = raw_sql
    if is_sqlx:
        cleaned = _DATAFORM_CONFIG_RE.sub(lambda m: _blank_preserving_lines(m.group(0)), cleaned)
        cleaned = _DATAFORM_OPS_RE.sub(lambda m: _blank_preserving_lines(m.group(0)), cleaned)
        cleaned = re.sub(
            r"\$\{ref\([^)]+\)\}",
            lambda m: "`__ref_table__`" + ("\n" * m.group(0).count("\n")),
            cleaned,
        )
        cleaned = re.sub(
            r"\$\{self\(\)\}",
            lambda m: "`__self_table__`" + ("\n" * m.group(0).count("\n")),
            cleaned,
        )
        cleaned = re.sub(
            r"\$\{[^}]+\}",
            lambda m: "1=1" if "when(" in m.group(0) else "'__var__'" + ("\n" * m.group(0).count("\n")),
            cleaned,
        )
    else:
        # Remove dbt config/set/if/endif control blocks preserving line numbers
        cleaned = _DBT_CONFIG_RE.sub(lambda m: _blank_preserving_lines(m.group(0)), cleaned)
        cleaned = re.sub(r"\{%-?\s*.*?-?%\}", lambda m: _blank_preserving_lines(m.group(0)), cleaned, flags=re.DOTALL)
        # Replace {{ ref(...) }} / {{ source(...) }} with placeholder identifiers
        cleaned = re.sub(
            r"\{\{\s*(?:ref|source)\s*\([^)]+\)\s*\}\}",
            lambda m: "__ref_table__" + ("\n" * m.group(0).count("\n")),
            cleaned,
        )
        cleaned = re.sub(
            r"\{\{\s*this\s*\}\}",
            lambda m: "__self_table__" + ("\n" * m.group(0).count("\n")),
            cleaned,
        )
        cleaned = re.sub(
            r"\{\{[^}]+\}\}",
            lambda m: "'__var__'" + ("\n" * m.group(0).count("\n")),
            cleaned,
        )
    return cleaned


def _find_line(lines: List[str], pattern: str, start_from: int = 1) -> int:
    """Finds the 1-based line number matching a regex outside line comments."""
    rx = re.compile(pattern, re.IGNORECASE)
    for idx in range(max(1, start_from), len(lines) + 1):
        code_only = _LINE_COMMENT_RE.sub("", lines[idx - 1])
        if rx.search(code_only):
            return idx
    return 1


def _sql_body_without_comments(raw_sql: str) -> str:
    return _LINE_COMMENT_RE.sub("", raw_sql)


def analyze_sql_content(
    content: str,
    file_path: str,
    dialect: str = "bigquery",
    partition_columns: Optional[Set[str]] = None,
) -> List[Finding]:
    """Runs deterministic FinOps and Data Safety AST rules on SQL / dbt / Dataform files."""
    findings: List[Finding] = []
    lines = content.splitlines()
    is_sqlx = file_path.lower().endswith(".sqlx")
    part_cols = {c.lower() for c in (partition_columns or set())}

    # 1. Materialization safety rules (SAF001, SAF002)
    mat_type, has_unique_key, has_inc_guard = _extract_model_metadata(content, is_sqlx=is_sqlx)
    code_no_comments = _sql_body_without_comments(content)

    if mat_type == "table" and _ROLLING_WINDOW_RE.search(code_no_comments):
        line_no = _find_line(lines, r"\bINTERVAL\s+(?:[1-9]|1[0-4])\s+DAY\b")
        findings.append(
            Finding(
                rule_id="SAF001",
                severity=Severity.BLOCKER,
                category="Safety",
                file_path=file_path,
                line=line_no,
                message="Model materialized as 'table' (full replace) with a short rolling DAY filter risks wiping historical data.",
                recommendation="Switch materialization to 'incremental' with a unique key and incremental partition filter, or remove the rolling window truncation.",
            )
        )

    if mat_type == "incremental" and not has_unique_key and not has_inc_guard:
        line_no = _find_line(lines, r"incremental")
        findings.append(
            Finding(
                rule_id="SAF002",
                severity=Severity.WARNING,
                category="Safety",
                file_path=file_path,
                line=line_no,
                message="Incremental model lacks both a unique key and an incremental predicate guard (is_incremental / when(incremental())).",
                recommendation="Define unique_key / uniqueKey or filter against the target table to guarantee idempotent re-runs without duplicates.",
            )
        )

    # 2. AST rules via sqlglot
    sanitized_sql = _sanitize_template_sql(content, is_sqlx=is_sqlx)
    if not sanitized_sql.strip():
        return findings

    try:
        statements = sqlglot.parse(sanitized_sql, read=dialect)
    except sqlglot.errors.ParseError:
        try:
            statements = sqlglot.parse(sanitized_sql)
        except sqlglot.errors.ParseError:
            return findings

    for stmt in statements:
        if stmt is None:
            continue

        # FIN001: SELECT * in columnar warehouses (excluding COUNT(*))
        for star in stmt.find_all(exp.Star):
            if isinstance(star.parent, exp.Count):
                continue
            line_no = _find_line(lines, r"\bSELECT\b[^\n]*\*|\b[a-zA-Z0-9_]+\.\*")
            findings.append(
                Finding(
                    rule_id="FIN001",
                    severity=Severity.WARNING,
                    category="FinOps",
                    file_path=file_path,
                    line=line_no,
                    message="SELECT * scans all columns in columnar storage (BigQuery/Snowflake/Delta), inflating query cost and creating silent schema drift.",
                    recommendation="Explicitly project only the columns required downstream.",
                )
            )
            break  # Report once per statement to avoid alert fatigue

        # FIN002: Partition/timestamp column wrapped in a function inside WHERE
        comparison_types = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between, exp.In)
        where_start_line = _find_line(lines, r"\bWHERE\b")
        for where_clause in stmt.find_all(exp.Where):
            reported_cols: Set[str] = set()
            stack = [where_clause.this]
            while stack:
                node = stack.pop()
                if node is None or isinstance(node, exp.Subquery):
                    continue
                if isinstance(node, comparison_types):
                    operands = [node.this]
                    if hasattr(node, "expression") and node.expression is not None:
                        operands.append(node.expression)
                    for operand in operands:
                        if isinstance(operand, (exp.Func, exp.Cast, exp.TryCast)) and not isinstance(operand, exp.AggFunc):
                            for col_node in operand.find_all(exp.Column):
                                col_name = col_node.name.lower()
                                if col_name in part_cols and col_name not in reported_cols:
                                    reported_cols.add(col_name)
                                    line_no = _find_line(lines, rf"\b{re.escape(col_name)}\b", start_from=where_start_line)
                                    findings.append(
                                        Finding(
                                            rule_id="FIN002",
                                            severity=Severity.BLOCKER,
                                            category="FinOps",
                                            file_path=file_path,
                                            line=line_no,
                                            message=f"Partition/date column '{col_node.name}' is wrapped inside a function/cast in WHERE, disabling partition pruning.",
                                            recommendation=f"Filter '{col_node.name}' directly with a range predicate (e.g., {col_node.name} >= TIMESTAMP(...) AND {col_node.name} < TIMESTAMP(...)).",
                                        )
                                    )
                    continue
                for child in node.iter_expressions():
                    stack.append(child)

        # FIN003: Unfiltered CROSS JOIN
        for join in stmt.find_all(exp.Join):
            is_cross = (join.kind or "").upper() == "CROSS"
            has_condition = join.args.get("on") is not None or join.args.get("using") is not None
            if is_cross or (not has_condition and (join.side or "").upper() != "NATURAL"):
                line_no = _find_line(lines, r"\bCROSS\s+JOIN\b|\bJOIN\b")
                findings.append(
                    Finding(
                        rule_id="FIN003",
                        severity=Severity.BLOCKER,
                        category="FinOps",
                        file_path=file_path,
                        line=line_no,
                        message="Unfiltered CROSS JOIN (Cartesian product) can cause exponential compute, shuffle, and cost blowups.",
                        recommendation="Replace with an explicit INNER/LEFT JOIN ON keys, or annotate with inline ignore if intentionally small.",
                    )
                )

        # FIN004: ORDER BY inside CTE or Subquery without LIMIT
        for container in list(stmt.find_all(exp.CTE)) + list(stmt.find_all(exp.Subquery)):
            inner = container.this
            if isinstance(inner, exp.Select) and inner.args.get("order") is not None and inner.args.get("limit") is None:
                line_no = _find_line(lines, r"\bORDER\s+BY\b")
                findings.append(
                    Finding(
                        rule_id="FIN004",
                        severity=Severity.WARNING,
                        category="Performance",
                        file_path=file_path,
                        line=line_no,
                        message="ORDER BY inside a CTE or subquery without LIMIT performs a wasted distributed sort.",
                        recommendation="Remove ORDER BY from the intermediate query or move it to the outermost SELECT.",
                    )
                )

    return findings
