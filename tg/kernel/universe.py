"""Declarative asset-role universe loader for config/universe.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

DEFAULT_UNIVERSE_PATH = Path("config/universe.yaml")


class BucketCap(BaseModel):
    ignition: float = Field(ge=0.0, le=1.0)
    normal: float = Field(ge=0.0, le=1.0)
    crowded: float = Field(ge=0.0, le=1.0)
    defense: float = Field(ge=0.0, le=1.0)

    def for_state(self, state: str) -> float:
        key = state.lower()
        if not hasattr(self, key):
            raise ValueError(f"Unknown regime state: {state}")
        return float(getattr(self, key))


class SingleAssetCaps(BaseModel):
    etf: float = Field(default=0.45, gt=0.0, le=1.0)
    etf_ignition: float = Field(default=0.50, gt=0.0, le=1.0)
    stock: float = Field(default=0.15, gt=0.0, le=1.0)
    stock_defensive: float = Field(default=0.20, gt=0.0, le=1.0)


class AssetEntry(BaseModel):
    ts_code: str
    name: str
    bucket: str
    role: str
    sub_theme: str = ""
    tradable: bool = True
    note: str = ""

    @field_validator("ts_code")
    @classmethod
    def _validate_ts_code(cls, value: str) -> str:
        code = value.strip().upper()
        if "." not in code:
            raise ValueError(f"ts_code must include exchange suffix (.SH/.SZ/.BJ): {value}")
        _, suffix = code.rsplit(".", 1)
        if suffix not in {"SH", "SZ", "BJ"}:
            raise ValueError(f"Unsupported exchange suffix in ts_code: {value}")
        return code


class UniverseConfig(BaseModel):
    version: int = 1
    updated_at: str = ""
    bucket_caps: dict[str, BucketCap]
    single_asset_caps: SingleAssetCaps = Field(default_factory=SingleAssetCaps)
    etfs: list[AssetEntry] = Field(default_factory=list)
    stocks: list[AssetEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_integrity(self) -> "UniverseConfig":
        seen: set[str] = set()
        for entry in (*self.etfs, *self.stocks):
            if entry.ts_code in seen:
                raise ValueError(f"Duplicate ts_code in universe: {entry.ts_code}")
            seen.add(entry.ts_code)
            if entry.bucket not in self.bucket_caps:
                raise ValueError(
                    f"Asset {entry.ts_code} ({entry.name}) references undeclared bucket '{entry.bucket}'"
                )
        return self

    def etf_codes(self, *, tradable_only: bool = False) -> list[str]:
        return [
            e.ts_code for e in self.etfs if (not tradable_only or e.tradable)
        ]

    def stock_codes(self, *, tradable_only: bool = False) -> list[str]:
        return [
            s.ts_code for s in self.stocks if (not tradable_only or s.tradable)
        ]

    def all_codes(self, *, tradable_only: bool = False) -> list[str]:
        return self.etf_codes(tradable_only=tradable_only) + self.stock_codes(
            tradable_only=tradable_only
        )

    def asset_map(self) -> dict[str, AssetEntry]:
        return {e.ts_code: e for e in (*self.etfs, *self.stocks)}

    def asset_kind(self, ts_code: str) -> Literal["etf", "stock"]:
        if any(e.ts_code == ts_code for e in self.etfs):
            return "etf"
        if any(s.ts_code == ts_code for s in self.stocks):
            return "stock"
        raise KeyError(f"Unknown ts_code in universe: {ts_code}")

    def bucket_cap(self, bucket: str, regime_state: str) -> float:
        if bucket not in self.bucket_caps:
            raise KeyError(f"Unknown bucket: {bucket}")
        return self.bucket_caps[bucket].for_state(regime_state)

    def single_cap(self, ts_code: str, regime_state: str = "normal") -> float:
        entry = self.asset_map()[ts_code]
        kind = self.asset_kind(ts_code)
        if kind == "etf":
            return (
                self.single_asset_caps.etf_ignition
                if regime_state.lower() == "ignition"
                else self.single_asset_caps.etf
            )
        if entry.bucket == "defensive_dividend":
            return self.single_asset_caps.stock_defensive
        return self.single_asset_caps.stock


def load_universe(path: Optional[Path | str] = None) -> UniverseConfig:
    target = Path(path) if path is not None else DEFAULT_UNIVERSE_PATH
    if not target.exists():
        raise FileNotFoundError(f"Universe config not found: {target}")
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    return UniverseConfig.model_validate(raw)
