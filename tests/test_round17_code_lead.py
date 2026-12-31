"""Round 17: the last code-lead defects from test run 6 (turns 303 to 314). Rows carry the real figure ids read from production through
get_rows and find_figures on 2026-12-20; the model is stubbed to the stored draft where a test runs `answer_question` end to end."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import real_stored_rows as rr  # noqa: E402
from code_lead_rows import row  # noqa: E402
from test_round15_end_to_end import _ask, _client, _lead  # noqa: E402

from linklib import code_lead as cl  # noqa: E402

BK25, MM, EM26 = rr.BK25, rr.MM, rr.EM26

# 304: gross margin at $20M-$50M (find_figures, band "$25M-$50M", 2026-12-20)
T304 = [rr.R(5256, BK25, "CY-24", "ARR", "$20M-$50M", "", "Total gross margin", "percent of GAAP revenue", "median", 79, "%", "196"),
        rr.R(5271, BK25, "CY-24", "ARR", "$20M-$50M", "", "Subscription gross margin", "percent of subscription GAAP revenue", "median", 86, "%", "76"),
        rr.R(34615, MM, "LTM through May 2026", "ARR", "$25M-$50M", "private", "Gross Margin", "percent of revenue", "median", 77, "%"),
        rr.R(47790, EM26, "Q4 2025", "revenue", "$20M-$100M", "", "Total gross margin", "percent of revenue, Q4 2025", "median", 68, "%")]
Q304 = "What's a typical gross margin for a $20M-$50M company?"
D304 = ("Benchmarkit's median gross margin at $20-50M was 79% in CY-24.[1] Emergence's median was 68% for $20-100M companies.[2]")


def test_304_second_sentence_takes_the_closest_band_not_a_wider_one(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, T304)
    _client(monkeypatch, D304)
    lead = _lead(_ask(lib, Q304))
    print("LEAD:", lead)
    assert "Mostly Metrics" in lead and "77%" in lead and "the nearest printed band" in lead
    assert "Emergence" not in lead and "68%" not in lead


def test_304_a_subscription_row_stays_out_of_the_main_chart_unless_asked(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, T304)
    _client(monkeypatch, D304)
    ans = _ask(lib, Q304)
    charts = [json.loads(b.split("\n:::", 1)[0]) for b in ans.text.split(":::chart\n")[1:]]
    assert charts, ans.text
    main = charts[0]
    labels = [r["label"] for r in main["rows"]]
    print("LABELS:", labels)
    assert len(labels) == len(set(labels)), "two rows with one label"
    assert not any(r.get("sec") for r in main["rows"]) or "Subscription" not in json.dumps(main["rows"])


def test_304_range_chart_keeps_the_total_form_and_names_the_subscription_form():
    from linklib import chart_render as cr
    def gm(key, slug, short, band, metric, den, std_den, v):
        return row(key, slug, short, "2025", "CY-24", band, "", metric, "Gross Margin", den, "median", v, "%", "median", "typical", std_den=std_den)
    rows = [gm(5256, "bk25", "Benchmarkit", "$20M-$50M", "Total gross margin", "percent of GAAP revenue", "pct_revenue", 79),
            gm(5271, "bk25", "Benchmarkit", "$20M-$50M", "Subscription gross margin", "percent of subscription GAAP revenue", "pct_subscription_revenue", 86),
            gm(34615, "mm", "Mostly Metrics", "$25M-$50M", "Gross Margin", "percent of revenue", "pct_revenue", 77)]
    for r in rows:
        r["match"] = "exact"
    spec = cr.range_spec(rows, band="$20M-$50M")
    labels = [x["label"] for x in spec["rows"]]
    assert len(labels) == 2 and len(set(labels)) == 2
    assert "subscription form" in spec["key"] and "Benchmarkit" in spec["key"]
    for r in rows:
        if cr.is_subscription_form(r):
            r["form_asked"] = True
    spec2 = cr.range_spec(rows, band="$20M-$50M")
    assert spec2 is not None and "subscription form" not in spec2["key"]      # both forms stay, as the two labelled sections


def test_a_subscription_question_keeps_the_subscription_rows(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, T304)
    _client(monkeypatch, D304)
    from linklib import agent
    ans = agent.answer_question(lib, "What's typical subscription gross margin for a $20M-$50M company?", effort="standard", use_library=True,
                                use_feed=False, use_web=False, figure_tokens=True, code_lead=True)
    charts = [json.loads(b.split("\n:::", 1)[0]) for b in ans.text.split(":::chart\n")[1:]]
    if charts:
        assert "subscription form" not in charts[0]["key"]


# 303: the same question's second sentence (High Alpha first, then Mostly Metrics' adjacent band with its definition)
def test_303_the_lead_has_a_second_sentence_from_the_adjacent_band(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, rr.T279)
    _client(monkeypatch, "High Alpha's median CAC payback at $20M\u2013$50M was 11 months in Q2 2026.[1]")
    lead = _lead(_ask(lib, "What's a typical CAC payback for a $20M-$50M company?"))
    print("LEAD:", lead)
    assert set(cl._MARKER_RX.findall(lead)) == {"1", "2"}
    assert "per Mostly Metrics.[2] It measures CAC payback as LTM S&M plus COGS, divided by new ARR, times 12.[2]" in lead and "37 months" in lead


def _near(rows, band):
    elig = {r["figure_key"] for r in rows if r["band"] == band}
    return cl.near_pool(rows, elig, band)


def test_band_ranking_closest_first_whatever_the_tier():
    a = row(1, "kb", "KeyBanc", "2026", "2025A", "$25-50M", "", "Gross Margin", "Gross Margin", "percent of revenue", "median", 79, "%", "median", "typical")
    b = row(2, "em", "Emergence", "2026", "Q4 2025", "$20M-$100M", "", "Gross Margin", "Gross Margin", "percent of revenue", "median", 68, "%", "median", "typical")
    ex = row(3, "bk", "Benchmarkit", "2025", "CY-24", "$20M-$50M", "", "Gross Margin", "Gross Margin", "percent of revenue", "median", 79, "%", "median", "typical")
    a["match"] = "adjacent_band"
    rows = [a, b, ex]
    s, ids, rules = cl.pool_sentences([ex, b], "$20M-$50M", lambda r: 1, extra=cl.near_pool(rows, {3, 2}, "$20M-$50M"))
    assert len(s) == 2 and "KeyBanc" in s[1] and 1 in ids and 2 not in ids


# 305: each comparison sentence carries the marker of its own report
SPEC305 = {"kind": "pair", "unit": "%", "slugs": ["kbcm-2026", "chartmogul-retention-ai-churn-2025"],
           "rows": [{"label": "KeyBanc AI x Software Benchmark \u00b7 2025A", "band": "", "a": {"name": "AI-native", "v": 107.0},
                     "b": {"name": "AI-enabled", "v": 102.0}},
                    {"label": "ChartMogul \u00b7 2025 \u00b7 $1-5M", "band": "$1M-$5M", "a": {"name": "AI-native", "v": 53.7},
                     "b": {"name": "Non-AI", "v": 84.0}}], "groups": []}


def test_305_every_comparison_sentence_carries_its_own_reports_marker():
    marks = {"kbcm-2026": 10, "chartmogul-retention-ai-churn-2025": 7}
    rec = cl.compose([], set(), asked_band="", question="What's typical NRR for AI-native vs other SaaS?", metric_name="net dollar retention (NRR)",
                     cite=lambda r: None, group_spec=SPEC305, cite_slug=lambda sl: marks.get(sl))
    s = rec["sentences"]
    print(s)
    assert "per KeyBanc AI x Software Benchmark." in s[0] and s[0].endswith(".[10]")
    assert "per ChartMogul." in s[1] and s[1].endswith(".[7]")


def test_every_composed_sentence_marker_belongs_to_the_report_it_names(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, rr.T279 + T304)
    _client(monkeypatch, "x.[1]")
    for q in ("What's a typical CAC payback for a $20M-$50M company?", Q304):
        ans = _ask(lib, q)
        names = {c["n"]: (c.get("title") or "") for c in ans.citations}
        owner = ""
        for sent in [x for x in cl.split_sentences(_lead(ans))]:
            ns = [int(m) for m in cl._MARKER_RX.findall(sent)]
            assert ns, sent
            if ", per " in sent:                    # a figure sentence names its report; the sentences after it keep that report
                owner = sent.split(", per ")[1].split(".[")[0].split(" ")[0].split("'")[0].rstrip(",")
            assert all(owner.lower() in names[n].lower() for n in ns), (sent, [names[n] for n in ns])


# 312: the main chart draws the asked basis only
def _r312(basis_group, other):
    return {"basis_group": basis_group, "other_basis": other}


def test_312_a_row_on_the_other_basis_stays_out_of_the_main_chart():
    from linklib import chart_render as cr
    base = dict(metric="S&M expense", canonical_metric="S&M Expense", unit="%", statistic="median", value_num=0.0)
    def mk(key, slug, short, band, lo, mid, hi, grp, other):
        rs = []
        for st, v in (("p25", lo), ("median", mid), ("p75", hi)):
            r = row(key + len(rs), slug, short, "2026", "Q2 2026", band, "", "S&M expense", "S&M Expense", "percent of revenue" if grp == "revenue" else "percent of ending ARR",
                    st, v, "%", st, {"p25": "weak", "median": "typical", "p75": "strong"}[st])
            r.update(basis_group=grp, other_basis=other)
            rs.append(r)
        return rs
    rows = mk(4781, "benchmarkit-saas-performance-2025", "Benchmarkit", "$50M-$100M", 33, 37, 50, "revenue", False) \
        + mk(47814, "emergence-beyond-benchmarks-2026", "Emergence", "$20M-$100M", 23, 41, 60, "revenue", False) \
        + mk(46600, "high-alpha-2026", "High Alpha", "Greater than $50M", 27, 32, 36, "arr", True)
    spec = cr.range_spec(rows, band="$50M-$100M")
    labels = [r["label"] for r in spec["rows"]]
    print(labels, spec["key"])
    assert not any("High Alpha" in l for l in labels)
    assert "Not charted: High Alpha, which prints this as a percent of ARR (in See the numbers)." in spec["key"]


# 313: no rows for the asked metric
def test_313_metric_names_in_code_sentences_use_the_prose_map():
    rec = cl.compose([], set(), asked_band="", question="What's a good LTV to CAC ratio?", metric_name="ltv to cac", cite=lambda r: None)
    assert rec["sentences"] == ["No report on file prints LTV to CAC figures."]
    rec = cl.compose([], set(), asked_band="", question="What's a good CAC payback for a usage-based pricing company?", metric_name="cac payback", cite=lambda r: None)
    assert rec["sentences"][0] == "No report on file splits CAC payback by pricing model."


def test_every_composed_template_prints_prose_case(tmp_path):
    import re
    from linklib import figure_tokens as ft
    for raw, want in (("ltv to cac", "LTV to CAC"), ("cac ratio", "CAC ratio"), ("arr growth", "ARR growth"), ("net new arr", "net new ARR")):
        rec = cl.compose([], set(), asked_band="", question="x usage-based pricing", metric_name=raw, cite=lambda r: None)
        assert all(want in s for s in rec["sentences"]), (raw, rec["sentences"])
        assert not re.search(r"\b(ltv|cac|arr)\b", " ".join(rec["sentences"]))


A2371 = ("Anything under 1x destroys value; 3x is the minimum most investors expect; over 5x is good, and a ratio above 10x may mean you are "
         "underinvesting in growth. Teams with 36 months of selling history read it best.")
A2284 = "A 3x LTV/CAC business commands roughly a 3x higher valuation multiple than a 2x business."
A4912 = "A ratio above 5x at $50M of CAC spend may compress toward 3x at $100M as efficiency falls with scale."
S_THRESH = "Anything under 1x destroys value, 3x is the minimum, and over 5x is good.[1]"
S_VAL = "A16z's analysis found a 3x LTV/CAC business commands roughly a 3x higher valuation multiple than a 2x business.[3]"
S_SCALE = "A16z also warns that a static LTV/CAC is a blunt proxy: efficiency usually falls with scale, so a ratio above 5x at $50M of CAC spend may compress toward 3x at $100M.[4]"
S_SKY = "A sky-high double-digit ratio may signal underinvestment in GTM and forgone growth, and you need 36+ months of selling history for a reliable read.[2]"


def _ctx(sents, rank):
    txt = " ".join(sents)
    srcs = {1: A2371, 2: A2371, 3: A2284, 4: A4912}
    return cl.filter_context(txt, question="What's a good LTV to CAC ratio?", asked_band="", source_texts=srcs, report_markers=set(),
                             metric_name="LTV to CAC", max_keep=3 if rank else 2, rank_thresholds=rank)


def test_301_when_the_metric_has_no_rows_threshold_sentences_come_first_and_three_pass():
    kept, dropped = _ctx([S_VAL, S_SCALE, S_THRESH, S_SKY], True)
    print(kept)
    assert kept[0] == S_THRESH and len(kept) == 3
    kept2, _ = _ctx([S_VAL, S_SCALE, S_THRESH, S_SKY], False)
    assert S_THRESH not in kept2


def test_313_the_stored_draft_keeps_the_threshold_sentences():
    kept, dropped = _ctx([S_VAL, S_SCALE], True)
    assert kept == [cl.keep_name_case(S_SCALE), cl.keep_name_case(S_VAL)]        # the one that states a threshold (above 5x) leads; every other filter still runs


def test_no_rows_flag_raises_the_cap_in_apply():
    rec = {"sentences": ["No report on file prints LTV to CAC figures."], "after_chart": [], "ids": [], "rules": ["no rows"]}
    txt = "x.\n\n" + S_THRESH + " " + S_VAL + " " + S_SCALE + " " + S_SKY
    out, info = cl.apply(txt, rec, question="What's a good LTV to CAC ratio?", asked_band="", source_texts={1: A2371, 2: A2371, 3: A2284, 4: A4912},
                         report_markers=set(), metric_name="LTV to CAC")
    assert len(info["context_kept"]) == 3 and info["context_kept"][0] == S_THRESH


# 313/314: the related block shows Weak, Typical and Good from one cell
def test_314_the_related_block_picks_the_cell_with_a_median_and_its_quartiles():
    from linklib.benchmark_prestep import pick_companion_rows
    def mk(key, st, level, band, v):
        return row(key, "bk26", "Benchmarkit", "2026", "CY-25", band, "", "CAC ratio", "CAC Ratio", "ratio", st, v, "x", st, level)
    p75a = mk(46722, "p75", "weak", "<$5M", 3.0)
    p75b = mk(46725, "p75", "weak", "$5-20M", 2.22)
    med = mk(46667, "median", "typical", "$20-50M", 1.46)
    p75 = mk(46668, "p75", "weak", "$20-50M", 1.78)
    p25 = mk(46666, "p25", "strong", "$20-50M", 1.0)
    got = pick_companion_rows([p75a, p75b, p75, med, p25], 6)
    keys = [r["figure_key"] for r in got]
    print(keys)
    assert keys[:3] == [46667, 46668, 46666]
    levels = {(r.get("std") or {}).get("level") for r in got[:3]}
    assert levels == {"typical", "weak", "strong"}


# 303, 311, 312, 314: one Sources entry per report
def test_the_sources_list_has_one_entry_for_a_report_that_was_sent():
    from linklib.benchmark_prestep import table_cite
    sent = [{"title": "Mostly Metrics Benchmarking Club, May 2026", "url": "https://x.test/mm", "type": "library", "figures": True,
             "identity": ["mm-benchmarking-1q26", "mostly metrics", "mostly metrics benchmarking club, may 2026", "2026"]}]
    cits = [{"n": 2, "title": sent[0]["title"], "url": sent[0]["url"], "type": "library", "figures": True}]
    cite = table_cite(cits, sent, extra=lambda r: {"title": "Mostly Metrics, Mostly Metrics Benchmarking Club, May 2026",
                                                    "url": "https://x.test/mm", "type": "library"})
    row_ = {"report_slug": "mm-benchmarking-1q26", "source": "Mostly Metrics", "report": "Mostly Metrics Benchmarking Club, May 2026", "report_year": ""}
    assert cite(row_) == 2 and len(cits) == 1
