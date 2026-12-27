"""DuckDB storage primitive for the tg kernel.

This intentionally stays small: connection management, schema creation from
DatasetSpec, typed inserts, and read helpers. All higher-level contracts live
in ``tg.kernel.contracts`` and ``tg.kernel.catalog``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

import duckdb
import pandas as pd


class DuckDBStore:
    """Single-file DuckDB store. One writer at a time by design."""

    def __init__(self, db_path: str = "data/trading_god.duckdb"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: Optional[duckdb.DuckDBPyConnection] = None

    @property
    def conn(self) -> duckdb.DuckDBPyConnection:
        if self._conn is None:
            self._conn = duckdb.connect(str(self.db_path))
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ── Query ────────────────────────────────────────────────────

    def query(
        self,
        sql: str,
        params: Optional[Sequence[object]] = None,
    ) -> pd.DataFrame:
        return self.conn.execute(sql, params or []).df()

    def execute(
        self,
        sql: str,
        params: Optional[Sequence[object]] = None,
    ) -> None:
        self.conn.execute(sql, params or [])

    def table_exists(self, table_name: str) -> bool:
        row = self.conn.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_name = ?",
            [table_name],
        ).fetchone()
        return bool(row and row[0] > 0)

    def table_schema(self, table_name: str) -> pd.DataFrame:
        return self.query(f'DESCRIBE "{table_name}"')

    def read_df(
        self,
        table_name: str,
        columns: Optional[list[str]] = None,
        where: Optional[str] = None,
        order_by: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> pd.DataFrame:
        cols = ", ".join(f'"{c}"' for c in columns) if columns else "*"
        sql = f'SELECT {cols} FROM "{table_name}"'
        if where:
            sql += f" WHERE {where}"
        if order_by:
            sql += f" ORDER BY {order_by}"
        if limit:
            sql += f" LIMIT {limit}"
        return self.query(sql)

    # ── Schema ───────────────────────────────────────────────────

    def ensure_table(self, spec) -> None:
        """Create a table from a DatasetSpec if it does not exist."""
        columns: list[str] = []
        for column in spec.all_columns:
            nullability = "" if column.nullable else " NOT NULL"
            columns.append(f'"{column.name}" {column.dtype}{nullability}')
        pk = ", ".join(f'"{name}"' for name in spec.pk)
        columns.append(f"PRIMARY KEY ({pk})")
        self.execute(
            f'CREATE TABLE IF NOT EXISTS "{spec.name}" '
            f"({', '.join(columns)})"
        )

    # ── Writes ───────────────────────────────────────────────────

    def write_df(self, table_name: str, df: pd.DataFrame, mode: str = "append") -> None:
        """Legacy-friendly write used by kernel bootstrap paths."""
        if df.empty:
            return
        if mode == "replace":
            self.execute(f'DROP TABLE IF EXISTS "{table_name}"')
        self.conn.register("_tg_write_df", df)
        try:
            self.execute(
                f'CREATE TABLE IF NOT EXISTS "{table_name}" AS '
                f"SELECT * FROM _tg_write_df LIMIT 0"
            )
            self.execute(
                f'INSERT INTO "{table_name}" BY NAME SELECT * FROM _tg_write_df'
            )
        finally:
            self.conn.unregister("_tg_write_df")

    def upsert_df(self, table_name: str, df: pd.DataFrame) -> int:
        """Insert rows, replacing existing primary keys. Returns row count."""
        if df.empty:
            return 0
        self.conn.register("_tg_upsert_df", df)
        try:
            self.execute(
                f'INSERT OR REPLACE INTO "{table_name}" BY NAME '
                f"SELECT * FROM _tg_upsert_df"
            )
        finally:
            self.conn.unregister("_tg_upsert_df")
        return len(df)
