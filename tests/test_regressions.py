"""
Regression Test Suite — prevents false positives and behavioral regressions as rules evolve.

Every fixed edge case or false positive gets locked here permanently.
"""

from __future__ import annotations

import ast
import subprocess
import textwrap
from pathlib import Path

from finops_guard.cli import main
from finops_guard.config import DEFAULT_PARTITION_COLUMNS, GuardConfig
from finops_guard.scanner import discover_files, discover_git_diff_files, scan_files
from finops_guard.spark_yaml_rules import analyze_databricks_yaml, analyze_pyspark_python
from finops_guard.sql_rules import analyze_sql_content


def test_reg01_count_star_must_not_trigger_select_star() -> None:
    sql = "SELECT store_id, COUNT(*) AS total_rows FROM sales GROUP BY store_id"
    findings = analyze_sql_content(sql, "agg.sql", dialect="bigquery", partition_columns=DEFAULT_PARTITION_COLUMNS)
    assert findings == []


def test_reg02_comments_and_string_literals_must_not_trigger_false_positives() -> None:
    sql = """
    -- Never use SELECT * or CROSS JOIN or INTERVAL 3 DAY here
    SELECT
        order_id,
        'SELECT * FROM fake CROSS JOIN y ORDER BY z' AS audit_note
    FROM analytics.orders
    WHERE order_date >= '2026-01-01'
    """
    findings = analyze_sql_content(sql, "clean_notes.sql", dialect="bigquery", partition_columns=DEFAULT_PARTITION_COLUMNS)
    assert findings == []


def test_reg03_order_by_in_cte_with_limit_is_valid_top_n() -> None:
    sql = """
    WITH top_customers AS (
        SELECT customer_id, revenue
        FROM customer_totals
        ORDER BY revenue DESC
        LIMIT 100
    )
    SELECT customer_id, revenue FROM top_customers
    """
    findings = analyze_sql_content(sql, "top_n.sql", dialect="bigquery", partition_columns=DEFAULT_PARTITION_COLUMNS)
    assert findings == []


def test_reg04_direct_range_predicate_on_partition_column_is_clean() -> None:
    sql = """
    SELECT event_id, user_id
    FROM raw.events
    WHERE event_ts >= TIMESTAMP('2026-01-01 00:00:00')
      AND event_ts < TIMESTAMP('2026-01-02 00:00:00')
    """
    findings = analyze_sql_content(sql, "pruned.sql", dialect="bigquery", partition_columns=DEFAULT_PARTITION_COLUMNS)
    assert findings == []


def test_reg05_pyspark_safe_overwrite_and_bounded_collect_produce_zero_findings() -> None:
    code = textwrap.dedent(
        """
        from pyspark.sql import SparkSession

        def run_safe(spark: SparkSession):
            df = spark.read.format("delta").load("/silver/sales")
            df.write.format("delta").mode("overwrite").option("replaceWhere", "event_date = '2026-01-15'").save("/gold/sales")
            sample = df.limit(20).collect()
            pdf = df.limit(100).toPandas()
            return sample, pdf
        """
    )
    ast.parse(code)
    assert analyze_pyspark_python(code, "safe_job.py") == []

    dynamic_code = textwrap.dedent(
        """
        from pyspark.sql import SparkSession

        def run_dynamic(spark: SparkSession):
            spark.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")
            df = spark.read.parquet("/silver/sales")
            df.write.mode("overwrite").partitionBy("event_date").parquet("/gold/sales")
        """
    )
    ast.parse(dynamic_code)
    assert analyze_pyspark_python(dynamic_code, "dynamic_job.py") == []


def test_reg06_non_pyspark_python_and_non_databricks_yaml_are_ignored() -> None:
    plain_py = textwrap.dedent(
        """
        class Collector:
            def collect(self):
                return [1, 2, 3]

        x = Collector().collect()
        """
    )
    ast.parse(plain_py)
    assert analyze_pyspark_python(plain_py, "helper.py") == []

    gh_workflow = textwrap.dedent(
        """
        name: CI
        on: [push]
        jobs:
          build:
            runs-on: ubuntu-latest
            steps:
              - run: echo ok
        """
    )
    assert analyze_databricks_yaml(gh_workflow, ".github/workflows/ci.yml") == []


