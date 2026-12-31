"""Repository-level configuration loader (.finopsguard.yml)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Set

import yaml


DEFAULT_PARTITION_COLUMNS: Set[str] = {
    "event_date",
    "event_ts",
    "event_timestamp",
    "created_at",
    "updated_at",
    "ingest_date",
    "ingested_at",
    "order_date",
    "transaction_date",
    "trade_date",
    "dt_ref",
    "partition_date",
    "_partitiontime",
    "_partitiondate",
}


@dataclass
class GuardConfig:
    disabled_rules: Set[str] = field(default_factory=set)
    exclude_paths: List[str] = field(default_factory=lambda: ["target/", "dbt_packages/", ".venv/", "node_modules/"])
    partition_columns: Set[str] = field(default_factory=lambda: set(DEFAULT_PARTITION_COLUMNS))
    default_dialect: str = "bigquery"
    fail_on: str = "blocker"  # "blocker" | "warning" | "none"

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "GuardConfig":
        if config_path is None or not config_path.exists():
            return cls()

        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            raise ValueError(f"Invalid configuration file (expected YAML mapping): {config_path}")

        cfg = cls()
        if "disabled_rules" in raw and isinstance(raw["disabled_rules"], list):
            cfg.disabled_rules = {str(r).upper() for r in raw["disabled_rules"]}
        if "exclude_paths" in raw and isinstance(raw["exclude_paths"], list):
            cfg.exclude_paths = [str(p) for p in raw["exclude_paths"]]
        if "partition_columns" in raw and isinstance(raw["partition_columns"], list):
            cfg.partition_columns |= {str(c).lower() for c in raw["partition_columns"]}
        if "default_dialect" in raw:
            cfg.default_dialect = str(raw["default_dialect"]).lower()
        if "fail_on" in raw:
            cfg.fail_on = str(raw["fail_on"]).lower()
        return cfg
