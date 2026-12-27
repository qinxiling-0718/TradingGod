"""Growth desk PM stub. The cycle framework is intentionally deferred."""

from __future__ import annotations

from datetime import datetime

from tg.agents.schemas import CycleMemo
from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore


def run(store: DuckDBStore, as_of: AsOf) -> dict:
    memo = CycleMemo(
        as_of=str(as_of),
        generated_at=datetime.now().isoformat(timespec="seconds"),
        desk="growth",
        phase=None,
        evidence_balance={},
        what_changed=[],
        what_unverified=["chain graph and evidence have not been curated yet"],
        next_checkpoints=[
            "curate chain_graph for one chain",
            "record sourced evidence with verification status",
            "run the cycle phase review",
        ],
        invalidation=["no phase call without verified evidence"],
    )
    return memo.to_dict()
