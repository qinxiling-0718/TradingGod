"""Bounded search over declared methodology parameters."""

from __future__ import annotations

import itertools
import json
import random
import shutil
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Candidate:
    artifact_id: str
    batch_id: str
    desk: str
    params: dict
    params_path: Path


def _next_batch_id(root: Path) -> str:
    existing = [path.name for path in root.glob("B*") if path.is_dir()]
    return f"B{len(existing) + 1:04d}"


def _artifact_id(desk: str, params: dict) -> str:
    return (
        f"{desk}_l{params['lookback_weeks']}"
        f"_s{params['skip_weeks']}"
        f"_n{params['top_n']}"
    )


def propose(
    desk: str,
    space_name: str,
    n: int,
    *,
    seed: int = 42,
    candidates_root: Path = Path("methodology/candidates"),
) -> tuple[str, list[Candidate]]:
    space_path = Path("methodology/space") / f"{space_name}.yaml"
    if not space_path.exists():
        raise FileNotFoundError(f"Search space not found: {space_path}")
    space = yaml.safe_load(space_path.read_text(encoding="utf-8"))
    grid: dict[str, list] = space.get("grid", {})
    fixed: dict = space.get("fixed", {})
    base_artifact = str(space.get("base_artifact", "v0"))

    keys = list(grid)
    combinations = [
        dict(zip(keys, values)) for values in itertools.product(*grid.values())
    ]
    rng = random.Random(seed)
    rng.shuffle(combinations)
    selected = combinations[: max(1, n)]

    batch_id = _next_batch_id(candidates_root)
    batch_dir = candidates_root / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    base_dir = Path("methodology/desks/trend") / base_artifact
    candidates: list[Candidate] = []
    manifest = []
    for index, params in enumerate(selected):
        merged = {**params, **fixed}
        artifact_id = _artifact_id(desk, merged)
        artifact_dir = batch_dir / artifact_id
        artifact_dir.mkdir(parents=True, exist_ok=True)
        (artifact_dir / "params.json").write_text(
            json.dumps(merged, indent=2, sort_keys=True), encoding="utf-8"
        )
        if (base_dir / "rules.md").exists():
            shutil.copy2(base_dir / "rules.md", artifact_dir / "rules.md")
        if (base_dir / "prompts").exists():
            shutil.copytree(
                base_dir / "prompts", artifact_dir / "prompts", dirs_exist_ok=True
            )
        candidates.append(
            Candidate(
                artifact_id=artifact_id,
                batch_id=batch_id,
                desk=desk,
                params=merged,
                params_path=artifact_dir / "params.json",
            )
        )
        manifest.append(
            {
                "artifact_id": artifact_id,
                "artifact_path": str(artifact_dir / "params.json"),
                "params": merged,
                "index": index,
            }
        )

    (batch_dir / "manifest.json").write_text(
        json.dumps(
            {
                "batch_id": batch_id,
                "desk": desk,
                "space": space_name,
                "seed": seed,
                "candidates": manifest,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return batch_id, candidates
