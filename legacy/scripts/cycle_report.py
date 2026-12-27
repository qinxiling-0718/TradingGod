"""Print the CCL/PCB cycle ledger: phase, evidence balance, gaps.

Usage:
  uv run python scripts/cycle_report.py
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from cycle import (
    CCL_PCB_CHAIN,
    EvidenceLedger,
    Phase,
    Signal,
    Verification,
    classify,
    next_phase,
)
from cycle.models import Direction

MAX_RECENT = 8
LOW_CONFIDENCE = 0.5

_LEVEL_RANK = {
    Verification.CONFIRMED: 2,
    Verification.PARTIAL: 1,
    Verification.UNVERIFIED: 0,
}
_MARK = {
    2: "[已确认]",
    1: "[部分]",
    0: "[仅线索]",
    -1: "[未见证据]",
}


def _indicator_levels(evidence) -> dict[str, int]:
    levels: dict[str, int] = {}
    for item in evidence:
        rank = _LEVEL_RANK[item.verification]
        levels[item.indicator] = max(levels.get(item.indicator, -1), rank)
    return levels


def _print_checklist(title: str, chain, phase: Phase, levels: dict[str, int]) -> None:
    print()
    print(f"{title} —— {phase.value}期检查清单")
    for item in chain.phase_checks[phase]:
        mark = _MARK[levels.get(item.indicator, -1)]
        print(f"  {mark} {item.text}")


def _print_signals(title: str, assessment) -> None:
    parts = [
        f"{signal.value} {assessment.signals.get(signal, 0.0):.1f}"
        for signal in Signal
        if assessment.signals.get(signal, 0.0) > 0
    ]
    print(f"{title}: " + (" | ".join(parts) if parts else "无"))


def main() -> None:
    chain = CCL_PCB_CHAIN
    ledger = EvidenceLedger()
    added = ledger.sync_seed()
    evidence = ledger.all(chain.chain_id)

    print("=" * 72)
    print(f"{chain.name} —— 供给需求周期台账")
    print("=" * 72)
    print(f"链条逻辑: {chain.thesis}")

    if not evidence:
        print()
        print("证据台账为空，请先运行种子同步。")
        return

    print()
    print(f"台账证据: {len(evidence)} 条（本次新增 {added} 条，存储于 cycle_evidence）")

    verification_counts = Counter(item.verification for item in evidence)
    print(
        "核实状态: "
        + " | ".join(
            f"{level.value} {verification_counts.get(level, 0)}"
            for level in Verification
        )
    )

    node_counts = Counter(item.node for item in evidence)
    print(
        "节点分布: "
        + " | ".join(f"{node} {node_counts.get(node, 0)}" for node in chain.nodes)
    )

    direction_counts = Counter(item.direction for item in evidence)
    print(
        "证据方向: "
        + " | ".join(
            f"{direction.value} {direction_counts.get(direction, 0)}"
            for direction in Direction
        )
    )

    signal_counts = Counter(item.signal for item in evidence)
    print(
        "信号条数: "
        + " | ".join(
            f"{signal.value} {signal_counts.get(signal, 0)}" for signal in Signal
        )
    )
    crowding_signals = (
        Signal.EXPANSION_ANNOUNCED,
        Signal.EXPANSION_ONLINE,
        Signal.EASING,
    )
    print(
        "拥挤度观察: "
        + " | ".join(
            f"{signal.value} {signal_counts.get(signal, 0)}"
            for signal in crowding_signals
        )
    )

    strict = classify(evidence)
    scenario = classify(evidence, include_unverified=True)

    print()
    print("-" * 72)
    print("当前阶段（只用已确认 / 部分确认证据）")
    if strict.phase is None:
        print("  判定: 证据不足 —— 暂不给出阶段结论")
        for line in strict.missing:
            print(f"  原因: {line}")
    else:
        print(f"  判定: {strict.phase.value}")
        print(
            f"  置信度: {strict.confidence:.2f}"
            f"（条件覆盖 {strict.coverage:.0%}，确认质量 {strict.support_quality:.0%}）"
        )
        for line in strict.matched:
            print(f"  已满足: {line}")
        if strict.phase is not Phase.REVERSAL and strict.confidence < LOW_CONFIDENCE:
            print("  提示: 置信度偏低，只能作为观察假设，不能作为加仓依据")
    _print_signals("  加权信号(严格)", strict)

    print()
    print("待核实情景（假设所有待核实线索成立，仅用于排验证顺序）")
    if scenario.phase is None:
        print("  判定: 仍不足以触发任何阶段规则")
    else:
        print(f"  若线索成立 -> {scenario.phase.value}")
        print(
            f"  条件覆盖: {scenario.coverage:.0%}"
            f" | 确认质量: {scenario.support_quality:.0%}"
            f" | 情景置信度: {scenario.confidence:.2f}"
        )
        for line in scenario.matched:
            print(f"  已满足: {line}")
        for line in scenario.missing:
            print(f"  未满足: {line}")
    _print_signals("  加权信号(情景)", scenario)

    print()
    print("-" * 72)
    print("什么变了（按台账顺序，不代表时间先后；中性扩产线索已单列）")
    recent = [
        item for item in evidence if item.direction is not Direction.NEUTRAL
    ][:MAX_RECENT]
    for item in recent:
        print(
            f"  [{item.direction.value}] {item.node} | "
            f"{item.verification.value} | {item.statement}"
        )
        print(f"      来源: {item.source}（{item.source_type}）")

    focus = strict.phase or scenario.phase or Phase.GERMINATION
    focus_label = "当前" if strict.phase else "情景"
    levels = _indicator_levels(evidence)
    _print_checklist(f"什么还没被验证（{focus_label}）", chain, focus, levels)

    upcoming = next_phase(focus)
    if upcoming is not None:
        _print_checklist("进入下一阶段需要看到", chain, upcoming, levels)

    print()
    print("-" * 72)
    print("相关标的 / 观察对象")
    for node, names in chain.watch_names.items():
        print(f"  {node}: " + " | ".join(names))

    print()
    print("说明: 待核实条目不参与严格判定；阶段结论必须能追溯到已确认的一手来源。")


if __name__ == "__main__":
    main()
