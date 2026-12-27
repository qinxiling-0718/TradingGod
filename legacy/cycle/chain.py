"""CCL/PCB chain definition and its verification checklists.

The chain is intentionally narrow: high-speed copper-clad laminate (CCL) and
high-layer PCB used by AI servers, GPUs and 800G/1.6T switches. Upstream
materials (low-Dk glass fabric, PPO/PCH resin, HVLP copper foil) are treated
as supply constraints rather than separate investment targets.

This module is static knowledge. Evidence is stored in the ledger; phase
classification lives in ``cycle.classifier``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from cycle.models import Phase, Signal


@dataclass(frozen=True)
class IndicatorRule:
    """A monitored indicator: what to look at and what signal it feeds."""

    key: str
    name: str
    node: str
    default_signal: Signal
    lead: str  # 领先 / 同步 / 滞后
    hint: str


@dataclass(frozen=True)
class CheckItem:
    """One verification item attached to a phase."""

    indicator: str
    text: str


@dataclass(frozen=True)
class ChainDefinition:
    """Static definition of one supply-demand chain."""

    chain_id: str
    name: str
    thesis: str
    nodes: tuple[str, ...]
    indicators: tuple[IndicatorRule, ...]
    phase_checks: dict[Phase, tuple[CheckItem, ...]]
    watch_names: dict[str, tuple[str, ...]]

    def indicator(self, key: str) -> Optional[IndicatorRule]:
        for rule in self.indicators:
            if rule.key == key:
                return rule
        return None


CCL_PCB_CHAIN = ChainDefinition(
    chain_id="ccl_pcb",
    name="CCL/PCB（AI服务器/高速交换机）",
    thesis=(
        "AI服务器与800G/1.6T交换机拉动高多层PCB和高速CCL需求；"
        "高端CCL（M6/M7/M8）、低介电玻纤布、PPO/PCH树脂、HVLP铜箔扩产周期长，"
        "供给扩张慢于需求时出现量价齐升。核心不是终局空间，而是"
        "‘谁在涨价、谁在扩产、对手为什么跟不上、紧缺何时缓解’。"
    ),
    nodes=("需求", "PCB", "CCL", "上游材料"),
    indicators=(
        IndicatorRule(
            key="demand_ai_server",
            name="AI服务器/加速卡出货与订单",
            node="需求",
            default_signal=Signal.DEMAND_UP,
            lead="领先",
            hint="GPU/加速卡出货、AI服务器ODM订单与能见度、云厂采购节奏",
        ),
        IndicatorRule(
            key="demand_switch",
            name="800G/1.6T交换机出货",
            node="需求",
            default_signal=Signal.DEMAND_UP,
            lead="领先",
            hint="交换机速率升级节奏、单机PCB价值量变化",
        ),
        IndicatorRule(
            key="customer_qualification",
            name="客户认证/送样进展",
            node="需求",
            default_signal=Signal.DEMAND_UP,
            lead="领先",
            hint="GB系列/新交换机平台认证、送样、AVL导入进度",
        ),
        IndicatorRule(
            key="ccl_asp",
            name="高端CCL（M6/M7/M8）ASP",
            node="CCL",
            default_signal=Signal.PRICE_UP,
            lead="领先",
            hint="季度ASP、AI料号占比、提价幅度与持续性",
        ),
        IndicatorRule(
            key="ccl_price_hike",
            name="CCL提价函与客户接受度",
            node="CCL",
            default_signal=Signal.PRICE_UP,
            lead="领先",
            hint="提价是否被大客户全额接受，还是只停留在报价函",
        ),
        IndicatorRule(
            key="glass_fabric",
            name="低介电玻纤布价格与交期",
            node="上游材料",
            default_signal=Signal.TIGHTNESS,
            lead="领先",
            hint="Low-Dk布供给、交期、是否出现配额",
        ),
        IndicatorRule(
            key="ppo_resin",
            name="PPO/PCH树脂供给与价格",
            node="上游材料",
            default_signal=Signal.TIGHTNESS,
            lead="领先",
            hint="高频树脂供应集中度、AI料号抢货情况",
        ),
        IndicatorRule(
            key="copper_foil",
            name="HVLP铜箔加工费与交期",
            node="上游材料",
            default_signal=Signal.TIGHTNESS,
            lead="领先",
            hint="加工费上调与交期拉长；需与CCL提价同步验证，避免只看铜价",
        ),
        IndicatorRule(
            key="ccl_utilization",
            name="CCL/PCB稼动率",
            node="CCL",
            default_signal=Signal.TIGHTNESS,
            lead="同步",
            hint="AI产线稼动率、是否满产、交期是否被动拉长",
        ),
        IndicatorRule(
            key="lead_time",
            name="高端CCL/PCB交期",
            node="CCL",
            default_signal=Signal.TIGHTNESS,
            lead="领先",
            hint="交期从常态到拉长，再到回落，是供给松紧的直观刻度",
        ),
        IndicatorRule(
            key="inventory_days",
            name="CCL/PCB库存天数",
            node="PCB",
            default_signal=Signal.TIGHTNESS,
            lead="同步",
            hint="库存下降=紧张；库存回升=需求或供给开始缓和",
        ),
        IndicatorRule(
            key="expansion_announce",
            name="扩产公告/环评/设备招标",
            node="CCL",
            default_signal=Signal.EXPANSION_ANNOUNCED,
            lead="领先",
            hint="公告到投产通常1-2年；重点看谁扩、扩什么等级、对手是否跟进",
        ),
        IndicatorRule(
            key="expansion_online",
            name="新产能投产/爬坡",
            node="CCL",
            default_signal=Signal.EXPANSION_ONLINE,
            lead="同步",
            hint="新产能实际投产、良率爬坡、客户认证进度",
        ),
        IndicatorRule(
            key="competitor_expansion",
            name="二线厂商扩产与认证进度",
            node="CCL",
            default_signal=Signal.SUPPLY_DISCIPLINE,
            lead="领先",
            hint="对手扩产慢、认证受限=供给纪律；对手集中扩产=拥挤风险",
        ),
        IndicatorRule(
            key="order_cut",
            name="砍单/推迟拉货",
            node="需求",
            default_signal=Signal.EASING,
            lead="领先",
            hint="客户砍单、推迟提货、订单能见度缩短",
        ),
    ),
    phase_checks={
        Phase.GERMINATION: (
            CheckItem(
                "demand_ai_server",
                "AI服务器/加速卡订单能见度连续改善，而非单月波动",
            ),
            CheckItem(
                "customer_qualification",
                "国内CCL/PCB厂进入新平台送样或认证流程",
            ),
            CheckItem(
                "demand_switch",
                "800G向1.6T升级带来单机PCB价值量提升的明确证据",
            ),
        ),
        Phase.VALIDATION: (
            CheckItem(
                "ccl_price_hike",
                "提价函落地并被至少两家大客户接受，而不是只有报价函",
            ),
            CheckItem(
                "lead_time",
                "高端CCL交期明显拉长，出现配额或插单困难",
            ),
            CheckItem(
                "glass_fabric",
                "低介电玻纤布/树脂/铜箔中至少一种出现供给紧张",
            ),
            CheckItem(
                "ccl_utilization",
                "头部厂商AI产线稼动率维持高位",
            ),
        ),
        Phase.ACCELERATION: (
            CheckItem(
                "ccl_asp",
                "高端CCL ASP连续两个季度上涨，且AI料号占比提升",
            ),
            CheckItem(
                "ccl_utilization",
                "行业稼动率维持90%以上，交期未见缓解",
            ),
            CheckItem(
                "expansion_announce",
                "头部厂商公告扩产，但新产能尚未投产",
            ),
            CheckItem(
                "competitor_expansion",
                "二线厂商扩产与认证明显慢于需求，供给纪律仍在",
            ),
        ),
        Phase.CROWDING: (
            CheckItem(
                "expansion_online",
                "新增产能开始投产或爬坡，供给增量可见",
            ),
            CheckItem(
                "expansion_announce",
                "多家厂商同时公告扩产，扩产成为行业共识",
            ),
            CheckItem(
                "lead_time",
                "交期从高点回落，涨价函不再被全额接受",
            ),
            CheckItem(
                "inventory_days",
                "渠道或客户库存天数开始回升",
            ),
        ),
        Phase.REVERSAL: (
            CheckItem(
                "ccl_asp",
                "高端CCL ASP环比转平或下跌",
            ),
            CheckItem(
                "order_cut",
                "客户砍单、推迟拉货或订单能见度明显缩短",
            ),
            CheckItem(
                "ccl_utilization",
                "稼动率下行，AI产线不再满产",
            ),
            CheckItem(
                "expansion_online",
                "竞争对手新产能集中释放，供给转为宽松",
            ),
        ),
    },
    watch_names={
        "需求": (
            "英伟达GB系列出货与指引",
            "800G/1.6T交换机出货",
            "北美云厂capex指引",
        ),
        "PCB": (
            "沪电股份 002463.SZ",
            "深南电路 002916.SZ",
            "胜宏科技 300476.SZ",
            "东山精密 002384.SZ",
            "景旺电子 603228.SH",
            "鹏鼎控股 002938.SZ",
        ),
        "CCL": (
            "生益科技 600183.SH",
            "华正新材 603186.SH",
            "南亚新材 688519.SH",
            "金安国纪 002636.SZ",
        ),
        "上游材料": (
            "低介电玻纤布（具体标的待核实）",
            "PPO/PCH树脂（具体标的待核实）",
            "HVLP铜箔（具体标的待核实）",
        ),
    },
)
