"""Round 8 (2026-12-15): fixtures built from the REAL production rows quoted in the round 8 brief (ask_questions 221 to 224):
their report slugs, periods, printed segments and denominators, values and n. The slice-map text mirrors how production stamps
them: ownership tags per printed segment, the `denominator` dimension for the printed denominators of the 2025 and 2026 reports,
and (as of today) NOTHING for KeyBanc 2023 and 2024, whose denominators are blank until batch 29. Third-party report text is not
committed: only the figures the brief quotes."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import figures_fixtures as fx  # noqa: E402
from linklib import benchmark_prestep as bp, figures as fg, standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402

D_KB26 = "(ending ARR - beginning ARR) / beginning ARR"
D_BK25 = "percent year over year"
D_KB24 = "% of prior-year ARR"
SL_BASE = ("dimension\traw_name\tstd_value\tstatus\n"
           "ownership_detail\tVC\tvc\tsafe\nownership_detail\tPE / Control\tpe\tsafe\nownership\tBootstrapped\tbootstrapped\tsafe\n"
           "ownership\tMinority / Growth\tequity_backed\tsafe\n"
           "ownership_detail\tVenture Capital\tvc\tsafe\nownership_detail\tPrivate Equity\tpe\tsafe\n"
           "ownership_detail\tVC-backed\tvc\tsafe\nownership\tIndependent\tbootstrapped\tsafe\nownership_detail\tPE-backed\tpe\tsafe\n"
           f"denominator\t{D_KB26}\tpct_prior_arr\tsafe\ndenominator\t{D_BK25}\tpct_prior_arr\tsafe\n")
SL_BATCH29 = f"denominator\t{D_KB24}\tpct_prior_arr\tsafe\n"
S = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}
REG = ("canonical_metric\tcard_url\tcontains\nARR Growth\thttps://c.test/g\tContains: arr growth, year-over-year arr growth\n"
       "Revenue Growth\thttps://c.test/r\tContains: revenue growth, ltm revenue growth\n"
       "CAC Payback\thttps://c.test/c\tContains: cac payback\nNet Dollar Retention\thttps://c.test/n\tContains: ndr, nrr, net dollar retention\n")


def g(src, rep, yr, per, seg, v, n, den, metric="ARR growth", band="", basis="none", unit="percent", stat="median"):
    return fx.frow(source=src, report=rep, year=yr, data_period=per, basis=basis, band=band, segment=seg, metric=metric,
                   denominator=den, value=v, unit=unit, statistic=stat, n=n)


def real_rows(with_batch29=False):
    """R1 to R12 of the brief's appendix (figure ids are assigned by the loader; the values, n, segments and denominators are real)."""
    kb26 = [g("KeyBanc", "KeyBanc AI x Software Benchmark 2026", "2026", "2025A", s, v, n, D_KB26)
            for s, v, n in (("VC", "25", "20-28"), ("Bootstrapped", "24", "7-9"), ("PE / Control", "7", "8"), ("Minority / Growth", "13", "7-8"))]
    bk25 = [g("Benchmarkit", "Benchmarkit SaaS Performance Metrics 2025", "2025", "CY-24", s, v, "149", D_BK25)
            for s, v in (("Venture Capital", "30"), ("Bootstrapped", "34"), ("Private Equity", "13"))]
    kb24 = [g("KeyBanc", "KeyBanc Private SaaS Company Survey 2024", "2024", "2023", s, v, "53", D_KB24)
            for s, v in (("VC-backed", "25"), ("Independent", "19"), ("PE-backed", "21"))]
    kb23 = [g("KeyBanc", "KeyBanc Private SaaS Company Survey 2023", "2023", "2022", s, v, "104", D_KB24)
            for s, v in (("VC-backed", "35"), ("Independent", "40"), ("PE-backed", "26"))]
    return {"kbcm-2026": kb26, "benchmarkit-saas-performance-2025": bk25, "kbcm-2024": kb24, "kbcm-2023": kb23}


