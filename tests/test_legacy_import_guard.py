"""The new kernel must never import archived methodology code."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

FORBIDDEN = {"legacy", "factors", "analysis", "backtest", "knowledge", "cycle"}


def _violations() -> list[str]:
    violations: list[str] = []
    for path in Path("tg").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in FORBIDDEN:
                        violations.append(f"{path}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in FORBIDDEN:
                    violations.append(f"{path}: from {node.module}")
    return violations


def test_no_legacy_imports():
    assert _violations() == []


def test_importing_cli_does_not_load_legacy():
    import tg.cli.main  # noqa: F401

    loaded = {name.split(".")[0] for name in sys.modules}
    assert not (loaded & FORBIDDEN)
