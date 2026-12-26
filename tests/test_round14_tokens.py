"""Round 14 (2026-12-19): token mode keeps what is right (K1, K4 to K8, K11, K12).

Fixture rows are the REAL stored rows the live turns 267 to 278 used (figure keys read through the read-only MCP on 2026-12-19:
turn 276's S&M rows 4781/4782/4783, 47814/47815/47816, 25072, 48422, R&D 48426; turn 270's rows 47290, 48193; turn 273's 48603/48604).
Where a field was not read it is set by hand and marked. The drafts are turn 276's `raw` and `retry_raw` and turn 270/273/278 text
as quoted in the brief."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figure_tokens as ft  # noqa: E402
from linklib.figure_source import row_ident  # noqa: E402
from test_figure_tokens import R, BK25, BK26, EM, KB, SC  # noqa: E402

ICONIQ = ("iconiq-state-of-scaling-2026", "ICONIQ", "ICONIQ State of Scaling 2026", "2026")

ROWS = {r["figure_key"]: r for r in [
    R(4781, BK25, "CY-24", "$50M-$100M", "", "S&M expense", "percent of GAAP revenue", "p25", 33, n="157", basis_group="revenue", older_edition=True),
    R(4782, BK25, "CY-24", "$50M-$100M", "", "S&M expense", "percent of GAAP revenue", "median", 37, n="157", basis_group="revenue", older_edition=True),
    R(4783, BK25, "CY-24", "$50M-$100M", "", "S&M expense", "percent of GAAP revenue", "p75", 50, n="157", basis_group="revenue", older_edition=True),
    R(47814, EM, "Q4 2025", "$20M-$100M", "", "S&M expense", "percent of revenue", "p25", 23, basis_group="revenue"),
    R(47815, EM, "Q4 2025", "$20M-$100M", "", "S&M expense", "percent of revenue", "median", 41, basis_group="revenue"),
    R(47816, EM, "Q4 2025", "$20M-$100M", "", "S&M expense", "percent of revenue", "p75", 60, basis_group="revenue"),
    R(25072, ICONIQ, "2026 through Q2", "<$100M", "", "S&M spend", "percent of revenue", "other", 58.9, basis_group="revenue"),   # statistic by hand
    R(48422, KB, "2025A", ">$50M", "", "sales & marketing expense", "percent of revenue", "median", 34, n="14", basis_group="revenue"),
    R(48426, KB, "2025A", ">$50M", "", "research & development expense", "percent of revenue", "median", 23, n="14", basis_group="revenue"),
    R(47290, BK26, "CY-25", "$5M-$20M", "", "ARR growth rate", "percent year over year", "median", 26, canon="ARR growth", n="20-28"),
    R(48193, KB, "2025A", "$10M-$25M", "", "ARR growth", "", "median", 25, canon="ARR growth", n="7-9"),
    R(48603, SC, "2025", "", "Bootstrapped", "revenue growth", "year-over-year revenue growth", "median", 20, canon="Revenue growth", pop=("ownership", "bootstrapped")),
    R(48604, SC, "2024", "", "Bootstrapped", "revenue growth", "year-over-year revenue growth", "median", 23, canon="Revenue growth", pop=("ownership", "bootstrapped")),
]}
CITE = {"benchmarkit-saas-performance-2025": 1, "emergence-beyond-benchmarks-2026": 2, "iconiq-state-of-scaling-2026": 3, "kbcm-2026": 4,
        "benchmarkit-saas-performance-2026": 5, "saas-capital-growth-benchmarks-2026": 6, "high-alpha-2026": 7}
SM = {"sm"}


def cite(row):
    return CITE.get(row["report_slug"])


def go(text, *, question="What's typical S&M spend as a percent of revenue for a $50M-$100M company?", eligible=None, asked=None,
       history="", comp=None, rows=None):
    rows = ROWS if rows is None else rows
    asked = {row_ident(ROWS[4782])} if asked is None else asked
    return ft.render(text, rows, question=question, eligible=set(rows) if eligible is None else eligible, asked_idents=asked,
                     ident_of=row_ident, cite=cite, article_ns=set(), article_nums=set(), visual_follows=True, history_text=history,
                     companion_texts=comp)


RAW_276 = ("Across the most recent surveys, S&M spend at the $50M\u2013$100M ARR scale runs from a median of 37% of GAAP revenue (Benchmarkit "
           "SaaS Performance Benchmarks, CY-24, $50M\u2013$100M ARR)[1] to a median of 41% of revenue (Emergence Beyond Benchmarks, Q4 2025, "
           "$20M\u2013$100M revenue)[2], with the bottom quartile starting around 23% and the top quartile reaching 60% in the Emergence data.")
RETRY_276 = ("Median S&M spend at the $50M\u2013$100M ARR scale runs 37% of GAAP revenue (Benchmarkit SaaS Performance Benchmarks, CY-24) with a "
             "bottom quartile of 33% and a top quartile of 50%[1], and 41% of revenue at the $20M\u2013$100M band (Emergence Beyond Benchmarks, "
             "Q4 2025) with a bottom quartile of 23% and a top quartile of 60%[2].")
S2_276 = ("ICONIQ State of Scaling 2026 prints 58.9% for the under-$100M ARR band (2026 through Q2; statistic not printed).[3] "
          "Benchmarkit 2025 (CY-24, $50M\u2013$100M ARR, n=157) puts the median at 37%, the bottom quartile at 33%, and the top quartile at 50% of GAAP revenue.[1]")


# --- K1 --------------------------------------------------------------------------------------------------------------------------------
def test_k1_turn_276_typed_figures_that_match_their_rows_are_kept():
    out, dropped, counts = go(RAW_276)
    assert out.startswith("Across the most recent surveys") and "37%" in out and "41%" in out
    assert [d["pattern"] for d in dropped] == ["typed number verified"]
    assert counts["sentences_verified"] == 1 and counts["lead_figures"] == 1 and out.rstrip().endswith("[1][2]")


def test_k1_the_retry_draft_with_quartiles_is_kept_whole():
    out, dropped, _ = go(RETRY_276)
    assert "bottom quartile of 33%" in out and "top quartile of 60%" in out
    assert [d["pattern"] for d in dropped] == ["typed number verified"]


def test_k1_a_figure_from_another_line_is_dropped():
    # 23 is KeyBanc's R&D (48426), not its S&M (48422 = 34): the same sentence with 23 for KeyBanc S&M must not be kept
    bad = "KeyBanc Capital Markets 2026 reports a median of 23% of revenue for S&M at companies above $50M ARR (2025A).[4]"
    out, dropped, _ = go(bad)
    assert "23%" not in out and [d["pattern"] for d in dropped][0] == "untokened number"
    good = "KeyBanc Capital Markets 2026 reports a median of 34% of revenue for S&M at companies above $50M ARR (2025A).[4]"
    out, dropped, _ = go(good)
    assert "34%" in out and [d["pattern"] for d in dropped] == ["typed number verified"]


def test_k1_a_figure_under_the_wrong_report_is_dropped():
    # 41 is Emergence's; the sentence names and cites Benchmarkit
    out, dropped, _ = go("Benchmarkit SaaS Performance Benchmarks puts the median at 41% of revenue (CY-24).[1]")
    assert "41%" not in out and dropped[0]["pattern"] == "untokened number"


def test_k1_a_wrong_band_period_or_statistic_is_dropped():
    assert ft_drops(go("Emergence Beyond Benchmarks puts the median at 41% of revenue for the $50M\u2013$100M band (Q4 2025).[2]"))
    assert ft_drops(go("Emergence Beyond Benchmarks puts the median at 41% of revenue (Q4 2024).[2]"))
    assert ft_drops(go("Emergence Beyond Benchmarks puts the top quartile at 41% of revenue (Q4 2025).[2]"))


def ft_drops(res):
    return [d for d in res[1] if d["pattern"] == "untokened number"]


def test_k1_a_sentence_with_no_report_named_or_cited_is_dropped():
    assert ft_drops(go("The median S&M spend is 37% of revenue for the band."))


def test_k1_a_lead_row_that_is_not_eligible_is_dropped():
    out, dropped, _ = go(RAW_276, eligible={4782})
    assert "lead row not eligible" in dropped[0]["detail"] or dropped[0]["pattern"] == "untokened number"
    assert "41%" not in out


def test_k1_iconiq_under_100m_band_and_statistic_not_printed():
    out, dropped, _ = go(S2_276)
    assert "58.9%" in out and "33%" in out and [d["pattern"] for d in dropped] == ["typed number verified", "typed number verified"]


# --- K4 --------------------------------------------------------------------------------------------------------------------------------
def test_k4_printed_n_ranges_render():
    out, dropped, _ = go("KeyBanc's 2026 survey puts the {{band:48193}} median at {{f:48193}} for 2025A (n={{n:48193}}).[4]",
                         asked={row_ident(ROWS[48193])})
    assert "(n=7-9)" in out and not dropped
    assert ft.render_token("n", dict(ROWS[47290], n="97 to 8")) == "97 to 8"
    assert ft.render_token("n", dict(ROWS[47290], n="20-28")) == "20-28"
    assert ft.render_token("n", dict(ROWS[47290], n="157")) == "157"
    assert ft.render_token("n", dict(ROWS[47290], n="about 20")) is None


# --- K5 --------------------------------------------------------------------------------------------------------------------------------
def test_k5_a_malformed_token_with_one_valid_key_renders():
    asked = {row_ident(ROWS[47290])}
    out, dropped, _ = go("Median ARR growth ran {{f:F47290}} in CY-25 ({{rep:F6:F47290}}).", asked=asked)
    assert "{{" not in out and "Benchmarkit SaaS Performance Benchmarks 2026" in out and "26%" in out
    assert "malformed token repaired" in [d["pattern"] for d in dropped]
    # two valid keys: not guessed
    out, dropped, _ = go("Median ARR growth ran {{f:F47290}} ({{rep:F47290:F48193}}).", asked=asked)
    assert "unparsed token" in [d["pattern"] for d in dropped]


# --- K6 --------------------------------------------------------------------------------------------------------------------------------
def test_k6_turn_273_an_earlier_period_of_an_eligible_series_leads():
    asked = {row_ident(ROWS[48603])}
    elig = ft.lead_eligible(list(ROWS.values()), asked, set(), set(), row_ident, True)
    assert 48603 in elig and 48604 in elig
    text = "Median revenue growth for bootstrapped SaaS was {{f:F48603}} in 2025 and {{f:F48604}} in 2024 (SaaS Capital Growth Benchmarks 2026)[6]."
    out, dropped, _ = go(text, asked=asked, eligible=elig, question="What's typical revenue growth for bootstrapped SaaS?")
    assert "20% in 2025 and 23% in 2024" in out and not [d for d in dropped if d["action"] == "removed"]


# --- K7 --------------------------------------------------------------------------------------------------------------------------------
def test_k7_a_band_asked_earlier_in_the_conversation_is_not_a_typed_figure():
    text = "No report in the sources covers CAC payback specifically for product-led companies at $20M\u2013$50M ARR."
    out, dropped, _ = go(text, question="How does that change for product-led companies?")
    assert [d["pattern"] for d in dropped][0] == "untokened number"
    out, dropped, _ = go(text, question="How does that change for product-led companies?", history="What's a good CAC payback for a $20M-$50M company?")
    assert out == text and not dropped


# --- K8 --------------------------------------------------------------------------------------------------------------------------------
def test_k8_a_paragraph_never_opens_on_a_bare_marker():
    assert ft.clean_debris("[3]. ARR growth tracks the recurring run rate.\n\nNext.") == "ARR growth tracks the recurring run rate.\n\nNext."
    assert ft.clean_debris(":::chart\n{}\n:::") == ":::chart\n{}\n:::"


def test_k8_companion_text_goes_with_its_dropped_companion_sentence():
    diff = "ARR growth tracks the recurring run rate; revenue growth also counts non-recurring revenue and is recognised over the period."
    dropped_sentence = "SaaS Capital's 2026 survey of the {{band:48603}} band shows a median of {{f:48603}}."   # no {{m}}: dropped as a related figure
    asked = {row_ident(ROWS[47290])}
    out, dropped, _ = go(dropped_sentence + " " + diff, asked=asked, comp=[diff], question="What's typical ARR growth?")
    assert diff not in out and "companion text without its companion sentence" in [d["pattern"] for d in dropped]
    out, dropped, _ = go("Median {{m:47290}} was {{f:47290}}.[5] " + diff, asked=asked, comp=[diff], question="What's typical ARR growth?")
    assert diff in out


# --- K11, K12 ----------------------------------------------------------------------------------------------------------------------------
def test_k11_prose_names():
    for raw, want in (("gross Dollar Retention (GRR / GDR)", "gross dollar retention (GRR)"), ("CAC Ratio", "CAC ratio"),
                      ("LTV/CAC ratio", "LTV to CAC"), ("ARR growth", "ARR growth"), ("Revenue growth", "revenue growth")):
        assert ft.prose_name(raw) == want
    assert ft.metric_prose({"metric": "CAC Ratio"}) == "CAC ratio"


def test_k12_the_no_figures_fallback():
    assert ft.FALLBACK_NONE == "The reports on file don't cover this question."


# --- K2, K3: end to end through answer_question, the model stubbed with the drafts ----------------------------------------------------------------
from types import SimpleNamespace  # noqa: E402

Q276 = "What's typical S&M spend as a percent of revenue for a $50M-$100M company?"
BAD_LEAD = ("KeyBanc Capital Markets 2026 reports a median of 23% of revenue for S&M at companies above $50M ARR (2025A).[4]\n\n"
            "{{table:spend}}\n\n**What shifted**\n\n{{shifts}}")
GOOD_RETRY = RETRY_276.replace("[1]", "") + "\n\n{{table:spend}}\n\n**What shifted**\n\n{{shifts}}"


def _db14(tmp_path, keys):
    import figures_fixtures as fx
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    by_slug: dict = {}
    for k in keys:
        by_slug.setdefault(ROWS[k]["report_slug"], []).append(ROWS[k])
    for slug, rs in by_slug.items():
        fx.load_report(lib, slug, [fx.frow(source=r["source"], report=r["report"], year=r["report_year"], data_period=r["data_period"],
                                           basis=("ARR" if r["band"] else "none"), band=r["band"], segment=r["segment"], metric=r["metric"],
                                           denominator=r["denominator"], value=str(int(r["value_num"])), unit="percent",
                                           statistic=r["statistic"], n=r["n"]) for r in rs])
        for i, r in enumerate(rs, start=1):
            lib.conn.execute("UPDATE benchmark_figures SET id=? WHERE report_slug=? AND row_no=?", (r["figure_key"], slug, i))
    lib.conn.commit()
    return lib


def _seq_client(monkeypatch, texts):
    from linklib import agent
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    calls, queue = [], list(texts)

    def create(**kw):
        calls.append(kw)
        t = queue.pop(0) if len(queue) > 1 else queue[0]
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=t, citations=None)], usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    return calls


def _ask14(lib, q=Q276):
    from linklib import agent
    return agent.answer_question(lib, q, effort="standard", use_library=True, use_feed=False, use_web=False, figure_tokens=True)


def test_k2_the_draft_with_a_surviving_bottom_line_is_kept(monkeypatch, tmp_path):
    lib = _db14(tmp_path, [4781, 4782, 4783, 47814, 47815, 47816, 48422])
    calls = _seq_client(monkeypatch, [BAD_LEAD, GOOD_RETRY])
    ans = _ask14(lib)
    assert not ans.failed, ans.error
    assert len(calls) == 2
    retry = ans.prestep["retry"]
    assert retry["kept"] == "retry" and retry.get("kept_by") == "lead figure", retry
    assert "bottom quartile of 33%" in ans.text.split("\n\n")[0] and "{{" not in ans.text
    d0, d1 = ans.prestep["tokens"]["drafts"]
    assert d0["counts"]["lead_figures"] == 0 and d1["counts"]["lead_figures"] == 1


def test_k3_a_short_bottom_line_retry_before_the_fallback(monkeypatch, tmp_path):
    lib = _db14(tmp_path, [4781, 4782, 4783, 47814, 47815, 47816, 48422])
    lead = "Median {{m:4782}} at {{band:4782}} was {{f:4782}} in {{rep:4782}} ({{per:4782}})."
    calls = _seq_client(monkeypatch, [BAD_LEAD, BAD_LEAD, lead])
    ans = _ask14(lib)
    assert not ans.failed, ans.error
    assert len(calls) == 3
    p = " ".join(str(m["content"]) for m in calls[2]["messages"])
    assert "[F4782]" in p and "never type a number" in p
    first = ans.text.split("\n\n")[0]
    assert first.startswith("Median S&M expense at $50M\u2013$100M was 37%") and "table below" not in first
    lr = ans.prestep["tokens"]["lead_retry"]
    assert lr["ran"] and lr["outcome"] == "rendered" and lr["cost_usd"] > 0


def test_k3_when_the_short_retry_also_fails_the_fallback_stays(monkeypatch, tmp_path):
    lib = _db14(tmp_path, [4781, 4782, 4783, 47814, 47815, 47816, 48422])
    _seq_client(monkeypatch, [BAD_LEAD, BAD_LEAD, "A median of 99% shows up."])
    ans = _ask14(lib)
    assert ans.text.startswith((ft.FALLBACK_VISUAL, ft.FALLBACK_CHART)) and ans.prestep["tokens"]["lead_retry"]["outcome"] == "fallback kept"
    assert "99%" not in ans.text


# --- K9: "LTV to CAC" is not "CAC ratio" ----------------------------------------------------------------------------------------------------------
import figures_fixtures as fx  # noqa: E402
from linklib import answer_shape as ash, benchmark_prestep as bp, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402

REG14 = ("canonical_metric\tcard_url\tcontains\n"
         "LTV/CAC ratio\thttps://c.test/l\tContains: ltv/cac ratio, ltv to cac, ltv/cac\n"
         "CAC Ratio\thttps://c.test/c\tContains: cac ratio, blended cac ratio\n"
         "CAC Payback\thttps://c.test/p\tContains: cac payback, cac payback period\n"
         "Gross Dollar Retention (GRR / GDR)\thttps://c.test/g\tContains: gross dollar retention, grr\n"
         "Net Dollar Retention (NRR / NDR)\thttps://c.test/n\tContains: net dollar retention, nrr\n")
S14 = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}


def _lib14(tmp_path, registry=REG14):
    lib = Library(str(tmp_path / "r.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv(registry)
    lib.seed_metric_registry(reg)
    return lib


def _nosplit():
    raise RuntimeError("no splitter in tests")


def _plan(lib, q):
    return bp.plan_turn(lib, q, tier="standard", settings=S14, model="claude-sonnet-4-6", remaining_usd=None, client_factory=_nosplit)


def test_k9_ltv_to_cac_is_not_also_cac_ratio(tmp_path):
    lib = _lib14(tmp_path)
    idx = fg._load_metric_index(lib)
    found = [d["canonical"] for d in fg.detect_metrics(lib, "What's a good LTV to CAC ratio?", _index=idx)]
    assert found == ["LTV/CAC ratio"], found
    found = [d["canonical"] for d in fg.detect_metrics(lib, "What's a good CAC ratio?", _index=idx)]
    assert found == ["CAC Ratio"], found


# --- K10: quartile words follow the metric's direction -----------------------------------------------------------------------------------------
# Benchmarkit 2026 CAC ratio rows as stored (read 2026-12-19): p75 blended total population 46650 = 1.78, std.level "weak", std.statistic
# "top_quartile" by default (statistic_note quartile_by_default); p25 new-customer <$5M 46720 = 1.30, std.level "strong", std.statistic
# "bottom_quartile". So {{stat}} is right (it follows the level); only a quartile word the model TYPES can be on the wrong end.
CACR = {r["figure_key"]: r for r in [
    R(46650, BK26, "CY-25", "", "total population", "Blended CAC ratio", "$ S&M per $1 new plus expansion ARR", "p75", 1.78, n="122", unit="x",
      canon="CAC Ratio", level="weak"),
    R(46720, BK26, "CY-25", "<$5M", "", "New CAC ratio", "$ S&M per $1 new customer ARR", "p25", 1.30, n="128", unit="x", canon="CAC Ratio", level="strong"),
]}


def test_k10_stat_token_names_the_good_end_and_a_typed_quartile_word_on_the_wrong_end_is_dropped():
    assert ft.stat_prose(CACR[46650]) == "bottom quartile" and ft.stat_prose(CACR[46720]) == "top quartile"
    kw = dict(question="What's a good CAC ratio?", eligible=set(CACR), asked_idents=set(), ident_of=row_ident, cite=lambda r: 5, article_ns=set(),
              article_nums=set(), visual_follows=True)
    bad = "Benchmarkit puts the top quartile at {{f:46650}} and the bottom quartile at {{f:46720}} (lower is better)."
    out, dropped, _ = ft.render(bad, CACR, **kw)
    assert [d["pattern"] for d in dropped][0] == "quartile word on the wrong end" and "1.78" not in out
    good = "Benchmarkit puts the {{stat:46720}} at {{f:46720}} and the {{stat:46650}} at {{f:46650}} (lower is better)."
    out, dropped, _ = ft.render(good, CACR, **kw)
    assert "top quartile at 1.3x" in out and "bottom quartile at 1.78x" in out and not dropped
    right = "Benchmarkit puts the top quartile at {{f:46720}}."
    out, dropped, _ = ft.render(right, CACR, **kw)
    assert "top quartile at 1.3x" in out and not dropped


# --- K13 -----------------------------------------------------------------------------------------------------------------------------------------
def test_k13_cac_ratio_without_ltv_gets_the_related_metric_line_after_the_lead():
    assert ash.wants_cac_ratio_note("What's a good CAC ratio?") and ash.wants_cac_ratio_note("what is a typical cac ratio at $20M")
    assert not ash.wants_cac_ratio_note("What's a good LTV to CAC ratio?") and not ash.wants_cac_ratio_note("What's a good CAC ratio and LTV?")
    out = ash.insert_after_lead("The lead.\n\n:::chart\n{}\n:::", ash.CAC_RATIO_NOTE)
    assert out.split("\n\n")[:2] == ["The lead.", ash.CAC_RATIO_NOTE]
    assert ash.CAC_RATIO_NOTE.startswith("A related metric: LTV to CAC") and "if you meant" not in ash.CAC_RATIO_NOTE.lower()
    assert ash.insert_after_lead(out, ash.CAC_RATIO_NOTE) == out


def test_k13_end_to_end_through_answer_question(monkeypatch, tmp_path):
    lib = _lib14(tmp_path)
    fx.load_report(lib, "benchmarkit-saas-performance-2026", [fx.frow(source="Benchmarkit", report="Benchmarkit SaaS Performance Benchmarks 2026",
        year="2026", data_period="CY-25", basis="none", band="", segment="total population", metric="Blended CAC ratio",
        denominator="$ S&M per $1 new plus expansion ARR", value="1.30", unit="x", statistic="median", n="122")])
    lib.conn.execute("UPDATE benchmark_figures SET id=46649 WHERE report_slug='benchmarkit-saas-performance-2026'")
    lib.conn.commit()
    _seq_client(monkeypatch, ["Median {{m:46649}} was {{f:46649}} in {{rep:46649}} ({{per:46649}})."])
    ans = _ask14(lib, "What's a good CAC ratio?")
    paras = ans.text.split("\n\n")
    assert not ans.failed, ans.error
    assert paras[0].startswith("Median CAC ratio was 1.30x") and ash.CAC_RATIO_NOTE in paras[:3], paras[:3]
    _seq_client(monkeypatch, ["Median {{m:46649}} was {{f:46649}} in {{rep:46649}} ({{per:46649}})."])
    assert ash.CAC_RATIO_NOTE not in _ask14(lib, "What's a good LTV to CAC ratio?").text


# --- K14 -----------------------------------------------------------------------------------------------------------------------------------------
def _cacratio_rows():
    """Benchmarkit 2026 (CY-25, p. 17, n 122) prints the blended CAC ratio for two groups, three statistics each, as stored (read through the
    MCP on 2026-12-19): sales-led p25 1.20 (46666), median 1.46 (46667), p75 1.78 (46668); hybrid p25 0.67 (46669), median 0.86 (46670),
    p75 1.60 (46671). There is no product-led row."""
    mk = lambda seg, st, v: fx.frow(source="Benchmarkit", report="Benchmarkit SaaS Performance Benchmarks 2026", year="2026", data_period="CY-25",
                                    basis="none", band="", segment=seg, metric="Blended CAC ratio", denominator="$ S&M per $1 new plus expansion ARR",
                                    value=v, unit="x", statistic=st, n="122", page="17")
    sl, hy = "Sales-led", "Hybrid (product-led and sales-led)"
    return [mk(sl, "p25", "1.20"), mk(sl, "median", "1.46"), mk(sl, "p75", "1.78"),
            mk(hy, "p25", "0.67"), mk(hy, "median", "0.86"), mk(hy, "p75", "1.60")]


MOTION_SLICES = ("dimension\traw_name\tstd_value\tstatus\treport_slug\n"
                 "motion\tSales-led\tslg\tsafe\tbenchmarkit-saas-performance-2026\n"
                 "motion\tHybrid (product-led and sales-led)\thybrid\tsafe\tbenchmarkit-saas-performance-2026\n")


def test_k14_the_thin_pairs_are_seeded_once_and_never_overwrite(tmp_path):
    lib = _lib14(tmp_path)
    assert lib.seed_thin_companions() == {"seeded": True, "pairs": 3}
    assert lib.seed_thin_companions()["seeded"] is False
    (c,) = [x for x in lib.get_companions("CAC Payback") if x["metric"] == "CAC Ratio"]
    assert c["mode"] == "thin" and c["difference"].startswith("CAC payback is the months of gross margin")
    modes = {x["metric"]: x["mode"] for x in lib.get_companions("CAC Ratio")}
    assert modes == {"CAC Payback": "thin", "LTV/CAC ratio": "thin"}
    g = lib.get_companions("Gross Dollar Retention (GRR / GDR)")
    assert g[0]["metric"].startswith("Net Dollar Retention") and g[0]["mode"] == "thin" and "can't exceed 100%" in g[0]["difference"]
    # an edited pair stays as saved
    lib.set_companion_pair("CAC Ratio", "CAC Payback", "always", "Mine.")
    assert lib.companion_mode("CAC Payback", "CAC Ratio") == "always"
    assert [x["difference"] for x in lib.get_companions("CAC Payback") if x["metric"] == "CAC Ratio"] == ["Mine."]
    import pytest as _pt
    with _pt.raises(ValueError):
        lib.set_companion_pair("CAC Ratio", "CAC Payback", "sometimes")
    with _pt.raises(ValueError):
        lib.set_companion_pair("CAC Ratio", "Gross Dollar Retention (GRR / GDR)", "thin")


def test_k14_turn_278_thin_data_offers_the_whole_motion_split_of_cac_ratio(tmp_path):
    lib = _lib14(tmp_path)
    lib.seed_thin_companions()
    fx.load_report(lib, "benchmarkit-saas-performance-2026", _cacratio_rows())
    from linklib import standard_slices as ss
    r, _e = ss.parse_slice_tsv(MOTION_SLICES)               # production's slice_map: scoped to the report, status safe
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    ps = _plan(lib, "What's the CAC payback for product-led companies at $20M-$50M ARR?")
    comps = {c["metric"]: c for c in ps.companions}
    assert "CAC Ratio" in comps and comps["CAC Ratio"]["mode"] == "thin" and comps["CAC Ratio"]["reason"] == "thin"
    c = comps["CAC Ratio"]
    assert c["population"] == "sibling groups"
    # every group of the split, from the same report, one statistic (the median)
    med = [r for r in c["rows"] if fg.stat_of(r) == "median"]
    assert sorted((r["segment"], r["value"]) for r in med) == [("Hybrid (product-led and sales-led)", "0.86"), ("Sales-led", "1.46")]
    # round 16, item 9: the quartiles of the same cells ride with the medians so Weak, Typical and Good all show
    assert any(fg.stat_of(r) in ("p25", "p75", "bottom_quartile", "top_quartile") for r in c["rows"])
    md = ash.companion_md(ps, lambda r: 5)
    assert md.startswith("**A related metric: CAC ratio**") and "CAC payback is the months of gross margin" in md
    assert "| 1.46x |" in md and "| 0.86x |" in md and "1.46 x" not in md and "1.5x" not in md
    assert "Benchmarkit doesn't print a product-led group." in md
    # hybrid is never placed in for product-led: no row is tagged as the asked product-led group
    assert not any(r.get("asked_pop") == ("motion", "plg") for r in c["rows"])
    rec = ps.log()
    assert rec["related"][0]["pair"] == "CAC Payback|CAC Ratio" and rec["related"][0]["reason"] == "thin" and len(rec["related"][0]["rows"]) >= 4


def test_k14_enough_data_means_a_thin_pair_stays_out(tmp_path):
    lib = _lib14(tmp_path)
    lib.seed_thin_companions()
    mk = lambda src, rep, per, v: fx.frow(source=src, report=rep, year="2026", data_period=per, basis="ARR", band="$20M-$50M", segment="", metric="CAC payback",
                                           denominator="months", value=v, unit="months", statistic="median", n="40")
    fx.load_report(lib, "high-alpha-2026", [mk("High Alpha", "High Alpha SaaS Benchmarks 2026", "Q2 2026", "11")])
    fx.load_report(lib, "emergence-beyond-benchmarks-2026", [mk("Emergence Capital", "Emergence Beyond Benchmarks 2026", "CY-25", "14")])
    fx.load_report(lib, "benchmarkit-saas-performance-2026", _cacratio_rows())
    ps = _plan(lib, "What's the CAC payback at $20M-$50M ARR?")
    assert not [c for c in ps.companions if c["metric"] == "CAC Ratio"]
    assert "related" not in ps.log()


def test_k14_an_always_pair_shows_whatever_the_data(tmp_path):
    lib = _lib14(tmp_path)
    lib.seed_thin_companions()
    lib.set_companion_pair("CAC Payback", "CAC Ratio", "always")
    mk = lambda src, rep, v: fx.frow(source=src, report=rep, year="2026", data_period="CY-25", basis="ARR", band="$20M-$50M", segment="", metric="CAC payback",
                                      denominator="months", value=v, unit="months", statistic="median", n="40")
    fx.load_report(lib, "a-2026", [mk("Alpha", "Alpha Benchmarks 2026", "11")])
    fx.load_report(lib, "b-2026", [mk("Beta", "Beta Benchmarks 2026", "14")])
    fx.load_report(lib, "benchmarkit-saas-performance-2026", _cacratio_rows())
    ps = _plan(lib, "What's the CAC payback at $20M-$50M ARR?")
    c = [c for c in ps.companions if c["metric"] == "CAC Ratio"]
    assert c and c[0]["reason"] == "always"


# --- K12 chart title ---------------------------------------------------------------------------------------------------------------------------
def test_k12_chart_titles_use_the_expense_abbreviation():
    from linklib import chart_render as cr
    assert cr.canon([{"std": {"metric": "Sales & marketing expense"}}]) == "S&M expense"
    assert cr.canon([{"metric": "Research and Development expense"}]) == "R&D expense"


# --- K14 admin: the pair setting on the existing metric-registry surface of /admin/fpa-buddy/figures ---------------------------------------------------
import importlib  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture
def adm14(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SAVE_TOKEN", "savetok")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    lib = appmod._lib()
    try:
        reg, _ = fg.parse_registry_tsv(REG14)
        lib.seed_metric_registry(reg)
        lib.seed_thin_companions()
    finally:
        lib.close()
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    yield appmod, c


def test_k14_admin_page_shows_the_mode_and_saves_it_through_the_existing_route(adm14):
    appmod, c = adm14
    page = c.get("/admin/fpa-buddy/figures")
    assert page.status_code == 200
    html = page.text
    assert "Show when data is thin" in html and "Pair: CAC Payback and CAC Ratio" in html
    sec = html[html.index("Related measures</h2>"):]
    sec = sec[:sec.index("<h2", 10)] if "<h2" in sec[10:] else sec
    assert "<th style=\"padding:10px 12px;text-align:left;font-size:13px;\">Actions</th>" in sec or ">Actions</th>" in sec
    r = c.post("/admin/fpa-buddy/figures/related-measures", data={"canonical_metric": "CAC Payback", "pair": "CAC Ratio", "mode": "always",
                                                              "difference": "Edited text."})
    assert r.status_code == 200
    lib = appmod._lib()
    try:
        assert lib.companion_mode("CAC Payback", "CAC Ratio") == "always"
        assert [x["difference"] for x in lib.get_companions("CAC Payback") if x["metric"] == "CAC Ratio"] == ["Edited text."]
    finally:
        lib.close()
    bad = c.post("/admin/fpa-buddy/figures/related-measures", data={"canonical_metric": "CAC Payback", "pair": "Net Dollar Retention (NRR / NDR)", "mode": "thin"})
    assert bad.status_code == 400


def test_a_ratio_prints_without_a_space_before_the_unit():
    from linklib import table_render as trm
    assert trm.value_text({"value": "1.46", "unit": "x"}) == "1.46x" and trm.value_text({"value": "37", "unit": "percent"}) == "37%"
    assert trm.value_text({"value": "11", "unit": "months"}) == "11 months"


def test_a_multiple_has_no_space_before_the_x_in_prose_tables_and_the_related_metric_block(tmp_path):
    """Brian, 2026-12-19: charts may round for display; prose, tables and blocks print the stored value, and a multiple reads "1.46x"."""
    # prose: a figure token
    row = R(46667, BK26, "CY-25", "", "Sales-led", "Blended CAC ratio", "$ S&M per $1 new plus expansion ARR", "median", 1.46, n="122", unit="x", canon="CAC Ratio")
    out, dropped, _ = ft.render("Median {{m:46667}} was {{f:46667}} in {{rep:46667}}.", {46667: row}, question="What's a good CAC ratio?", eligible={46667},
                                asked_idents=set(), ident_of=row_ident, cite=lambda r: 1, article_ns=set(), article_nums=set(), visual_follows=True)
    assert "1.46x" in out and "1.46 x" not in out and not dropped
    # a table cell
    from linklib import table_render as trm
    assert trm.value_text(row) == "1.46x"
    # the related-metric block
    lib = _lib14(tmp_path)
    lib.seed_thin_companions()
    fx.load_report(lib, "benchmarkit-saas-performance-2026", _cacratio_rows())
    from linklib import standard_slices as ss
    r, _e = ss.parse_slice_tsv(MOTION_SLICES)
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    md = ash.companion_md(_plan(lib, "What's the CAC payback for product-led companies at $20M-$50M ARR?"), lambda r: 5)
    assert "| 1.46x |" in md and "| 0.86x |" in md and " x |" not in md
