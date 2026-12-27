"""Evidence ledger backed by DuckDB, seeded from a YAML file.

Design:
  - YAML is the human-edited seed (version controlled).
  - DuckDB is the working store (queryable, joins with market data later).
  - Seeding is idempotent: existing evidence IDs are never overwritten, so
    manual verification edits survive re-runs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pandas as pd
import yaml

from cycle.models import Direction, Evidence, Signal, Verification
from data.store.duckdb_store import DuckDBStore

DEFAULT_SEED = Path(__file__).parent / "seeds" / "ccl_pcb.yaml"


class EvidenceLedger:
    """Read/write store for cycle evidence."""

    TABLE = "cycle_evidence"

    def __init__(
        self,
        store: Optional[DuckDBStore] = None,
        seed_path: Optional[Path] = None,
    ):
        self.store = store or DuckDBStore("data/trading_god.duckdb")
        self.seed_path = Path(seed_path) if seed_path else DEFAULT_SEED

    # ── Write ────────────────────────────────────────────────────

    def sync_seed(self) -> int:
        """Insert seed evidence that is not already stored.

        Returns the number of newly inserted rows.
        """
        if not self.seed_path.exists():
            return 0

        raw = yaml.safe_load(self.seed_path.read_text(encoding="utf-8")) or []
        seed = [self._parse_seed(item) for item in raw]

        existing: set[str] = set()
        if self.store.table_exists(self.TABLE):
            df = self.store.query(f"SELECT evidence_id FROM {self.TABLE}")
            existing = set(df["evidence_id"].astype(str))

        new = [item for item in seed if item.evidence_id not in existing]
        if new:
            rows = pd.DataFrame([item.to_row() for item in new])
            self.store.write_df(self.TABLE, rows)

        return len(new)

    def add(self, evidence: Evidence) -> None:
        """Append one evidence item."""
        self.store.write_df(self.TABLE, pd.DataFrame([evidence.to_row()]))

    # ── Read ─────────────────────────────────────────────────────

    def all(self, chain_id: Optional[str] = None) -> list[Evidence]:
        """Load all evidence, optionally filtered by chain."""
        if not self.store.table_exists(self.TABLE):
            return []

        where = None
        if chain_id:
            where = f"chain_id = '{chain_id}'"

        df = self.store.read_df(self.TABLE, where=where, order_by="evidence_id")
        return [Evidence.from_row(row) for row in df.to_dict("records")]

    # ── Parsing ──────────────────────────────────────────────────

    @staticmethod
    def _parse_seed(item: dict) -> Evidence:
        return Evidence(
            evidence_id=str(item["evidence_id"]),
            chain_id=str(item.get("chain_id", "ccl_pcb")),
            node=str(item["node"]),
            indicator=str(item["indicator"]),
            statement=str(item["statement"]),
            signal=Signal(str(item["signal"])),
            direction=Direction(str(item["direction"])),
            verification=Verification(str(item.get("verification", "待核实"))),
            observed_at=str(item.get("observed_at", "待核实")),
            source=str(item.get("source", "待补")),
            source_type=str(item.get("source_type", "待补")),
            note=str(item.get("note", "")),
        )
