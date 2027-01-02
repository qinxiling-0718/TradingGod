"""Create one local Markdown research card from the shared, blank templates."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT / "docs" / "market-behavior"
CARDS = ROOT / "local_research" / "cards"


def questions() -> dict[str, str]:
    text = (GUIDES / "cards.md").read_text(encoding="utf-8")
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return {name: body.strip() for name, body in zip(parts[1::2], parts[2::2], strict=True)}


def create(card_id: str, kind: str, *, folder: Path = CARDS) -> Path:
    if (not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", card_id)
            or re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", card_id, re.I)):
        raise ValueError("编号需以英文字母开头，限 48 个字母、数字、下划线或连字符")
    fields = questions()
    if kind not in fields:
        raise ValueError("未知研究问题")
    guide = (GUIDES / "attention-cards.md").read_text(encoding="utf-8")
    _, start, tail = guide.partition("<!-- card:start -->")
    template, end, _ = tail.partition("<!-- card:end -->")
    if not start or not end or template.count("<!-- card:questions -->") != 1:
        raise ValueError("个股卡模板缺少必要标记")
    text = template.strip().replace("〔问题编号〕", card_id).replace(
        "<!-- card:questions -->", f"**{kind}**\n\n{fields[kind]}"
    )
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{card_id}.md"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text + "\n")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="在本机创建一张空白个股研究卡，不读取持仓或历史研究。")
    parser.add_argument("id", help="新问题编号，如 R001")
    parser.add_argument("kind", choices=questions())
    args = parser.parse_args()
    try:
        print(create(args.id, args.kind))
    except FileExistsError:
        parser.exit(2, "编号已使用，未覆盖原卡。请续写原卡或使用新编号。\n")
    except (ValueError, OSError) as error:
        parser.exit(2, f"{error}\n")
