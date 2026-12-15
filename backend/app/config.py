"""Configuration: config.yaml (tables, thresholds, settings) + environment (connection)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

HERE = Path(__file__).resolve().parent
RULES = HERE / "rules"


def read_yaml(path: Path) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


class Config:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else HERE / "config.yaml"
        raw = read_yaml(self.path)
        self.tables: Dict[str, Any] = raw.get("tables") or {}
        self.settings: Dict[str, Any] = raw.get("settings") or {}
        self.thresholds: Dict[str, Any] = raw.get("thresholds") or {}
        self.ta: Dict[str, Any] = raw.get("ta") or {}

    def setting(self, key: str, default=None):
        return self.settings.get(key, default)

    def threshold(self, metric: str) -> Optional[float]:
        v = self.thresholds.get(metric)
        return None if v is None else float(v)

    @staticmethod
    def connection() -> Dict[str, str]:
        e = os.environ
        return {
            "driver": e.get("ENIQ_DRIVER", "SQL Anywhere 17"),
            "host": e.get("ENIQ_HOST", ""),
            "port": e.get("ENIQ_PORT", "2640"),
            "database": e.get("ENIQ_DB", "dwhdb"),
            "user": e.get("ENIQ_USER", ""),
            "password": e.get("ENIQ_PWD", ""),
        }

    @staticmethod
    def data_source() -> str:
        """eniq | demo. Default: eniq when ENIQ_HOST is set, otherwise demo."""
        v = os.environ.get("DATA_SOURCE", "").strip().lower()
        if v in ("eniq", "demo"):
            return v
        return "eniq" if os.environ.get("ENIQ_HOST") else "demo"
