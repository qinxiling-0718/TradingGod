"""Reusable broker research report fetcher (decoupled from methodology).

Cleanly lifted from legacy/scripts/fetch_reports.py into the tg/ingest data
infrastructure layer. Used for ad-hoc qualitative checks, earnings/business
verification, and universe curation—never as an automated buy/sell trigger.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd


def bare_symbol(code: str) -> str:
    text = str(code).strip().upper()
    if "." in text:
        text = text.split(".", 1)[0]
    for prefix in ("SH", "SZ", "BJ"):
        if text.startswith(prefix) and len(text) > 6:
            text = text[len(prefix) :]
    return text


def _pick(row: pd.Series, candidates: tuple[str, ...], fallback_idx: Optional[int] = None):
    for col in candidates:
        if col in row.index:
            val = row[col]
            if pd.notna(val) and str(val).strip() not in ("", "nan", "None"):
                return val
    if fallback_idx is not None and 0 <= fallback_idx < len(row):
        val = row.iloc[fallback_idx]
        if pd.notna(val) and str(val).strip() not in ("", "nan", "None"):
            return val
    return None


def normalize_research_reports(
    df: pd.DataFrame,
    *,
    keyword: Optional[str] = None,
    limit: Optional[int] = None,
) -> pd.DataFrame:
    """Normalize AKShare EastMoney stock research report output into a stable schema."""
    if df is None or df.empty:
        return pd.DataFrame(
            columns=[
                "publish_date",
                "institution",
                "rating",
                "title",
                "industry",
                "pdf_url",
            ]
        )

    frame = df.copy()
    if keyword:
        mask = frame.apply(
            lambda r: r.astype(str).str.contains(keyword, case=False, na=False).any(),
            axis=1,
        )
        frame = frame[mask]

    rows: list[dict] = []
    for _, row in frame.iterrows():
        rows.append(
            {
                "publish_date": str(
                    _pick(row, ("日期", "发布日期"), fallback_idx=0) or ""
                ),
                "institution": str(
                    _pick(row, ("机构", "机构名称"), fallback_idx=4) or ""
                ),
                "rating": str(
                    _pick(row, ("东财评级", "评级"), fallback_idx=3) or ""
                ),
                "title": str(
                    _pick(row, ("报告名称", "标题"), fallback_idx=5) or ""
                ),
                "industry": str(
                    _pick(row, ("行业",), fallback_idx=12) or ""
                ),
                "pdf_url": str(
                    _pick(row, ("报告PDF链接", "pdf"), fallback_idx=15) or ""
                ),
            }
        )

    out = pd.DataFrame(rows)
    if limit is not None and limit > 0:
        out = out.head(limit)
    return out.reset_index(drop=True)


@dataclass
class ReportSummary:
    symbol: str
    total: int
    reports: pd.DataFrame
    top_institutions: dict[str, int]
    rating_counts: dict[str, int]


def fetch_stock_reports(
    code: str,
    *,
    keyword: Optional[str] = None,
    limit: int = 10,
) -> ReportSummary:
    """Fetch latest broker research reports for an A-share stock via AKShare."""
    import akshare as ak

    sym = bare_symbol(code)
    raw = ak.stock_research_report_em(symbol=sym)
    all_norm = normalize_research_reports(raw, keyword=keyword, limit=None)
    top_inst = (
        all_norm["institution"].value_counts().head(10).to_dict()
        if not all_norm.empty
        else {}
    )
    ratings = (
        all_norm["rating"].value_counts().to_dict()
        if not all_norm.empty
        else {}
    )
    return ReportSummary(
        symbol=sym,
        total=len(all_norm),
        reports=all_norm.head(limit) if limit > 0 else all_norm,
        top_institutions={str(k): int(v) for k, v in top_inst.items() if k},
        rating_counts={str(k): int(v) for k, v in ratings.items() if k},
    )


def format_report_summary(summary: ReportSummary) -> str:
    if summary.total == 0:
        return f"No research reports found for {summary.symbol}."
    lines = [
        f"Research Reports for {summary.symbol} (showing {len(summary.reports)}/{summary.total}):",
        "-" * 72,
    ]
    for _, r in summary.reports.iterrows():
        lines.append(f"[{r['publish_date']}] {r['institution']} | 评级: {r['rating']}")
        lines.append(f"  标题: {r['title']}")
        if r["pdf_url"] and "http" in r["pdf_url"]:
            lines.append(f"  PDF:  {r['pdf_url']}")
    if summary.top_institutions:
        lines.append("-" * 72)
        inst_str = ", ".join(
            f"{k}:{v}" for k, v in list(summary.top_institutions.items())[:8]
        )
        lines.append(f"机构分布: {inst_str}")
    if summary.rating_counts:
        rate_str = ", ".join(f"{k}:{v}" for k, v in summary.rating_counts.items())
        lines.append(f"评级分布: {rate_str}")
    return "\n".join(lines)
