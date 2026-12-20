"""Stored benchmark_figures rows read from production through the CFO Navigator MCP on 2026-12-19 and 2026-12-20 (get_rows and
find_figures, one row at a time), kept in the stored shape and loaded into a temp database under their real figure ids.
Fields not read back (a stored metric string where only a canonical name was shown) are marked "as shown by find_figures"."""
import figures_fixtures as fx

HA = ("high-alpha-2026", "High Alpha", "2026 Startup Benchmarks Report", "2026")
EM25 = ("emergence-beyond-benchmarks-2025", "Emergence Capital", "Emergence Beyond Benchmarks 2025", "2025")
EM26 = ("emergence-beyond-benchmarks-2026", "Emergence Capital", "Emergence Beyond Benchmarks 2026", "2026")
MM = ("mm-benchmarking-1q26", "Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", "2026")
BK25 = ("benchmarkit-saas-performance-2025", "Benchmarkit", "2025 B2B SaaS Performance Metrics Benchmarks", "2025")
BK26 = ("benchmarkit-saas-performance-2026", "Benchmarkit", "2026 B2B SaaS and AI-Native Performance Benchmarks", "2026")
IC = ("iconiq-state-of-gtm-2026", "ICONIQ", "ICONIQ State of GTM 2026", "2026")
MMP = ("mm-annual-planning-bible-2027", "Mostly Metrics", "Mostly Metrics Annual Planning Bible 2027", "2027")


def R(key, rep, period, basis, band, seg, metric, den, stat, val, unit, n=""):
    return {"id": key, "rep": rep, "data_period": period, "basis": basis, "band": band, "segment": seg, "metric": metric,
            "denominator": den, "statistic": stat, "value": str(val), "unit": unit, "n": n}


# 279 (CAC payback at $20-50M)
T279 = [R(46529, HA, "Q2 2026", "ARR", "$20-50M", "", "CAC payback", "months of subscription gross margin", "median", 11, "months"),
        R(46530, HA, "Q2 2026", "ARR", "$20-50M", "", "CAC payback", "months of subscription gross margin", "p25", 8, "months"),
        R(46531, HA, "Q2 2026", "ARR", "$20-50M", "", "CAC payback", "months of subscription gross margin", "p75", 21, "months"),
        R(47878, EM25, "CY-24", "ARR", "$20M-$50M", "", "CAC payback period", "months", "top quartile", 12, "months"),
        R(34699, MM, "LTM through May 2026", "ARR", "$25M-$50M", "private", "CAC Payback", "[(LTM S&M + COGS) / new ARR] x 12", "median", 37, "months")]
# 283 (pipeline coverage)
T283 = [R(24515, IC, "2026 survey", "none", "", "Medium/low AI adopters (AI not fully embedded in GTM)", "Pipeline coverage ratio",
          "pipeline to quota or target (not defined)", "mean", 3.6, "x"),
        R(24516, IC, "2026 survey", "none", "", "High AI adopters (AI fully embedded in GTM)", "Pipeline coverage ratio",
          "pipeline to quota or target (not defined)", "mean", 3.9, "x"),
        R(33657, MMP, "rule of " + "thumb", "none", "", "SMB", "pipeline to target", "pipeline / target", "other", 2.0, "x"),
        R(33658, MMP, "rule of " + "thumb", "none", "", "Mid-Market", "pipeline to target", "pipeline / target", "other", 2.5, "x"),
        R(33659, MMP, "rule of " + "thumb", "none", "", "Enterprise", "pipeline to target", "pipeline / target", "other", 3.0, "x")]
# 288 (S&M at $50-100M): Benchmarkit 2025 is the exact band, Emergence 2026 a wider $20M-$100M band
T288 = [R(4781, BK25, "CY-24", "ARR", "$50M-$100M", "", "S&M expense", "percent of GAAP revenue", "p25", 33, "%", "157"),
        R(4782, BK25, "CY-24", "ARR", "$50M-$100M", "", "S&M expense", "percent of GAAP revenue", "median", 37, "%", "157"),
        R(4783, BK25, "CY-24", "ARR", "$50M-$100M", "", "S&M expense", "percent of GAAP revenue", "p75", 50, "%", "157"),
        R(47814, EM26, "Q4 2025", "revenue", "$20M-$100M", "", "S&M expense", "percent of revenue", "p25", 23, "%"),
        R(47815, EM26, "Q4 2025", "revenue", "$20M-$100M", "", "S&M expense", "percent of revenue", "median", 41, "%"),
        R(47816, EM26, "Q4 2025", "revenue", "$20M-$100M", "", "S&M expense", "percent of revenue", "p75", 60, "%")]


def load(tmp_path, rows):
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    fx.seed_registry(lib)                 # the metric registry production has; pipeline coverage and its drivers are seeded the same way
    lib.seed_pipeline_metrics()
    by: dict = {}
    for r in rows:
        by.setdefault(r["rep"][0], []).append(r)
    for slug, rs in by.items():
        rep = rs[0]["rep"]
        fr = [fx.frow(source=rep[1], report=rep[2], year=rep[3], data_period=r["data_period"], basis=r["basis"], band=r["band"],
                      segment=r["segment"], metric=r["metric"], denominator=r["denominator"], value=r["value"], unit=r["unit"],
                      statistic=r["statistic"], n=r["n"]) for r in rs]
        fx.load_report(lib, slug, fr)
        for i, r in enumerate(rs, start=1):
            lib.conn.execute("UPDATE benchmark_figures SET id=? WHERE report_slug=? AND row_no=?", (r["id"], slug, i))
    lib.conn.commit()
    return lib
