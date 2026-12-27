"""Human-in-the-loop agent runtime.

Roles are fixed contracts. The runtime only dispatches deterministic
functions; LLM-backed narrative can be added later behind the same schema.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd
import yaml

from tg.agents.backoffice import data_steward, performance_attribution
from tg.agents.desks.growth import pm as growth_pm
from tg.agents.desks.trend import market_regime
from tg.agents.desks.trend import pm as trend_pm
from tg.kernel.asof import AsOf
from tg.kernel.catalog import init_kernel
from tg.kernel.store import DuckDBStore

ROLES_PATH = Path(__file__).parent / "roles.yaml"


def load_roles() -> dict[str, dict]:
    payload = yaml.safe_load(ROLES_PATH.read_text(encoding="utf-8")) or {}
    return {role["name"]: role for role in payload.get("roles", [])}


def list_roles() -> list[dict]:
    return list(load_roles().values())


def save_memo(
    store: DuckDBStore,
    *,
    desk: str,
    role: str,
    as_of: AsOf,
    payload: dict,
) -> str:
    init_kernel(store)
    memo_id = f"M{datetime.now():%Y%m%d%H%M%S%f}"[:24]
    store.upsert_df(
        "memo",
        pd.DataFrame(
            [
                {
                    "memo_id": memo_id,
                    "desk": desk,
                    "role": role,
                    "as_of": as_of.value,
                    "created_at": datetime.now(),
                    "payload_json": json.dumps(payload, ensure_ascii=False),
                }
            ]
        ),
    )
    return memo_id


def run_role(
    store: DuckDBStore,
    *,
    role: str,
    as_of: AsOf,
) -> tuple[str, dict]:
    roles = load_roles()
    if role not in roles:
        raise ValueError(f"Unknown role: {role}. Available: {', '.join(roles)}")

    if role == "data_steward":
        payload = data_steward.run(store, as_of)
    elif role == "performance_attribution":
        payload = performance_attribution.run(store, as_of)
    elif role == "trend_market_regime":
        payload = market_regime.run(store, as_of)
    elif role == "trend_pm":
        payload = trend_pm.run(store, as_of)
    elif role == "growth_pm":
        payload = growth_pm.run(store, as_of)
    else:
        payload = {
            "as_of": str(as_of),
            "role": role,
            "status": "stub",
            "notes": ["role contract registered; implementation deferred"],
        }

    memo_id = save_memo(
        store,
        desk=str(roles[role].get("desk", "shared")),
        role=role,
        as_of=as_of,
        payload=payload,
    )
    return memo_id, payload