def lib_with(tmp_path, reports: dict, batch29=False):
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv(REG)
    lib.seed_metric_registry(reg)
    lib.seed_companion_metrics()
    r, _e = ss.parse_slice_tsv(SL_BASE + (SL_BATCH29 if batch29 else ""))
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    for slug, rows in reports.items():
        fx.load_report(lib, slug, rows)
    return lib


def _nosplit():
    raise RuntimeError("no splitter in tests")


def plan(lib, q):
    return bp.plan_turn(lib, q, tier="standard", settings=S, model="claude-sonnet-4-6", remaining_usd=None, client_factory=_nosplit)


Q221 = "What's typical ARR growth for bootstrapped vs VC-backed vs PE-backed SaaS companies?"


Q222 = "What's typical revenue growth for bootstrapped SaaS companies?"
D_SC = "percent change in revenue"


def rows_222():
    """222's shape: SaaS Capital 2026 prints Bootstrapped all-size revenue growth (figure 48603, 20%); Mostly Metrics prints
    private revenue growth at $25M-$50M (45 in July 2025, 24 in May 2026); OpenView 2023 prints $20-50M at 24%."""
    sc = [g("SaaS Capital", "SaaS Capital 2026 Benchmarks", "2026", "2025", "Bootstrapped", "20", "~1000", D_SC, metric="Revenue growth", basis="ARR")]
    mm_jul = [g("Mostly Metrics", "Mostly Metrics Benchmarking Club, July 2025", "2025", "LTM 2025-07", "private", "45", "30", "percent of prior-year revenue",
                metric="LTM revenue growth", band="$25M-$50M", basis="ARR")]
    mm_may = [g("Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", "2026", "LTM 2026-05", "private", "24", "30", "percent of prior-year revenue",
                metric="LTM revenue growth", band="$25M-$50M", basis="ARR")]
    # The data period is Q2 2025, inside the 24-month grace of Mostly Metrics' May 2026 move: since the polish PR (item 7) another
    # report corroborates a move only inside the same recency window as every other figure ("2022" would now be left out).
    ov = [g("OpenView", "OpenView SaaS Benchmarks 2023", "2023", "Q2 2025", "All", "24", "300", "percent of prior-year revenue",
            metric="Revenue growth", band="$20-50M", basis="ARR")]
    return {"sc-2026": sc, "mm-2025-07": mm_jul, "mm-2026-05": mm_may, "ov-2023": ov}


def rows_223():
    """223's NDR move: Mostly Metrics $50M+ 122 -> 102 (Q1 2025 to Q1 2026); High Alpha prints Greater than $50M at 102."""
    mk = lambda src, rep, yr, per, v, band, den="percent of starting ARR": g(src, rep, yr, per, "All", v, "40", den, metric="NDR", band=band, basis="ARR")
    return {"mm-2025": [mk("Mostly Metrics", "Mostly Metrics Benchmarking Club, Feb 2025", "2025", "Q1 2025", "122", "$50M+")],
            "mm-2026": [mk("Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", "2026", "Q1 2026", "102", "$50M+")],
            "ha-2026": [mk("High Alpha", "High Alpha SaaS Benchmarks 2026", "2026", "Q2 2026", "102", "Greater than $50M")]}


Q223 = "What's typical NDR for SaaS companies above $50M ARR?"


def rows_224():
    """224's CAC payback: High Alpha $20M-$50M median 20 (Q2 2025) then 11 (Q2 2026), with its own top quartile 8 and bottom 21."""
    mk = lambda rep, yr, per, v, stat: g("High Alpha", rep, yr, per, "All", v, "90", "months of gross margin", metric="CAC payback",
                                         band="$20M-$50M", basis="ARR", unit="months", stat=stat)
    return {"ha-2025": [mk("High Alpha SaaS Benchmarks 2025", "2025", "Q2 2025", "20", "median")],
            "ha-2026": [mk("High Alpha SaaS Benchmarks 2026", "2026", "Q2 2026", "11", "median"),
                        mk("High Alpha SaaS Benchmarks 2026", "2026", "Q2 2026", "8", "p25"),
                        mk("High Alpha SaaS Benchmarks 2026", "2026", "Q2 2026", "21", "p75")]}


Q224 = "What's a good CAC payback for a $20M-$50M company?"
