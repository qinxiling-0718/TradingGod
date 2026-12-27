"""Validate project skills and their role references."""

from __future__ import annotations

from pathlib import Path

import yaml

SKILLS_ROOT = Path(".trae/skills")
ROLES_PATH = Path("tg/agents/roles.yaml")


def _frontmatter(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), path
    front, body = text[4:].split("\n---\n", 1)
    return yaml.safe_load(front), body


def test_skill_frontmatter_and_names():
    paths = sorted(SKILLS_ROOT.glob("*/SKILL.md"))
    assert paths, "no project skills found"
    for path in paths:
        meta, body = _frontmatter(path)
        assert meta["name"] == path.parent.name
        description = meta["description"]
        assert description and "\n" not in description
        assert ": " not in description
        assert "<" not in description and ">" not in description
        assert body.strip()
        assert len(path.read_text(encoding="utf-8").splitlines()) < 500


def test_role_skill_references_exist():
    payload = yaml.safe_load(ROLES_PATH.read_text(encoding="utf-8")) or {}
    for role in payload.get("roles", []):
        skill = role.get("skill")
        if not skill:
            continue
        path = SKILLS_ROOT / skill / "SKILL.md"
        assert path.exists(), f"{role['name']} references missing skill {skill}"
