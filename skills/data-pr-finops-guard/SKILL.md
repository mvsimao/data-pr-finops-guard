---
name: data-pr-finops-guard
description: >-
  Deterministic Shift-Left FinOps and data safety guardrail for data engineering Pull Requests.
  Run before merging SQL, dbt, Dataform (.sqlx), Databricks Asset Bundle YAMLs, or PySpark code
  to catch partition-pruning breaks, full table wipes, expensive All-Purpose clusters, cross joins,
  and unbounded driver collects at zero LLM token cost, then apply surgical fixes only for real findings.
---

# Data PR FinOps Guard (`.py`-First + Surgical LLM)

Use this skill whenever reviewing, opening, or hardening a Pull Request that modifies SQL, dbt models, Dataform `.sqlx` files, Databricks Job YAMLs, or PySpark pipelines.

## Workflow (Follow Strictly)

### 1. Run Deterministic Audit First (0 LLM Tokens)
Never guess cost or safety issues by reading raw diffs manually first. Run the deterministic AST scanner:

```bash
# Audit only files changed against main
finops-guard --git-diff origin/main --format markdown

# Or audit a specific folder / file
finops-guard --path <target_dir> --dialect bigquery --format json
```

Supported dialects: `bigquery`, `snowflake`, `databricks`, `spark`, `postgres`.

### 2. Interpret Results & Gate Merge
* **`BLOCKER` findings** (`FIN002`, `FIN003`, `SAF001`, `DBX001`, `SPK001`): **do not approve/merge** until fixed or explicitly justified via an audited inline suppression (`-- finops-guard: ignore=RULE_ID` or `# finops-guard: ignore=RULE_ID`).
* **`WARNING` findings** (`FIN001`, `FIN004`, `SAF002`, `DBX002`, `SPK002`): review with the author; fix before merge whenever trivial.
* **Exit code `0` with 0 findings**: stop immediately — do not burn extra LLM tokens rewriting clean code.

### 3. Apply Surgical Fixes (Only Where Flagged)
When findings exist:
1. Open only the flagged file and exact line number reported by `finops-guard`.
2. Apply the minimal fix matching the rule recommendation (e.g., range predicate on partition column, `replaceWhere` on Delta overwrite, `job_clusters` instead of `existing_cluster_id`, explicit column projection).
3. Re-run `finops-guard` and confirm `blockers=0` and exit code `0`.

### 4. Regression Protection
Whenever a new cost incident or false positive is discovered in a repository, add a corresponding regression case to `tests/test_regressions.py` before closing the PR.
