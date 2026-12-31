"""Unit tests for SQL, dbt, and Dataform AST rules (FIN001-FIN004, SAF001-SAF002)."""

from __future__ import annotations

import pytest

from finops_guard.config import DEFAULT_PARTITION_COLUMNS
from finops_guard.models import Severity
from finops_guard.sql_rules import analyze_sql_content


def test_fin001_detects_select_star() -> None:
    sql = "SELECT * FROM analytics.orders WHERE order_date >= '2026-01-01'"
    findings = analyze_sql_content(sql, "orders.sql", dialect="bigquery", partition_columns=DEFAULT_PARTITION_COLUMNS)
    assert [f.rule_id for f in findings] == ["FIN001"]
    assert findings[0].severity == Severity.WARNING


@pytest.mark.parametrize("dialect", ["bigquery", "snowflake", "databricks", "postgres"])
def test_fin002_detects_wrapped_partition_column_across_dialects(dialect: str) -> None:
    sql = "SELECT order_id FROM orders WHERE DATE(created_at) >= '2026-01-01'"
    findings = analyze_sql_content(sql, "orders.sql", dialect=dialect, partition_columns=DEFAULT_PARTITION_COLUMNS)
    assert [f.rule_id for f in findings] == ["FIN002"]
    assert findings[0].severity == Severity.BLOCKER


def test_fin003_detects_cross_join() -> None:
    sql = "SELECT a.id, b.rate FROM fact_orders a CROSS JOIN dim_rates b"
    findings = analyze_sql_content(sql, "mart.sql", dialect="snowflake", partition_columns=DEFAULT_PARTITION_COLUMNS)
    assert [f.rule_id for f in findings] == ["FIN003"]
    assert findings[0].severity == Severity.BLOCKER


def test_fin004_detects_order_by_in_cte_without_limit() -> None:
    sql = """
    WITH base AS (
        SELECT order_id, amount
        FROM orders
        ORDER BY amount DESC
    )
    SELECT order_id, amount FROM base
    """
    findings = analyze_sql_content(sql, "cte.sql", dialect="bigquery", partition_columns=DEFAULT_PARTITION_COLUMNS)
    assert [f.rule_id for f in findings] == ["FIN004"]
    assert findings[0].severity == Severity.WARNING


def test_saf001_detects_dataform_table_downgrade_with_rolling_window() -> None:
    sqlx = """
    config {
      type: "table",
      schema: "silver_sales"
    }
    SELECT order_id
    FROM ${ref("bronze_raw", "orders")}
    WHERE order_date >= CURRENT_DATE() - INTERVAL 7 DAY
    """
    findings = analyze_sql_content(sqlx, "fct_orders.sqlx", dialect="bigquery", partition_columns=DEFAULT_PARTITION_COLUMNS)
    assert [f.rule_id for f in findings] == ["SAF001"]
    assert findings[0].severity == Severity.BLOCKER


def test_saf002_detects_incremental_without_key_or_guard() -> None:
    dbt_sql = """
    {{ config(materialized='incremental') }}
    SELECT order_id, amount
    FROM {{ ref('stg_orders') }}
    """
    findings = analyze_sql_content(dbt_sql, "fct_orders.sql", dialect="bigquery", partition_columns=DEFAULT_PARTITION_COLUMNS)
    assert [f.rule_id for f in findings] == ["SAF002"]
    assert findings[0].severity == Severity.WARNING
