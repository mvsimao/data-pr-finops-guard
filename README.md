# data-pr-finops-guard

[![CI](https://github.com/mvsimao/data-pr-finops-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/mvsimao/data-pr-finops-guard/actions/workflows/ci.yml)

Shift-Left FinOps and data safety guardrail for data engineering Pull Requests.

Scans SQL, dbt, Dataform (`.sqlx`), Databricks Asset Bundle YAMLs, and PySpark scripts deterministically (**0 LLM tokens**) using `sqlglot` and Python's AST to block cost regressions and accidental data wipes before merge.

Works both as a standalone CLI / reusable **GitHub Action** and as an open-standard **Agent Skill** (`skills/data-pr-finops-guard/SKILL.md`).

---

## Why

Teams using BigQuery, Snowflake, and Databricks typically discover broken partition pruning, All-Purpose clusters in production jobs, or full-table overwrites **after** merge — when the monthly cloud bill spikes or historical data disappears.

`data-pr-finops-guard` enforces deterministic FinOps and safety checks directly on PR diffs in milliseconds, leaving LLM tokens strictly for fixing confirmed issues.

---

## Rules

| Rule | Severity | Scope | What it catches |
| :--- | :--- | :--- | :--- |
| `FIN001` | `WARNING` | SQL / dbt / Dataform | `SELECT *` in columnar warehouses (ignores `COUNT(*)`) |
| `FIN002` | `BLOCKER` | SQL / dbt / Dataform | Partition/date column wrapped in a function in `WHERE` (breaks partition pruning) |
| `FIN003` | `BLOCKER` | SQL / dbt / Dataform | Unfiltered `CROSS JOIN` / Cartesian product |
| `FIN004` | `WARNING` | SQL / dbt / Dataform | `ORDER BY` inside a CTE or subquery without `LIMIT` |
| `SAF001` | `BLOCKER` | dbt / Dataform | `table` materialization paired with a short rolling `DAY` window (wipes history) |
| `SAF002` | `WARNING` | dbt / Dataform | `incremental` model without `unique_key`/`uniqueKey` or incremental guard |
| `DBX001` | `BLOCKER` | Databricks YAML | `existing_cluster_id` (All-Purpose compute) in scheduled Jobs |
| `DBX002` | `WARNING` | Databricks YAML | Job/tasks missing `timeout_seconds` ceiling |
| `SPK001` | `BLOCKER` | PySpark | `.mode("overwrite")` without `replaceWhere` or dynamic `partitionOverwriteMode` |
| `SPK002` | `WARNING` | PySpark | Unbounded `.collect()` or `.toPandas()` without `.limit()` |

---

## Quick Start

```bash
pip install -e ".[dev]"

# Run the built-in multi-platform showcase (BigQuery/Dataform, dbt, Databricks YAML, PySpark)
finops-guard --path examples/sample_pr --format markdown

# Scan only files changed in a Pull Request
finops-guard --git-diff origin/main --dialect bigquery --format markdown
```

### Example Output

**Blocked PR (`examples/sample_pr` — exit code `1`):**
```markdown
## FinOps & Data Safety Gate — FAILED (Blockers Detected)

**Files scanned:** 5 | **Blockers:** 5 | **Warnings:** 6 | **Suppressed:** 0 | **Time:** 9.6 ms | **LLM Tokens:** 0

| Rule | Location | Finding & Recommended Fix |
| :--- | :--- | :--- |
| **BLOCKER**<br>`SAF001` | `definitions/fct_orders.sqlx:9` | Model materialized as 'table' with a short rolling DAY filter risks wiping historical data.<br>**Fix:** Switch materialization to 'incremental' with a unique key and incremental partition filter. |
| **BLOCKER**<br>`FIN002` | `definitions/fct_orders.sqlx:9` | Partition/date column 'event_ts' is wrapped inside a function/cast in WHERE, disabling partition pruning.<br>**Fix:** Filter 'event_ts' directly with a range predicate. |
| **BLOCKER**<br>`FIN003` | `models/mart_revenue.sql:10` | Unfiltered CROSS JOIN (Cartesian product) can cause exponential compute, shuffle, and cost blowups.<br>**Fix:** Replace with an explicit INNER/LEFT JOIN ON keys. |
| **BLOCKER**<br>`DBX001` | `resources/bakery_job.yml:7` | Task 'bronze_to_silver' runs on an All-Purpose cluster (existing_cluster_id).<br>**Fix:** Replace 'existing_cluster_id' with 'job_cluster_key' or Serverless compute. |
| **BLOCKER**<br>`SPK001` | `pipelines/load_gold_sales.py:10` | PySpark write uses mode('overwrite') without 'replaceWhere' or dynamic 'partitionOverwriteMode'.<br>**Fix:** Add .option('replaceWhere', ...) or set partitionOverwriteMode='dynamic'. |
```

**Clean PR (`examples/sample_pr/models/clean_daily_sales.sql` — exit code `0`):**
```markdown
## FinOps & Data Safety Gate — PASSED

**Files scanned:** 1 | **Blockers:** 0 | **Warnings:** 0 | **Suppressed:** 0 | **Time:** 1.8 ms | **LLM Tokens:** 0

No FinOps or data safety regressions detected.
```

### Exit Codes
* `0` — Clean (or findings below `--fail-on` threshold)
* `1` — Findings met `--fail-on` threshold (`blocker` by default)
* `2` — Invalid path, config, or git reference

---

## Usage as a GitHub Action

```yaml
name: FinOps PR Gate
on: [pull_request]

permissions:
  contents: read
  pull-requests: write  # required only when comment-pr: true

jobs:
  finops-guard:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: mvsimao/data-pr-finops-guard@v0.1.0
        with:
          git-diff: origin/${{ github.base_ref }}
          dialect: bigquery
          fail-on: blocker
          comment-pr: "true"
```

## Usage as an Agent Skill

Copy `skills/data-pr-finops-guard/` into your workspace `.agents/skills/` (or install the package so `finops-guard` is on `PATH`). The skill instructs coding agents to run `finops-guard` first at zero token cost and only open flagged lines to apply surgical fixes.

---

## Configuration & Inline Suppressions

Optional `.finopsguard.yml` (see [`.finopsguard.yml.example`](.finopsguard.yml.example)) controls `disabled_rules`, `exclude_paths`, custom `partition_columns`, and `default_dialect`.

To intentionally allow a specific line with an audit trail:

```sql
-- finops-guard: ignore=FIN001
SELECT * FROM small_lookup_table
```

```python
# finops-guard: ignore=SPK001
df.write.format("delta").mode("overwrite").save(small_dim_path)
```

---

## Tests & Regression Policy

```bash
pytest -v --cov=finops_guard --cov-report=term-missing
```

* `tests/test_sql_rules.py` — multi-dialect SQL/dbt/Dataform AST rules
* `tests/test_spark_yaml_rules.py` — Databricks Asset Bundle YAML & PySpark AST rules
* `tests/test_regressions.py` — regression guards preventing false positives (comments, strings, `COUNT(*)`, Top-N CTEs, safe overwrites, inline ignores, `git diff` isolation)
* `tests/test_e2e_showcase.py` — full end-to-end validation against `examples/sample_pr/`

**Regression standard:** every new rule or reported false positive must include a permanent regression test in `tests/test_regressions.py` before merging.