def test_reg07_databricks_job_cluster_with_timeout_is_clean() -> None:
    yml = """
    resources:
      jobs:
        clean_job:
          name: "Clean Bakery Job"
          timeout_seconds: 3600
          job_clusters:
            - job_cluster_key: main_cluster
              new_cluster:
                spark_version: "15.4.x-scala2.12"
                num_workers: 2
          tasks:
            - task_key: run_silver
              job_cluster_key: main_cluster
              notebook_task:
                notebook_path: ../src/silver.py
    """
    assert analyze_databricks_yaml(yml, "resources/clean_job.yml") == []


def test_reg08_inline_suppression_silences_only_targeted_rule(tmp_path: Path) -> None:
    sql_file = tmp_path / "suppressed.sql"
    sql_file.write_text(
        "-- finops-guard: ignore=FIN001\n"
        "SELECT *\n"
        "FROM fact_orders\n"
        "WHERE DATE(order_date) >= '2026-01-01'\n",
        encoding="utf-8",
    )
    report = scan_files([sql_file], display_root=tmp_path)
    assert [f.rule_id for f in report.findings] == ["FIN002"]
    assert report.suppressed_count == 1


def test_reg09_config_disabled_rules_custom_partitions_and_excludes(tmp_path: Path) -> None:
    cfg_file = tmp_path / ".finopsguard.yml"
    cfg_file.write_text(
        "disabled_rules:\n  - FIN001\npartition_columns:\n  - billing_month\nexclude_paths:\n  - ignored_dir/\n",
        encoding="utf-8",
    )
    (tmp_path / "ignored_dir").mkdir()
    (tmp_path / "ignored_dir" / "bad.sql").write_text("SELECT * FROM a CROSS JOIN b", encoding="utf-8")
    active = tmp_path / "active.sql"
    active.write_text("SELECT * FROM bills WHERE DATE(billing_month) >= '2026-01-01'", encoding="utf-8")

    cfg = GuardConfig.load(cfg_file)
    files = discover_files(tmp_path, cfg)
    assert files == [active]

    report = scan_files(files, config=cfg, display_root=tmp_path)
    assert [f.rule_id for f in report.findings] == ["FIN002"]
    assert report.suppressed_count == 1


def test_reg10_git_diff_mode_scans_only_modified_pr_files(tmp_path: Path) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)

    legacy = tmp_path / "legacy_bad.sql"
    legacy.write_text("SELECT * FROM a CROSS JOIN b\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=tmp_path, check=True, capture_output=True)

    # New PR adds a clean file only — untouched legacy_bad.sql must NOT fail the PR
    new_clean = tmp_path / "new_clean.sql"
    new_clean.write_text("SELECT order_id, amount FROM orders WHERE order_date >= '2026-01-01'\n", encoding="utf-8")
    subprocess.run(["git", "add", "new_clean.sql"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "add clean model"], cwd=tmp_path, check=True, capture_output=True)

    diff_files = discover_git_diff_files(tmp_path, "HEAD~1", GuardConfig())
    assert diff_files == [new_clean]
    rc = main(["--path", str(tmp_path), "--git-diff", "HEAD~1", "--format", "json"])
    assert rc == 0


def test_reg11_cli_exit_codes_for_invalid_path_and_fail_on_modes(tmp_path: Path) -> None:
    assert main(["--path", str(tmp_path / "does_not_exist")]) == 2

    warn_only = tmp_path / "warn.sql"
    warn_only.write_text("SELECT * FROM orders WHERE order_date >= '2026-01-01'\n", encoding="utf-8")
    assert main(["--path", str(warn_only), "--fail-on", "blocker"]) == 0
    assert main(["--path", str(warn_only), "--fail-on", "warning"]) == 1
    assert main(["--path", str(warn_only), "--fail-on", "none"]) == 0
