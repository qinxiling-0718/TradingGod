"""Configuration loading."""

from __future__ import annotations

import os
from pathlib import Path

import yaml


def load_env(path: str = ".env") -> None:
    """Load simple KEY=VALUE lines into os.environ without overriding."""
    env_path = Path(path)
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8-sig").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_settings(path: str = "config/settings.yaml") -> dict:
    config_path = Path(path)
    if not config_path.exists():
        return {}
    return yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}


def db_path(override: str | None = None) -> str:
    if override:
        return override
    return str(load_settings().get("data", {}).get("db_path", "data/trading_god.duckdb"))
