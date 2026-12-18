"""FP&A Buddy round 12 (2026-12-18): fixes from test run 1 (turns 239 to 250). R1 to R16 are the brief's appendix sentences, verbatim.

R1, R3, R6 and R7 use REAL production rows (read through the read-only MCP on 2026-12-17/18: figures 46529, 47000, 47009, 47021, 47025,
48422, 48426, 48566, 48567, 34650). A value or band not in a stored row is marked INVENTED in a comment."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figure_source as fs  # noqa: E402
from linklib import answer_lint as al  # noqa: E402
from linklib import answer_strip as ast_  # noqa: E402


def mrow(v, metric, unit="percent", band="", period="", basis="", std=None, **extra):
    r = {"value": f"{v}%" if unit == "percent" else str(v), "value_num": float(v), "unit": unit, "band": band, "data_period": period,
         "metric": metric, "band_basis": basis, "std": dict({"metric": metric}, **(std or {}))}
    r.update(extra)
    return r


def src(n, source, title, year, rows):
    for r in rows:
        r.update({"source": source, "report": title, "report_year": str(year), "report_named": True})
    return {"n": n, "figure": True, "title": title, "rows": rows, "report_year": year}


def art(n, title="An article", nums=()):
    return {"n": n, "figure": False, "title": title, "text_nums": {(float(x), "*") for x in nums}}


def _ident(r):
    return getattr(fs, "row_ident", lambda x: "")(r)          # absent on the pre-change checkout: the tests then fail one by one


def run(text, specs, asked=None, comp=None):
    try:
        return fs.check_figure_sources(text, fs.make_sources(specs), asked_ids=asked, comp_ids=comp)
    except TypeError:                                          # the pre-change signature has no asked_ids
        return fs.check_figure_sources(text, fs.make_sources(specs))


CAC = "CAC Payback"
ASKED_CAC = {_ident(mrow(1, CAC))}


# --- R1, R2, R3 (G1a, G1b, G1e) ---------------------------------------------------------------------------------------------------------
# REAL: high-alpha-2026 figure 46529, ARR "$20-50M", median 11 months, Q2 2026 (not an ACV row)
HA26 = src(1, "High Alpha", "High Alpha SaaS Benchmarks 2026", 2026,
           [mrow(11, CAC, "months", "$20-50M", "Q2 2026", "ARR", figure_key=46529, denominator="months of subscription gross margin")])
# REAL values: Benchmarkit 2026 ACV rows, 11 at "<$5K ACV" and 22 at "$50K-$100K ACV" (figure keys not read: the MCP could not list them cheaply)
BK26 = src(4, "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2026", 2026,
           [mrow(11, CAC, "months", "<$5K ACV", "CY-25", "ACV"), mrow(22, CAC, "months", "$50K-$100K ACV", "CY-25", "ACV")])
BKMKT = src(6, "Benchmarkit", "Benchmarkit B2B Marketing Benchmarks 2025", 2025, [mrow(40, "Pipeline coverage", "x")])        # INVENTED row
HA25 = src(7, "High Alpha", "High Alpha SaaS Benchmarks 2025", 2025, [mrow(20, CAC, "months", "$20-50M", "Q2 2025")])
MM26 = src(2, "Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", 2026,
           [mrow(28, CAC, "months", "$5M-$25M", "May 2026"), mrow(37, CAC, "months", "$25M-$50M", "May 2026")])               # bands INVENTED from the sentence
MM25 = src(8, "Mostly Metrics", "Mostly Metrics Benchmarking Club, July 2025", 2025, [mrow(21, CAC, "months", "$25M-$50M", "July 2025")])
EM24 = src(9, "Emergence", "Emergence Beyond Benchmarks 2024", 2024, [mrow(20, CAC, "months", "$20-50M", "CY-23")])


def test_r1_acv_sentence_keeps_only_the_report_with_acv_rows():
    t = ("On ACV, Benchmarkit's CY-25 medians run from 11 months at ACV below $5K to 22 months at ACV $50K\u2013$100K\u2014payback lengthens "
         "as deal size rises.[1][4]")
    out, ch, fl = run(t, [HA26, BK26, BKMKT], asked=ASKED_CAC)
    assert out == t.replace("[1][4]", "[4]") and [c["from"] for c in ch] == [[1]]


def test_r2_each_figure_gets_its_own_report_and_one_marker_per_report_in_a_clause():
    t = ("The High Alpha move[1]\u201420 months to 11 months in one year[1]\u2014breaks from Mostly Metrics' May 2026 figure of 28 months median at "
         "the adjacent $5M\u2013$25M band and from the $25M\u2013$50M median of 37 months.[2]")
    out, ch, fl = run(t, [HA26, MM26, HA25, MM25, EM24], asked=ASKED_CAC)
    assert out == ("The High Alpha move\u201420 months[7] to 11 months in one year[1]\u2014breaks from Mostly Metrics' May 2026 figure of 28 months "
                   "median at the adjacent $5M\u2013$25M band and from the $25M\u2013$50M median of 37 months.[2]")


GM = "Gross Margin"
# MM [2]: the sentence's own figures. INVENTED holdings (the production Mostly Metrics gross margin rows were not read): 75/77/82 by band, 76/62 by business type.
MM_GM = src(2, "Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", 2026,
            [mrow(75, GM, band="$5M-$25M"), mrow(77, GM, band="$25M-$50M"), mrow(82, GM, band="$50M+"),
             mrow(76, GM, std={"business_type": "horizontal"}), mrow(62, GM, std={"business_type": "marketplace"})])
# REAL: benchmarkit-saas-performance-2026 "Total gross margin", figures 47000 (total population, median 76), 47009 (total population, median 77),
# 47021 ("Usage-based only", median 62), 47025 ("growth <10%", p75 82)
BK_GM = src(7, "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2026", 2026,
            [mrow(76, "Total gross margin", period="CY-25", figure_key=47000), mrow(77, "Total gross margin", period="CY-25", figure_key=47009),
             mrow(62, "Total gross margin", period="CY-25", figure_key=47021), mrow(82, "Total gross margin", period="CY-25", figure_key=47025)])
DIGEST = art(5, "Mostly Metrics Benchmarking Club May 2026 edition (digest: spend as percent of revenue)")


def test_r3_a_coincidental_value_of_another_metric_does_not_hold_the_figure():
    t = ("Mostly Metrics shows median gross margin rising with ARR band\u201475% at $5M\u2013$25M, 77% at $25M\u2013$50M, and 82% at $50M+\u2014and by "
         "business type, from 76% for horizontal SaaS and back office down to 62% for marketplaces and consumer.[2][7]")
    out, ch, fl = run(t, [MM_GM, BK_GM, DIGEST], asked={_ident(mrow(1, GM))})
    assert out == t.replace("[2][7]", "[2]")


# --- R4 (G1c, G5b) ------------------------------------------------------------------------------------------------------------------------
def test_r4_vs_is_not_a_sentence_end_and_the_because_clause_goes():
    t = ("Kyle Poyar and OpenView note that usage and consumption models tend to run higher NRR than subscription, roughly 125% vs.[3] 115%, "
         "because retention grows with data and usage.[3]")
    cut, rec = ast_.strip_because_clause(t)
    assert rec and "because" not in cut
    out, ch, fl = run(cut, [art(3, "Grow While You Sleep: Net Revenue Retention", (125, 115)), BK26G])
    assert out == "Kyle Poyar and OpenView note that usage and consumption models tend to run higher NRR than subscription, roughly 125% vs. 115%.[3]"


# --- R5 (G5d) ---------------------------------------------------------------------------------------------------------------------------
def test_r5_held_back_wording_is_replaced_by_a_plain_line():
    t = ("GRR figures for Mostly Metrics Benchmarking Club (May 2026), Benchmarkit SaaS Performance Benchmarks 2026, and ChartMogul SaaS "
         "Retention Report 2025 were held back from this lookup and are available on request.")
    out, rec = ast_.strip_held_back(t)
    assert out == "Mostly Metrics, Benchmarkit and ChartMogul also print GRR; ask for them by name." and rec[0]["action"] == "replaced"


# --- R6 (G1a, G1d) ---------------------------------------------------------------------------------------------------------------------
# REAL: kbcm-2026 figure 48422 (">$50M", "sales & marketing expense", median 34%, n=14, 2025A) and 48426 ("research & development expense", median 23%)
KB26 = src(2, "KeyBanc", "KeyBanc AI x Software Benchmark 2026", 2026,
           [mrow(34, "sales & marketing expense", band=">$50M", period="2025A", basis="ARR", n="14", denominator="percent of revenue", figure_key=48422),
            mrow(23, "research & development expense", band=">$50M", period="2025A", basis="ARR", n="14", denominator="percent of revenue", figure_key=48426)])
SM = "Sales and marketing expense"


def test_r6_a_figure_that_is_another_lines_row_flags_and_gives_the_stored_value():
    t = "KeyBanc AI x Software Benchmark reports 23% for companies above $50M ARR (2025A, percent of revenue, n=14).[2]"
    out, ch, fl = run(t, [KB26], asked={_ident(mrow(1, SM))})
    f = [x for x in fl if x["phrase"] == fs.FLAG_DIFF]
    assert f and f[0]["stored"] == "34"


# --- R7, R8 (G2) ----------------------------------------------------------------------------------------------------------------------
ARR = "ARR growth"
REVG = "Revenue growth"
SC26 = src(1, "SaaS Capital", "SaaS Capital Growth Benchmarks 2026", 2026, [mrow(22, REVG, band="$10-$20M", period="2025"), mrow(39, REVG, band="$10-$20M", period="2025")])
BK26G = src(2, "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2026", 2026, [mrow(26, ARR, band="$5-20M", period="CY-25")])
MM26G = src(5, "Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", 2026, [mrow(58, REVG, band="$5M-$25M")])
COMP = {_ident(mrow(1, REVG))}
ASKED_ARR = {_ident(mrow(1, ARR))}


def test_r7_a_companion_figure_in_the_lead_is_flagged():
    t = ("Median ARR growth at $10M\u2013$20M ARR ran 22%\u201326%[2] across the most recent surveys, with the top quartile reaching 39%[1]\u201358%[5] "
         "depending on the source.")
    out, ch, fl = run(t, [SC26, BK26G, MM26G], asked=ASKED_ARR, comp=COMP)
    assert any(f["phrase"] == fs.FLAG_COMP for f in fl)


def test_r8_a_sentence_about_the_companion_without_naming_it_is_flagged():
    t = "SaaS Capital puts the median at 22% for 2025, with the bottom quartile at 13%, top quartile at 39%, and top decile at 65%\u2014all for the $10\u2013$20M ARR band.[1]"
    out, ch, fl = run(t, [SC26, BK26G], asked=ASKED_ARR, comp=COMP)
    assert any(f["phrase"] == fs.FLAG_COMP for f in fl)
    ok, _c, fl2 = run("SaaS Capital's revenue growth median is 22% for 2025.[1]", [SC26, BK26G], asked=ASKED_ARR, comp=COMP)
    assert not any(f["phrase"] == fs.FLAG_COMP for f in fl2)               # naming the related measure is the allowed form


# --- R9 to R11, R16 (G3, G4) ---------------------------------------------------------------------------------------------------------
def test_r9_lead_band_other_than_the_one_asked():
    lead = "Median total gross margin for $20M\u2013$100M ARR SaaS companies runs from 68% to 79% across the latest surveys, with the top quartile reaching 80% or above.[1][3]"
    q = "What's typical gross margin for a $20M-$50M company?"
    assert [f["phrase"] for f in al.lead_band_problems(lead, q)] == ["lead names a band other than the one asked"]
    assert not al.lead_band_problems(lead.replace("for $20M\u2013$100M ARR", "for the $20M\u2013$50M band, and the wider $20M\u2013$100M ARR"), q)


def test_r10_range_mixes_size_scopes_is_a_trigger():
    from linklib import answer_repair as ar
    assert "range mixes size scopes" in ar.TRIGGER_PHRASES
    lead = "Median S&M as a percent of revenue at $50M\u2013$100M ARR runs from 26%[1] to 39%[3] across the latest surveys."
    rows = [{"value_num": 26.0, "band": "$50M-$100M"}, {"value_num": 39.0, "band": "$20M-$100M"}]
    assert [f["phrase"] for f in al.scope_range_problems(lead, rows)] == ["range mixes size scopes"]


def test_r7_lead_range_leaves_out_a_chart_figure():
    lead = "Median ARR growth at $10M\u2013$20M ARR ran 22%\u201326% across the most recent surveys."
    assert al.lead_chart_range_problems(lead, [40.0, 26.0])[0]["phrase"] == "lead range leaves out a chart figure"
    assert not al.lead_chart_range_problems(lead, [24.0, 26.0])


def test_r11_range_ends_are_subgroup_figures():
    lead = "Pipeline coverage across the latest surveys runs from 3.2x[1] to 3.9x[2]."
    rows = [{"value_num": 3.2, "segment": "Product-led", "std": {"motion": "plg"}}, {"value_num": 3.9, "segment": "AI fully embedded in GTM", "std": {"ai_role": "core"}}]
    assert al.lead_subgroup_range_problems(lead, rows, "What's a typical pipeline coverage ratio?")[0]["phrase"] == "range ends are subgroup figures"
    assert not al.lead_subgroup_range_problems(lead, rows, "pipeline coverage for product-led companies")


def test_r16_a_follow_up_whose_earlier_turn_named_the_band_has_no_opener_flag():
    first = "At $20M\u2013$50M ARR, median growth runs 30% to 40%.[1]"
    q = "How does that change for product-led companies?"
    assert al.band_opener_problems(first, q)                                                   # the old behaviour: flagged
    assert not al.band_opener_problems(first, al.question_with_prior(q, "$20M-$50M"))


# --- R12, R13 (G5a, G5c) ---------------------------------------------------------------------------------------------------------------
def test_r12_stage_ask_recast_as_growth_rate_is_stripped_and_the_code_line_says_so():
    from linklib import benchmark_prestep as bp
    t = "No report in this window prints burn multiple segmented specifically by growth rate, so the figures above reflect all-company medians within each ARR band."
    out, rec = ast_.strip_stage_recast(t, "What's a typical burn multiple for a growth-stage company?")
    assert out == "" and rec[0]["pattern"] == "stage ask recast as growth rate"

    class S:
        text = "What's a typical burn multiple for a growth-stage company?"
        metrics = ["Burn Multiple"]
    assert bp.stage_split_clause([S()], [{"std": {}}]) == "No report on file splits burn multiple by company stage."
    assert not bp.stage_split_clause([S()], [{"std": {"stage": "growth"}}])
    assert not ast_.strip_stage_recast(t, "typical burn multiple?")[1]


def test_r13_a_sentence_about_an_unasked_metric_is_stripped():
    t = ("On spending, bootstrapped companies run materially leaner than equity-backed peers\u201410% of ARR on sales versus 17%, and 5% on marketing "
         "versus 10%\u2014with 83% of bootstrapped companies operating at or near breakeven against 52% of equity-backed ones.[1][3]")
    rows = [mrow(10, "Sales spend"), mrow(17, "Sales spend"), mrow(5, "Marketing spend"), mrow(10, "Marketing spend"), mrow(83, "Breakeven share"), mrow(52, "Breakeven share")]
    out, rec = fs.strip_unasked_metric(t + "\nBootstrapped revenue growth ran 20% in 2025.[1]", rows + [mrow(20, REVG)], {_ident(mrow(1, REVG))})
    assert rec[0]["pattern"] == "unasked metric" and "Bootstrapped revenue growth ran 20%" in out and "On spending" not in out


# --- R14, R15 (G6) ---------------------------------------------------------------------------------------------------------------------
def test_r14_a_single_dot_chart_is_not_drawn():
    from linklib import chart_render as cr
    spec = {"kind": "range", "rows": [{"label": "SaaS Capital", "lo": None, "mid": 20.0, "hi": None}]}
    orig = cr._build_chart
    cr._build_chart = lambda *a, **k: spec
    try:
        assert cr.build_chart([], "") is None
        spec["rows"].append({"label": "B", "lo": None, "mid": 25.0, "hi": None})
        assert cr.build_chart([], "") is spec
    finally:
        cr._build_chart = orig


def test_r15_one_expense_line_charts_that_line_across_reports():
    from linklib import chart_render as cr
    base = dict(report_slug="a", source="KeyBanc", report="KeyBanc AI x Software Benchmark", report_year="2026", unit="percent", denominator="percent of revenue",
                band=">$50M", band_basis="arr", data_period="2025A", statistic="median", segment="", match="exact", std={})

    def row(slug, name, v, src_):
        return dict(base, report_slug=slug, source=src_, metric=name, value=f"{v}%", value_num=float(v), short_name=src_)
    rows = [row("a", "S&M expense", 34, "KeyBanc"), row("a", "R&D expense", 23, "KeyBanc"), row("a", "G&A expense", 17, "KeyBanc"),
            row("b", "S&M expense", 26, "Benchmarkit"), row("c", "S&M expense", 39, "Emergence")]
    spec = cr.build_chart(rows, "$50M-$100M", ("spend",), only_line="sm")
    assert spec and {r["label"] for r in spec["rows"]} != {"S&M", "R&D", "G&A"}
    assert len(spec["rows"]) >= 2


# --- G1d fix: the sentence splitter, duplicate markers, the abbreviation list ----------------------------------------------------------
def test_abbreviations_do_not_end_a_sentence_in_either_splitter():
    assert len(fs._sentences("Medians run 125% vs. 115% for e.g. usage models.[3] Next one.")) == 2
    assert len(ast_._SENT.split("Medians run 125% vs.[3] 115% for incl. usage models.[3] Next one.")) == 2


# --- G1f: the answer rule is present ---------------------------------------------------------------------------------------------------
def test_g1f_rule_text_is_in_the_answer_rules():
    from linklib import answer_rules as ar
    blob = " ".join(str(v) for v in vars(ar).values() if isinstance(v, str))
    assert "A point taken from an article cites that article" in blob and "held back" in blob


# --- controls: unchanged, no new flag ---------------------------------------------------------------------------------------------------
def test_controls_turn_244_and_239_leads_raise_no_new_flag():
    lead244 = ("Across the reports that split by funding source, VC-backed companies show a 2025A median ARR growth of 25% and PE-backed 7%[1]\u2014an "
               "18-point gap within the same report\u2014while bootstrapped ran at 24%, 1 point below VC-backed (KeyBanc AI x Software Benchmark 2026).[1]")
    lead239 = ("High Alpha puts the median at 11 months for Q2 2026, with a top quartile of 8 months and a bottom quartile of 21 months, measured as "
               "months of subscription gross margin to recover acquisition cost.[1]")
    q = "How does ARR growth differ for VC-backed, PE-backed and bootstrapped companies?"
    for lead, qq in ((lead244, q), (lead239, "What's a typical CAC payback?")):
        assert not al.lead_band_problems(lead, qq) and not al.lead_chart_range_problems(lead, []) and not al.lead_subgroup_range_problems(lead, [], qq)
        assert not ast_.strip_because_clause(lead)[1] and not ast_.strip_held_back(lead)[1] and not ast_.strip_stage_recast(lead, qq)[1]


# --- end to end through the answer path -----------------------------------------------------------------------------------------------
def _scripted(monkeypatch, first, part=None):
    import json
    from types import SimpleNamespace
    from linklib import agent, benchmark_prestep as bp
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    calls = []

    def create(**kw):
        calls.append(kw)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        if kw.get("max_tokens") == bp.SPLIT_MAX_TOKENS:
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps({"subqueries": [part] if part else [], "rest_of_question": ""}))],
                                   usage=SimpleNamespace(input_tokens=300, output_tokens=200))
        if str(kw.get("system", "")).startswith("You repair"):
            return SimpleNamespace(content=[SimpleNamespace(type="text", text='{"repairs":[]}')], usage=usage)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=first, citations=None)], usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    return calls


def _real_row(slug, source, report, year, per, band, basis, seg, metric, den, stat, v, n="", unit="percent"):
    import figures_fixtures as fx
    return fx.frow(source=source, report=report, year=year, data_period=per, basis=basis, band=band, segment=seg, metric=metric,
                   denominator=den, value=v, unit=unit, statistic=stat, n=n)


def test_r6_end_to_end_the_flag_reaches_the_repair_prompt_with_the_stored_value(monkeypatch, tmp_path):
    import figures_fixtures as fx
    from linklib import agent
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    kb = lambda metric, v: _real_row("kbcm-2026", "KeyBanc Capital Markets", "KeyBanc AI x Software Benchmark 2026", "2026", "2025A", ">$50M", "ARR",
                                     "", metric, "percent of revenue", "median", v, "14")
    fx.load_report(lib, "kbcm-2026", [kb("sales & marketing expense", "34"), kb("research & development expense", "23")])     # figures 48422, 48426
    first = ("Median sales and marketing spend runs 34% of revenue above $50M ARR.\n\n"
             "KeyBanc AI x Software Benchmark reports 23% for companies above $50M ARR (2025A, percent of revenue, n=14).[1]\n\n{{table:spend}}")
    calls = _scripted(monkeypatch, first, {"intent": "benchmark", "metric": "Sales and marketing expense", "band": ">$50M ARR", "segment": "", "year": "all",
                                           "text": "Sales and marketing spend as a percent of revenue above $50M ARR"})
    ans = agent.answer_question(lib, "What's typical sales and marketing spend as a percent of revenue for a company above $50M ARR?",
                                effort="standard", use_library=True, use_feed=False, use_web=False)
    assert not ans.failed, ans.error
    phrases = [f["phrase"] for f in ans.lint_flags] + [f["phrase"] for f in (ans.prestep.get("retry") or {}).get("first_flags", [])]
    prompts = [c["messages"][0]["content"] for c in calls if str(c.get("system", "")).startswith("You repair")]
    assert "figure differs from the report's row" in phrases
    assert prompts and "the report's stored value is 34" in prompts[0]


def test_r7_end_to_end_the_companion_flag_triggers_a_repair(monkeypatch, tmp_path):
    """Real rows: SaaS Capital 2026 revenue growth, $10 - $20 Million, 2025 (figure 48566 median 22, 48565 p25 13, 48567 p75 39) and Mostly Metrics
    May 2026 LTM Revenue Growth, $5M-$25M, private (34650, median 37). The asked metric (ARR growth) rows: Benchmarkit 2026 at $5-20M, median 26
    (INVENTED row; the brief's main-chart list was not in this thread)."""
    import figures_fixtures as fx
    from test_round6_companions import build, Q_ARR
    from linklib import agent
    lib = build(tmp_path, sc=False)
    sc = lambda stat, v: _real_row("sc", "SaaS Capital", "SaaS Capital Growth Benchmarks 2026", "2026", "2025", "$10 - $20 Million", "ARR", "",
                                   "revenue growth", "year-over-year revenue growth", stat, v)
    fx.load_report(lib, "saas-capital-growth-benchmarks-2026", [sc("p25", "13"), sc("median", "22"), sc("p75", "39")])
    fx.load_report(lib, "mm-benchmarking-1q26", [_real_row("mm", "Mostly Metrics", "Mostly Metrics Benchmarking Club May 2026 edition", "2026",
                   "LTM through May 2026", "$5M-$25M", "ARR", "private", "LTM Revenue Growth", "year over year", "median", "37")])
    fx.load_report(lib, "benchmarkit-saas-performance-2026", [_real_row("bk", "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2026", "2026", "CY-25",
                   "$5-20M", "ARR", "", "ARR growth", "percent year over year", "median", "26")])
    first = ("Median ARR growth at $10M\u2013$20M ARR ran 22%\u201326% across the most recent surveys, with the top quartile reaching 39%.\n\n"
             "Mostly Metrics puts private companies at $5M\u2013$25M ARR at 37%.")
    calls = _scripted(monkeypatch, first, {"intent": "benchmark", "metric": "ARR growth", "band": "$10-$20M ARR", "segment": "", "year": "all",
                                           "text": "ARR growth at $10M-$20M ARR"})
    ans = agent.answer_question(lib, "What's typical ARR growth at $10M-$20M ARR?", effort="standard", use_library=True, use_feed=False, use_web=False)
    assert not ans.failed, ans.error
    rt = ans.prestep.get("retry") or {}
    phrases = [f["phrase"] for f in ans.lint_flags] + [f["phrase"] for f in rt.get("first_flags", [])]
    prompts = [c["messages"][0]["content"] for c in calls if str(c.get("system", "")).startswith("You repair")]
    assert "companion figure stated as the asked metric" in phrases
    assert prompts and "related measure, not the asked metric" in prompts[0]


# --- R14: the question names one group; the same report's other groups are fetched and the comparison is drawn ------------------------------
def _sc_lib(tmp_path, with_siblings=True):
    """REAL: saas-capital-growth-benchmarks-2026, 2025 revenue growth by funding source: Bootstrapped median 20 (48603), Equity-backed 25 (48605),
    Overall 22 (48601). Production stores no other group for that period (read 2026-12-18; 2024 prints Overall 25, Bootstrapped 23, Equity-backed 25)."""
    import figures_fixtures as fx
    from linklib import figures as fg, standard_slices as ss
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv("canonical_metric\tcard_url\tcontains\nRevenue growth\thttps://c.test/r\tContains: revenue growth\n")
    lib.seed_metric_registry(reg)
    r, _e = ss.parse_slice_tsv("dimension\traw_name\tstd_value\tstatus\nownership\tBootstrapped\tbootstrapped\tsafe\nownership\tEquity-backed\tequity_backed\tsafe\n")
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    mk = lambda seg, v: _real_row("sc", "SaaS Capital", "SaaS Capital Growth Benchmarks 2026", "2026", "2025", "", "none", seg, "revenue growth",
                                  "year-over-year revenue growth", "median", v)
    rows = [mk("Bootstrapped", "20")] + ([mk("Equity-backed", "25"), mk("Overall", "22")] if with_siblings else [])
    fx.load_report(lib, "saas-capital-growth-benchmarks-2026", rows)
    return lib


def _plan(lib, q):
    from linklib import benchmark_prestep as bp
    S = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}
    def nosplit():
        raise RuntimeError("no splitter in tests")
    return bp.plan_turn(lib, q, tier="standard", settings=S, model="claude-sonnet-4-6", remaining_usd=None, client_factory=nosplit)


def test_r14_one_asked_group_draws_the_same_reports_group_comparison(tmp_path):
    ps = _plan(_sc_lib(tmp_path), "What is typical revenue growth for bootstrapped SaaS companies?")
    assert ps.chart and ps.chart["kind"] == "pop", ps.chart
    names = {d["base"] for r in ps.chart["rows"] for d in r["dots"]}
    assert {"Bootstrapped", "Equity-backed"} <= {n.title() if n.islower() else n for n in names} | names
    vals = {d["base"]: d["v"] for r in ps.chart["rows"] for d in r["dots"]}
    assert 20.0 in vals.values() and 25.0 in vals.values() and 22.0 in vals.values()
    assert ps.chart["slugs"] == ["saas-capital-growth-benchmarks-2026"]


def test_r14_a_report_that_prints_no_other_group_draws_no_chart(tmp_path):
    ps = _plan(_sc_lib(tmp_path, with_siblings=False), "What is typical revenue growth for bootstrapped SaaS companies?")
    assert ps.chart is None
