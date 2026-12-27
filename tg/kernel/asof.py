"""Point-in-time (as-of) primitives.

All public data APIs must require an AsOf value. Queries must never see a row
whose knowledge_time is later than the requested as_of.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Union


class AsOfRequiredError(TypeError):
    """Raised when a data API is called without an explicit as-of."""


@dataclass(frozen=True)
class AsOf:
    value: date

    @classmethod
    def parse(cls, value: Union["AsOf", date, datetime, str, None]) -> "AsOf":
        if value is None:
            raise AsOfRequiredError("as_of is required; pass an AsOf(date)")
        if isinstance(value, cls):
            return value
        if isinstance(value, datetime):
            return cls(value.date())
        if isinstance(value, date):
            return cls(value)
        if isinstance(value, str):
            return cls(datetime.strptime(value[:10], "%Y-%m-%d").date())
        raise AsOfRequiredError(f"Unsupported as_of type: {type(value)!r}")

    def timestamp_sql(self) -> str:
        return f"TIMESTAMP '{self.value.isoformat()} 23:59:59'"

    def date_sql(self) -> str:
        return f"DATE '{self.value.isoformat()}'"

    def __str__(self) -> str:
        return self.value.isoformat()


def asof_predicate(
    as_of: Union[AsOf, date, datetime, str],
    *,
    event_column: str = "event_time",
    knowledge_column: str = "knowledge_time",
) -> str:
    """Return a SQL predicate enforcing PIT visibility."""
    resolved = AsOf.parse(as_of)
    return (
        f'"{knowledge_column}" <= {resolved.timestamp_sql()} '
        f'AND "{event_column}" <= {resolved.date_sql()}'
    )
