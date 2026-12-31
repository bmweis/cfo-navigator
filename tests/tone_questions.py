"""The twelve test-set questions (turns 279 to 290 of test run 4, the run the tone pass is checked against; docs/BUDDY_TEST_SET.md), plus
one extra motion question, each on a small
database that reproduces the stored rows that answer it. Rows carrying a real figure id were read from production in earlier
rounds (see real_stored_rows.py and code_lead_rows.py); the others are invented figures in the same shape. The model is
stubbed with a plain cited draft, which the code-written lead replaces."""
import os
import re
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import real_stored_rows as rr  # noqa: E402

BM = rr.BK26
KB = ("kbcm-2026", "KeyBanc", "KeyBanc AI x Software Benchmark", "2026")
CM = ("chartmogul-2025", "ChartMogul", "ChartMogul Retention and AI churn 2025", "2025")
HA = rr.HA
SC = ("saas-capital-growth-benchmarks-2026", "SaaS Capital", "SaaS Capital Growth Benchmarks 2026", "2026")


def _grr():
    return [rr.R(k, HA, "Q2 2026", "ARR", b, "", "gross revenue retention", "percent of beginning ARR", "median", v, "%")
            for k, b, v in ((46535, "Less than $1M", 100), (46538, "$1-5M", 89), (46541, "$5-20M", 90), (46544, "$20-50M", 93),
                            (46547, "Greater than $50M", 90))]


def _motion():
    out = []
    for k, seg, st, v in ((46666, "Sales-led", "p25", 1.20), (46667, "Sales-led", "median", 1.46), (46668, "Sales-led", "p75", 1.78),
                          (46669, "Hybrid (product-led and sales-led)", "p25", 0.67),
                          (46670, "Hybrid (product-led and sales-led)", "median", 0.86),
                          (46671, "Hybrid (product-led and sales-led)", "p75", 1.60)):
        out.append(rr.R(k, BM, "CY-25", "none", "", seg, "Blended CAC ratio", "$ S&M per $1 new plus expansion ARR", st, v, "x"))
    return out


def _bm(key, stat, v):
    return rr.R(key, BM, "CY-25", "none", "", "total population", "Burn multiple", "$ net burn per $1 net new ARR", stat, v, "x")


REGISTRY = ("canonical_metric\tcard_url\tcontains\n"
            "ARR Growth\thttps://c.test/ag\tContains: arr growth, growth rate, year-over-year growth rate\n"
            "Revenue Growth\thttps://c.test/rg\tContains: revenue growth, revenue growth rate\n"
            "LTV/CAC ratio\thttps://c.test/l\tContains: ltv/cac ratio, ltv to cac, ltv/cac\n"
            "CAC Ratio\thttps://c.test/c\tContains: cac ratio, blended cac ratio\n"
            "CAC Payback\thttps://c.test/p\tContains: cac payback, cac payback period\n"
            "Gross Dollar Retention (GRR / GDR)\thttps://c.test/g\tContains: gross dollar retention, grr, gross revenue retention\n")
