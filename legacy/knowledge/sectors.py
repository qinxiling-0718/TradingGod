"""AI Infrastructure Supply Chain Knowledge Base.

Structured knowledge for 11 AI sub-sectors:
  - Investment thesis, key drivers, valuation framework
  - Tracking metrics (leading / coincident / lagging)
  - Competitive dynamics and moat analysis
  - Cycle position and inflection signals
  - Catalyst calendar and risk factors

Design philosophy:
  - 80% static knowledge (version-controlled in git)
  - 20% semi-static fields (cycle phase, catalyst dates) — updated quarterly
  - Importable by report generators, stock analyzers, and future automation pipelines

Usage:
    from knowledge import KnowledgeBase

    kb = KnowledgeBase()
    print(kb.chain_summary())
    print(kb.sector_report("optical_modules"))
    stocks = kb.stocks_for("optical_modules")
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# ── Leaf Dataclasses ─────────────────────────────────────────────────


@dataclass
class TrackingMetric:
    """A single indicator to monitor for a sector."""

    name: str  # Chinese name
    name_en: str = ""  # English name
    unit: str = ""  # "亿美元", "万只", "%", etc.
    frequency: str = "quarterly"  # weekly / monthly / quarterly / annual
    source: str = ""  # "公司财报", "AKShare", "产业链调研", etc.
    interpretation: str = ""  # How to read the metric
    lag_lead: str = "coincident"  # leading / coincident / lagging


@dataclass
class SectorMetrics:
    """Organized collection of tracking indicators by lead/lag type."""

    leading: list[TrackingMetric] = field(default_factory=list)
    coincident: list[TrackingMetric] = field(default_factory=list)
    lagging: list[TrackingMetric] = field(default_factory=list)
    key_watch_items: list[str] = field(default_factory=list)


@dataclass
class CompetitiveDynamics:
    """Competitive landscape and barrier analysis."""

    barriers_to_entry: list[str] = field(default_factory=list)
    domestic_vs_foreign_gap: str = ""
    domestic_leaders: list[str] = field(default_factory=list)
    foreign_competitors: list[str] = field(default_factory=list)
    substitution_timeline: str = ""
    market_structure: str = ""
    moat_type: str = ""  # technology / customer-relationship / scale / regulation / brand


@dataclass
class CycleAssessment:
    """Where the sector is in its investment cycle."""

    phase: str = ""  # early / growth / mature / consolidation
    confidence: str = ""  # high / medium / low
    key_uncertainties: list[str] = field(default_factory=list)
    inflection_signals: list[str] = field(default_factory=list)
    next_inflection_eta: str = ""  # "2026H2", "2027Q1", etc.


@dataclass
class CatalystCalendar:
    """Known upcoming events and catalysts."""

    earnings_seasons: str = ""
    product_launches: list[str] = field(default_factory=list)
    industry_conferences: list[str] = field(default_factory=list)
    policy_events: list[str] = field(default_factory=list)
    seasonal_patterns: str = ""


@dataclass
class SectorRisks:
    """Sector-specific risk catalog."""

    policy_risks: list[str] = field(default_factory=list)
    technology_risks: list[str] = field(default_factory=list)
    supply_chain_risks: list[str] = field(default_factory=list)
    customer_concentration: str = ""
    macro_sensitivity: str = ""
    valuation_specific: str = ""


# ── Top-Level Sector Profile ────────────────────────────────────────


@dataclass
class SectorProfile:
    """Complete knowledge profile for one AI sub-sector."""

    # Identity
    sector_code: str = ""
    sector_name: str = ""
    layer: int = 0  # 2, 3, or 4
    layer_label: str = ""  # "核心半导体" / "算力基础设施" / "AI应用"
    chain_node: str = ""  # Key into AI_INDUSTRY_CHAINS
    description: str = ""

    # Investment thesis
    value_proposition: str = ""
    key_drivers: list[str] = field(default_factory=list)
    revenue_drivers: list[str] = field(default_factory=list)
    margin_drivers: list[str] = field(default_factory=list)
    valuation_framework: str = ""
    winner_attributes: str = ""

    # Sub-objects
    metrics: SectorMetrics = field(default_factory=SectorMetrics)
    competition: CompetitiveDynamics = field(default_factory=CompetitiveDynamics)
    cycle: CycleAssessment = field(default_factory=CycleAssessment)
    catalysts: CatalystCalendar = field(default_factory=CatalystCalendar)
    risks: SectorRisks = field(default_factory=SectorRisks)

    # Stock labels that match AI_STOCKS entries
    stock_labels: list[str] = field(default_factory=list)


# ══════════════════════════════════════════════════════════════════════
# 11 AI Sub-Sector Profiles
# ══════════════════════════════════════════════════════════════════════


def _build_all_sectors() -> list[SectorProfile]:
    """Factory: build and return all 11 sector profiles."""

    return [
        # ══════════════════════════════════════════════════════════════
        # LAYER 2 — 核心半导体 (The Silicon Foundation)
        # ══════════════════════════════════════════════════════════════

        # ── 1. 半导体设备 ──────────────────────────────────────────
        SectorProfile(
            sector_code="semicon_equipment",
            sector_name="半导体设备",
            layer=2,
            layer_label="核心半导体",
            chain_node="mechanical_equipment",
            description=(
                "半导体设备是芯片制造的基础工具，包括刻蚀机、薄膜沉积、光刻机（非中国厂商）、"
                "清洗、检测、离子注入等环节。设备决定了芯片制程的天花板——没有先进设备就没有先进芯片。"
                "中国半导体设备厂商目前主要集中在成熟制程（28nm及以上）和特定环节（刻蚀、沉积、清洗），"
                "在光刻、检测等高端环节仍严重依赖进口。2023-2025年中国半导体设备国产化率从15%提升至约25%，"
                "但先进制程（14nm以下）设备国产化率仍不足10%。"
                "AI需求驱动逻辑：GPU/HBM/先进封装产能扩张→晶圆厂和设备capex增加→设备订单增长。"
            ),
            value_proposition=(
                "半导体设备是AI产业链中最具'铲子'属性的环节——无论哪家芯片厂胜出，都需要买设备。"
                "国产替代是这个赛道最核心的alpha来源：美国制裁越严，国产设备导入越快。"
                "当前处于国产替代加速期（2024-2028），头部设备厂商订单增速40-60%，远超全球设备行业15-20%的增速。"
                "估值锚点：PEG在0.5-1.0之间为合理，高于1.5需谨慎。设备厂商的特点是订单领先营收约2-3个季度，"
                "因此合同负债/在手订单是比当期营收更好的先行指标。"
            ),
            key_drivers=[
                "中芯国际/华虹/长存等国内晶圆厂capex预算增速（需求端直接驱动）",
                "美国对华半导体设备出口管制升级节奏（越严=国产替代越紧迫）",
                "先进封装（CoWoS/HBM）设备需求爆发——AI芯片的关键瓶颈",
                "关键零部件（射频电源、真空泵、阀门）国产化进度",
                "半导体设备国产化率从25%→50%的爬坡速度",
            ],
            revenue_drivers=[
                "国内晶圆厂产能扩张：中芯国际(北京/上海/深圳/临港四大基地)、华虹(无锡)、长存(武汉)等",
                "单万片晶圆/月产能对应设备投资约5-8亿美元(28nm)至15-20亿美元(7nm)",
                "先进封装设备需求：台积电CoWoS月产能从35k→70k→100k wpm，长电/通富同步扩张",
            ],
            margin_drivers=[
                "产品结构升级：成熟制程设备(毛利率35-40%)→先进制程设备(毛利率45-55%)",
                "零部件国产化：降低BOM成本5-15%",
                "规模效应：年出货从10台→50台→100台，单位研发和制造成本显著下降",
            ],
            valuation_framework=(
                "核心用PEG，正常区间0.6-1.2。设备厂商订单领先营收2-3个季度，"
                "关注合同负债/存货QoQ增速作为前瞻指标。前瞻PE<30x+PEG<0.8=低估区间。"
            ),
            winner_attributes=(
                "1) 在关键工艺环节(刻蚀/沉积/清洗/检测)进入中芯国际/华虹的量产产线；"
                "2) 产品从单一设备向平台型(多个工艺环节)扩展；"
                "3) 关键零部件自研率提升(降低海外供应链依赖)；"
                "4) 在新兴领域(先进封装/SiC/3D DRAM)有先发布局。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="国内晶圆厂Capex指引",
                        name_en="Domestic Fab Capex Guidance",
                        unit="亿美元",
                        frequency="quarterly",
                        source="中芯/华虹/长存等公司财报及业绩会",
                        interpretation="Capex增速>30%→未来2-4季度设备订单强劲。Capex增速<10%→行业下行信号。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="半导体设备合同负债(预收款/QoQ增速)",
                        name_en="Semicon Equipment Contract Liabilities QoQ",
                        unit="%",
                        frequency="quarterly",
                        source="北方华创/中微公司/拓荆科技等财报",
                        interpretation="合同负债QoQ>20%→未来营收确定性强。合同负债QoQ转负→订单开始萎缩。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="美国BIS对华设备管制更新",
                        name_en="US BIS Equipment Export Control Updates",
                        unit="定性",
                        frequency="annual",
                        source="美国商务部/BIS公告",
                        interpretation="管制升级→国产替代加速(短期利空、中长期利好设备厂商)。管制放松→竞争加剧风险。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="ASML/AMAT/LAM对华出货数据",
                        name_en="ASML/AMAT/LAM China Shipment Data",
                        unit="亿欧元/亿美元",
                        frequency="quarterly",
                        source="海外设备龙头财报",
                        interpretation="海外设备对华出货下降+国产设备营收上升=国产替代在加速。反之=国产替代减速。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="半导体设备厂商季度营收/毛利率",
                        name_en="Equipment Vendor Revenue / Gross Margin",
                        unit="亿元/%",
                        frequency="quarterly",
                        source="公司财报",
                        interpretation="营收QoQ>20%+毛利率提升=量价齐升。营收增长但毛利率下降=竞争或成本压力。",
                        lag_lead="coincident",
                    ),
                ],
                lagging=[
                    TrackingMetric(
                        name="国产设备在国内晶圆厂中的市占率",
                        name_en="Domestic Equipment Market Share in Chinese Fabs",
                        unit="%",
                        frequency="annual",
                        source="SEMI/行业报告",
                        interpretation="市占率从25%→30%→50%的爬坡轨迹验证国产替代逻辑。",
                        lag_lead="lagging",
                    ),
                ],
                key_watch_items=[
                    "中芯国际是否获得7nm以下制程设备许可(影响设备技术路线)",
                    "台积电CoWoS扩产节奏→先进封装设备需求",
                    "3D DRAM设备需求何时启动(兆易/长鑫的研发进展)",
                    "日本/荷兰是否跟随美国加强对华设备管制",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "技术壁垒：半导体设备需要多学科交叉(物理/化学/材料/精密机械)，单台设备研发投入5-20亿，周期3-5年",
                    "客户认证壁垒：进入晶圆厂产线需要12-24个月的验证周期，一旦通过具有极强的黏性(更换成本极高)",
                    "专利壁垒：海外龙头在关键工艺上拥有数十年积累的专利壁垒",
                    "供应链壁垒：关键零部件(射频电源/真空泵/光学系统)由美日德少数供应商垄断",
                ],
                domestic_vs_foreign_gap=(
                    "刻蚀(中微/北方华创)：28nm已追平，14nm接近，7nm仍有3-5年差距。"
                    "薄膜沉积(拓荆)：28nm已量产，14nm验证中。"
                    "清洗(盛美)：已进入5nm产线，是差距最小的环节。"
                    "检测(中科飞测/精测)：光学检测已追至28nm，电子束检测差距较大(5-7年)。"
                    "光刻：中国无EUV能力，DUV依赖ASML二手设备。"
                    "总体判断：中国在成熟制程(28nm+)已有完整设备链，先进制程(14nm以下)还需3-5年。"
                ),
                domestic_leaders=[
                    "北方华创(002371) — 国内最大半导体设备平台，覆盖刻蚀/薄膜/清洗/炉管",
                    "中微公司(688012) — 刻蚀机龙头，CCP刻蚀进入5nm产线",
                    "盛美上海(688082) — 清洗设备龙头，进入5nm",
                    "拓荆科技(688072) — PECVD/ALD薄膜沉积龙头",
                    "华海清科(688120) — CMP设备龙头",
                ],
                foreign_competitors=[
                    "Applied Materials(AMAT/US)",
                    "Lam Research(LRCX/US)",
                    "Tokyo Electron(TEL/JP)",
                    "ASML(NL)",
                    "KLA(US)",
                ],
                substitution_timeline=(
                    "2025-2028：成熟制程(28nm+)设备国产化率从25%→50%。"
                    "2028-2030：先进制程(14nm)部分环节突破。"
                    "2030+：7nm及以下制程设备仍需依赖进口或另辟技术路线。"
                    "先进封装设备国产化窗口更大(不受制程限制)，预计2025-2027年快速突破。"
                ),
                market_structure="全球：高度集中(前5大占>60%份额)。国内：北方华创+中微双龙头格局，各细分环节1-3家竞争。",
                moat_type="技术+客户关系。设备可靠性是晶圆厂的第一考量，价格敏感度相对低。",
            ),
            cycle=CycleAssessment(
                phase="growth",
                confidence="high",
                key_uncertainties=[
                    "美国对华设备管制是否进一步升级(或放松)——这是最大的政策变量",
                    "国内晶圆厂产能扩张节奏是否因产能过剩担忧而放缓",
                    "关键零部件(如射频电源)国产化能否在2027年前突破",
                    "AI芯片需求增速放缓是否导致晶圆厂capex增速下降",
                ],
                inflection_signals=[
                    "上行信号：新晶圆厂项目获批(如中芯7nm线)、新设备进入大客户产线、美国管制升级",
                    "下行信号：晶圆厂产能过剩→capex削减、设备订单出现砍单、美国管制放松→进口替代放缓",
                ],
                next_inflection_eta="2026Q3-Q4(国内晶圆厂2027年Capex预算制定窗口)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="1月底-2月初(业绩预告)、4月(年报+Q1)、8月(中报)、10月(三季报)",
                product_launches=[
                    "北方华创/中微公司新一代刻蚀机发布(通常SEMICON期间)",
                    "先进封装设备(混合键合/TSV)新产品线推出",
                ],
                industry_conferences=[
                    "SEMICON China — 每年3月，上海，全球最大半导体设备展",
                    "SEMICON West — 每年7月，旧金山",
                    "SEMICON Taiwan — 每年9月，台北",
                ],
                policy_events=[
                    "美国BIS出口管制年度更新(通常10月/12月)",
                    "中国大基金三期/四期出资进展",
                    "中国半导体设备采购补贴/税收优惠政策更新",
                ],
                seasonal_patterns="Q1为交付确认淡季(春节)，Q4为交付确认旺季(年末验收冲刺)。设备订单全年分布相对均匀。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "美国出口管制是双刃剑：管制升级利好国产替代(短期)，但若彻底切断设备进口，国内晶圆厂可能因缺少关键设备而减产",
                    "日本/荷兰是否跟进对华设备管制(日荷设备在非光刻环节同样关键)",
                    "国内补贴政策变化：大基金出资金额和节奏影响设备采购意愿",
                ],
                technology_risks=[
                    "技术路线选错风险：如3D NAND向更高层数演进可能导致设备路线根本变化",
                    "Chiplet/先进封装技术路线可能减少对前道先进制程设备的需求",
                    "关键零部件被断供风险(射频电源/真空泵目前90%+依赖进口)",
                ],
                supply_chain_risks=[
                    "关键零部件(射频电源→MKS/AE，真空泵→Edwards/Pfeiffer)几乎完全依赖美日德供应商",
                    "零部件交期长达6-12个月，供应链脆弱",
                ],
                customer_concentration=(
                    "中高：前3大客户(中芯国际/华虹/长存)可能占设备厂商营收50-70%。"
                    "客户capex波动直接影响设备订单。"
                ),
                macro_sensitivity="中等：半导体设备capex与全球半导体周期相关但非完全同步，国产替代提供了独立于周期的alpha。",
                valuation_specific=(
                    "设备股PEG在0.5-1.0为合理区间。当前(2026Q2)部分龙头PEG已低至0.3-0.5，"
                    "包含了市场对晶圆厂capex增速放缓的悲观预期。如果capex维持30%+增速，当前估值极具吸引力。"
                ),
            ),
            stock_labels=["半导体设备"],
        ),

        # ── 2. 芯片设计/制造 ──────────────────────────────────────
        SectorProfile(
            sector_code="chip_design_foundry",
            sector_name="芯片设计/制造",
            layer=2,
            layer_label="核心半导体",
            chain_node="electronics",
            description=(
                "AI芯片是算力的物理载体，是整个AI产业链最核心的价值环节。涵盖AI训练/推理芯片(GPU/ASIC/FPGA)、"
                "存储芯片(HBM/DRAM/NAND)、CPU(服务器/PC)、模拟芯片(电源管理/信号链)、"
                "SoC(物联网/智能终端)、CIS(图像传感器)、MCU(微控制器)等。"
                "AI需求牵引的三大芯片品类：1) 计算芯片(GPU/ASIC)——AI训练和推理的核心算力引擎；"
                "2) 存储芯片(HBM/DRAM)——高带宽存储是AI芯片的关键配套，HBM占GPU BOM成本30-40%；"
                "3) 互联芯片(网络/SerDes)——GPU间高速互联所需的网络芯片和接口IP。"
                "中国芯片设计行业在AI芯片(寒武纪/海光)、存储(兆易创新)、FPGA(紫光国微)、"
                "模拟(圣邦/思瑞浦)等品类已有较完整布局，但在最先进的GPU(GPGPU)和HBM环节与海外差距显著。"
            ),
            value_proposition=(
                "芯片是AI链条中价值量最大、技术壁垒最高的环节。英伟达市值突破10万亿美元的背后，"
                "是GPU在AI训练中近乎垄断的地位。中国芯片投资的逻辑不是'替代英伟达'（短期内不可能），"
                "而是：1) 在英伟达无法覆盖的领域(信创/国产替代/特定推理场景)获得结构性份额；"
                "2) 在英伟达供应链中占据不可替代的位置(如存储/接口/配套芯片)；"
                "3) 在AI应用端(推理芯片/端侧AI)找到差异化机会。"
                "估值框架：AI芯片(高增长高估值，PEG 0.5-1.5)、成熟芯片设计(PEG 0.8-1.5)、晶圆代工(PB为主)。"
            ),
            key_drivers=[
                "英伟达GPU出货量/数据中心营收——全球AI芯片需求的晴雨表",
                "HBM产能扩张节奏(SK海力士/三星/美光)——HBM供不应求持续到2027-2028年",
                "国产替代订单(信创/运营商/金融)——为国产CPU/GPU/FPGA提供确定性需求",
                "AI推理/端侧AI芯片需求——AI从训练走向推理的第二波浪潮",
                "存储周期——DRAM/NAND/NOR Flash价格周期影响存储芯片厂商利润",
            ],
            revenue_drivers=[
                "计算芯片：AI服务器出货量×每台GPU数量×GPU ASP",
                "存储芯片：DRAM/NAND位元需求增长(20-30% YoY)+价格波动(±20-30% QoQ)",
                "模拟芯片：每台设备芯片用量增长(智能化提升芯片密度)",
                "晶圆代工：晶圆出货量×晶圆ASP×产能利用率",
            ],
            margin_drivers=[
                "产品结构：高毛利产品(AI芯片70%+vs传统芯片40-50%)占比提升",
                "制程节点升级：更先进制程芯片ASP更高但设计成本也更高(7nm设计成本5亿美元+)",
                "晶圆代工产能利用率：90%+利用率→毛利率最大化，<70%→毛利率承压",
                "Fabless模式：轻资产，毛利率通常50-65%",
            ],
            valuation_framework=(
                "AI芯片(寒武纪/海光)：高速增长期用PEG(正常0.5-1.5)，重视PS(营收还在爆发期时)。"
                "存储芯片(兆易创新)：周期性较强，PE在周期底部可低至15-20x，顶部可达50-60x。"
                "模拟芯片(圣邦/思瑞浦)：成熟期用PE(25-40x)，关注毛利率稳定性。"
                "晶圆代工(中芯国际)：PB为主(1.0-2.5x)，辅以EV/EBITDA。"
            ),
            winner_attributes=(
                "1) 在AI芯片/存储/关键模拟品类中占据国内领先地位且海外客户在突破；"
                "2) 研发投入持续增长(研发费用率>15%)且专利布局完善；"
                "3) 与下游大客户(互联网/运营商/车企)有深度绑定关系(联合研发/长期供应协议)；"
                "4) 在先进制程(7nm及以下)或Chiplet技术上有所布局。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="英伟达数据中心收入(季度)",
                        name_en="NVIDIA Data Center Revenue",
                        unit="亿美元",
                        frequency="quarterly",
                        source="英伟达财报",
                        interpretation=">200亿且QoQ>20%=AI芯片需求继续爆发。增速放缓至<10%=行业可能进入平台期。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="HBM/DDR5价格及交期",
                        name_en="HBM/DDR5 Price and Lead Time",
                        unit="美元/GB，周",
                        frequency="monthly",
                        source="DRAMeXchange/TrendForce",
                        interpretation="HBM价格上升+交期延长=供不应求持续。HBM开始降价=产能过剩信号。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="北美四大云厂商AI CapEx",
                        name_en="NA Cloud AI Capex",
                        unit="亿美元",
                        frequency="quarterly",
                        source="MSFT/GOOG/AMZN/META财报",
                        interpretation="AI CapEx增速是芯片需求的前瞻指标(1-2个季度领先)。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="国产CPU/GPU信创中标公告",
                        name_en="Domestic CPU/GPU Xinchuang Bid Wins",
                        unit="亿元/万片",
                        frequency="quarterly",
                        source="中国政府采购网/运营商招标公告",
                        interpretation="中标金额QoQ增长→国产替代在加速。中标金额下降→替代节奏放缓。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="芯片设计公司季度营收/毛利率",
                        name_en="Chip Design Revenue / Gross Margin",
                        unit="亿元/%",
                        frequency="quarterly",
                        source="公司财报",
                        interpretation="营收增速30%+且毛利率不降=产品竞争力强。营收增但毛利降=价格战或产品同质化。",
                        lag_lead="coincident",
                    ),
                ],
                lagging=[
                    TrackingMetric(
                        name="全球半导体销售额(分品类)",
                        name_en="Global Semiconductor Sales by Category",
                        unit="亿美元",
                        frequency="monthly",
                        source="SIA/WSTS",
                        interpretation="确认行业景气度方向。存储/逻辑/模拟各品类增速差异反映结构性变化。",
                        lag_lead="lagging",
                    ),
                ],
                key_watch_items=[
                    "英伟达B200/GB300的HBM配置量(堆叠层数从8→12→16)决定HBM需求弹性",
                    "华为昇腾芯片的性能迭代进度(国产AI芯片的天花板)",
                    "长鑫存储的HBM研发进展(国产HBM能否在2028年前量产)",
                    "台积电CoWoS产能扩张节奏(AI芯片的物理瓶颈)",
                    "美国是否对华禁售H100/B200(直接影响国产AI芯片的竞争格局)",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "设计壁垒：先进芯片(7nm以下)设计成本5-10亿美元，设计周期2-3年，需要数百人团队",
                    "IP和架构壁垒：x86/ARM/CUDA生态构成了不可逾越的软件壁垒(寒武纪最大的挑战是CUDA生态)",
                    "制造壁垒：先进制程(7nm以下)只能依赖台积电/三星，中国大陆无法制造",
                    "认证壁垒：进入汽车/工业/服务器市场需要AEC-Q100等行业认证，周期12-24个月",
                ],
                domestic_vs_foreign_gap=(
                    "AI芯片(寒武纪 vs 英伟达)：性能差距约2-3代(3-5年)，但软件生态(CUDA)差距可能10年+。"
                    "CPU(海光/飞腾 vs Intel/AMD)：x86 CPU在服务器市场已接近(海光利用了AMD Zen1授权)，但在PC市场差距大。"
                    "存储(兆易创新 vs 三星/美光/SK海力士)：NOR Flash已全球第二，DRAM/NAND差距显著，HBM为零。"
                    "模拟(圣邦/思瑞浦 vs TI/ADI)：消费级已追平，工业和车规级仍有3-5年差距。"
                    "FPGA(紫光国微 vs Xilinx/Altera)：中低端已替代，高端(7nm以下)差距5年+。"
                ),
                domestic_leaders=[
                    "寒武纪(688256) — AI训练/推理芯片，国内GPU龙头",
                    "海光信息(688041) — x86 CPU+DCU，信创服务器核心供应商",
                    "兆易创新(603986) — NOR Flash全球第二，DRAM积极布局",
                    "紫光国微(002049) — FPGA+特种芯片",
                    "韦尔股份(603501) — CIS图像传感器，全球第三",
                    "圣邦股份(300661) — 国内模拟芯片龙头",
                    "中芯国际(688981) — 国内最大晶圆代工厂",
                ],
                foreign_competitors=[
                    "NVIDIA(US)", "Intel(US)", "AMD(US)",
                    "Samsung(KR)", "SK Hynix(KR)", "Micron(US)",
                    "Qualcomm(US)", "Broadcom(US)", "TI(US)", "ADI(US)",
                    "Xilinx/AMD(US)", "TSMC(TW)",
                ],
                substitution_timeline=(
                    "2026-2028：信创CPU/GPU在政府和关键行业实现基本替代。NOR Flash/MCU国产份额持续提升。"
                    "2028-2030：国产AI推理芯片在云端推理场景有竞争力。DRAM国产初步突破。"
                    "2030+：国产AI训练芯片可能在某些场景接近英伟达(但CUDA生态仍难替代)。"
                ),
                market_structure="极度分化：GPU(英伟达垄断)、CPU(Intel/AMD双寡头)、存储(三星/SK海力士/美光三寡头)、模拟(TI/ADI主导)、FPGA(Xilinx双寡头)。国产在每个细分都是追赶者。",
                moat_type="技术+生态。芯片的技术壁垒已经是全球最高的行业之一，生态壁垒(如CUDA)甚至比技术更难突破。",
            ),
            cycle=CycleAssessment(
                phase="growth",
                confidence="medium",
                key_uncertainties=[
                    "AI芯片需求增速何时从爆发期(100%+YoY)进入成长期(30-50%YoY)",
                    "HBM产能扩张能否在2027-2028年实现供需平衡(影响存储价格和AI芯片成本)",
                    "美国对华芯片禁令是否升级至全面禁止AI芯片出口",
                    "国内AI芯片(寒武纪/海光)能否在2027年前推出有竞争力的7nm以下产品",
                    "存储周期拐点何时到来——NOR Flash/DRAM价格是否在2026H2见顶",
                ],
                inflection_signals=[
                    "上行信号：英伟达财报继续超预期+CapEx指引上调；国产AI芯片获得互联网大客户规模化订单",
                    "下行信号：云厂商开始削减AI CapEx；存储价格见顶回落；国产芯片性能被证明无法满足大模型需求",
                ],
                next_inflection_eta="2026Q3(北美云厂商2027年CapEx预算+英伟达GB300发布)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="1月底-2月初(业绩预告)、4月(年报+Q1)、8月(中报)、10月(三季报)",
                product_launches=[
                    "英伟达GB300发布(预计2026H2)",
                    "寒武纪思元590/690发布",
                    "海光DCU深算三号发布",
                    "兆易创新DRAM新产品线(LPDDR5/HBM?)",
                ],
                industry_conferences=[
                    "英伟达GTC — 每年3月(AI行业最重要的会议)",
                    "Hot Chips — 每年8月",
                    "ISSCC — 每年2月(芯片技术顶级会议)",
                    "中国国际半导体博览会(IC China) — 每年9月",
                ],
                policy_events=[
                    "美国BIS对华芯片出口管制年度更新(10月/12月)",
                    "中国大基金/国家集成电路产业政策更新",
                    "中美贸易谈判中芯片议题的进展",
                ],
                seasonal_patterns="芯片设计公司Q1通常为低点(春节+消费电子淡季)，Q3-Q4为旺季(新手机/新服务器发布+年末备货)。存储芯片季节性相对弱于消费芯片。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "美国对华芯片禁令全面升级——从限制高端GPU扩展到限制所有AI相关芯片(最大尾部风险)",
                    "中国芯片补贴退坡——如果国产替代取得阶段性进展，补贴可能减少",
                    "技术出口管制——国内芯片设计公司流片可能因台积电断供而中断",
                ],
                technology_risks=[
                    "CUDA生态锁死：即使国产芯片硬件追上，软件生态差距可能需要10年+来弥合",
                    "Chiplet/先进封装技术路径可能改变芯片设计范式(利好有先进封装能力的公司)",
                    "量子计算/光子计算等颠覆性技术路径可能使当前芯片架构过时(长期风险)",
                ],
                supply_chain_risks=[
                    "先进制程(7nm以下)代工完全依赖台积电/三星，地缘政治风险极高",
                    "HBM供应被SK海力士/三星垄断，国产替代至少需要3-5年",
                    "EDA工具(Cadence/Synopsys)被断供将中断所有国内芯片设计",
                ],
                customer_concentration=(
                    "差异化：寒武纪/海光高度依赖政府和信创(客户集中度中)，兆易创新客户相对分散(消费电子+工业+汽车)。"
                    "AI芯片公司若获得互联网大客户(字节/阿里/腾讯)订单，可能面临单一客户占比过高(>30%)的风险。"
                ),
                macro_sensitivity=(
                    "高(存储芯片)：DRAM/NAND价格与全球宏观高度相关，经济衰退=存储过剩=价格暴跌。"
                    "中(AI计算芯片)：AI CapEx相对抗周期，但严重衰退下也会推迟采购。"
                    "低(信创芯片)：政府和央企采购相对刚性，不受商业周期影响。"
                ),
                valuation_specific=(
                    "AI芯片估值波动极大：寒武纪PS可以从5x到50x(取决于市场对AI叙事的态度)。"
                    "存储芯片的周期陷阱：PE极低(如PEG 0.1-0.3)时往往是周期顶点而非买入点。"
                    "当前(2026Q2)存储芯片PE 50-60x处于周期中等偏上位置，需判断增速是结构性还是周期性。"
                ),
            ),
            stock_labels=[
                "晶圆代工", "AI芯片", "存储芯片", "FPGA芯片",
                "内存接口", "CIS芯片", "SoC芯片", "模拟芯片",
                "射频芯片", "指纹芯片", "功率半导体", "功率IDM",
                "芯片IP", "存储控制", "功率代工", "CPU/DCU",
                "碳化硅", "激光芯片", "芯片分销", "电源管理",
                "功率器件", "蓝牙芯片",
            ],
        ),

        # ── 3. 封测/材料 ──────────────────────────────────────────
        SectorProfile(
            sector_code="packaging_materials",
            sector_name="封测/材料",
            layer=2,
            layer_label="核心半导体",
            chain_node="electronics",
            description=(
                "封装测试是芯片制造的最后一个环节，将晶圆切割、封装、测试后交付成品芯片。"
                "传统封装(引线键合/QFP/BGA)技术门槛低、毛利率薄(15-25%)，但先进封装(CoWoS/InFO/3D IC/"
                "混合键合)正在重新定义封测的价值——它从'后端工序'变成了'性能瓶颈的解决方案'。"
                "AI时代封测的逻辑：GPU算力卡在HBM的带宽瓶颈→HBM需要3D堆叠→先进封装是3D堆叠的核心使能技术。"
                "台积电CoWoS产能是目前AI芯片最大的物理瓶颈，2024年从35k月产能扩至70k，2025年100k+，"
                "但需求仍在排队。中国封测厂商(长电/通富/华天)在传统封装全球前三，但在先进封装(特别是"
                "硅中介层/TSV/混合键合)上与台积电/三星/日月光有显著差距。"
                "半导体材料(硅片/光刻胶/CMP/电子气体)是另一个维度，国产化率更低(多数<20%)，"
                "但市场规模相对封测更小，且重资产、低周转。"
            ),
            value_proposition=(
                "先进封装是AI芯片产业链中被最严重低估的环节。市场把封测当作'低端代工'，"
                "但实际上先进封装正在成为决定AI芯片性能的关键瓶颈。台积电CoWoS产能紧张导致H100/B200"
                "交货延迟半年以上——先进封装成了AI芯片的'卡脖子'环节。"
                "中国封测三强(长电/通富/华天)在全球传统封装市场进入前三(合计约25%份额)，"
                "但在先进封装(特别是2.5D/3D封装)领域仍在追赶。估值锚：传统封测PE 10-20x，"
                "进封装能力强的给予20-35x。PB在1.0-2.0x之间。"
            ),
            key_drivers=[
                "台积电CoWoS月产能扩张(35k→70k→100k+ wpm)——先进封装需求的最直接指标",
                "AI芯片/GPU出货量——每片GPU/B200都需要CoWoS或类似先进封装",
                "Chiplet生态成熟度——UCIe标准推广使chiplet从定制走向标准化，利好封测厂商",
                "HBM3E/HBM4的堆叠层数(8→12→16层)——每增加一层都需要更高精度的3D封装",
                "国内芯片设计公司转向先进封装的需求(被台积电产能排队挤出，转向长电/通富)",
            ],
            revenue_drivers=[
                "先进封装营收占比提升：传统封装ASP 0.1-1元/颗→先进封装ASP 5-50元/颗(10-100x提升)",
                "封测产能利用率：>90%为满产(毛利率最大化)，<70%为亏损边缘",
                "国内Fabless客户的先进封装需求外溢(无法在台积电排产→转向国内)",
            ],
            margin_drivers=[
                "产品结构：传统封装毛利率15-25%→先进封装毛利率30-45%",
                "产能利用率：从70%→90%+可提升毛利率5-10个百分点",
                "垂直整合：自有基板/载板能力→降低BOM成本",
            ],
            valuation_framework=(
                "传统封测(长电/通富/华天)：PE 10-20x，PB 1.0-2.0x。"
                "进封装能力强的(长电科技)：PE可给到20-35x。"
                "核心跟踪指标：先进封装营收占比(越高越好)、产能利用率(>85%为健康)。"
            ),
            winner_attributes=(
                "1) 在2.5D/3D先进封装(硅中介层/TSV/混合键合)有量产能力且进入大客户供应链；"
                "2) 与国内AI芯片设计公司(寒武纪/海光/百度昆仑)有深度封装合作；"
                "3) 拥有自有基板/载板产能(降低对外部供应商的依赖)；"
                "4) 在新加坡/马来西亚/越南有海外产能(服务非中国大陆客户)。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="台积电CoWoS月产能及扩张计划",
                        name_en="TSMC CoWoS Capacity and Expansion Plan",
                        unit="千片晶圆/月(k wpm)",
                        frequency="quarterly",
                        source="台积电财报/业绩会",
                        interpretation="CoWoS产能增速>30%→先进封装需求持续爆发。产能增速放缓→AI芯片供应瓶颈缓解。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="封测厂资本开支/扩产计划",
                        name_en="OSAT Capex / Expansion Plan",
                        unit="亿元",
                        frequency="quarterly",
                        source="长电/通富/华天/日月光财报",
                        interpretation="资本开支大幅增长→厂商对未来订单有信心。资本开支削减→行业下行信号。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="封测厂商季度营收/产能利用率",
                        name_en="OSAT Revenue / Utilization Rate",
                        unit="亿元/%",
                        frequency="quarterly",
                        source="公司财报",
                        interpretation="产能利用率>90%+毛利率>25%=行业景气。利用率<70%=行业低谷。",
                        lag_lead="coincident",
                    ),
                ],
                lagging=[
                    TrackingMetric(
                        name="全球封测市场排名/份额",
                        name_en="Global OSAT Market Ranking / Share",
                        unit="%",
                        frequency="annual",
                        source="ChipInsights/TrendForce",
                        interpretation="中国厂商排名/份额持续上升→竞争力在增强。",
                        lag_lead="lagging",
                    ),
                ],
                key_watch_items=[
                    "长电科技/通富微电是否进入英伟达先进封装供应商名单",
                    "国内Chiplet生态(UCIe/CCITA)的标准推进和商业化进展",
                    "混合键合(Hybrid Bonding)技术在国产设备上的验证进度",
                    "日本/韩国是否加大对先进封装的投资(可能分流全球订单)",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "资本壁垒：建设一条先进封装产线需要投资50-100亿元，回收周期3-5年",
                    "技术壁垒：2.5D/3D封装的TSV/硅通孔/bumping/混合键合需要多学科技术积累",
                    "客户认证壁垒：进入芯片大厂供应链需要12-18个月的质量认证",
                    "规模壁垒：先进封装的经济性建立在规模之上，产能利用率低于70%就亏损",
                ],
                domestic_vs_foreign_gap=(
                    "传统封装(引线键合/QFP)：中国已全球领先(长电全球第三，份额~10%)。"
                    "先进封装(FC-BGA/SiP)：中国已具备量产能力，与日月光差距缩小至1-2年。"
                    "2.5D/3D封装(CoWoS级)：长电科技FC-BGA已在部分产品量产，但与台积电CoWoS差距3-5年。"
                    "混合键合(Hybrid Bonding)：中国尚处于研发/小批量阶段，落后5年+。"
                ),
                domestic_leaders=[
                    "长电科技(600584) — 国内封测龙头，全球第三",
                    "通富微电(002156) — AMD核心封测合作伙伴",
                    "华天科技(002185) — 天水/西安/南京/昆山多地布局",
                ],
                foreign_competitors=[
                    "台积电(TSMC/TW) — CoWoS/InFO/SoIC，先进封装全球领先",
                    "日月光(ASE/TW) — 全球最大封测厂",
                    "三星(Samsung/KR) — I-Cube/X-Cube先进封装",
                    "安靠(Amkor/US)",
                    "Intel(US) — EMIB/Foveros先进封装",
                ],
                substitution_timeline=(
                    "2025-2027：FC-BGA/2.5D封装国产化率提升至20-30%。"
                    "2027-2030：硅通孔TSV技术突破，国产3D封装初步量产。"
                    "2030+：混合键合技术国产化。"
                ),
                market_structure="全球封测：中高集中度(前10大占>80%)。中国三强进入全球前10(长电#3，通富#5，华天#6)。先进封装更集中(台积电+三星+Intel占>60%)。",
                moat_type="规模+技术+客户关系。先进封装的重资产属性形成了天然壁垒。",
            ),
            cycle=CycleAssessment(
                phase="growth",
                confidence="medium",
                key_uncertainties=[
                    "先进封装产能是否会在2027-2028年出现过剩(多个厂商同时在扩产)",
                    "国内封测厂能否在2.5D封装上获得AI芯片大客户的规模订单",
                    "台积电是否会将更多先进封装产能开放给第三方(目前自用为主)",
                    "传统封装产能向东南亚转移的趋势对中国封测厂商的影响",
                ],
                inflection_signals=[
                    "上行信号：长电/通富获得AI芯片先进封装规模订单；台积电CoWoS进一步扩产→行业蛋糕变大",
                    "下行信号：传统封装产能过剩→价格战；先进封装技术被海外垄断→国产始终无法突破",
                ],
                next_inflection_eta="2026Q3-Q4(下一代AI芯片的封装方案确认)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="1月底-2月初(业绩预告)、4月(年报+Q1)、8月(中报)、10月(三季报)",
                product_launches=[
                    "长电科技先进封装新产线投产(预计2026-2027年多条产线陆续投产)",
                    "Chiplet互联标准UCIe 2.0发布",
                ],
                industry_conferences=[
                    "SEMICON China — 每年3月",
                    "ECTC(Electronic Components and Technology Conference) — 每年5月(封装技术顶级会议)",
                    "ICEPT(International Conference on Electronic Packaging Technology) — 每年8月",
                ],
                policy_events=[
                    "中国先进封装产业扶持政策(大基金三期重点支持方向之一)",
                ],
                seasonal_patterns="封测行业季节性较弱，与半导体整体周期同步。Q1略淡(春节)，Q3-Q4为旺季(年末备货+新芯片发布)。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "美国是否将先进封装设备列入对华出口管制(目前已有部分设备受控)",
                    "中美贸易紧张→下游客户可能要求封测产能必须在中国以外(东南亚)",
                ],
                technology_risks=[
                    "先进封装技术路线不确定性：CoWoS vs EMIB vs SoIC vs UCIe，不同路线此消彼长",
                    "2D MCM(Multi-Chip Module)在某些场景可能替代2.5D封装(性价比更高)",
                ],
                supply_chain_risks=[
                    "先进封装设备(混合键合机/临时键合/解键合)主要由奥地利EVG/德国SUSS供应",
                    "ABF载板(FC-BGA基板关键材料)供应高度集中于日本(味之素/Showa Denko)",
                    "高端封装基板产能紧张，交期长达6-12个月",
                ],
                customer_concentration="中：长电前5大客户占比约40-50%，但客户分散在高通/博通/联发科/国内芯片厂等多领域。通富微电对AMD的依赖度较高(AMD贡献营收约30-40%)。",
                macro_sensitivity="高：封测与全球半导体周期高度同步，半导体下行周期中封测产能利用率和毛利率会快速下滑。",
                valuation_specific=(
                    "封测股PE受产能利用率波动影响极大：满产时PE 10-15x看似便宜，"
                    "但一旦利用率下降到70%以下，利润可能腰斩(PE跳升至20-30x)。"
                    "关键判断变量：已公告的资本开支计划中先进封装占比越高，估值溢价越大。"
                ),
            ),
            stock_labels=["封测", "化合物半导体", "面板", "硅片", "基带芯片"],
        ),

        # ══════════════════════════════════════════════════════════════
        # LAYER 3 — 算力基础设施 (The Compute Backbone)
        # ══════════════════════════════════════════════════════════════

        # ── 4. 光模块/器件 ──────────────────────────────────────────
        SectorProfile(
            sector_code="optical_modules",
            sector_name="光模块/器件",
            layer=3,
            layer_label="算力基础设施",
            chain_node="telecom",
            description=(
                "光模块是AI数据中心内部高速互联的核心硬件，负责将电信号转换为光信号并通过光纤传输。"
                "随着AI训练集群从万卡向百万卡扩展，光互联需求从800G向1.6T/3.2T快速迭代。"
                "中国光模块厂商(中际旭创、新易盛、天孚通信等)在全球800G市场占据30-40%份额，"
                "深度绑定英伟达、微软、谷歌等北美云厂商的AI算力建设。"
                "产业链位置：上游依赖光芯片(EML/CW激光器，主要由美日光博通、三菱、Lumentum供应)"
                "和电芯片(DSP，主要由Broadcom/Marvell供应)；下游直供AI服务器/交换机系统集成商。"
            ),
            value_proposition=(
                "光模块是AI算力投资中单位成本占比最高(10-15%)且迭代速度最快(2年一代)的环节。"
                "每代产品升级(400G→800G→1.6T)带来ASP提升50-100%，同时毛利率从25%提升至35%+。"
                "中国厂商的优势在于：1) 制造良率和规模效应全球领先；2) 深度参与北美大客户前期研发；"
                "3) 800G时代实现了从追赶到领先。AI集群规模越大，光互联占比越高——这是结构性增长。"
                "估值锚：PEG在0.5-1.5之间为合理，800G放量期PEG可低至0.3-0.5(市场低估增速持续性)。"
            ),
            key_drivers=[
                "北美四大云厂商(MSFT/GOOG/AMZN/META)AI CapEx预算增长",
                "GPU出货量(英伟达B200/GB300)→配套光模块比率(1:2.5到1:4)",
                "速率升级周期：800G→1.6T渗透率提升带来的ASP膨胀",
                "英伟达Spectrum-X/InfiniBand网络架构迭代带来的光模块需求乘数",
                "硅光/CPO等新技术路线对传统分立方案的替代节奏",
            ],
            revenue_drivers=[
                "云厂商AI CapEx→数据中心内部互联带宽需求→光模块出货量",
                "GPU集群规模扩大→每GPU需要更多光模块(Scale-out网络)",
                "800G/1.6T新产品爬坡→ASP提升+出货量增长双击",
            ],
            margin_drivers=[
                "制造良率：800G良率从60%→85%显著提升毛利率",
                "产品结构：高速率(800G/1.6T)占比提升→综合毛利率上行",
                "垂直整合：自有光芯片(EML/SiPh)降低BOM成本10-15%",
                "规模效应：100万只+年出货降低单位制造成本",
            ],
            valuation_framework=(
                "核心用PEG，正常区间0.5-1.5。800G放量期PEG可低至0.4-0.6。"
                "辅助用EV/EBITDA(适用于已有规模利润的龙头)。"
                "前瞻PE<20x+PEG<0.6=市场在按周期股给估值(可能是买点)。"
            ),
            winner_attributes=(
                "1) 已进入北美大客户(NVDA/MSFT/GOOG)核心供应链且份额上升；"
                "2) 800G/1.6T产品已通过客户认证并量产(认证周期12-18个月是天然壁垒)；"
                "3) 具备光芯片自研能力或稳定日美供应商关系；"
                "4) 产能扩张速度快于同行。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="北美四大云厂商AI CapEx指引",
                        name_en="NA Cloud AI CapEx Guidance",
                        unit="亿美元",
                        frequency="quarterly",
                        source="公司财报/业绩会",
                        interpretation="CapEx增速>30%→未来2-4季度光模块订单确定性强。增速<10%→重大风险信号。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="英伟达数据中心收入/GPU出货量",
                        name_en="NVIDIA DC Revenue / GPU Shipments",
                        unit="亿美元/万片",
                        frequency="quarterly",
                        source="英伟达财报",
                        interpretation="GPU出货量是光模块需求的先行指标(1-2个季度前置)。每片H100/B200需要2.5-4个800G光模块。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="光芯片/电芯片交期",
                        name_en="Optical/DSP Chip Lead Time",
                        unit="周",
                        frequency="monthly",
                        source="产业链调研",
                        interpretation="正常8-12周。延长至16-20周→供不应求→涨价空间。缩短至4-6周→需求走弱。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="光模块厂商季度营收/毛利率",
                        name_en="Optical Module Revenue / Gross Margin",
                        unit="亿元/%",
                        frequency="quarterly",
                        source="公司财报",
                        interpretation="营收QoQ>20%且毛利率环比提升→量价齐升。营收增长但毛利率下降→价格战或产品结构恶化。",
                        lag_lead="coincident",
                    ),
                ],
                lagging=[
                    TrackingMetric(
                        name="全球800G/1.6T出货市占率变化",
                        name_en="Global 800G/1.6T Shipment Market Share",
                        unit="%",
                        frequency="annual",
                        source="LightCounting / Cignal AI",
                        interpretation="份额上升说明技术/成本优势在扩大。",
                        lag_lead="lagging",
                    ),
                ],
                key_watch_items=[
                    "英伟达是否将CPO技术路线图提前(替代可插拔光模块)",
                    "美国是否对光模块加征关税(目前光模块未被列入芯片制裁范围)",
                    "DSP芯片供应是否出现瓶颈(Broadcom/Marvell集中度极高)",
                    "国内是否有新竞争者通过北美大客户认证",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "客户认证壁垒：北美云厂商/英伟达认证周期12-18个月，需多轮样品测试和产线审核",
                    "制造良率壁垒：800G/1.6T需要极高的光学耦合精度(亚微米级)，良率提升需要2-3年",
                    "供应链壁垒：高端EML激光器、DSP芯片由海外少数供应商垄断，新进入者拿不到产能配额",
                    "研发壁垒：每代产品研发投入5-10亿，从立项到量产18-24个月",
                ],
                domestic_vs_foreign_gap=(
                    "800G时代中国已接近持平甚至局部领先(中际旭创全球份额~20%，仅次于Coherent~25%)。"
                    "1.6T产品中际旭创、新易盛同步发布甚至领先海外1-2个季度。"
                    "核心短板在上游：EML激光器(三菱/Lumentum/博通>80%)、DSP芯片(Broadcom/Marvell双寡头)"
                    "短期内无法突破。国内长光华芯、源杰科技在25G/50G EML上有进展但距200G EML仍有3-5年。"
                ),
                domestic_leaders=[
                    "中际旭创(300308)—全球光模块龙头，800G份额~20%",
                    "新易盛(300502)—Meta核心供应商，高速率占比高",
                    "天孚通信(300394)—光器件龙头，提供核心光学组件",
                    "光迅科技(002281)—国内光器件龙头",
                ],
                foreign_competitors=[
                    "Coherent(US)", "Lumentum(US)", "Fabrinet(US)", "旭创台湾",
                ],
                substitution_timeline=(
                    "光模块层面：中国已基本追平。光芯片层面：低速(25G)已国产化；100G EML预计2027-2028；"
                    "DSP芯片预计2029+。短期内(3年)上游依赖海外不会改变。"
                ),
                market_structure="中高集中度：前5大厂商占据全球800G市场75%+份额。中国双龙头(中际+新易盛)格局。",
                moat_type="技术+客户关系+规模。认证周期+联合研发深度构成最强壁垒。",
            ),
            cycle=CycleAssessment(
                phase="growth",
                confidence="high",
                key_uncertainties=[
                    "2027年北美云厂商AI CapEx是否出现增速放缓(市场共识从50%降至30-40%)",
                    "1.6T产品2026H2实际放量节奏(当前预期过于乐观)",
                    "CPO(共封装光学)对传统可插拔光模块的替代何时开启(2028?2030?)",
                    "客户Diversity风险：中际/新易盛收入中单一客户占比可能>30%",
                ],
                inflection_signals=[
                    "上行：云厂商超预期上调AI CapEx；1.6T认证提前通过；新客户(特斯拉/苹果)加入采购",
                    "下行：云厂商削减CapEx；800G库存高企；DSP芯片大幅涨价；CPO商用时间表提前",
                ],
                next_inflection_eta="2026Q3-Q4(北美云厂商2027年CapEx指引发布窗口)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="北美云厂商4月/7月/10月/1月。国内厂商4月/8月/10月。",
                product_launches=[
                    "英伟达GB300发布(预计2026H2)→配套1.6T光模块需求确认",
                    "1.6T DR8/FR4光模块量产爬坡(2026Q3-Q4)",
                    "3.2T光模块原型机展示(2027 OFC)",
                ],
                industry_conferences=[
                    "OFC — 每年3月，全球最大光通信展",
                    "ECOC — 每年9月，欧洲最大",
                    "CIOE(中国光博会) — 每年9月，深圳",
                    "英伟达GTC — 每年3月",
                ],
                policy_events=[
                    "美国对华半导体出口管制更新(关注是否扩展至光模块)",
                    "美国关税政策变化(当前光模块未被加征)",
                ],
                seasonal_patterns="Q1淡季(春节+北美预算制定)，Q2-Q3交付高峰(配合数据中心年中建设)，Q4年末冲刺。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "美国出口管制升级至光模块：目前BIS清单不含光模块，但存在扩展风险",
                    "关税风险：若对光模块加征25-50%关税，需在东南亚建厂(旭创已在泰国设厂)",
                ],
                technology_risks=[
                    "CPO替代风险：英伟达2026年展示CPO交换机原型，若2028年商用可能颠覆可插拔光模块",
                    "硅光子技术：Intel/Marvell推进硅光子集成，可能降低对分立光模块的需求",
                    "LPO(线性驱动)：无DSP方案可降功耗和成本，可能改变产业链价值分配",
                ],
                supply_chain_risks=[
                    "EML激光器单一来源：200G EML全球仅三菱/Lumentum/博通三家可量产",
                    "DSP芯片双寡头：Broadcom+Marvell占95%+份额",
                ],
                customer_concentration=(
                    "极高：中际旭创前两大客户(NVDA+MSFT)收入占比可能>50%。"
                    "新易盛第一大客户(Meta)占比可能40%+。大客户砍单=股价剧烈冲击。"
                ),
                macro_sensitivity="中等。AI CapEx相对抗周期，但全球衰退下云厂商IT预算也会受影响。人民币贬值利好(收入以美元计价)。",
                valuation_specific=(
                    "PEG陷阱：当前PEG=0.4-0.6看似极低，但若2027年增速回落至20%，PEG跳升至1.2-1.8。"
                    "关键是判断40%+增速的可持续性。"
                ),
            ),
            stock_labels=["光模块", "光器件", "光芯片", "光通信"],
        ),

        # ── 5. PCB/载板 ───────────────────────────────────────────
        SectorProfile(
            sector_code="pcb_substrates",
            sector_name="PCB/载板",
            layer=3,
            layer_label="算力基础设施",
            chain_node="electronics",
            description=(
                "PCB(印制电路板)是电子元器件的物理载体，AI服务器用PCB在层数(20-30层vs普通8-12层)、"
                "材料(超低损耗高速材料vs普通FR-4)、工艺(HDI/背钻/埋盲孔)上与普通PCB有本质区别。"
                "AI服务器PCB的单机价值量是传统服务器的5-8倍。CCL(覆铜板)是PCB的核心原材料，"
                "占PCB成本的30-40%，高端CCL(高频高速)由日本/台湾厂商主导。"
                "中国PCB厂商(沪电股份/深南电路/胜宏科技)在AI服务器PCB领域全球领先，"
                "深度供应英伟达GPU载板和AI服务器主板。沪电股份和深南电路是英伟达H100/B200 PCB的Tier 1供应商。"
            ),
            value_proposition=(
                "PCB被称为'电子工业之母'，但在AI时代被严重低估。AI服务器PCB的增速远超传统PCB："
                "1) GPU出货量增长→配套PCB增长(1:1关系)；2) 每代GPU功耗增加→PCB层数增加→ASP提升；"
                "3) 交换机/光模块配套PCB需求(800G交换机PCB价值量是400G的3-4倍)。"
                "中国PCB行业经历了2021-2023年的产能出清，竞争格局改善。AI PCB是少数几个'需求爆发+供给收缩'"
                "同时发生的细分赛道。估值锚：PEG 0.4-0.8为合理，低于0.4可能是周期低点。"
            ),
            key_drivers=[
                "英伟达GPU出货量(GPU载板/服务器主板PCB需求)",
                "AI服务器出货量增速(每台AI服务器PCB价值量$150-300)",
                "交换机速率升级(400G→800G→1.6T，每代升级PCB价值量翻倍)",
                "CCL原材料价格(铜价/树脂价格影响PCB成本)",
                "PCB厂商AI产能占比提升(从10%→30%→50%带来的利润率改善)",
            ],
            revenue_drivers=[
                "AI服务器出货量×单台PCB价值量(传统$30-50→AI$150-300)",
                "PCB层数升级(12→20→30层)→单价指数级增长",
                "新客户/新产品认证通过→进入新增量市场",
            ],
            margin_drivers=[
                "产品结构：高多层(>20层)占比提升→毛利率从25%→35%+",
                "产能利用率：>90%→单位折旧和固定成本摊薄",
                "高端CCL国产化→降低BOM成本5-10%",
            ],
            valuation_framework=(
                "核心用PEG，正常区间0.4-0.8。PCB是轻资产+高周转的制造业，"
                "PE在15-25x之间波动。低于15x时如果AI需求仍在增长=低估。"
                "关注ROE(>15%为优秀)和经营现金流(验证利润质量)。"
            ),
            winner_attributes=(
                "1) 是英伟达/AMD GPU载板或AI服务器主板的Tier 1/2供应商；"
                "2) AI PCB产能占比持续提升(从10%→30%+)，传统PCB占比下降；"
                "3) 具备高层数(>24层)+高速材料+背钻等全套工艺能力；"
                "4) 产能扩张有序(资本开支/营收比在5-10%为健康)。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="英伟达GPU出货量/季度指引",
                        name_en="NVIDIA GPU Shipment / Guidance",
                        unit="万片",
                        frequency="quarterly",
                        source="英伟达财报",
                        interpretation="GPU出货量QoQ>20%→PCB需求强劲。增速放缓→需关注是否份额被抢或需求下降。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="铜价(LME铜期货)",
                        name_en="LME Copper Price",
                        unit="美元/吨",
                        frequency="daily",
                        source="LME/SHFE",
                        interpretation="铜价上涨→CCL成本上升→毛利率承压(滞后1-2个季度)。铜价下跌→利好。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="PCB厂商季度营收/毛利率/高层数占比",
                        name_en="PCB Revenue / Gross Margin / High-Layer Ratio",
                        unit="亿元/%/ %",
                        frequency="quarterly",
                        source="公司财报",
                        interpretation="高层数(>20层)占比提升+毛利率稳定或上升=结构性升级在兑现。",
                        lag_lead="coincident",
                    ),
                ],
                lagging=[
                    TrackingMetric(
                        name="全球PCB百强排名/份额",
                        name_en="Global PCB Top 100 Ranking / Share",
                        unit="%",
                        frequency="annual",
                        source="Prismark/NTI",
                        interpretation="中国厂商排名持续上升→全球竞争力增强。",
                        lag_lead="lagging",
                    ),
                ],
                key_watch_items=[
                    "沪电/深南是否获得英伟达GB300 PCB供应商资格(每次GPU换代需要重新认证)",
                    "国内其他PCB厂商(AI PCB新进入者)的产能扩张计划(可能打破供需紧张)",
                    "CCL(覆铜板)价格走势(铜价+树脂价格+加工费)",
                    "东南亚PCB产能建设进度(客户要求供应链多元化)",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "技术壁垒：20层+高速PCB需要精密的对准技术(±25μm)、背钻(Stub<5mil)、阻抗控制等",
                    "认证壁垒：进入英伟达/AMD的AVL(合格供应商清单)需要12-18个月",
                    "资本壁垒：一条高端PCB产线投资10-20亿元",
                    "规模壁垒：高端PCB的良率爬坡周期长(12-24个月)，新进入者前期亏损大",
                ],
                domestic_vs_foreign_gap=(
                    "中国在PCB制造领域全球领先(占全球产值55%+)。"
                    "AI服务器PCB(高层数/高速材料)中国已基本追平(沪电/深南是英伟达Tier 1)。"
                    "核心差距在：(1)高端CCL(覆铜板)——日本松下/日立/三菱占据高端份额>70%，"
                    "国内生益科技/华正新材在追赶；(2)IC载板(ABF/BT)——日本Ibiden/Shinko/韩国SEMCO主导，"
                    "国内深南/兴森/珠海越亚在建产能。"
                ),
                domestic_leaders=[
                    "沪电股份(002463)—AI服务器PCB龙头，英伟达核心供应商",
                    "深南电路(002916)—IC载板+高端PCB，英伟达供应商",
                    "胜宏科技(300476)—AI服务器PCB，客户包括英伟达/AMD",
                    "东山精密(002384)—PCB+LED+特斯拉产业链",
                ],
                foreign_competitors=[
                    "Ibiden(JP)", "Shinko(JP)", "Unimicron(TW)",
                    "SEMCO(KR)", "AT&S(AT)",
                ],
                substitution_timeline=(
                    "PCB制造：中国已领先，无需追赶。"
                    "高端CCL：预计2027-2028年国产化率从20%→40%。"
                    "IC载板：预计2028-2030年国产ABF载板达到规模量产。"
                ),
                market_structure="PCB：分散(全球前10占~40%)。IC载板：高度集中(前5占>70%)。高端CCL：集中(前5占>60%)。",
                moat_type="技术+客户关系+规模。认证周期+高层数良率壁垒是核心护城河。",
            ),
            cycle=CycleAssessment(
                phase="growth",
                confidence="high",
                key_uncertainties=[
                    "AI服务器需求增速是否在2027年放缓(PCB需求高度依赖AI服务器出货)",
                    "铜价是否大幅上涨(影响CCL和PCB成本)",
                    "传统PCB(消费电子/汽车)需求走弱是否会拖累AI PCB的高毛利",
                    "东南亚PCB产能竞争(泰国/越南/马来西亚大量新厂在建)",
                ],
                inflection_signals=[
                    "上行：英伟达超预期上调GPU出货指引；沪电/深南获得GB300认证",
                    "下行：GPU出货增速放缓；铜价暴涨+CCL涨价压缩毛利；PCB出现产能过剩",
                ],
                next_inflection_eta="2026Q3-Q4(GB300 PCB认证结果+2027年GPU出货指引)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="1月底-2月初(业绩预告)、4月(年报+Q1)、8月(中报)、10月(三季报)",
                product_launches=[
                    "英伟达GB300发布(预计2026H2)→配套PCB方案确认",
                    "深南电路IC载板新产能投产",
                ],
                industry_conferences=[
                    "IPC APEX EXPO — 每年1月，PCB行业最大展会",
                    "TPCA Show — 每年10月，台北",
                    "国际电子电路(深圳)展览会 — 每年12月",
                ],
                policy_events=[
                    "美国关税政策变化(PCB是否被加征关税)",
                    "中国PCB产业政策(环保+高端PCB扶持)",
                ],
                seasonal_patterns="Q1为淡季(春节+客户年初去库存)，Q2-Q3为旺季(新项目开始)，Q4为年末交付高峰。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "环保政策趋严→PCB电镀/蚀刻环节成本上升",
                    "中美贸易/关税→可能要求PCB在中国以外生产",
                ],
                technology_risks=[
                    "先进封装(如CoWoS集成更多功能)可能减少对外部PCB的需求",
                    "玻璃基板(Glass Core Substrate)可能替代部分高端PCB(Intel/三星在推进)",
                    "3D打印电子可能改变PCB制造方式(长期风险)",
                ],
                supply_chain_risks=[
                    "高端CCL(超低损耗材料)严重依赖日本进口(松下Megtron系列)",
                    "ABF膜(IC载板关键材料)由日本味之素垄断(全球>99%份额)",
                    "铜价波动+加工费上涨→CCL涨价→PCB毛利率压缩",
                ],
                customer_concentration=(
                    "中高：沪电/深南对英伟达的依赖度可能在20-30%级别(直接+间接)。"
                    "如果算上AMD+Intel，AI芯片合计占比可能40-50%。单一客户风险可控但行业集中度风险较高。"
                ),
                macro_sensitivity="中高：PCB与全球电子制造周期高度相关。AI PCB相对抗周期(结构性需求)，但传统PCB受消费/汽车/工业周期影响。",
                valuation_specific=(
                    "PCB是典型的'高增长+低估值'陷阱：PE 15-20x时看似便宜，"
                    "但投资者需要判断AI PCB的增速(30-50%)能否弥补传统PCB的下滑。"
                    "沪电的AI营收占比从20%→40%→60%的时间轴是关键。"
                ),
            ),
            stock_labels=["PCB", "CCL", "FPC"],
        ),

        # ── 6. AI服务器/计算 ──────────────────────────────────────
        SectorProfile(
            sector_code="ai_server_computing",
            sector_name="AI服务器/计算",
            layer=3,
            layer_label="算力基础设施",
            chain_node="computer",
            description=(
                "AI服务器是AI算力的集成和交付平台，将GPU、HBM、光模块、PCB等组件集成成可部署的计算系统。"
                "AI服务器分为训练服务器(高算力/高功耗/高价值)和推理服务器(低功耗/低成本/大规模部署)。"
                "AI训练服务器单台价值量$200-500万(GPU+网络+存储)，是传统服务器的20-50倍。"
                "AI推理服务器价值量大幅降低($5-20万)，但出货量是训练服务器的10-100倍。"
                "中国服务器厂商(浪潮/中科曙光/工业富联)在全球AI服务器ODM中占据重要地位："
                "工业富联是全球最大的AI服务器代工厂(为AWS/Azure/GCP代工)，"
                "浪潮信息是中国最大的AI服务器厂商(国内市场份额>30%)。"
                "GPU(景嘉微/寒武纪/海光)是AI服务器的核心计算芯片，处于国产替代的早期阶段。"
            ),
            value_proposition=(
                "AI服务器的核心逻辑：1) 训练侧：GPU出货量持续高速增长→AI服务器ODM/白牌厂商营收水涨船高；"
                "2) 推理侧：AI应用爆发→推理服务器需求开始加速(2026-2028年可能是推理的拐点)；"
                "3) 国产替代：信创/国产化要求→国产AI服务器(昇腾/寒武纪/海光平台)有独立于全球市场的增量。"
                "AI服务器是一个'量价齐升'的赛道——量(GPU出货增长)→价(每台服务器GPU数量增加+价值量提升)。"
                "但利润率极薄(ODM毛利率3-8%)是最大的制约——这是一个规模驱动的商业模式。"
            ),
            key_drivers=[
                "全球AI服务器出货量(训练+推理)",
                "GPU供应量(英伟达/AMD/Intel的AI芯片出货)",
                "AI从训练向推理的迁移节奏(推理服务器出货量拐点)",
                "中国信创/国产AI服务器采购政策(运营商/政府/金融)",
                "液冷渗透率(AI服务器功耗从1kW→5kW→10kW，液冷从可选变为必须)",
            ],
            revenue_drivers=[
                "训练服务器：GPU出货量×单台GPU数量(4→8→16)→服务器出货量×ASP($100-500k/台)",
                "推理服务器：AI应用数量×每应用算力需求→大规模部署×ASP($5-20k/台)",
                "国产替代：信创服务器采购量×国产化率(当前~20%，目标50-70%)",
            ],
            margin_drivers=[
                "产品结构：高ASP训练服务器占比提升→营收增长但毛利率稀释(高ASP产品毛利率更低)",
                "垂直整合：自有液冷/机柜/电源能力→降低外购成本",
                "GPU供应缓解→ODM议价能力提升(当前GPU供应紧张→GPU成本占比>70%→ODM毛利极薄)",
            ],
            valuation_framework=(
                "ODM/白牌(工业富联/浪潮)：PS(0.3-1.0x)或PE(10-20x)，低毛利率+高周转→规模为王。"
                "GPU/算力芯片(寒武纪/海光/景嘉微)：高速增长期用PS(5-30x)或PEG(0.5-2.0)。"
                "核心变量：推理服务器的放量节奏——如果推理服务器出货量在2027年达到训练服务器的3-5倍，"
                "整个赛道的可寻址市场将重新定价。"
            ),
            winner_attributes=(
                "1) ODM：是全球Top 3 AI服务器代工厂(工业富联/广达/纬创)之一，且大客户关系稳固；"
                "2) 品牌服务器(浪潮/曙光)：在国内信创/互联网市场保持>25%份额；"
                "3) GPU/算力芯片：产品在至少一个关键场景(训练/推理/信创)实现了规模出货；"
                "4) 拥有液冷/整机柜/白盒交换机等差异化能力。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="全球AI服务器出货量(季度)",
                        name_en="Global AI Server Shipments",
                        unit="万台",
                        frequency="quarterly",
                        source="IDC / TrendForce / 英伟达财报",
                        interpretation="出货量QoQ>15%→需求旺盛。出货量QoQ负增长→关注是否是季节性还是趋势变化。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="GPU订单/交期",
                        name_en="GPU Order Backlog / Lead Time",
                        unit="周",
                        frequency="monthly",
                        source="产业链调研/英伟达财报",
                        interpretation="GPU交期>16周→供不应求。交期<8周→供应充足(可能需求走弱)。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="中国信创服务器采购招标公告",
                        name_en="China Xinchuang Server Procurement Tenders",
                        unit="亿元",
                        frequency="quarterly",
                        source="政府采购网/运营商/金融招标",
                        interpretation="招标金额QoQ增长→国产替代在加速。招标规模缩减→政策驱动减弱。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="服务器厂商季度营收/毛利率/库存",
                        name_en="Server Vendor Revenue / Gross Margin / Inventory",
                        unit="亿元/%/亿元",
                        frequency="quarterly",
                        source="公司财报",
                        interpretation="营收增速>30%+库存下降=供不应求。营收增但库存激增=提前备货透支未来需求。",
                        lag_lead="coincident",
                    ),
                ],
                lagging=[
                    TrackingMetric(
                        name="全球AI服务器市场份额排名",
                        name_en="Global AI Server Market Share Ranking",
                        unit="%",
                        frequency="annual",
                        source="IDC",
                        interpretation="中国厂商排名上升→竞争力增强。",
                        lag_lead="lagging",
                    ),
                ],
                key_watch_items=[
                    "AI推理需求何时爆发(推理服务器出货量超过训练)=服务器赛道的第二增长曲线",
                    "英伟达是否会自研AI服务器整机(NVL72/NVL144)与ODM厂商直接竞争",
                    "液冷在AI服务器中的渗透率从15%→50%→85%的时间轴",
                    "中国信创服务器国产化率目标的完成进度",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "规模壁垒：AI服务器ODM需要年出货100亿+才能摊薄固定成本",
                    "客户关系：深度绑定大客户(CSP需要3-5年合作才能成为Tier 1供应商)",
                    "供应链壁垒：拿到GPU配额是关键(英伟达决定谁能买多少GPU=决定了谁能做多少AI服务器)",
                    "工程能力壁垒：AI服务器的散热/供电/互联设计复杂度远超传统服务器",
                ],
                domestic_vs_foreign_gap=(
                    "AI服务器ODM：中国工业富联全球领先(与广达/纬创并列Top 3)。"
                    "GPU：中国差距巨大(寒武纪vs英伟达硬件差距3-5年+软件生态10年+)。"
                    "服务器CPU：海光/飞腾在信创市场有份额，但在商业市场无力竞争。"
                    "AI服务器系统集成：浪潮/中科曙光在液冷/整机柜方案上有差异化优势。"
                ),
                domestic_leaders=[
                    "工业富联(601138)—全球最大AI服务器ODM，AWS/Azure/GCP核心代工厂",
                    "浪潮信息(000977)—中国最大AI服务器品牌厂商",
                    "中科曙光(603019)—国产AI服务器(海光/昇腾平台)+超算",
                    "寒武纪(688256)—国产AI训练/推理芯片",
                    "海光信息(688041)—国产x86 CPU+DCU",
                ],
                foreign_competitors=[
                    "NVIDIA(US)—GPU+DGX整机",
                    "AMD(US)—GPU+CPU",
                    "Intel(US)—CPU+Gaudi AI芯片",
                    "广达/纬创/英业达(TW)—ODM三巨头",
                ],
                substitution_timeline=(
                    "服务器ODM：中国已成熟。GPU：国产推理芯片可能在2027-2028年某些场景有竞争力。"
                    "训练芯片：预计2030年前英伟达将保持绝对主导地位。"
                ),
                market_structure="AI服务器ODM：高度集中(前5占>80%)。AI芯片：英伟达垄断(>90%训练市场份额)。国产GPU：极度分散(多家竞争但每家份额<5%)。",
                moat_type="规模+供应链+客户关系。ODM的核心护城河是规模和GPU配额(谁能从英伟达拿到更多GPU)。",
            ),
            cycle=CycleAssessment(
                phase="growth",
                confidence="high",
                key_uncertainties=[
                    "AI训练需求何时从爆发期进入平稳增长期",
                    "AI推理需求规模何时超过训练需求(推理爆发=服务器的第二增长曲线)",
                    "英伟达是否会进一步自研整机(挤压ODM的空间)",
                    "GPU供应何时从紧缺走向平衡(影响ODM的毛利谈判能力)",
                ],
                inflection_signals=[
                    "上行：推理服务器出货量加速(>30% QoQ)；云厂商AI CapEx继续超预期",
                    "下行：训练服务器增速放缓+推理未及时接力；GPU供应过剩→服务器价格战",
                ],
                next_inflection_eta="2026Q3-Q4(2027年云厂商CapEx+推理需求拐点确认)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="4月/8月/10月/1月(服务器ODM)。2月/5月/8月/11月(英伟达)。",
                product_launches=[
                    "英伟达GB300发布(预计2026H2)",
                    "英伟达NVL144/288机柜级产品发布",
                    "寒武纪思元590/690发布",
                    "AMD MI400发布",
                ],
                industry_conferences=[
                    "英伟达GTC — 每年3月(全行业最重要的会议)",
                    "Computex — 每年6月，台北",
                    "SC(Supercomputing) — 每年11月",
                    "中国算力大会 — 每年8月",
                ],
                policy_events=[
                    "美国对华AI芯片出口管制更新",
                    "中国算力基础设施政策(东数西算/智算中心建设)",
                ],
                seasonal_patterns="Q1淡季(年初预算+春节)，Q2-Q3为交付高峰(配合数据中心年中投产)，Q4为年末冲刺。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "美国对华AI芯片禁令——影响最大(国产AI芯片性能与英伟达差距大)",
                    "中国信创服务器采购政策变化(政策驱动需求vs市场驱动需求的切换)",
                ],
                technology_risks=[
                    "英伟达GB300架构可能将更多组件集成到机柜(减少对第三方服务器的依赖)",
                    "推理芯片的专业化(ASIC)趋势可能改变服务器架构(减少GPU服务器需求)",
                    "光互联/CPO可能改变服务器内部互联方式",
                ],
                supply_chain_risks=[
                    "GPU供应几乎完全被英伟达控制→ODM厂商几乎没有议价权",
                    "HBM供应紧张→GPU供应受限→服务器出货受限(连锁反应)",
                    "先进制程代工仅台积电/三星→GPU供应根本上受制于代工产能",
                ],
                customer_concentration=(
                    "极高：工业富联前3大客户(AWS/Azure/GCP)占比可能>70%。"
                    "浪潮信息对阿里/腾讯/字节的依赖度较高。单一CSP客户砍单=重大冲击。"
                ),
                macro_sensitivity="中等：AI CapEx相对抗周期，但企业级IT支出受宏观影响。推理需求与经济活动相关度更高(应用场景决定)。",
                valuation_specific=(
                    "ODM估值的天花板：毛利率3-8%→PS是最合适的估值锚(0.3-1.0x)。"
                    "GPU/芯片估值波动极大：市场情绪从'国产替代'到'替代失败'切换时，PS可以从30x跌到5x。"
                ),
            ),
            stock_labels=[
                "AI服务器", "AI服务器代工", "GPU", "AI视觉",
                "数字地球", "网安", "大数据", "云计算",
            ],
        ),

        # ── 7. 数据中心/液冷 ──────────────────────────────────────
        SectorProfile(
            sector_code="datacenter_cooling",
            sector_name="数据中心/液冷",
            layer=3,
            layer_label="算力基础设施",
            chain_node="electric_equipment",
            description=(
                "AI数据中心是承载GPU集群的物理基础设施，涵盖供配电(UPS/HVDC/变压器)、"
                "散热(液冷/精密空调)、机柜、布线等。AI训练集群的功耗密度从传统数据中心的5-10kW/机柜"
                "飙升至50-150kW/机柜，传统风冷已无法满足散热需求，液冷(GPU直接液冷/浸没式液冷)"
                "正在从可选变为必须。英伟达GB300 NVL72机柜功耗高达120kW——液冷渗透率在未来3年"
                "可能从15%飙升至85%。中国市场额外受益于'东数西算'和智算中心建设政策。"
                "数据中心运营商(光环新网/润泽科技/奥飞数据)提供IDC机柜租赁，"
                "AI需求带来了高功率机柜(8kW+)的强劲需求，但传统低功率机柜面临过剩。"
            ),
            value_proposition=(
                "液冷是AI数据中心最确定的增量赛道——不是'可选项'而是'必选项'。"
                "每一块H100/B200都需要液冷(或至少冷板)，液冷渗透率从15%→85%意味着市场空间5-6倍增长。"
                "中国液冷厂商(英维克/高澜股份)已进入英伟达和国内互联网巨头的供应链。"
                "数据中心的另一个逻辑是：AI推理需求爆发→需要更多分布式数据中心(低延迟要求)→"
                "数据中心运营商(光环新网/润泽科技)的AIDC(智算中心)机柜需求增长。"
                "估值框架：液冷(高增长高估值，PEG 0.5-1.5)，数据中心运营商(REITs逻辑，PE 15-30x，关注EBITDA增速)。"
            ),
            key_drivers=[
                "AI服务器功耗密度提升(GPU从700W→1200W→1800W+)→液冷需求乘数增长",
                "英伟达GPU出货量→配套液冷系统(1:1的关系，每GPU配一套冷板)",
                "东数西算/智算中心建设政策→国内数据中心基础设施投资",
                "PUE政策要求(中国要求新建数据中心PUE<1.25)→液冷是实现合规的唯一路径",
                "液冷技术路线之争(冷板vs浸没vs喷淋)→不同路线对应不同供应商",
            ],
            revenue_drivers=[
                "液冷：GPU出货量×单GPU液冷ASP($1000-3000)→总市场规模",
                "数据中心：AI机柜数×单机柜租金(8kW+机柜租金是传统机柜的3-5倍)",
                "UPS/配电：数据中心总功率×每kW配电设备投资",
            ],
            margin_drivers=[
                "液冷：规模效应(年出货从千台→万台→十万台)→毛利率从30%→45%",
                "数据中心：高功率机柜占比提升→单机柜利润提升+上架率提升→Margin改善",
                "解决方案vs单品：液冷整体解决方案ASP是单品销售的5-10倍，毛利率也更高",
            ],
            valuation_framework=(
                "液冷(高增长)：PEG 0.5-1.5，正常PS 3-8x。关注估值锚切换：从'制造业'到'技术方案商'的PE重估。"
                "数据中心运营商：PE 15-30x，EV/EBITDA 8-15x。关注机柜上架率(>75%为健康)和AI机柜占比。"
            ),
            winner_attributes=(
                "1) 液冷：已进入英伟达/Intel认证的液冷供应商名单；"
                "2) 在国内互联网巨头(字节/阿里/腾讯)的液冷项目中有份额且规模在扩大；"
                "3) 具备冷板+CDU+管路+控制系统的一体化解决方案能力(不是只做单一组件)；"
                "4) 数据中心运营商：AIDC(智算中心)机柜占比>30%，且上架率>80%。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="英伟达GPU出货量/功耗演进路线图",
                        name_en="NVIDIA GPU Shipment / Power Roadmap",
                        unit="万片/W",
                        frequency="quarterly",
                        source="英伟达财报/GTC",
                        interpretation="GPU功耗持续上升→液冷需求乘数增长。GPU从700W→1200W→1800W→液冷ASP成倍增长。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="智算中心/AIDC建设公告",
                        name_en="AIDC Construction Announcements",
                        unit="MW/MW",
                        frequency="quarterly",
                        source="公司公告/政府公告",
                        interpretation="新项目IT功率>50MW→大项目。AIDC建设量QoQ增长→液冷+数据中心需求强。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="液冷厂商季度营收/订单/毛利率",
                        name_en="Cooling Vendor Revenue / Orders / Gross Margin",
                        unit="亿元/%",
                        frequency="quarterly",
                        source="英维克/高澜股份等财报",
                        interpretation="营收QoQ>30%+订单增速>50%=液冷在爆发。",
                        lag_lead="coincident",
                    ),
                ],
                lagging=[
                    TrackingMetric(
                        name="液冷在AI服务器中的渗透率",
                        name_en="Liquid Cooling Penetration in AI Servers",
                        unit="%",
                        frequency="annual",
                        source="IDC/行业报告",
                        interpretation="渗透率从15%→30%→50%→85%的爬坡轨迹。",
                        lag_lead="lagging",
                    ),
                ],
                key_watch_items=[
                    "英伟达是否将液冷系统整合进NVL机柜(从外部供应商转为内部方案)",
                    "冷板vs浸没式液冷的技术路线选择(浸没式冷却效率更高但成本更高+技术不成熟)",
                    "国内AIDC是否出现产能过剩(各地都在建智算中心→警惕供给过剩)",
                    "数据中心电力配额政策(部分地区用电指标紧张→限制新项目)",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "技术壁垒：液冷冷板需要微通道加工(微米级精度)，CDU需要精密温控(±0.5℃)",
                    "认证壁垒：进入GPU大厂(英伟达/Intel)的液冷认证清单需要1-2年测试",
                    "客户壁垒：数据中心基础设施与客户深度绑定(更换成本高)",
                ],
                domestic_vs_foreign_gap=(
                    "冷板液冷：中国已追平(CoolIT/Asetek vs 英维克/高澜，性能相当)。"
                    "浸没式液冷：中国在部分场景领先(阿里/字节率先大规模采用浸没式液冷)。"
                    "芯片级微流体冷却：海外领先(台积电/imec在研发)。"
                ),
                domestic_leaders=[
                    "英维克(002837)—精密温控龙头，液冷+机房空调双驱动",
                    "高澜股份(300499)—电力电子冷却龙头，GPU冷板已进入英伟达供应链",
                    "润泽科技(300442)—AIDC运营商龙头",
                    "光环新网(300383)—北京及周边最大第三方IDC运营商",
                ],
                foreign_competitors=[
                    "CoolIT Systems(US)", "Asetek(DK/US)",
                    "Vertiv(US)", "Schneider Electric(FR)",
                ],
                substitution_timeline="液冷：中国在冷板液冷领域已追平，2025-2027年是份额快速扩张期。浸没式液冷中国领先。",
                market_structure="液冷：分散(参与者多，技术门槛中等)。数据中心IDC：相对集中(光环/万国/润泽在国内独立IDC中领先)。",
                moat_type="客户关系+技术认证+规模。液冷客户一旦采用更换成本极高(需重新设计机柜和管路)。",
            ),
            cycle=CycleAssessment(
                phase="early_to_growth",
                confidence="high",
                key_uncertainties=[
                    "液冷市场何时从'概念/试点'进入'大规模标准化部署'(2026H2?2027?)",
                    "英伟达是否将液冷内化为机柜方案的一部分(使第三方液冷厂商被绕过)",
                    "国内AIDC建设的持续性(政策驱动vs需求驱动)",
                    "传统IDC(低功率机柜)过剩是否拖累运营商整体估值",
                ],
                inflection_signals=[
                    "上行：英伟达明确液冷为GB300标配；互联网巨头(字节/阿里)液冷订单规模从亿级→十亿级",
                    "下行：新冷却技术(如芯片级冷却)跳过液冷方案；AIDC机柜上架率持续低于50%",
                ],
                next_inflection_eta="2026H2(GB300 NVL72液冷方案最终设计确认)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="4月/8月/10月(数据中心和液冷厂商)",
                product_launches=[
                    "英伟达GB300 NVL72液冷方案发布(预计2026H2)",
                    "浸没式液冷商业化项目(阿里/字节的万台级浸没式液冷集群)",
                ],
                industry_conferences=[
                    "ODCC(开放数据中心委员会)峰会 — 每年9月，北京",
                    "DCD(Data Center Dynamics) — 每年12月",
                    "中国液冷产业联盟会议 — 不定期",
                ],
                policy_events=[
                    "中国PUE政策进一步收紧(目前要求<1.25，可能进一步要求<1.15)",
                    "东数西算工程年度投资计划",
                    "数据中心用电指标/电价政策变化(部分地区限制数据中心用电)",
                ],
                seasonal_patterns="数据中心建设全年相对均匀，但Q4通常为交付和验收高峰。液冷交付与GPU出货节奏同步(Q2-Q3为高峰)。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "部分城市限制数据中心用电→新建项目批准难度加大",
                    "碳中和政策→高能耗数据中心的审批受到越来越严格的环保审查",
                    "PUE政策标准提升→利好液冷但增加了传统数据中心的改造成本",
                ],
                technology_risks=[
                    "芯片级/板级微流体冷却可能跳过冷板液冷方案(长期风险)",
                    "液冷液(氟化液/矿物油)的环保法规风险(PFAS禁令可能影响氟化液使用)",
                    "浸没式液冷对IT设备的长期可靠性尚未充分验证",
                ],
                supply_chain_risks=[
                    "液冷冷板微通道加工设备依赖进口(德国/日本精密CNC)",
                    "氟化液(3M Novec)被3M停产→替代品价格昂贵且供应有限",
                ],
                customer_concentration=(
                    "中高：液冷厂商的前3大客户(字节/阿里/腾讯)可能占营收50-70%。"
                    "CSP资本开支节奏直接影响液冷订单。"
                ),
                macro_sensitivity="中等：AI数据中心建设受AI产业驱动，相对抗周期。但宏观衰退下CSP可能推迟部分扩张计划。",
                valuation_specific=(
                    "液冷股的风险在于'预期差'：当前市场按30-50%增速定价，但实际情况可能在2026H2才明朗。"
                    "如果液冷大规模部署推迟到2027年→2026年的高估值会承压。"
                ),
            ),
            stock_labels=[
                "数据中心", "液冷", "AIDC", "网络设备", "散热材料", "UPS电源",
            ],
        ),

        # ── 8. 通信设备 ──────────────────────────────────────────
        SectorProfile(
            sector_code="telecom_equipment",
            sector_name="通信设备",
            layer=3,
            layer_label="算力基础设施",
            chain_node="telecom",
            description=(
                "通信设备赛道覆盖了AI数据中心之间的高速互联基础设施：交换机（800G/1.6T）、"
                "路由器、光纤光缆、专网通信设备等。AI时代通信设备的核心增量来自："
                "1) AI训练集群内部的东西向流量爆发（GPU间通信占数据中心流量的80%+）；"
                "2) 分布式AI训练对超低延迟互联的需求（跨数据中心/跨区域）；"
                "3) 后5G/6G时代的通信基础设施建设。"
                "中国通信设备厂商在光通信（烽火/华为/中兴）和数通交换机（锐捷/新华三）领域有较强实力，"
                "但在AI网络的核心芯片（交换芯片/PHY芯片）上仍高度依赖Broadcom/Marvell。"
                "这个赛道在AI投资中占比相对光模块和服务器较小，但必不可少。"
            ),
            value_proposition=(
                "通信设备是AI基础设施中最'稳'的环节——不像光模块/芯片有剧烈的技术迭代和价格波动，"
                "交换机和光纤光缆属于成熟的寡头行业，增长由AI网络扩容驱动。"
                "核心增量来自：800G→1.6T交换机升级周期（每端口单价翻倍+端口数量增加），"
                "以及AI推动的超大规模数据中心互联(DCI)需求。"
                "估值锚：PE 15-25x，PEG 0.8-1.5。通信设备毛利率稳定(30-45%)，分红相对可观。"
            ),
            key_drivers=[
                "800G/1.6T交换机出货量（跟随AI数据中心建设节奏）",
                "超大规模数据中心互联(DCI)建设（跨城市/跨区域光传输）",
                "运营商5G/5.5G/6G资本开支（传统通信基建）",
                "AI网络架构升级（从传统三层架构到Spine-Leaf/胖树架构，需要更多交换机）",
                "国产交换芯片/PHY芯片的突破（降低对Broadcom的依赖）",
            ],
            revenue_drivers=[
                "交换机：AI数据中心数量×每数据中心交换机端口数×每端口ASP",
                "光纤光缆：数据中心互联链路长度×纤芯数×每芯公里价格",
                "传统运营商业务：运营商Capex×市场份额",
            ],
            margin_drivers=[
                "产品结构：高速率交换机(800G/1.6T)占比提升→毛利率从30%→40%+",
                "软件/服务占比：交换机软件(License/订阅)和服务收入占比提升→综合毛利率改善",
                "国产交换芯片替代：降低BOM成本(交换芯片占交换机BOM的15-25%)",
            ],
            valuation_framework=(
                "核心用PE(15-25x)和PEG(0.8-1.5)。高股息(>3%)的公司给予PE估值溢价。"
                "通信设备是典型的价值+成长混合型赛道：传统运营商业务提供价值底，AI业务提供成长增量。"
            ),
            winner_attributes=(
                "1) 在800G/1.6T交换机领域有先发优势且进入大型CSP供应体系；"
                "2) AI相关营收占比从10%→20%→30%持续提升；"
                "3) 有稳定的运营商业务提供现金流和安全垫；"
                "4) 在国产交换芯片/白盒交换机等新方向上有所布局。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="数据中心交换机市场出货量(按速率)",
                        name_en="DC Switch Shipments by Speed",
                        unit="万端口",
                        frequency="quarterly",
                        source="IDC / Dell'Oro Group",
                        interpretation="800G端口出货量QoQ>20%→AI网络升级加速。400G端口出货量下降+800G上升→正常的技术替代。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="通信设备厂商季度营收/交换机毛利率",
                        name_en="Telecom Equipment Revenue / Switch Gross Margin",
                        unit="亿元/%",
                        frequency="quarterly",
                        source="烽火/锐捷网络等财报",
                        interpretation="营收增速>20%+高速率交换机占比提升=结构升级逻辑兑现。",
                        lag_lead="coincident",
                    ),
                ],
                lagging=[
                    TrackingMetric(
                        name="全球数通交换机市场份额",
                        name_en="Global DC Switch Market Share",
                        unit="%",
                        frequency="annual",
                        source="Dell'Oro Group",
                        interpretation="中国厂商份额上升趋势验证全球竞争力。",
                        lag_lead="lagging",
                    ),
                ],
                key_watch_items=[
                    "Broadcom Tomahawk 6(1.6T交换芯片)对国内交换机厂商的供应情况",
                    "国产交换芯片(盛科通信/华为)能否在2027年推出可商用的1.6T芯片",
                    "白盒交换机(软件定义+开放硬件)在中国数据中心中的渗透率",
                    "运营商集采招标金额(QoQ变化)",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "芯片壁垒：高端交换芯片(>12.8T)由Broadcom垄断(Tomahawk/Jericho系列)",
                    "软件壁垒：交换机操作系统(SONiC/Cumulus/华为VRP)的生态和稳定性",
                    "客户壁垒：运营商和大型CSP的集采认证周期长(12-18个月)",
                ],
                domestic_vs_foreign_gap=(
                    "数通交换机(白盒)：中国华为/锐捷/H3C在硬件设计上已追平，差距在交换芯片。"
                    "高端交换芯片(>12.8T)：中国空白(盛科通信在3.2-6.4T级别，12.8T+预计2027-2028)。"
                    "光传输/OTN：华为全球领先。"
                ),
                domestic_leaders=[
                    "烽火通信(600498)—光通信+交换机+光纤光缆一体化",
                    "锐捷网络(301165)—数通交换机龙头",
                    "星网锐捷(002396)—企业级网络设备",
                ],
                foreign_competitors=[
                    "Cisco(US)", "Arista(US)", "Juniper(US)",
                    "华为(CN)", "新华三/H3C(CN)",
                ],
                substitution_timeline=(
                    "交换机硬件：中国已追平(华为/锐捷数通交换机全球份额持续上升)。"
                    "交换芯片：国产12.8T+芯片预计2027-2028年突破。"
                ),
                market_structure="寡头格局：Cisco+Arista+华为+H3C占全球数通交换机>70%。国产交换芯片被Broadcom垄断(10T+级别)。",
                moat_type="芯片+软件+客户关系。交换芯片壁垒是核心(类似GPU在AI芯片的地位)。",
            ),
            cycle=CycleAssessment(
                phase="growth",
                confidence="medium",
                key_uncertainties=[
                    "800G/1.6T交换机放量节奏是否与光模块同步(还是滞后1-2个季度)",
                    "国产交换芯片何时能达到商用水平(12.8T+)",
                    "白盒交换机是否能打破品牌交换机的寡头格局",
                    "运营商传统业务(5G)是否已到增长天花板",
                ],
                inflection_signals=[
                    "上行：800G交换机出货量加速；国产交换芯片获得大客户商用突破",
                    "下行：AI网络架构不再升级(如224G SerDes的延迟推迟了1.6T)；传统运营商业务持续萎缩",
                ],
                next_inflection_eta="2026Q4(1.6T交换机首批商用部署)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="4月/8月/10月(通信设备厂商)",
                product_launches=[
                    "1.6T交换机首批商用(预计2026Q4)",
                    "国产12.8T交换芯片流片/送样(盛科通信)",
                ],
                industry_conferences=[
                    "MWC(Mobile World Congress)—每年2月，巴塞罗那",
                    "中国国际信息通信展—每年9月，北京",
                ],
                policy_events=[
                    "中国5.5G/6G频谱分配和建设规划",
                    "算力网络(CFN)相关政策",
                ],
                seasonal_patterns="运营商集采通常在上半年(H1)招标、下半年(H2)交付。Q4为验收和确认收入高峰。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "中美贸易/技术管制→高端交换芯片对华供应可能受限(类似GPU禁令)",
                    "中国运营商资本开支下降→传统通信设备需求减少",
                ],
                technology_risks=[
                    "交换芯片被Broadcom垄断→中国厂商的交换机本质上是'Broadcom芯片+自主硬件设计'，芯片断供=业务停滞",
                    "CPO/硅光交换机可能取代传统交换机架构(长期趋势)",
                    "DCN架构从Spine-Leaf向全光互联演进→交换机需求量可能减少",
                ],
                supply_chain_risks=[
                    "交换芯片(Broadcom Tomahawk/Jericho)单一来源→断供风险极高",
                    "高端光模块/DAC线缆供应→影响交换机整体交付",
                ],
                customer_concentration=(
                    "中等：运营商集采占营收30-50%(烽火)，CSP/互联网占比在提升(锐捷)。"
                    "运营商业务提供稳定现金流，CSP业务提供高增长。"
                ),
                macro_sensitivity="中等：运营商业务受国家投资周期影响(相对刚性)；CSP业务受AI投资影响(相对独立于宏观)。",
                valuation_specific=(
                    "通信设备股通常PE不高(15-25x)，因为市场把它当'基础设施'而非'科技'来估值。"
                    "AI业务占比提升可能带来PE重估——但需要AI营收占比>20%才可能被市场认可。"
                ),
            ),
            stock_labels=[
                "网络设备", "光通信", "通信终端", "通信设备",
                "专网通信", "工业通信", "光纤光缆", "通信测试",
            ],
        ),

        # ══════════════════════════════════════════════════════════════
        # LAYER 4 — AI应用 (AI Applications)
        # ══════════════════════════════════════════════════════════════

        # ── 9. AI软件/平台 ────────────────────────────────────────
        SectorProfile(
            sector_code="ai_software_platform",
            sector_name="AI软件/平台",
            layer=4,
            layer_label="AI应用",
            chain_node="computer",
            description=(
                "AI软件/平台是AI产业链的'最后一公里'——将算力转化为用户可用的产品和服务。"
                "涵盖大模型平台(科大讯飞/百度/字节)、AI办公(金山办公/致远互联)、AI金融(同花顺/恒生电子)、"
                "AI视觉(海康威视/大华股份/虹软科技)、AI安全(深信服/奇安信)、AI创意(万兴科技)等细分方向。"
                "AI软件的投资逻辑与上游硬件完全不同：硬件靠'量'(GPU出货量×单价)，"
                "软件靠'渗透率'(用户数×ARPU)和'生态粘性'(用户迁移成本)。"
                "中国AI软件市场处于极度早期——大模型API调用量在快速增长(月度翻倍)，"
                "但大部分企业仍在'试用'阶段，付费转化率低(<10%)。"
                "真正的投资机会可能在：1) 拥有数据和场景壁垒的垂直AI应用(金融/办公/安防)；"
                "2) AI Native的SaaS产品(不是传统软件+AI聊天界面)。"
            ),
            value_proposition=(
                "AI软件的投资逻辑是'渗透率×ARPU提升'。当前矛盾：大模型调用量在爆发，"
                "但收入转化低——企业愿意免费试用但付费意愿不强。拐点可能在："
                "1) Agent(自主执行任务)证明ROI→企业愿意为Agent付费(定价从'每用户'变成'每任务')；"
                "2) 行业Know-how壁垒——通用大模型无法替代垂直场景的深度理解。"
                "中国AI软件赛道中最看好的是：AI金融(数据丰富+付费意愿高+合规壁垒)、"
                "AI办公(用户基数大+高频使用+金山办公有文档生态)、AI安全(攻击手段AI化→防御必须AI化)。"
                "估值框架：SaaS公司用PS(5-20x)或EV/Revenue(10-30x)，关注NDR(净收入留存>120%为优秀)。"
            ),
            key_drivers=[
                "中国大模型调用量月度增速(反映需求端的爆发速度)",
                "AI Agent的商业化程度(从chat→task的定价权跃升)",
                "企业对AI的付费意愿和预算占比(从'AI实验'到'AI部署')",
                "国产大模型与GPT/Claude/Gemini的性能差距缩小速度",
                "AI监管政策(生成式AI管理办法/数据安全法)",
            ],
            revenue_drivers=[
                "SaaS订阅：企业客户数×ARPU×留存率(基于AI功能的增值定价)",
                "API调用：API调用量×每百万Token价格(当前价格战激烈→价格在快速下降)",
                "AI解决方案：项目制交付(非标准化→毛利率低但可积累行业Know-how)",
            ],
            margin_drivers=[
                "SaaS模式毛利率高(70-85%)，但获客成本(CAC)高→需关注CAC Payback(<12个月为优秀)",
                "大模型训练/推理成本下降(摩尔定律+推理优化)→毛利率改善",
                "标准化产品占比提升→规模效应(减少定制化开发)",
            ],
            valuation_framework=(
                "SaaS(金山办公/广联达/用友)：PS 5-20x，关注Rule of 40(增速+FCF Margin>40%)。"
                "项目制公司(恒生电子/科大讯飞)：PE 30-50x，关注Order Backlog(在手订单)。"
                "AI Native公司(万兴科技/虹软科技)：PS 10-30x，关注用户增速和留存。"
            ),
            winner_attributes=(
                "1) 在垂直行业(金融/办公/安防/工业)有深厚的场景Know-how和数据积累；"
                "2) AI功能推动ARPU显著提升(而不是仅增加function但不增收)；"
                "3) 用户留存率高(>90%)且NDR>120%；"
                "4) 自研垂直模型(而非仅封装GPT API)以建立技术壁垒。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="中国大模型API调用量月度增速",
                        name_en="China LLM API Call Volume Monthly Growth",
                        unit="亿次/月",
                        frequency="monthly",
                        source="各厂商公布数据/行业报告",
                        interpretation="调用量月环比>50%→需求在爆发。增速<20%→需求进入平稳增长期。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="企业AI预算调查(CIO Survey)",
                        name_en="Enterprise AI Budget Survey (CIO Survey)",
                        unit="%",
                        frequency="quarterly",
                        source="Gartner / IDC / 券商调研",
                        interpretation="AI预算占比从5%→10%→15%→20%的上行轨迹。预算占比下降=AI热度降温。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="AI软件公司季度ARR/NDR/毛利率",
                        name_en="AI Software ARR / NDR / Gross Margin",
                        unit="亿元/%/%",
                        frequency="quarterly",
                        source="公司财报",
                        interpretation="ARR增速>30%+NDR>120%+毛利率>75%=优秀的SaaS公司。",
                        lag_lead="coincident",
                    ),
                ],
                key_watch_items=[
                    "AI Agent的商业化时间表(从chat到task→定价权跃升)",
                    "GPT/Claude中国版(合规版本)的推出时间和定价→对国产大模型的竞争冲击",
                    "AI监管政策变化(生成式AI备案/大模型安全评估)",
                    "开源大模型(LLaMA/Qwen/DeepSeek)的商用能力提升→降低AI应用开发门槛",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "数据壁垒：垂直行业的数据积累(金融/医疗/政务)是新进入者的最大障碍",
                    "客户关系壁垒：企业级软件的更换成本极高(已嵌入业务流程)",
                    "合规壁垒：AI应用需要通过内容审查/数据安全/算法备案等多重监管",
                    "人才壁垒：同时懂AI+行业的人才极度稀缺",
                ],
                domestic_vs_foreign_gap=(
                    "在AI办公/金融/安防等垂直场景，中国有独立优势(数据不能出国+场景理解更深)。"
                    "在大模型底座能力上，国产与GPT-5差距约1-2代(6-18个月)。"
                    "在AI Agent/工具使用/代码生成方面，国产与海外差距在缩小。"
                ),
                domestic_leaders=[
                    "科大讯飞(002230)—语音AI+教育+医疗垂直大模型",
                    "金山办公(688111)—WPS AI，国内最大办公软件用户基数",
                    "同花顺(300033)—AI金融+量化交易平台",
                    "恒生电子(600570)—金融IT+AI投研",
                    "海康威视(002415)—AI视觉+安防",
                ],
                foreign_competitors=[
                    "Microsoft/OpenAI(US)", "Google(US)", "Anthropic(US)",
                    "Salesforce(US)", "ServiceNow(US)",
                ],
                substitution_timeline="中国在垂直AI应用(特别是金融/政务/安防)拥有'数据不出国'的政策壁垒，海外厂商难以替代。大模型底座的差距在缩小。",
                market_structure="极度分散(大模型平台+垂直应用+传统软件AI化+AI Native创业公司)。集中度提升可能需要3-5年。",
                moat_type="数据+客户关系+行业Know-how。数据和场景壁垒是大模型无法替代的。",
            ),
            cycle=CycleAssessment(
                phase="early",
                confidence="medium",
                key_uncertainties=[
                    "AI应用的付费拐点何时到来(从免费试用到大量付费)",
                    "AI Agent能否实现真正的自主任务执行(而非仅chat)",
                    "大模型价格战何时结束(当前每百万Token价格在指数级下降→应用层利润率不确定)",
                    "中国的AI监管是会放松(鼓励创新)还是收紧(强调安全)",
                ],
                inflection_signals=[
                    "上行：AI应用ARR开始加速增长(>50% YoY)；某AI应用实现百万付费用户",
                    "下行：大模型价格战持续恶化→应用层利润率无法改善；AI监管收紧→创新受限",
                ],
                next_inflection_eta="2027H1(AI Agent商业化落地的关键窗口)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="4月/8月/10月(SaaS公司)",
                product_launches=[
                    "GPT-5发布(可能2026H2)→推动AI应用新一轮创新",
                    "国内AI Agent平台上线(字节Coze/阿里百炼/百度千帆)",
                ],
                industry_conferences=[
                    "世界人工智能大会(WAIC)—每年7月，上海",
                    "中国AI开发者大会—每年9月",
                ],
                policy_events=[
                    "中国生成式AI管理办法更新",
                    "AI备案/大模型安全评估新规",
                ],
                seasonal_patterns="SaaS公司Q4为最强季度(年末预算冲刺+续约)。AI应用使用量在Q1(春节后复工)有季节性高峰。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "AI监管收紧→生成式AI内容审查更严格→限制应用场景",
                    "数据安全法/隐私保护法→限制AI训练数据的使用",
                    "AI版权问题(训练数据版权)→可能增加成本或限制技术路线",
                ],
                technology_risks=[
                    "大模型同质化→应用层没有差异化(所有应用都变成GPT Wrapper)",
                    "开源大模型性能追平闭源→商业大模型API的价值被稀释",
                    "AI Agent失败→如果Agent无法达到生产级可靠性，AI应用的天花板很低",
                ],
                supply_chain_risks=[
                    "GPU供应→大模型训练和推理需要大量GPU→算力成本是AI应用的主要成本项",
                    "云计算成本→推理成本的下降速度决定AI应用的毛利率",
                ],
                customer_concentration=(
                    "B2B AI应用(恒生/广联达/科大讯飞)：客户相对分散(数百到数千个客户)。"
                    "B2C AI应用(金山办公/同花顺)：用户基数大(百万到亿级)，单一客户风险低。"
                ),
                macro_sensitivity="低：AI软件采用受宏观影响相对较小(提升效率的产品在经济下行时反而更有吸引力)。但如果企业全面削减IT预算，AI部署可能推迟。",
                valuation_specific=(
                    "AI软件公司最大的估值风险：市场在按'AI赛道'给估值(PS 20x+)，"
                    "但如果AI不能推动营收和利润的实质性加速增长，估值会快速回归传统软件水平(PS 3-5x)。"
                    "关键是区分'AI赋能'(营收增速从15%→25%)和'AI Native'(营收增速>50%)。"
                ),
            ),
            stock_labels=[
                "AI平台", "AI应用", "AI金融", "数字建筑",
                "金融IT", "AI视觉", "AI创意", "协同办公", "网安",
            ],
        ),

        # ── 10. 汽车/自动驾驶 ──────────────────────────────────────
        SectorProfile(
            sector_code="auto_autonomous",
            sector_name="汽车/自动驾驶",
            layer=4,
            layer_label="AI应用",
            chain_node="auto",
            description=(
                "自动驾驶是AI技术最具商业价值的应用场景之一，也是AI从'数字世界'走向'物理世界'的桥头堡。"
                "中国自动驾驶/智能汽车产业链涵盖：自动驾驶域控制器(德赛西威/经纬恒润)、"
                "激光雷达(万集科技/禾赛/速腾)、智能座舱(华阳集团/中科创达)、"
                "线控制动/转向(伯特利/耐世特)、电驱动/减速器(双环传动/汇川技术)等。"
                "中国在电动化(电池/电驱)上全球领先，在智能化(自动驾驶/座舱)上快速追赶。"
                "FSD(特斯拉)入华和华为ADS的竞争正在加速中国自动驾驶的渗透。"
                "L3级自动驾驶在2026-2027年可能进入规模化商用阶段。"
            ),
            value_proposition=(
                "自动驾驶的投资逻辑是'渗透率×ASP升级'：ADAS渗透率从50%→70%→90%，"
                "同时单车的智能化BOM成本从¥5000→¥15000→¥30000(更高级别的传感器和算力平台)。"
                "中国的结构性优势：1) 政策支持(多个城市开放L3测试/运营)；"
                "2) 消费者对智能驾驶的付费意愿高于欧美(调查显示>60%中国消费者愿意为智驾付溢价)；"
                "3) 华为/小鹏/理想/蔚来在城区NOA上的激烈竞争→技术迭代快。"
                "估值框架：Tier 1汽车电子公司PE 25-40x，激光雷达等早期公司PS 5-15x。"
            ),
            key_drivers=[
                "乘用车L2+/L3自动驾驶渗透率提升(从目前的约40%→2028年70%)",
                "激光雷达/4D毫米波雷达的成本下降(从$500→$200→$100)→推动大规模采用",
                "FSD中国版/华为ADS/小鹏XNGP等城市NOA的覆盖城市数量(从50→200→全国)",
                "新能源汽车销量增速(电动化是智能化的前提)",
                "Robotaxi的商业化运营(百度Apollo/滴滴/小马智行)",
            ],
            revenue_drivers=[
                "域控制器：L2+/L3渗透率×单车域控制器ASP(¥2000-8000)",
                "激光雷达：L3渗透率×单车激光雷达数量(1-3个)×ASP(当前$500-800，快速下降中)",
                "智能座舱：智能座舱渗透率(>70%)×单车座舱芯片+屏幕+交互系统ASP(¥2000-5000)",
            ],
            margin_drivers=[
                "产品结构：从分布式ECU→域控制器→中央计算平台的升级→ASP和毛利率同时提升",
                "软件/服务收入占比：OTA升级/智驾订阅服务→纯软件收入(毛利率80%+)",
                "规模效应：域控制器出货量从十万→百万→千万台→研发费用摊薄",
            ],
            valuation_framework=(
                "Tier 1汽车电子(德赛西威/拓普/经纬恒润)：PE 25-40x，PEG 0.8-1.5。"
                "激光雷达(万集/禾赛/速腾)：早期用PS(5-15x)，关注毛利率转正和盈利拐点。"
                "核心变量：L3法规落地时间+城市NOA渗透率从5%→15%→30%的爬坡速度。"
            ),
            winner_attributes=(
                "1) 与头部新能源车企(比亚迪/华为/理想/蔚来/小鹏)有深度供应关系；"
                "2) 在域控制器/智驾平台上拥有软硬件一体化能力(不是纯硬件代工)；"
                "3) 产品从单一品类向平台化扩展(如德赛从座舱→智驾→网联)；"
                "4) 激光雷达公司：已实现车规级量产(>10万台/年)且有第二增长曲线(机器人/工业)。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="中国乘用车L2+/L3渗透率",
                        name_en="China Passenger Car L2+/L3 Penetration",
                        unit="%",
                        frequency="monthly",
                        source="乘联会/高工智能汽车",
                        interpretation="渗透率每月上升1-2pp=健康增长。渗透率停滞=智驾需求遇冷。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="激光雷达月度出货量+ASP趋势",
                        name_en="LiDAR Monthly Shipment + ASP Trend",
                        unit="万台/$",
                        frequency="monthly",
                        source="禾赛/速腾/万集等公告",
                        interpretation="出货量月环比>30%+ASP下降<10%=量增价稳(最佳)。ASP暴降>20%=价格战。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="汽车电子公司季度营收/新项目定点",
                        name_en="Auto Electronics Revenue / New Project Wins",
                        unit="亿元/个",
                        frequency="quarterly",
                        source="公司财报/公告",
                        interpretation="新定点项目数量>20个/季+订单金额>10亿元=未来2-3年营收确定性强。",
                        lag_lead="coincident",
                    ),
                ],
                key_watch_items=[
                    "特斯拉FSD中国版的定价和用户接受度",
                    "华为ADS 4.0的功能迭代和覆盖城市数",
                    "中国L3级自动驾驶法规何时正式落地(影响Robotaxi和私人L3的商业模式)",
                    "激光雷达技术路线之争(905nm vs 1550nm，ToF vs FMCW)",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "车规认证壁垒：进入车企供应链需要IATF 16949+ASPICE+功能安全(ISO 26262)等多重认证",
                    "定点周期壁垒：从获取定点项目到SOP量产需要2-3年，但一旦定点关系极稳定(5-7年车型周期)",
                    "软硬件一体化壁垒：域控制器需要同时精通硬件设计+底层软件+中间件+AI算法",
                ],
                domestic_vs_foreign_gap=(
                    "自动驾驶域控制器：德赛西威(基于英伟达Orin/Thor)已成为全球Tier 1，与博世/大陆直接竞争。"
                    "激光雷达：禾赛/速腾/华为全球领先(禾赛全球份额>40%)。"
                    "智驾芯片：极度依赖英伟达/高通/Mobileye(国产地平线/黑芝麻在追赶)。"
                    "高阶智驾算法：华为/小鹏/理想与Waymo/Cruise差距在缩小。"
                ),
                domestic_leaders=[
                    "德赛西威(002920)—自动驾驶域控制器龙头，英伟达核心Tier 1",
                    "拓普集团(601689)—底盘+热管理+汽车电子平台型企业",
                    "华阳集团(002906)—智能座舱+抬头显示(HUD)+车载无线充电",
                    "中科创达(300496)—智能汽车操作系统+智能座舱软件",
                ],
                foreign_competitors=[
                    "Bosch(DE)", "Continental(DE)", "ZF(DE)",
                    "Mobileye(IL/US)", "Qualcomm(US)", "NVIDIA(US)",
                    "Waymo(US)", "Cruise(US)",
                ],
                substitution_timeline=(
                    "域控制器：中国已与国际Tier 1平起平坐(德赛西威全球第四大ADAS Tier 1)。"
                    "智驾芯片：国产(地平线征程6/黑芝麻A2000)预计2027-2028年在10-20万价位车型上开始规模替代。"
                ),
                market_structure="域控制器：Tier 1市场相对集中(前10占>80%)。激光雷达：中国三强(禾赛+速腾+华为)格局，份额向龙头集中。",
                moat_type="客户关系(定点周期)+车规认证+软硬件一体化。",
            ),
            cycle=CycleAssessment(
                phase="early_to_growth",
                confidence="medium",
                key_uncertainties=[
                    "L3自动驾驶法规何时在中国正式落地(决定商业模式能否闭环)",
                    "城市NOA功能何时从'高端车配置'变成'中端车标配'(决定渗透率天花板)",
                    "激光雷达是否会被纯视觉方案替代(特斯拉的方案vs激光雷达方案)",
                    "车企自研智驾(蔚来/小鹏/理想)对Tier 1的挤压有多大",
                ],
                inflection_signals=[
                    "上行：L3法规正式发布；城市NOA渗透率突破10%；激光雷达成本降至$200以下",
                    "下行：特斯拉纯视觉方案被行业广泛采纳→激光雷达需求崩塌；车企全面自研→Tier 1被边缘化",
                ],
                next_inflection_eta="2026H2-2027H1(L3法规+城市NOA大规模落地)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="4月/8月/10月(汽车电子Tier 1)",
                product_launches=[
                    "特斯拉FSD中国版正式推送(2026年)",
                    "华为ADS 4.0发布",
                    "英伟达Thor芯片量产上车(2026-2027年)",
                ],
                industry_conferences=[
                    "北京/上海车展—每年4月(双年轮换)",
                    "CES—每年1月，拉斯维加斯(自动驾驶是重要主题)",
                    "中国汽车工程学会年会—每年10月",
                ],
                policy_events=[
                    "中国L3级自动驾驶法规发布",
                    "各地自动驾驶示范区政策更新",
                ],
                seasonal_patterns="乘用车销量季节性明显：Q1淡季(春节)，Q2回暖，Q3平稳，Q4冲量(年末促销+购置税政策)。汽车电子交付与整车销售同步。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "L3法规迟迟不落地→自动驾驶商业模式无法闭环→行业信心受挫",
                    "数据安全法规→限制车企收集和使用驾驶数据→影响算法迭代",
                    "中美贸易→智驾芯片(英伟达/高通)对华供应可能受限",
                ],
                technology_risks=[
                    "纯视觉vs激光雷达的技术路径之争→如果纯视觉胜出，激光雷达行业将归零",
                    "端到端AI智驾的技术不确定性→可能改变产业链价值分配(从Tier 1转移到AI公司)",
                    "V2X/车路协同可能改变单车智能的技术路线",
                ],
                supply_chain_risks=[
                    "智驾芯片(英伟达Orin/Thor)供应→如果类似GPU的供应紧张出现，整车交付受影响",
                    "车规MCU/功率芯片的供应稳定性",
                ],
                customer_concentration=(
                    "中高：德赛西威最大客户可能占营收20-30%。"
                    "拓普集团客户相对分散(比亚迪/特斯拉/吉利/蔚来/理想等)。"
                ),
                macro_sensitivity="中高：汽车是大宗消费品，与宏观经济、消费者信心高度相关。新能源汽车渗透率可能在经济下行期增长放缓。",
                valuation_specific=(
                    "汽车电子Tier 1的估值天花板：PE 25-40x已经包含了较高的增长预期。"
                    "如果智驾渗透率提升速度低于预期，估值可能回归传统汽车零部件水平(PE 10-15x)。"
                ),
            ),
            stock_labels=[
                "自动驾驶", "汽车电子", "智能座舱",
                "减速器", "激光雷达", "智能OS",
            ],
        ),

        # ══════════════════════════════════════════════════════════════
        # INDUSTRIAL — AI硬件/工业配套
        # ══════════════════════════════════════════════════════════════

        # ── 11. AI硬件/工业 ───────────────────────────────────────
        SectorProfile(
            sector_code="ai_hardware_industrial",
            sector_name="AI硬件/工业",
            layer=3,
            layer_label="算力基础设施(配套)",
            chain_node="computer",
            description=(
                "AI硬件/工业配套是AI产业链中'卖铲子'但最不被关注的环节。涵盖AI服务器结构件(利通电子)、"
                "电源/电源管理(麦格米特/科士达)、连接器(瑞可达)、散热材料(飞荣达/中石科技)、"
                "工业互联网(宝信软件)等。这些公司毛利率通常不高(15-30%)，但需求确定性极强——"
                "每一台AI服务器、每一个数据中心机柜都需要这些配套产品。"
                "AI硬件/工业配套的投资逻辑类似'基础设施ETF'——不赌单一技术路线，"
                "而是AI整体蛋糕变大带来的水涨船高。其中工业富联作为AI服务器代工龙头，"
                "是这个赛道中规模和市值最大的标的。"
            ),
            value_proposition=(
                "AI硬件/工业配套是低风险获取AI产业链敞口的方式。这些公司："
                "1) 不赌技术路线(无论GPU/ASIC/光模块谁赢，都需要电源/散热/连接器)；"
                "2) 不依赖单一客户(产品可以卖给多个服务器ODM/品牌商)；"
                "3) 估值相对合理(PE 15-25x，而非AI芯片/软件的30-50x+)。"
                "核心风险是低毛利率(15-30%)导致利润对成本波动敏感(铜价/铝价/人工成本)。"
            ),
            key_drivers=[
                "AI服务器出货量→结构件/电源/散热/连接器需求(1:1或1:N关系)",
                "数据中心建设量→UPS/配电/机柜需求",
                "AI服务器功耗密度提升→高功率电源+更精密散热方案→ASP升级",
                "工业富联等代工龙头的毛利率改善(AI服务器代工毛利率从3%→5%→7%的爬坡)",
            ],
            revenue_drivers=[
                "AI服务器出货量×单机配套价值(结构件¥500-1000+电源¥1000-3000+连接器¥200-500)",
                "非AI业务(传统服务器/储能/工业)提供业绩安全垫",
            ],
            margin_drivers=[
                "规模效应：AI配套出货量增长→单位固定成本下降",
                "高功率/高价值产品占比提升→ASP提升带动毛利率改善",
                "原材料(铜/铝/钢)价格下行→毛利率扩张",
            ],
            valuation_framework=(
                "工业富联：PE 10-20x或PS 0.3-1.0x(ODM模式)，关注ROE(>15%为优秀)。"
                "电源/散热/连接器：PE 20-35x，PEG 0.8-1.5。"
                "结构件/机柜：PE 15-25x，关注下游AI客户占比。"
            ),
            winner_attributes=(
                "1) AI相关营收占比>30%且持续提升；"
                "2) 在多个AI服务器ODM/品牌商中有供应关系(客户多元化)；"
                "3) 具备一定的垂直整合能力(如同时做电源+散热+结构件的平台型公司)；"
                "4) 毛利率稳定或上升(而非在AI规模扩大中毛利率持续下降)。"
            ),
            metrics=SectorMetrics(
                leading=[
                    TrackingMetric(
                        name="全球AI服务器出货量(季度)",
                        name_en="Global AI Server Shipments",
                        unit="万台",
                        frequency="quarterly",
                        source="IDC / TrendForce",
                        interpretation=">50万台/季且QoQ>15%→AI硬件配套需求强劲。",
                        lag_lead="leading",
                    ),
                    TrackingMetric(
                        name="铜/铝/钢的LME/SHFE期货价格",
                        name_en="Copper / Aluminum / Steel Futures",
                        unit="美元/吨",
                        frequency="daily",
                        source="LME / SHFE",
                        interpretation="金属价格上涨→硬件配套毛利率承压(滞后1-2个季度)。",
                        lag_lead="leading",
                    ),
                ],
                coincident=[
                    TrackingMetric(
                        name="工业富联/利通电子等季度营收/毛利率",
                        name_en="Foxconn Industrial / Litong Revenue / Gross Margin",
                        unit="亿元/%",
                        frequency="quarterly",
                        source="公司财报",
                        interpretation="营收QoQ>15%+毛利率稳定≥3-4%=健康的AI规模增长。",
                        lag_lead="coincident",
                    ),
                ],
                key_watch_items=[
                    "工业富联AI服务器代工的利润率拐点(从3%→5%→7%)何时确认",
                    "英伟达NVL机柜方案是否整合了电源/散热/结构件(减少外部采购)",
                    "原材料(铜/铝)价格趋势(直接影响配套厂商毛利率)",
                    "AI推理服务器(小功率/低成本)对配套产品的需求变化(AI推理vs训练对配套的要求不同)",
                ],
            ),
            competition=CompetitiveDynamics(
                barriers_to_entry=[
                    "客户认证壁垒(进入服务器ODM的AVL需要6-12个月)",
                    "规模壁垒(大批量低成本制造能力)",
                    "供应链管理能力(及时交付率>98%+多基地协调)",
                ],
                domestic_vs_foreign_gap=(
                    "AI服务器代工：中国(工业富联)全球领先。"
                    "电源/散热/连接器：中国厂商在大部分品类已追平或接近国际水平。"
                    "高端连接器(>224Gbps)：海外仍领先(泰科/安费诺/莫仕)。"
                ),
                domestic_leaders=[
                    "工业富联(601138)—全球最大AI服务器代工厂",
                    "麦格米特(002851)—电源/电源管理",
                    "瑞可达(688800)—连接器",
                ],
                foreign_competitors=[
                    "TE Connectivity(US)", "Amphenol(US)", "Molex(US)",
                    "Delta Electronics(TW)", "Lite-On(TW)",
                ],
                substitution_timeline="连接器/电源/散热：中国已基本追平。高端(>224Gbps连接器)仍需2-3年。",
                market_structure="AI服务器代工：高度集中(前5占>80%)。电源/散热/连接器：相对分散(大量供应商)。",
                moat_type="规模+制造效率+客户关系。代工龙头(工业富联)最深的护城河是规模(年营收>万亿)。",
            ),
            cycle=CycleAssessment(
                phase="growth",
                confidence="high",
                key_uncertainties=[
                    "工业富联的利润率改善何时兑现(市场最大的分歧点)",
                    "英伟达机柜整合是否减少对第三方配套的需求",
                    "原材料价格走势(铜/铝)对配套厂商利润的影响",
                ],
                inflection_signals=[
                    "上行：工业富联毛利率突破5%的明确信号；AI配套营收增速>30%",
                    "下行：AI服务器出货增速放缓+原材料涨价→双重挤压",
                ],
                next_inflection_eta="2026Q3-Q4(AI服务器2027年出货指引+工业富联利润率趋势)",
            ),
            catalysts=CatalystCalendar(
                earnings_seasons="4月/8月/10月(代工和配套厂商)",
                product_launches=[
                    "英伟达GB300 NVL72/NVL144发布→对电源/散热/结构件的新要求",
                ],
                industry_conferences=[
                    "ODCC峰会—每年9月",
                    "Computex—每年6月",
                ],
                policy_events=[
                    "AI服务器功耗标准/能效政策",
                    "东南亚产能建设政策(越南/泰国/墨西哥的税收优惠)",
                ],
                seasonal_patterns="Q1淡季(春节)，Q2-Q3交付高峰，Q4年末冲刺。AI服务器代工与GPU出货节奏同步。",
            ),
            risks=SectorRisks(
                policy_risks=[
                    "中美贸易→AI服务器代工可能被要求在中国大陆以外生产→增加成本",
                    "美国对华科技政策→可能限制中国代工厂获取高端AI服务器订单",
                ],
                technology_risks=[
                    "英伟达NVL机柜整合→可能减少第三方电源/散热/结构件的需求(被英伟达集成)",
                    "液冷替代风冷→影响传统风冷散热厂商",
                ],
                supply_chain_risks=[
                    "关键零部件(如GPU/交换芯片)短缺→AI服务器出货受限→配套需求同时下降",
                    "金属原材料(铜/铝/钢)价格波动",
                ],
                customer_concentration=(
                    "工业富联：高(前3大CSP客户占比>70%)。"
                    "配套厂商：中等(客户覆盖多个ODM/品牌商，客户结构相对分散)。"
                ),
                macro_sensitivity="中高：AI硬件配套本质上仍是制造业，受宏观(原材料价格+人工成本+物流)影响较大。AI需求提供了结构性的抗周期能力。",
                valuation_specific=(
                    "工业富联的最大机会在于市场对其的估值锚切换：从'传统代工厂'(PE 10x)到"
                    "'AI服务器基础设施龙头'(PE 15-20x)。催化剂是AI营收占比提升+毛利率改善。"
                ),
            ),
            stock_labels=[
                "AI服务器代工", "结构件", "电源", "连接器",
                "散热", "工业互联网", "电池", "正极材料", "回收", "储能",
            ],
        ),
    ]


# ══════════════════════════════════════════════════════════════════════
# KnowledgeBase Query Class
# ══════════════════════════════════════════════════════════════════════


class KnowledgeBase:
    """Programmatic query interface for AI supply-chain sector knowledge.

    Usage:
        kb = KnowledgeBase()
        sector = kb.get("optical_modules")
        layer3 = kb.layer(3)
        upstream = kb.upstream_of("optical_modules")
        stocks = kb.stocks_for("optical_modules")
        print(kb.chain_summary())
        print(kb.sector_report("optical_modules"))
    """

    def __init__(self):
        self._sectors: dict[str, SectorProfile] = {}
        self._label_index: dict[str, str] = {}  # label -> sector_code

        for profile in _build_all_sectors():
            self._sectors[profile.sector_code] = profile
            for label in profile.stock_labels:
                self._label_index[label] = profile.sector_code

    # ── Basic Lookups ────────────────────────────────────────────

    def get(self, code: str) -> Optional[SectorProfile]:
        """Get a sector profile by its machine code."""
        return self._sectors.get(code)

    def get_by_name(self, name: str) -> Optional[SectorProfile]:
        """Get a sector profile by its Chinese name (exact match)."""
        for p in self._sectors.values():
            if p.sector_name == name:
                return p
        return None

    def get_by_label(self, label: str) -> Optional[SectorProfile]:
        """Get the sector that contains a given stock label."""
        code = self._label_index.get(label)
        return self._sectors.get(code) if code else None

    def all_sectors(self) -> list[SectorProfile]:
        """Return all sector profiles."""
        return list(self._sectors.values())

    # ── Layer Queries ────────────────────────────────────────────

    def layer(self, n: int) -> list[SectorProfile]:
        """Return all sectors at a given layer (2, 3, or 4)."""
        return [p for p in self._sectors.values() if p.layer == n]

    @property
    def layers(self) -> dict[int, list[SectorProfile]]:
        """Return sectors grouped by layer."""
        result: dict[int, list[SectorProfile]] = {}
        for p in self._sectors.values():
            result.setdefault(p.layer, []).append(p)
        return result

    # ── Chain Queries ────────────────────────────────────────────

    def upstream_of(self, code: str) -> list[SectorProfile]:
        """Find sectors that are upstream of the given sector."""
        target = self.get(code)
        if not target:
            return []
        return [
            p for p in self._sectors.values()
            if p.chain_node in target.get("upstream", [])
        ]

    def downstream_of(self, code: str) -> list[SectorProfile]:
        """Find sectors that are downstream of the given sector."""
        target = self.get(code)
        if not target:
            return []
        return [
            p for p in self._sectors.values()
            if p.chain_node in target.get("downstream", [])
        ]

    # ── Keyword Search ───────────────────────────────────────────

    def dependent_on(self, keyword: str) -> list[SectorProfile]:
        """Find sectors whose description/drivers mention a keyword.

        Useful for: 'which sectors depend on HBM?', 'which sectors are affected by CoWoS?'
        """
        results = []
        keyword_lower = keyword.lower()
        for p in self._sectors.values():
            search_text = (
                p.description + " " + p.value_proposition + " " +
                " ".join(p.key_drivers) + " " + " ".join(p.revenue_drivers) +
                " " + " ".join(p.margin_drivers)
            ).lower()
            if keyword_lower in search_text:
                results.append(p)
        return results

    def tracking_metric(self, keyword: str) -> list[tuple[SectorProfile, TrackingMetric]]:
        """Find sectors and their metrics matching a keyword.

        Useful for: 'what metrics track optical shipments?', 'what tracks CapEx?'
        """
        results = []
        keyword_lower = keyword.lower()
        for p in self._sectors.values():
            for m in p.metrics.leading + p.metrics.coincident + p.metrics.lagging:
                if keyword_lower in m.name.lower() or keyword_lower in m.name_en.lower():
                    results.append((p, m))
        return results

    # ── Stock Mapping ────────────────────────────────────────────

    def stocks_for(self, code: str) -> list[tuple[str, str, str]]:
        """Get all AI_STOCKS entries mapped to a sector.

        Returns:
            List of (ts_code, stock_name, label) tuples.
        """
        try:
            from scripts.ingest_tushare import AI_STOCKS
        except ImportError:
            return []

        sector = self.get(code)
        if not sector:
            return []

        labels = set(sector.stock_labels)
        return [(c, n, l) for c, n, l in AI_STOCKS if l in labels]

    def sector_for_stock(self, stock_label: str) -> Optional[SectorProfile]:
        """Given a stock label (from AI_STOCKS), find its sector profile."""
        code = self._label_index.get(stock_label)
        return self._sectors.get(code) if code else None

    # ── Report Generators ────────────────────────────────────────

    def chain_summary(self) -> str:
        """Generate a human-readable overview of the entire AI supply chain."""
        lines = []
        lines.append("=" * 72)
        lines.append("TradingGod AI Infrastructure Supply Chain — Knowledge Base")
        lines.append("=" * 72)

        for layer_num in [2, 3, 4]:
            sections = self.layer(layer_num)
            if not sections:
                continue

            labels = {2: "核心半导体 (The Silicon Foundation)",
                      3: "算力基础设施 (The Compute Backbone)",
                      4: "AI应用 (AI Applications)"}
            lines.append(f"\n{'─' * 60}")
            lines.append(f"Layer {layer_num}: {labels.get(layer_num, '')}")
            lines.append(f"{'─' * 60}")

            for s in sections:
                n_stocks = len(self.stocks_for(s.sector_code))
                lines.append(f"\n  [{s.sector_code}] {s.sector_name}")
                lines.append(f"    Stocks: {n_stocks} | Chain: {s.chain_node}")
                lines.append(f"    Cycle: {s.cycle.phase} ({s.cycle.confidence})")
                lines.append(f"    Thesis: {s.value_proposition[:120]}...")
                lines.append(f"    Key Drivers: {', '.join(s.key_drivers[:3])}")

        lines.append(f"\n{'─' * 60}")
        lines.append(f"Total: {len(self._sectors)} sectors, "
                     f"{sum(len(self.stocks_for(s.sector_code)) for s in self.all_sectors())} stocks mapped")
        lines.append("=" * 72)
        return "\n".join(lines)

    def sector_report(self, code: str) -> str:
        """Generate a comprehensive markdown report for one sector."""
        s = self.get(code)
        if not s:
            return f"Sector '{code}' not found."

        stocks = self.stocks_for(code)

        lines = []
        lines.append(f"# {s.sector_name} ({s.sector_code})")
        lines.append(f"Layer {s.layer} — {s.layer_label} | Chain Node: {s.chain_node}")
        lines.append("")
        lines.append("## 赛道概述")
        lines.append(s.description)
        lines.append("")
        lines.append("## 核心投资逻辑")
        lines.append(s.value_proposition)
        lines.append("")
        lines.append("### 关键驱动因素")
        for d in s.key_drivers:
            lines.append(f"- {d}")
        lines.append("")
        lines.append("### 营收驱动")
        for d in s.revenue_drivers:
            lines.append(f"- {d}")
        lines.append("")
        lines.append("### 利润率驱动")
        for d in s.margin_drivers:
            lines.append(f"- {d}")
        lines.append("")
        lines.append(f"### 估值框架\n{s.valuation_framework}")
        lines.append("")
        lines.append(f"### 赢家特征\n{s.winner_attributes}")
        lines.append("")
        lines.append("## 跟踪指标体系")
        for cat, metrics in [("领先指标", s.metrics.leading),
                              ("同步指标", s.metrics.coincident),
                              ("滞后指标", s.metrics.lagging)]:
            if metrics:
                lines.append(f"\n### {cat}")
                for m in metrics:
                    lines.append(f"- **{m.name}** ({m.name_en})")
                    lines.append(f"  - 频率: {m.frequency} | 来源: {m.source} | 单位: {m.unit}")
                    lines.append(f"  - 解读: {m.interpretation}")
        if s.metrics.key_watch_items:
            lines.append("\n### 关键观察项")
            for item in s.metrics.key_watch_items:
                lines.append(f"- {item}")
        lines.append("")
        lines.append("## 竞争格局")
        lines.append(f"- 市场结构: {s.competition.market_structure}")
        lines.append(f"- 护城河类型: {s.competition.moat_type}")
        lines.append(f"- 国内外差距: {s.competition.domestic_vs_foreign_gap}")
        lines.append(f"- 替代时间线: {s.competition.substitution_timeline}")
        lines.append(f"- 进入壁垒:")
        for b in s.competition.barriers_to_entry:
            lines.append(f"  - {b}")
        lines.append(f"- 国内龙头: {', '.join(s.competition.domestic_leaders)}")
        lines.append(f"- 海外对手: {', '.join(s.competition.foreign_competitors)}")
        lines.append("")
        lines.append("## 周期位置")
        lines.append(f"- 阶段: {s.cycle.phase} (置信度: {s.cycle.confidence})")
        lines.append(f"- 下次拐点预期: {s.cycle.next_inflection_eta}")
        lines.append(f"- 关键不确定性:")
        for u in s.cycle.key_uncertainties:
            lines.append(f"  - {u}")
        lines.append(f"- 拐点信号:")
        for sig in s.cycle.inflection_signals:
            lines.append(f"  - {sig}")
        lines.append("")
        lines.append("## 催化剂日历")
        lines.append(f"- 财报季: {s.catalysts.earnings_seasons}")
        lines.append(f"- 季节性: {s.catalysts.seasonal_patterns}")
        if s.catalysts.product_launches:
            lines.append("- 产品发布:")
            for p in s.catalysts.product_launches:
                lines.append(f"  - {p}")
        if s.catalysts.industry_conferences:
            lines.append("- 行业会议:")
            for c in s.catalysts.industry_conferences:
                lines.append(f"  - {c}")
        if s.catalysts.policy_events:
            lines.append("- 政策事件:")
            for p in s.catalysts.policy_events:
                lines.append(f"  - {p}")
        lines.append("")
        lines.append("## 风险因素")
        if s.risks.policy_risks:
            lines.append("### 政策风险")
            for r in s.risks.policy_risks:
                lines.append(f"- {r}")
        if s.risks.technology_risks:
            lines.append("### 技术风险")
            for r in s.risks.technology_risks:
                lines.append(f"- {r}")
        if s.risks.supply_chain_risks:
            lines.append("### 供应链风险")
            for r in s.risks.supply_chain_risks:
                lines.append(f"- {r}")
        lines.append(f"### 客户集中度\n{s.risks.customer_concentration}")
        lines.append(f"### 宏观敏感度\n{s.risks.macro_sensitivity}")
        lines.append(f"### 估值特有风险\n{s.risks.valuation_specific}")
        lines.append("")
        lines.append("## 覆盖标的")
        lines.append(f"共 {len(stocks)} 只股票:")
        for ts_code, name, label in stocks:
            lines.append(f"- {ts_code} {name} ({label})")

        return "\n".join(lines)


# ── Module Self-Test ──────────────────────────────────────────────────

if __name__ == "__main__":
    kb = KnowledgeBase()
    print(kb.chain_summary())
    print()
    print("=" * 72)
    print("Sector report example: optical_modules")
    print("=" * 72)
    print(kb.sector_report("optical_modules"))
    print()
    print("=" * 72)
    print("Cross-reference tests:")
    print(f"  dependent_on('HBM'): {[s.sector_code for s in kb.dependent_on('HBM')]}")
    print(f"  dependent_on('CoWoS'): {[s.sector_code for s in kb.dependent_on('CoWoS')]}")
    print(f"  Layer 3 sectors: {[s.sector_code for s in kb.layer(3)]}")
    print(f"  stocks_for('optical_modules'): {len(kb.stocks_for('optical_modules'))} stocks")
    print(f"  sector_for_stock('光模块'): {kb.sector_for_stock('光模块').sector_code if kb.sector_for_stock('光模块') else None}")
    print(f"  sector_for_stock('PCB'): {kb.sector_for_stock('PCB').sector_code if kb.sector_for_stock('PCB') else None}")
