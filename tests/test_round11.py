"""FP&A Buddy round 11 (2026-12-17): every cited figure points at its own report (F1 to F3).

Sentences and sources are the verbatim ones in the brief's appendix (R1 to R11, ask_questions 235 to 238). Figure holdings are the ones the
brief lists; a value or band the brief does not list is marked INVENTED below. None is a production row."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
try:
    from linklib import figure_source as fs  # noqa: E402
except ImportError:          # the pre-change checkout: the same tests run against the citation check alone, so they can fail first
    fs = None
FLAG_FIG, FLAG_RANGE, FLAG_POP = "figure not in its cited report", "range mixes bands", "population word not on the row"


def row(v, unit="percent", band="", period="", own=None, detail=None):
    std = {}
    if own:
        std["ownership"] = own
    if detail:
        std["ownership_detail"] = detail
        std.setdefault("ownership", "equity_backed")
    return {"value": f"{v}%" if unit == "percent" else str(v), "value_num": float(v), "unit": unit, "band": band, "data_period": period, "std": std}


def src(n, source, title, year, rows, named=True):
    for r in rows:
        r.update({"source": source, "report": title, "report_year": str(year), "report_named": named})
    return {"n": n, "figure": True, "title": title, "rows": rows, "report_year": year}


def art(n, title="A digest", nums=()):
    return {"n": n, "figure": False, "title": title, "text_nums": {(float(x), "*") for x in nums}}


def run(text, specs, **kw):
    if fs is not None:
        return fs.check_figure_sources(text, fs.make_sources(specs), **kw)
    from linklib import citation_check as cc          # what _post did before round 11
    carriers = {sp["n"]: {c for c in (cc.row_carry(r) for r in sp.get("rows", [])) if c} for sp in specs if sp["figure"]}
    out, _ch, amb = cc.check_citations(text, carriers, {}, pinned=kw.get("pinned"))
    return out, [], [{"phrase": a["phrase"], "snippet": a["snippet"]} for a in amb]


# --- 236 ---------------------------------------------------------------------------------------------------------------------------------
SC = src(1, "SaaS Capital", "SaaS Capital Growth Benchmarks 2026", 2026, [row(20, period="2025", own="bootstrapped"), row(23, period="2024", own="bootstrapped")])
MM = src(2, "Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", 2026,
         [row(32, band="$1M-$5M", period="LTM May 2026"), row(37, band="$5M-$25M", period="LTM May 2026"),
          row(24, band="$25M-$50M", period="LTM May 2026"), row(23, band="$50M+", period="LTM May 2026")])
KB26 = src(3, "KeyBanc", "KeyBanc AI x Software Benchmark 2026", 2026, [row(24, period="2025A", own="bootstrapped")])
S236 = [SC, MM, KB26]


def test_r1_lead_naming_a_report_with_no_marker_gets_that_report_marker():
    t = "Median revenue growth for bootstrapped SaaS companies was 20% in 2025, across all ARR bands (SaaS Capital Growth Benchmarks 2026)."
    out, ch, fl = run(t, S236)
    assert out == t + "[1]"
    assert [(c["action"], c["to"], c["figure"]) for c in ch] == [("added", [1], "20%")] and not fl
    again, ch2, _ = run(out, S236)
    assert again == out and not ch2                                                       # a second pass changes nothing


def test_r2_a_named_report_whose_marker_is_another_report_is_swapped():
    t = "The KeyBanc AI x Software Benchmark 2026 covers ARR growth as a different measure; its bootstrapped median was 24% for 2025A.[2]"
    out, ch, fl = run(t, S236)
    assert out == t[:-3] + "[3]"
    assert ch[0]["action"] == "swapped" and ch[0]["from"] == [2] and ch[0]["to"] == [3] and ch[0]["figure"] == "24%" and not fl


def test_r3_markers_are_unchanged_and_the_equity_backed_word_is_flagged():
    t = ("For context on the equity-backed side by size, Mostly Metrics' Benchmarking Club puts LTM revenue growth through May 2026 at 32% for "
         "private companies at $1M\u2013$5M ARR, 37% at $5M\u2013$25M ARR, 24% at $25M\u2013$50M ARR, and 23% at $50M+ ARR[2]\u2014though that survey "
         "covers private companies broadly, not bootstrapped specifically.")
    out, ch, fl = run(t, S236)
    assert out == t and not ch
    assert [f["phrase"] for f in fl] == [FLAG_POP] and "equity-backed" in fl[0]["snippet"]


# --- 237 ---------------------------------------------------------------------------------------------------------------------------------
EM25 = src(1, "Emergence", "Emergence Beyond Benchmarks 2025", 2025, [row(132, period="CY-24"), row(108, period="CY-24")])
KB237 = src(2, "KeyBanc", "KeyBanc AI x Software Benchmark 2026", 2026, [row(107, period="2025A"), row(102, period="2025A")])
CM = src(7, "ChartMogul", "ChartMogul SaaS Retention Report 2025", 2025, [row(84.0, band="$1M-$5M", period="2025"), row(53.7, band="$1M-$5M", period="2025")])
S237 = [EM25, KB237, CM]


def test_r4_a_named_report_clause_with_no_marker_gets_its_marker_and_the_other_stays():
    t = ("The two reports that split AI-native from other SaaS disagree: Emergence Beyond Benchmarks 2025 puts AI-native at 132% against 108% for "
         "adopted-or-adopting-AI companies (CY-24, no size band, statistic not printed for either), while ChartMogul 2025 runs the opposite "
         "direction within its bands.[1]")
    out, ch, fl = run(t, S237)
    assert out == t + "[7]"
    assert [(c["action"], c["to"], c["name"]) for c in ch] == [("added", [7], "ChartMogul")] and not fl


def test_r5_a_figure_under_the_wrong_report_is_swapped_to_the_named_one():
    t = ("At $1M\u2013$5M ARR, ChartMogul reports 84.0% for B2B SaaS and 53.7% for AI-native, both measured as a percent of prior-year revenue "
         "annualized from monthly MRR for 2025.[1]")
    out, ch, fl = run(t, S237)
    assert out == t[:-3] + "[7]" and ch[0]["from"] == [1] and ch[0]["to"] == [7] and not fl


def test_r6_control_unchanged():
    t = ("KeyBanc AI x Software Benchmark 2026 reports a 2025A median of 107% for companies where AI is core to the product and 102% for "
         "companies where AI is embedded, measured as (beginning ARR minus churn minus downsell plus expansion) divided by beginning ARR, with no "
         "size band stated.[2]")
    out, ch, fl = run(t, S237)
    assert out == t and not ch and not fl


# --- 238 ---------------------------------------------------------------------------------------------------------------------------------
HA26 = src(1, "High Alpha", "High Alpha SaaS Benchmarks 2026", 2026,
           [row(11, "months", "$20M-$50M", "Q2 2026"), row(8, "months", "$20M-$50M", "Q2 2026"), row(21, "months", "$20M-$50M", "Q2 2026")])
HA25 = src(7, "High Alpha", "High Alpha SaaS Benchmarks 2025", 2025, [row(20, "months", "$20M-$50M", "Q2 2025")])
MM26 = src(2, "Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", 2026,
           [row(37, "months", "$25M-$50M", "May 2026"), row(28, "months", "$5M-$25M", "May 2026")])
MM25 = src(8, "Mostly Metrics", "Mostly Metrics Benchmarking Club, July 2025", 2025, [row(21, "months", "$25M-$50M", "July 2025")])
EM = src(3, "Emergence", "Emergence Beyond Benchmarks 2025", 2025, [row(12, "months", "$20M-$50M", "CY-24")])
EM24 = src(9, "Emergence", "Emergence Beyond Benchmarks 2024", 2024, [row(20, "months", "$20M-$50M", "2023")])
BK = src(4, "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2026", 2026,
         [row(16, "months", "", "CY-25"), row(10, "months", "", "CY-25"), row(24, "months", "", "CY-25"),
          row(11, "months", "ACV <$5K", "CY-25"), row(22, "months", "ACV $50K-$100K", "CY-25")])
BK_M = src(6, "Benchmarkit", "Benchmarkit B2B Marketing Benchmarks 2025", 2025, [row(3, "months", "", "CY-24")])        # 3 is INVENTED
DIGEST = art(5, "High Alpha SaaS Benchmarks Report 2025 (digest: CAC payback rule of 40 and fundraising)")
S238 = [HA26, MM26, EM, BK, DIGEST, BK_M, HA25, MM25, EM24]


def test_r7_a_marker_for_a_report_that_is_not_named_is_dropped_when_the_named_one_covers_both_figures():
    t = ("Benchmarkit breaks CY-25 payback by ACV across all company sizes: it ranges from 11 months at ACV below $5K to 22 months at ACV "
         "$50K\u2013$100K, rising with deal size.[1][4]")
    out, ch, fl = run(t, S238)
    assert out == t.replace("[1][4]", "[4]")
    assert [(c["action"], c["from"]) for c in ch] == [("removed", [1])] and not fl


R8_IN = ("High Alpha's Q2 2026 figure of 11 months[1] breaks from Mostly Metrics' adjacent-band figure of 28\u201337 months[2] and from Emergence "
         "2024's $20\u2013$50M figure of 20 months[5]; the Mostly Metrics $25\u2013$50M increase from 21 to 37 months similarly breaks from the other "
         "reports\u2014so treat both shifts with caution until corroborated.")
R8_OUT = R8_IN.replace("20 months[5]", "20 months[9]").replace("from 21 to 37 months similarly", "from 21 to 37 months[8][2] similarly")


def test_r8_swap_the_digest_add_two_markers_and_flag_the_cross_band_range():
    out, ch, fl = run(R8_IN, S238)
    assert out == R8_OUT
    acts = [(c["action"], c["from"], c["to"]) for c in ch]
    assert ("swapped", [5], [9]) in acts and ("added", [], [8]) in acts and ("added", [], [2]) in acts and len(acts) == 3
    assert [f["phrase"] for f in fl] == [FLAG_RANGE] and "$5M-$25M" in fl[0]["snippet"] and "$25M-$50M" in fl[0]["snippet"]
    again, ch2, fl2 = run(out, S238)
    assert again == out and not ch2 and [f["phrase"] for f in fl2] == [FLAG_RANGE]


def test_r9_controls_unchanged_and_no_flag():
    for t in ("Emergence Beyond Benchmarks puts the top quartile at 12 months for the $20M\u2013$50M band in CY-24 (where shorter is better).[3]",
              "High Alpha reports a median of 11 months for the $20\u2013$50M band in Q2 2026, measured as months of subscription gross margin to "
              "recover fully loaded acquisition cost, with the top quartile recovering in 8 months and the bottom quartile at 21 months.[1]",
              "Mostly Metrics' formula explicitly includes COGS alongside S&M, which mechanically extends the payback period."):
        out, ch, fl = run(t, S238)
        assert out == t and not ch and not fl, t


# --- 235 ---------------------------------------------------------------------------------------------------------------------------------
KB235 = src(1, "KeyBanc", "KeyBanc AI x Software Benchmark 2026", 2026,
            [row(25, period="2025A", detail="vc"), row(7, period="2025A", detail="pe"), row(24, period="2025A", own="bootstrapped")])
SC235 = src(2, "SaaS Capital", "SaaS Capital Growth Benchmarks 2026", 2026, [row(20, period="2025", own="bootstrapped")])
KB24 = src(10, "KeyBanc", "KeyBanc Private SaaS Survey 2024", 2024, [row(25, period="2023", detail="vc"), row(21, period="2023", detail="pe")])     # INVENTED values
KB25 = src(12, "KeyBanc", "KeyBanc Private SaaS Survey 2025", 2025, [row(27, period="2024", detail="vc"), row(23, period="2024", detail="pe")])     # INVENTED values
S235 = [KB235, SC235, KB24, KB25]


def test_r10_controls_unchanged_derived_gaps_and_n_values_are_skipped():
    for t in ("Across the reports with same-survey comparisons, VC-backed companies grew at 25% median ARR growth in 2025A, PE-backed at 7%, and "
              "bootstrapped at 24%\u2014VC and PE differed by 18 points in the same survey while VC and bootstrapped were within 1 point of each other.[1]",
              "KeyBanc AI x Software Benchmark 2026 reports 2025A median ARR growth of 25% for VC-backed (n=20\u201328), 7% for PE/Control (n=8), and 24% "
              "for bootstrapped (n=7\u20139).[1]"):
        out, ch, fl = run(t, S235)
        assert out == t and not ch and not fl, (out, fl)


def test_r11_an_ambiguous_year_name_and_a_derived_gap_leave_the_sentence_alone():
    t = ("Across 5 reports, VC sits above PE in all 5\u2014gap ranges from 4 points (KeyBanc 2024 data) to 18 points, where KeyBanc AI x Software "
         "Benchmark 2026 shows VC at 25% and PE at 7% median ARR growth for 2025A[1]\u2014VC runs above bootstrapped in 3 of 5, and bootstrapped above "
         "PE in 4 of 5; counts are directional across different surveys, not a single dataset.")
    out, ch, fl = run(t, S235)
    assert out == t and not ch and not fl
    if fs is None:
        return
    m = fs._mentions(fs._split_marks(t)[0], fs.make_sources(S235))
    ambiguous = [x for x in m if x["alias"] == "KeyBanc"]
    assert ambiguous and ambiguous[0]["S"] == {10, 12}                      # report year 2024 is [10], data year 2024 is [12]


# --- the rules in the brief that no appendix case pins ----------------------------------------------------------------------------------------
def test_an_unresolved_figure_under_a_marker_is_flagged_and_left_alone():
    t = "KeyBanc AI x Software Benchmark 2026 reports a bootstrapped median of 31%.[3]"
    out, ch, fl = run(t, S236)
    assert out == t and not ch and [f["phrase"] for f in fl] == [FLAG_FIG]


def test_the_figure_flag_is_a_repair_trigger_but_not_a_full_retry_trigger():
    from linklib import answer_repair as ar
    assert FLAG_FIG in ar.TRIGGER_PHRASES and FLAG_FIG in ar.RULE_TEXT and FLAG_FIG not in ar.STRUCTURAL
    assert FLAG_RANGE not in ar.TRIGGER_PHRASES and FLAG_POP not in ar.TRIGGER_PHRASES


def test_an_article_that_states_a_figure_no_report_is_named_for_keeps_its_marker():
    t = "Median growth is 20% in 2025.[6]"
    out, ch, fl = run(t, S236 + [art(6, "An article", nums=[20])])
    assert out == t and not ch and not fl


def test_admin_text_code_lines_and_pinned_sentences_are_skipped():
    diff = "ARR growth tracks the recurring run rate, so it reads 24% here."
    t = f"Bootstrapped ARR growth is 24%.[3] {diff}"
    out, ch, _ = run(t, S236, skip_text=[diff])
    assert out == t and not ch
    t2 = "KeyBanc reports ARR growth of 24%.[2]"
    out2, ch2, _ = run(t2, S236, pinned=[(re.compile(r"ARR growth", re.I), {2})])
    assert out2 == t2 and not ch2


def test_tables_headings_and_whitespace_between_sentences_are_left_exactly_as_written():
    t = "| Source | 24% |\n## Heading 24%\nPlain sentence.  Two spaces before this one.\n\n{{table:spend}}"
    out, ch, _ = run(t, S236)
    assert out == t and not ch


# --- end to end: R8 through the answer path ---------------------------------------------------------------------------------------------------
def test_r8_through_the_answer_path_stores_the_corrected_text_and_every_change(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import figures_fixtures as fx
    from linklib import agent, benchmark_prestep as bp
    from linklib import figures as fg
    from linklib.db import Library
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, err = fg.parse_registry_tsv("canonical_metric\tcard_url\tcontains\nCAC Payback\thttps://c.test/c\tContains: cac payback\n")
    assert not err
    lib.seed_metric_registry(reg)

    def mk(slug, source, report, year, period, band, value, stat="median"):
        return (slug, source, report, str(year), [fx.frow(source=source, report=report, year=str(year), data_period=period, basis="ARR", band=band,
                                                          metric="CAC payback", value=str(value), unit="months", statistic=stat,
                                                          denominator="months")])
    reports = [mk("ha-2026", "High Alpha", "High Alpha SaaS Benchmarks 2026", 2026, "Q2 2026", "$20M-$50M", 11),
               mk("mm-2026", "Mostly Metrics", "Mostly Metrics Benchmarking Club May 2026", 2026, "May 2026", "$25M-$50M", 37),
               mk("mm-2025", "Mostly Metrics", "Mostly Metrics Benchmarking Club July 2025", 2025, "July 2025", "$25M-$50M", 21),
               mk("em-2024", "Emergence", "Emergence Beyond Benchmarks 2024", 2024, "2023", "$20M-$50M", 20)]
    reports[1][4].append(fx.frow(source="Mostly Metrics", report="Mostly Metrics Benchmarking Club May 2026", year="2026", data_period="May 2026",
                                 basis="ARR", band="$5M-$25M", metric="CAC payback", value="28", unit="months", statistic="median", denominator="months"))
    for slug, _s, _r, _y, rows in reports:
        fx.load_report(lib, slug, rows)

    state = {}

    def create(**kw):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        content = kw["messages"][-1]["content"]
        docs = [b for b in content if isinstance(b, dict) and b.get("type") == "document"] if isinstance(content, list) else []
        if kw.get("max_tokens") == bp.SPLIT_MAX_TOKENS:
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="{}", citations=None)], usage=SimpleNamespace(input_tokens=1, output_tokens=1))
        if not docs:                                    # a repair or full retry: the same draft again (this test is about the code fix)
            return SimpleNamespace(content=state["resp"].content, usage=usage, stop_reason="end_turn") if "resp" in state else \
                SimpleNamespace(content=[SimpleNamespace(type="text", text='{"repairs":[]}', citations=None)], usage=usage, stop_reason="end_turn")
        idx = {}
        for i, d in enumerate(docs):
            for key in ("2026 Q2", "High Alpha"), ("May 2026", "Mostly"), ("July 2025", "Mostly"), ("2024", "Emergence"):
                if key[1] in d["title"] and (key[0] in d["title"] or key[0] == "2026 Q2" and "2026" in d["title"]):
                    idx.setdefault(key, i)
        state["docs"] = [d["title"] for d in docs]
        ha, mm26, em = idx[("2026 Q2", "High Alpha")], idx[("May 2026", "Mostly")], idx[("2024", "Emergence")]

        def blk(text, i=None):
            cit = [SimpleNamespace(type="char_location", document_index=i, cited_text="x")] if i is not None else None
            return SimpleNamespace(type="text", text=text, citations=cit)
        # the model cites the wrong document for Emergence's figure (the High Alpha one again) and leaves the last clause uncited
        state["resp"] = SimpleNamespace(content=[
            blk("High Alpha's Q2 2026 figure of 11 months", ha),
            blk(" breaks from Mostly Metrics' adjacent-band figure of 28\u201337 months", mm26),
            blk(" and from Emergence 2024's $20\u2013$50M figure of 20 months", ha),
            blk("; the Mostly Metrics $25\u2013$50M increase from 21 to 37 months similarly breaks from the other reports\u2014so treat both shifts "
                "with caution until corroborated.")], usage=usage, stop_reason="end_turn")
        return state["resp"]
    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    monkeypatch.setattr(agent, "_get_client", lambda: client)
    q = "How has median CAC payback at $20-$50M ARR changed since 2023, across all editions?"
    ans = agent.answer_question(lib, q, effort="standard", use_library=True, use_feed=False, use_web=False)
    assert not ans.failed, ans.error
    titles = {c["n"]: c["title"] for c in ans.citations}
    n = {key: next(i for i, t in titles.items() if key in t) for key in ("High Alpha", "Emergence", "May 2026", "July 2025")}
    lead = ans.text.split("\n")[0]
    assert lead == (f"High Alpha's Q2 2026 figure of 11 months[{n['High Alpha']}] breaks from Mostly Metrics' adjacent-band figure of 28\u201337 months"
                    f"[{n['May 2026']}] and from Emergence 2024's $20\u2013$50M figure of 20 months[{n['Emergence']}]; the Mostly Metrics $25\u2013$50M "
                    f"increase from 21 to 37 months[{n['July 2025']}][{n['May 2026']}] similarly breaks from the other reports"
                    "\u2014so treat both shifts with caution until corroborated.")
    marks = [c for c in ans.stripped if c.get("pattern") == "marker corrected"]
    assert sorted((c["action"], tuple(c["from"]), tuple(c["to"])) for c in marks) == sorted([
        ("swapped", (n["High Alpha"],), (n["Emergence"],)), ("added", (), (n["July 2025"],)), ("added", (), (n["May 2026"],))])
    assert all(c["reason"] and c["figure"] for c in marks)                    # each change names its figure and why
    assert any(f["phrase"] == FLAG_RANGE for f in ans.lint_flags)           # F2 reaches the stored flags
