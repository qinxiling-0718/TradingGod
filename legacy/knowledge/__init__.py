"""TradingGod Knowledge Base — AI Infrastructure Supply Chain.

Public API:
    from knowledge import KnowledgeBase

    kb = KnowledgeBase()
    kb.chain_summary()              # Full chain overview
    kb.sector_report("optical_modules")  # Deep dive on one sector
    kb.stocks_for("optical_modules")     # Stocks mapped to sector
"""

from knowledge.sectors import KnowledgeBase, SectorProfile

__all__ = ["KnowledgeBase", "SectorProfile"]
