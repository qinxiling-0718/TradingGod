"""Shared test fixtures."""

from __future__ import annotations

import pytest

from tg.kernel.catalog import init_kernel
from tg.kernel.store import DuckDBStore


@pytest.fixture()
def store(tmp_path):
    db = DuckDBStore(str(tmp_path / "test.duckdb"))
    init_kernel(db)
    yield db
    db.close()
