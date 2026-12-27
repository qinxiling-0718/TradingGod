"""Print top N stocks ranked by hybrid PEG signal.

Usage:
  uv run python scripts/top_stocks.py        # top 20
  uv run python scripts/top_stocks.py 30     # top 30
"""

import sys
sys.path.insert(0, str(__import__('pathlib').Path(__file__).parent.parent))

from data.store.duckdb_store import DuckDBStore
from factors.peg_factor import compute_peg_factors

TOP_N = int(sys.argv[1]) if len(sys.argv) > 1 else 20

store = DuckDBStore("data/trading_god.duckdb")

# Compute PEG factors for all stocks
peg_df = compute_peg_factors(use_revisions=False)

# Filter: >= 3 analysts
peg_df = peg_df[peg_df["n_analysts"] >= 3].copy()

# Sort by hybrid_signal descending
peg_df = peg_df.sort_values("hybrid_signal", ascending=False)

# Print top N
print()
header = (
    f"{'#':>3s}  {'ts_code':<14s} {'Name':<12s} {'Signal':>7s} {'RealPEG':>7s} "
    f"{'Act.G':>7s} {'Con.G':>7s} {'Rev.G':>7s} {'Margin':>7s} "
    f"{'Q':>5s} {'Ana':>4s} {'Disp':>6s} {'Surp':>6s}"
)
print(header)
print("-" * 120)

for i, (_, r) in enumerate(peg_df.head(TOP_N).iterrows()):
    code = str(r["ts_code"]).split(".")[0]
    name = str(r["name"])[:12]
    print(
        f"{i+1:>3d}. {r['ts_code']:<14s} {name:<12s} "
        f"{r['hybrid_signal']:>+7.3f} "
        f"{r['peg']:>7.2f} "
        f"{r['actual_growth']:>6.1%} "
        f"{r['consensus_growth']:>6.1%} "
        f"{r['revenue_growth']:>6.1%} "
        f"{r['net_margin']:>6.1%} "
        f"{r['profit_quality']:>5.2f} "
        f"{r['n_analysts']:>4d} "
        f"{r['dispersion']:>5.1%} "
        f"{r['surprise_ratio']:>5.1f}"
    )

print()
print(f"Showing top {TOP_N} of {len(peg_df)} stocks (>= 3 analysts)")
