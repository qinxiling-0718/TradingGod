"""Methodology artifact loading and hashing."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MethodologyArtifact:
    desk: str
    artifact_id: str
    params: dict
    params_path: Path
    rules_path: Path | None
    prompts_dir: Path | None
    hash: str


def artifact_hash(params: dict, rules_path: Path | None, prompts_dir: Path | None) -> str:
    digest = hashlib.sha256(
        json.dumps(params, sort_keys=True, ensure_ascii=False).encode("utf-8")
    )
    if rules_path and rules_path.exists():
        digest.update(rules_path.read_text(encoding="utf-8").encode("utf-8"))
    if prompts_dir and prompts_dir.exists():
        for path in sorted(prompts_dir.glob("*.md")):
            digest.update(path.read_text(encoding="utf-8").encode("utf-8"))
    return digest.hexdigest()[:16]


def load_artifact(desk: str, artifact: str) -> MethodologyArtifact:
    candidate = Path(artifact)
    if candidate.suffix == ".json" and candidate.exists():
        params_path = candidate
        artifact_id = (
            candidate.parent.name if candidate.name == "params.json" else candidate.stem
        )
    else:
        artifact_id = artifact
        params_path = Path("methodology") / "desks" / desk / artifact / "params.json"
    if not params_path.exists():
        raise FileNotFoundError(f"Artifact params not found: {params_path}")
    params = json.loads(params_path.read_text(encoding="utf-8"))
    rules_path = params_path.parent / "rules.md"
    prompts_dir = params_path.parent / "prompts"
    return MethodologyArtifact(
        desk=desk,
        artifact_id=artifact_id,
        params=params,
        params_path=params_path,
        rules_path=rules_path if rules_path.exists() else None,
        prompts_dir=prompts_dir if prompts_dir.exists() else None,
        hash=artifact_hash(params, rules_path, prompts_dir),
    )
