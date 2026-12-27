"""Fetch research reports + financial disclosures for any A-share stock.

Usage:
  uv run python scripts/fetch_reports.py 603986               # 研报列表
  uv run python scripts/fetch_reports.py 603986 --keyword 存储  # 搜关键词
  uv run python scripts/fetch_reports.py 603986 --latest 5     # 最新5篇
"""

import sys, time

code = sys.argv[1] if len(sys.argv) > 1 else "603986"
keyword = None
latest_n = 10

for i, arg in enumerate(sys.argv):
    if arg == "--keyword" and i + 1 < len(sys.argv):
        keyword = sys.argv[i + 1]
    if arg == "--latest" and i + 1 < len(sys.argv):
        latest_n = int(sys.argv[i + 1])

import akshare as ak

print(f"Fetching reports for {code}...")
time.sleep(2)

try:
    df = ak.stock_research_report_em(symbol=code)
except Exception as e:
    print(f"ERROR: {e}")
    sys.exit(1)

if df is None or df.empty:
    print("No reports found.")
    sys.exit(0)

# Filter by keyword
if keyword:
    mask = df.apply(lambda r: r.astype(str).str.contains(keyword, case=False).any(), axis=1)
    df = df[mask]
    print(f"Filtered by '{keyword}': {len(df)} reports")

cols = df.columns
print(f"Total: {len(df)} reports")
print()

# Show latest N
for i in range(min(latest_n, len(df))):
    r = df.iloc[i]
    print(f"[{r.iloc[0]}] {r.iloc[4]} | 评级: {r.iloc[3]}")
    print(f"  标题: {r.iloc[5]}")
    # EPS forecasts
    try:
        eps26 = float(r.iloc[7]) if r.iloc[7] and r.iloc[7] != 'nan' else None
        pe26 = float(r.iloc[8]) if r.iloc[8] and r.iloc[8] != 'nan' else None
        eps27 = float(r.iloc[9]) if r.iloc[9] and r.iloc[9] != 'nan' else None
        pe27 = float(r.iloc[10]) if r.iloc[10] and r.iloc[10] != 'nan' else None
        if eps26:
            print(f"  预测: 2026E EPS={eps26:.2f} PE={pe26:.1f} | 2027E EPS={eps27:.2f} PE={pe27:.1f}")
    except:
        pass
    print(f"  研究员: {r.iloc[13]} | 行业: {r.iloc[12]}")
    pdf = r.iloc[15]
    if pdf and 'http' in str(pdf):
        print(f"  PDF: {pdf}")
    print()

# Summary: institution distribution
print("=" * 60)
print("机构分布 (Top 10):")
for inst, cnt in df.iloc[:, 4].value_counts().head(10).items():
    print(f"  {inst}: {cnt}篇")

# Rating distribution
print()
print("评级分布:")
for rating, cnt in df.iloc[:, 3].value_counts().items():
    print(f"  {rating}: {cnt}篇")