ARR = "percent change in ARR, Q2 2026 vs Q2 2025"
Q = [
    ("What's a typical CAC payback for a $20M-$50M company?", rr.T279, ""),
    ("What's a typical gross margin for a $20M-$50M company?",
     [rr.R(5256, rr.BK25, "CY-24", "ARR", "$20M-$50M", "", "Total gross margin", "percent of GAAP revenue", "median", 79, "%", "196"),
      rr.R(34615, rr.MM, "LTM through May 2026", "ARR", "$25M-$50M", "private", "Gross Margin", "percent of revenue", "median", 77, "%")], ""),
    ("What's typical NRR for AI-native vs other SaaS?",
     [rr.R(48001, KB, "2025A", "none", "", "AI-native", "Net revenue retention", "percent of starting ARR", "median", 107, "%"),
      rr.R(48002, KB, "2025A", "none", "", "AI-enabled", "Net revenue retention", "percent of starting ARR", "median", 102, "%"),
      rr.R(48003, CM, "2025", "ARR", "$1M-$5M", "AI-native", "Net revenue retention", "percent of starting ARR", "median", 53.7, "%"),
      rr.R(48004, CM, "2025", "ARR", "$1M-$5M", "Non-AI companies", "Net revenue retention", "percent of starting ARR", "median", 84, "%")],
     "ai_role\tAI-native\tcore\tsafe\nai_role\tAI-enabled\tsupporting\tsafe\nai_role\tNon-AI companies\tnone\tsafe\n"),
    ("What's typical ARR growth for a $10M-$20M company?",
     [rr.R(46451, HA, "Q2 2026", "ARR", "$5-20M", "", "year-over-year growth rate", ARR, "median", 40, "%")], ""),
    ("What's a good pipeline coverage ratio?", rr.T283, ""),
    ("How does ARR growth compare for bootstrapped vs VC-backed vs PE-backed companies?",
     [rr.R(48269, KB, "2025A", "none", "", "Bootstrapped", "ARR growth", "percent of prior-year ARR", "median", 24, "%"),
      rr.R(48266, KB, "2025A", "none", "", "VC", "ARR growth", "percent of prior-year ARR", "median", 25, "%"),
      rr.R(48268, KB, "2025A", "none", "", "PE / Control", "ARR growth", "percent of prior-year ARR", "median", 7, "%")],
     "ownership_detail\tVC\tvc\tsafe\nownership_detail\tPE / Control\tpe\tsafe\nownership\tBootstrapped\tbootstrapped\tsafe\n"),
    # Q7 of the test set (turn 285): SaaS Capital 2026's bootstrapped rows, figures 48603 and 48604 (read 2026-12-31)
    ("What's typical revenue growth for bootstrapped SaaS companies?",
     [rr.R(48603, SC, "2025", "none", "", "Bootstrapped", "revenue growth", "year-over-year revenue growth", "median", 20, "%"),
      rr.R(48604, SC, "2024", "none", "", "Bootstrapped", "revenue growth", "year-over-year revenue growth", "median", 23, "%")],
     "ownership\tBootstrapped\tbootstrapped\tsafe\n"),
    ("What's a typical burn multiple for a growth-stage company?",
     [_bm(47346, "p25", 0.4), _bm(47347, "median", 1.0), _bm(47348, "p75", 2.0)], ""),
    ("What's typical gross dollar retention for usage-based pricing companies?", _grr(), ""),
    ("What's typical S&M spend as a percent of revenue for a $50M-$100M company?", rr.T288, ""),
    ("What's a good LTV to CAC ratio?", _motion(), ""),
    ("What's the CAC payback for product-led companies at $20M-$50M ARR?", rr.T279, ""),
    # not in the test set: kept from the first fixture list, which had it in Q7's place, so the motion rows stay covered
    ("What's a good CAC ratio?", _motion(), "motion\tSales-led\tslg\tsafe\nmotion\tHybrid (product-led and sales-led)\thybrid\tsafe\n"),
]
DRAFT = "The reports on file give a figure.[1]"


def library(tmp_path, i):
    from linklib import standard_slices as ss
    question, rows, slices = Q[i]
    lib = rr.load(tmp_path, rows)
    from linklib import figures as fg
    reg, err = fg.parse_registry_tsv(REGISTRY)
    assert not err, err
    lib.seed_metric_registry(reg)
    if slices:
        parsed, serr = ss.parse_slice_tsv("dimension\traw_name\tstd_value\tstatus\n" + slices)
        assert not serr, serr
        lib.apply_slice_map(ss.plan_slice_map(lib, parsed)["writes"])
    return lib


def answer(monkeypatch, tmp_path, i):
    from linklib import agent
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def create(**kw):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=DRAFT, citations=None)], usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    d = tmp_path / f"q{i}"
    d.mkdir(exist_ok=True)
    lib = library(d, i)
    ans = agent.answer_question(lib, Q[i][0], effort="standard", use_library=True, use_feed=False, use_web=False,
                                figure_tokens=True, code_lead=True)
    assert not ans.failed, ans.error
    return ans


def lead(ans) -> str:
    return ans.text.split("\n\n")[0]


_MARK = re.compile(r"\[(\d{1,3})\]")
_STATS = re.compile(r"median|mean|top quartile|bottom quartile|upper quartile|lower quartile|top decile|bottom decile|"
                    r"\d+th percentile|planning heuristic|statistic not printed", re.I)
_BANDS = re.compile(r"(?:(?:less|greater) than |<|>|above |under )?\$\d[\d.]*[MKB]?(?:\s?(?:-|to)\s?\$?\d[\d.]*[MKB])?\+?", re.I)
_FIGS = re.compile(r"(?<![\w.$-])\d+(?:\.\d+)?(?:%|x\b|\s+months?\b)", re.I)
_LABELS = ("bootstrapped", "vc", "pe / control", "sales-led", "hybrid (product-led and sales-led)", "ai-native", "ai-enabled",
           "non-ai", "smb", "mid-market", "enterprise", "medium/low ai adopters (ai not fully embedded in gtm)",
           "high ai adopters (ai fully embedded in gtm)", "all companies")


def facts(ans) -> dict:
    """Everything the tone pass must not move, read from the code-written lead (and the Sources list)."""
    t = lead(ans)
    plain = _MARK.sub("", t)
    return {"figures": sorted(set(x.replace("  ", " ") for x in _FIGS.findall(plain))),
            "bands": sorted(set(b.strip().rstrip(".") for b in _BANDS.findall(plain))),
            "stats": sorted(set(s.lower() for s in _STATS.findall(plain))),
            "labels": sorted(x for x in _LABELS if re.search(r"(?<![\w-])" + re.escape(x) + r"(?![\w-])", plain, re.I)),
            "markers": sorted(set(int(m) for m in _MARK.findall(t))),
            "sources": [[c.get("n"), c.get("title"), c.get("pages")] for c in ans.citations]}
