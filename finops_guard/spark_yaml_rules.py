"""Deterministic FinOps and Safety rules for Databricks Asset Bundle YAMLs and PySpark scripts."""

from __future__ import annotations

import ast
from typing import Any, Dict, List

import yaml

from finops_guard.models import Finding, Severity


def _find_yaml_line(lines: List[str], key: str) -> int:
    for idx, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        if not stripped.startswith("#") and f"{key}:" in stripped:
            return idx
    return 1


def _walk_databricks_jobs(doc: Any) -> List[Dict[str, Any]]:
    """Extracts Databricks job definitions from DAB (resources.jobs) or standalone job YAML."""
    jobs: List[Dict[str, Any]] = []
    if not isinstance(doc, dict):
        return jobs

    resources = doc.get("resources")
    if isinstance(resources, dict) and isinstance(resources.get("jobs"), dict):
        for job_key, job_def in resources["jobs"].items():
            if isinstance(job_def, dict):
                jobs.append({"_key": job_key, **job_def})
    elif "tasks" in doc and isinstance(doc.get("tasks"), list):
        jobs.append({"_key": doc.get("name", "job"), **doc})

    return jobs


def analyze_databricks_yaml(content: str, file_path: str) -> List[Finding]:
    """Audits Databricks Asset Bundle / Job YAML definitions for FinOps cost traps."""
    findings: List[Finding] = []
    lines = content.splitlines()

    try:
        doc = yaml.safe_load(content)
    except yaml.YAMLError:
        return findings

    jobs = _walk_databricks_jobs(doc)
    if not jobs:
        return findings

    for job in jobs:
        job_name = job.get("name") or job.get("_key") or "unnamed_job"
        job_has_timeout = bool(job.get("timeout_seconds"))
        tasks = job.get("tasks") or []

        # DBX001: existing_cluster_id (All-Purpose compute billed 2x-3x higher than Job compute)
        if job.get("existing_cluster_id"):
            findings.append(
                Finding(
                    rule_id="DBX001",
                    severity=Severity.BLOCKER,
                    category="FinOps",
                    file_path=file_path,
                    line=_find_yaml_line(lines, "existing_cluster_id"),
                    message=f"Databricks job '{job_name}' uses an All-Purpose cluster (existing_cluster_id), which costs 2x-3x more per DBU than Job Compute or Serverless.",
                    recommendation="Switch to ephemeral 'job_clusters' or Databricks Serverless compute for scheduled production jobs.",
                )
            )

        all_tasks_have_timeout = bool(tasks)
        for task in tasks:
            if not isinstance(task, dict):
                continue
            task_key = task.get("task_key", "unnamed_task")
            if task.get("existing_cluster_id"):
                findings.append(
                    Finding(
                        rule_id="DBX001",
                        severity=Severity.BLOCKER,
                        category="FinOps",
                        file_path=file_path,
                        line=_find_yaml_line(lines, "existing_cluster_id"),
                        message=f"Task '{task_key}' in job '{job_name}' runs on an All-Purpose cluster (existing_cluster_id).",
                        recommendation="Replace 'existing_cluster_id' with 'job_cluster_key' or Serverless compute.",
                    )
                )
            if not task.get("timeout_seconds"):
                all_tasks_have_timeout = False

        # DBX002: Missing timeout_seconds guard against runaway clusters
        if not job_has_timeout and not all_tasks_have_timeout:
            findings.append(
                Finding(
                    rule_id="DBX002",
                    severity=Severity.WARNING,
                    category="FinOps",
                    file_path=file_path,
                    line=_find_yaml_line(lines, "tasks"),
                    message=f"Databricks job '{job_name}' defines no 'timeout_seconds' on the job or all tasks, risking runaway compute charges on hung runs.",
                    recommendation="Set an explicit 'timeout_seconds' ceiling (e.g., 3600) on the job or each task.",
                )
            )

    return findings


def _extract_call_chain(node: ast.AST) -> List[tuple[str, ast.Call]]:
    """Extracts chained method calls (e.g. df.write.mode('overwrite').save(...)) in source order."""
    chain: List[tuple[str, ast.Call]] = []
    curr = node
    while isinstance(curr, ast.Call):
        if isinstance(curr.func, ast.Attribute):
            chain.append((curr.func.attr, curr))
            curr = curr.func.value
        else:
            break
    chain.reverse()
    return chain


def _is_string_literal(node: ast.AST, target: str) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.lower() == target.lower()


def _has_dynamic_partition_overwrite(content: str) -> bool:
    lower = content.lower()
    return "partitionoverwritemode" in lower and "dynamic" in lower


def analyze_pyspark_python(content: str, file_path: str) -> List[Finding]:
    """Audits PySpark Python pipelines using Python's AST for data-loss and OOM risks."""
    findings: List[Finding] = []
    if "pyspark" not in content and "spark" not in content.lower():
        return findings

    try:
        tree = ast.parse(content)
    except SyntaxError:
        return findings

    has_global_dynamic_overwrite = _has_dynamic_partition_overwrite(content)
    visited_calls: set[int] = set()

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or id(node) in visited_calls:
            continue

        chain = _extract_call_chain(node)
        if not chain:
            continue
        for _, call_node in chain:
            visited_calls.add(id(call_node))

        method_names = [name for name, _ in chain]

        # SPK001: .mode("overwrite") without replaceWhere or dynamic partitionOverwriteMode
        if "mode" in method_names and any(m in method_names for m in ("save", "saveAsTable", "parquet", "delta", "orc")):
            overwrite_call = None
            has_safe_option = has_global_dynamic_overwrite
            for name, call_node in chain:
                if name == "mode" and call_node.args and _is_string_literal(call_node.args[0], "overwrite"):
                    overwrite_call = call_node
                if name == "option" and len(call_node.args) >= 1:
                    if _is_string_literal(call_node.args[0], "replaceWhere") or (
                        _is_string_literal(call_node.args[0], "partitionOverwriteMode")
                        and len(call_node.args) >= 2
                        and _is_string_literal(call_node.args[1], "dynamic")
                    ):
                        has_safe_option = True

            if overwrite_call is not None and not has_safe_option:
                findings.append(
                    Finding(
                        rule_id="SPK001",
                        severity=Severity.BLOCKER,
                        category="Safety",
                        file_path=file_path,
                        line=overwrite_call.lineno,
                        message="PySpark write uses mode('overwrite') without 'replaceWhere' or dynamic 'partitionOverwriteMode', risking full table wipes during backfill.",
                        recommendation="Add .option('replaceWhere', \"event_date >= '...'\") for Delta Lake or set partitionOverwriteMode='dynamic'.",
                    )
                )

        # SPK002: Unbounded .collect() or .toPandas() without .limit()
        if any(m in method_names for m in ("collect", "toPandas")) and "limit" not in method_names:
            terminal_call = next(c for n, c in chain if n in ("collect", "toPandas"))
            terminal_name = next(n for n, _ in chain if n in ("collect", "toPandas"))
            findings.append(
                Finding(
                    rule_id="SPK002",
                    severity=Severity.WARNING,
                    category="Performance",
                    file_path=file_path,
                    line=terminal_call.lineno,
                    message=f"Unbounded .{terminal_name}() pulls the entire distributed DataFrame into driver memory, risking OOM crashes.",
                    recommendation=f"Bound driver materialization with .limit(N).{terminal_name}() or write results directly to distributed storage.",
                )
            )

    return findings
