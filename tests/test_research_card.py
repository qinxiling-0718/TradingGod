"""Public templates should work in a clean checkout without any saved studies."""
import pytest

from tools import research_card
from tools.market_history import REPLAYS


def test_only_the_selected_question_is_inserted(tmp_path):
    fields = research_card.questions()
    assert set(fields) == {"未知买盘", "预期形成", "新需求", "产业传导", "流动性修复", "载体替换", "拥挤与退出"}
    for i, (kind, body) in enumerate(fields.items()):
        key = f"R{i:03}"
        path = research_card.create(key, kind, folder=tmp_path / "cards")
        card = path.read_text(encoding="utf-8")
        assert path.name == key + ".md"
        assert card.startswith(f"# {key} ·") and "<!-- card:" not in card
        assert body in card and all(block not in card for name, block in fields.items() if name != kind)
        first, rest = card.split("## 本次要查的事")
        for label in ["为何现在看", "改了哪一句", "下一步只查一件事", "持仓例外", "资料缺口"]:
            assert label in first
        assert rest.index(body) < rest.index("最强的另一种解释") < rest.index("<details>")
        assert "首次可知时间" in rest and "市场变化" in rest and "研究变化" in rest


def test_card_id_cannot_overwrite_history(tmp_path):
    dest = research_card.create("R001", "未知买盘", folder=tmp_path)
    dest.write_text("locked", encoding="utf-8")
    with pytest.raises(FileExistsError):
        research_card.create("R001", "产业传导", folder=tmp_path)
    assert dest.read_text(encoding="utf-8") == "locked"


@pytest.mark.parametrize("key", ["../x", "C:/x", "A\\B", "A.md", "CON", "nul", "R" * 49, ""])
def test_bad_ids_fail_before_creating_a_directory(tmp_path, key):
    with pytest.raises(ValueError):
        research_card.create(key, "载体替换", folder=tmp_path / "cards")
    assert not list(tmp_path.iterdir())


def test_private_outputs_are_separate_from_templates_and_briefs():
    local = research_card.ROOT / "local_research"
    assert research_card.CARDS == local / "cards"
    assert REPLAYS == local / "replays"
    assert not research_card.GUIDES.is_relative_to(local)
