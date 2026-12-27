"""Source adapter contract for future live ingestion.

v1 intentionally ships only the legacy migration path. A live adapter should
return an IngestBatch that already conforms to the canonical DatasetSpec; the
catalog then validates and publishes it.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

import pandas as pd


@dataclass
class IngestBatch:
    dataset: str
    frame: pd.DataFrame
    source: str
    fetched_at: datetime
    source_params: dict = field(default_factory=dict)

    def snapshot_hash(self) -> str:
        payload = {
            "dataset": self.dataset,
            "source": self.source,
            "params": self.source_params,
            "rows": len(self.frame),
            "columns": list(self.frame.columns),
        }
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class SourceAdapter(Protocol):
    name: str

    def fetch(
        self,
        dataset: str,
        *,
        start: str | None = None,
        end: str | None = None,
        **kwargs,
    ) -> IngestBatch:
        ...
