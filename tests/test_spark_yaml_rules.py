"""Unit tests for Databricks Asset Bundle YAML (DBX001-DBX002) and PySpark AST rules (SPK001-SPK002)."""

from __future__ import annotations

import textwrap

from finops_guard.models import Severity
from finops_guard.spark_yaml_rules import analyze_databricks_yaml, analyze_pyspark_python


def test_dbx001_and_dbx002_detect_all_purpose_cluster_and_missing_timeout() -> None:
    yml = textwrap.dedent(
        """
        resources:
          jobs:
            sales_job:
              name: "Sales Pipeline"
              tasks:
                - task_key: load_silver
                  existing_cluster_id: "0101-120000-abcd1234"
                  notebook_task:
                    notebook_path: ./silver.py
        """
    )
    findings = analyze_databricks_yaml(yml, "resources/sales_job.yml")
    ids = {f.rule_id for f in findings}
    assert ids == {"DBX001", "DBX002"}
    assert next(f for f in findings if f.rule_id == "DBX001").severity == Severity.BLOCKER


def test_spk001_and_spk002_detect_unsafe_overwrite_and_unbounded_collect() -> None:
    code = textwrap.dedent(
        """
        from pyspark.sql import SparkSession

        def run(spark: SparkSession):
            df = spark.read.format("delta").load("/bronze/sales")
            df.write.format("delta").mode("overwrite").save("/gold/sales")
            rows = df.filter("amount > 0").collect()
            pdf = df.toPandas()
            return rows, pdf
        """
    )
    findings = analyze_pyspark_python(code, "pipelines/gold.py")
    ids = [f.rule_id for f in findings]
    assert ids.count("SPK001") == 1
    assert ids.count("SPK002") == 2
