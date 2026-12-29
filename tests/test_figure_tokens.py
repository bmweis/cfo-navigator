"""Figure tokens (2026-12-18, Phase 2): Buddy never types a benchmark figure.

Every fixture row is a REAL stored row, read through the read-only MCP on 2026-12-17 and 2026-12-18, with its real figure key:
  ARR growth      47290 Benchmarkit 2026 $5M-$20M median 26 (CY-25) | 48193 KeyBanc 2026 $10M-$25M median 25 (2025A) | 46451 High Alpha 2026 $5-20M median 40
  Revenue growth  48566 SaaS Capital 2026 $10 - $20 Million median 22 | 48601 overall 2025 22 | 48602 overall 2024 25 | 48603 bootstrapped 2025 20
                  48604 bootstrapped 2024 23 | 48605 equity-backed 2025 25
  S&M             48422 KeyBanc 2026 >$50M median 34 | 47815 Emergence 2026 $20M-$100M median 41 | 4782 Benchmarkit 2025 $50M-$100M median 37 | 46472 High Alpha 2026 >$50M 32
  R&D             48426 KeyBanc 2026 >$50M median 23 | 47826 / 47827 / 47828 Emergence 2026 $20M-$100M p25 23 / median 39 / p75 66
Where a field was not read (a std level, a family key) it is set by hand and marked in a comment."""
import json
import os
import sys
from types import SimpleNamespace


sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figure_tokens as ft  # noqa: E402
from linklib.figure_source import row_ident  # noqa: E402

SC = ("saas-capital-growth-benchmarks-2026", "SaaS Capital", "SaaS Capital Growth Benchmarks 2026", "2026")
BK26 = ("benchmarkit-saas-performance-2026", "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2026", "2026")
BK25 = ("benchmarkit-saas-performance-2025", "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2025", "2025")
KB = ("kbcm-2026", "KeyBanc Capital Markets", "KeyBanc AI x Software Benchmark 2026", "2026")
EM = ("emergence-beyond-benchmarks-2026", "Emergence Capital", "Emergence Beyond Benchmarks 2026", "2026")
HA = ("high-alpha-2026", "High Alpha", "High Alpha SaaS Benchmarks 2026", "2026")


def R(key, rep, period, band, seg, metric, den, stat, val, n="", unit="%", level="typical", basis_group="", pop=None, **kw):
    r = {"figure_key": key, "report_slug": rep[0], "source": rep[1], "report": rep[2], "report_year": rep[3], "report_named": True,
         "data_period": period, "band": band, "segment": seg, "metric": metric, "denominator": den, "statistic": stat,
         "value": str(val), "value_num": float(val), "unit": unit, "n": n, "match": "exact", "basis_group": basis_group,
         "other_basis": False, "band_context": False, "family_key": "series: " + rep[1].lower(), "asked_pop": pop,
         "std": {"metric": kw.pop("canon", ""), "statistic": stat, "level": level, "cohort": "", "ownership": ""}}
    r.update(kw)
    return r


ROWS = {r["figure_key"]: r for r in [
    R(47290, BK26, "CY-25", "$5M-$20M", "", "ARR growth rate", "percent year over year", "median", 26, canon="ARR growth"),
    R(48193, KB, "2025A", "$10M-$25M", "", "ARR growth", "", "median", 25, canon="ARR growth"),
    R(46451, HA, "Q2 2026", "$5-20M", "", "year-over-year growth rate", "percent change in ARR, Q2 2026 vs Q2 2025", "median", 40, canon="ARR growth"),
    R(48566, SC, "2025", "$10 - $20 Million", "All", "revenue growth", "year-over-year revenue growth", "median", 22, canon="Revenue growth"),
    R(48601, SC, "2025", "", "", "revenue growth", "year-over-year revenue growth", "median", 22, canon="Revenue growth"),
    R(48602, SC, "2024", "", "", "revenue growth", "year-over-year revenue growth", "median", 25, canon="Revenue growth", period_gap=1),
    R(48603, SC, "2025", "", "Bootstrapped", "revenue growth", "year-over-year revenue growth", "median", 20, canon="Revenue growth", pop=("ownership", "bootstrapped")),
    R(48604, SC, "2024", "", "Bootstrapped", "revenue growth", "year-over-year revenue growth", "median", 23, canon="Revenue growth", pop=("ownership", "bootstrapped"), period_gap=1),
    R(48605, SC, "2025", "", "Equity-backed", "revenue growth", "year-over-year revenue growth", "median", 25, canon="Revenue growth"),
    R(48422, KB, "2025A", ">$50M", "", "sales & marketing expense", "percent of revenue", "median", 34, n="14", basis_group="revenue"),
    R(47815, EM, "Q4 2025", "$20M-$100M", "", "S&M expense", "percent of revenue", "median", 41, basis_group="revenue"),
    R(4782, BK25, "CY-24", "$50M-$100M", "", "S&M expense", "percent of GAAP revenue", "median", 37, n="157", basis_group="revenue", older_edition=True),
    R(46472, HA, "Q2 2026", "Greater than $50M", "", "sales and marketing spend", "percent of ending ARR", "median", 32, basis_group="arr"),
    R(48426, KB, "2025A", ">$50M", "", "research & development expense", "percent of revenue", "median", 23, n="14", basis_group="revenue"),
    R(47826, EM, "Q4 2025", "$20M-$100M", "", "R&D expense", "percent of revenue", "p25", 23, basis_group="revenue", level="strong"),   # level set by hand: lower spend = good end
    R(47827, EM, "Q4 2025", "$20M-$100M", "", "R&D expense", "percent of revenue", "median", 39, basis_group="revenue"),
    R(47828, EM, "Q4 2025", "$20M-$100M", "", "R&D expense", "percent of revenue", "p75", 66, basis_group="revenue", level="weak"),    # level set by hand
]}


def cite(row):
    return {"benchmarkit-saas-performance-2026": 1, "kbcm-2026": 2, "saas-capital-growth-benchmarks-2026": 3, "emergence-beyond-benchmarks-2026": 4,
            "benchmarkit-saas-performance-2025": 5, "high-alpha-2026": 6}.get(row["report_slug"])


def go(text, question="", eligible=None, asked=None, article_ns=(), article_nums=(), visual=True):
    return ft.render(text, ROWS, question=question, eligible=set(ROWS) if eligible is None else eligible, asked_idents=asked or set(),
                     ident_of=row_ident, cite=cite, article_ns=set(article_ns), article_nums=set(article_nums), visual_follows=visual)


def reasons(dropped):
    return [d["pattern"] for d in dropped]


# --- the three worked examples, rendered -------------------------------------------------------------------------------------------------------------
def test_turn_254_the_revenue_growth_figure_cannot_be_stated_as_arr_growth():
    asked = {row_ident(ROWS[47290])}
    ok = "Median {{m:47290}} at {{band:47290}} was {{f:47290}} in {{rep:47290}} and {{f:48193}} at {{band:48193}} in {{rep:48193}}."
    out, dropped, _ = go(ok, asked=asked)
    assert out == ("Median ARR growth at $5M\u2013$20M was 26% in Benchmarkit SaaS Performance Benchmarks 2026 and 25% at $10M\u2013$25M "
                   "in KeyBanc AI x Software Benchmark 2026.[1][2]") and not dropped
    # run 2: SaaS Capital's revenue growth (22, 39) written into the ARR growth sentence. Same row, no metric name of its own: dropped.
    bad = "Median ARR growth at $10M\u2013$20M ran {{f:47290}} to {{f:48566}}."
    out, dropped, _ = go(bad, asked=asked, eligible=set(ROWS), question="What is typical ARR growth for a $10M-$20M company?")
    assert reasons(dropped)[0] in ("range of mismatched figures", "related measure's figure without its metric name") and "22" not in out
    # and with only the revenue row, the related measure needs its own metric name
    out, dropped, _ = go("ARR growth ran {{f:48566}} at $10M\u2013$20M.", asked=asked, question="ARR growth for $10M-$20M")
    assert reasons(dropped)[0] == "related measure's figure without its metric name"
    out, dropped, _ = go("SaaS Capital's {{m:48566}}, a related measure, was {{f:48566}}.", asked=asked)
    assert out == "SaaS Capital's revenue growth, a related measure, was 22%.[3]" and not dropped


def test_turn_257_a_2024_figure_cannot_carry_a_2025_label():
    # run 2: "20% in 2025, versus 25% for the overall market": 25 is the 2024 overall figure (48602), 22 the 2025 one (48601).
    good = "{{stat:48603}} {{m:48603}} for bootstrapped companies was {{f:48603}} in {{per:48603}}, against {{f:48601}} for all companies in {{per:48601}}."
    out, dropped, _ = go(good)
    assert out == "Median revenue growth for bootstrapped companies was 20% in 2025, against 22% for all companies in 2025.[3]" and not dropped
    typed = "Median revenue growth for bootstrapped companies was 20% in 2025, versus 25% for the overall market.[3]"
    out, dropped, _ = go(typed)
    assert reasons(dropped)[0] == "untokened number" and "25%" not in out
    # the 2024 figure with its own period reads 2024
    out, _, _ = go("Overall {{m:48602}} was {{f:48602}} in {{per:48602}}.")
    assert out == "Overall revenue growth was 25% in 2024.[3]"


def test_turn_260_an_r_and_d_key_cannot_be_written_as_s_and_m():
    asked = {row_ident(ROWS[48422])}
    good = "{{stat:48422}} {{m:48422}} was {{f:48422}} at {{band:48422}} in {{rep:48422}}, and {{f:47815}} at {{band:47815}} in {{rep:47815}}."
    out, dropped, _ = go(good, asked=asked)
    assert out == ("Median S&M expense was 34% above $50M in KeyBanc AI x Software Benchmark 2026, and 41% at $20M\u2013$100M in "
                   "Emergence Beyond Benchmarks 2026.[2][4]") and not dropped
    # run 2: "23%" (R&D, 48426) as the KeyBanc S&M median, and "39%" (R&D, 47827) as Emergence's S&M median
    for sent in ("KeyBanc puts median S&M at {{f:48426}} above $50M.", "Emergence puts the S&M median at {{f:47827}}."):
        out, dropped, _ = go(sent, asked=asked, question="S&M for a $50M-$100M company")
        assert reasons(dropped)[0] in ("expense-line word beside another line's figure", "related measure's figure without its metric name") and not out.strip().startswith("KeyBanc puts")
    # the R&D row under its own metric name is fine
    out, dropped, _ = go("Median {{m:48426}} was {{f:48426}}.", asked=asked)
    assert out == "Median R&D expense was 23%.[2]" and not dropped


# --- the rules, one example each -----------------------------------------------------------------------------------------------------------------
def test_dropped_range_mismatched_statistics_and_bands():
    out, dropped, _ = go("R&D ran {{f:47826}} to {{f:47827}}.")                         # p25 against median
    assert reasons(dropped)[0] == "range of mismatched figures" and "23" not in out
    out, dropped, _ = go("Median {{m:48422}} ran {{f:48422}} to {{f:47815}}.")          # two bands, one metric and statistic: split by label
    assert reasons(dropped) == ["range split by label"] and out == (
        "Median S&M expense ran 34% (above $50M, 2025A) and 41% ($20M\u2013$100M, Q4 2025).[2][4]")
    out, dropped, _ = go("Median {{m:47827}} ran {{f:47827}} to {{f:48566}}.")          # another metric: still dropped
    assert reasons(dropped)[0] == "range of mismatched figures"
    out, dropped, _ = go("Overall {{m:48601}} ran {{f:48602}} to {{f:48601}}.")          # one band, two periods: split with the periods
    assert reasons(dropped) == ["range split by label"] and out == "Overall revenue growth ran 25% (2024) and 22% (2025).[3]"
    out, dropped, _ = go("Median {{m:47827}} ran {{f:47827}} to {{f:47828}}.")          # median against p75
    assert reasons(dropped)[0] == "range of mismatched figures"


def test_dropped_untokened_number_and_what_stays():
    out, dropped, _ = go("Median S&M was 34% above $50M.")
    assert reasons(dropped)[0] == "untokened number"
    keep = "Q2 2026 data in the 2025A column, n=14, the top 10 companies, and the $20M asked in the question."
    out, dropped, _ = go(keep, question="What is typical for a $20M company?")
    assert not dropped and out == keep
    out, dropped, _ = go("Three of five reports agree on this order.")
    assert reasons(dropped)[0] == "untokened count"
    out, dropped, _ = go("Median {{m:48422}} was {{f:48422}}, in two of the reports.")
    assert reasons(dropped)[0] == "untokened count"


def test_article_number_kept_only_when_the_sentence_cites_that_article():
    # LTV to CAC (turns 249 and 261) is article text, not a stored row: 3 is in the article, so a sentence citing the article keeps it
    t = "A healthy LTV to CAC runs about 3 to 1 in the post.[7]"
    out, dropped, _ = go(t, article_ns={7}, article_nums={3.0, 1.0})
    assert out == t and not dropped
    out, dropped, _ = go("A healthy LTV to CAC runs about 3 to 1.", article_ns={7}, article_nums={3.0, 1.0})      # no article marker: dropped
    assert reasons(dropped)[0] == "untokened number"
    out, dropped, _ = go("A healthy LTV to CAC runs about 5 to 1 in the post.[7]", article_ns={7}, article_nums={3.0, 1.0})   # not in the article
    assert reasons(dropped)[0] == "untokened number"


def test_unknown_key_drops_the_sentence():
    out, dropped, _ = go("Median {{m:99999}} was {{f:99999}}.\n\nKept paragraph with no figure.")
    assert reasons(dropped)[:1] == ["unknown figure key"] and "Kept paragraph" in out


def test_lead_row_not_eligible_only_in_the_bottom_line():
    # 48602 is the 2024 period of a report whose newest period is 2025; the lead may not use it, a later paragraph may
    eligible = set(ROWS) - {48602}
    text = "Overall {{m:48602}} was {{f:48602}}.\n\nIn the prior period, overall {{m:48602}} was {{f:48602}} in {{per:48602}}."
    out, dropped, _ = go(text, eligible=eligible)
    assert [d["pattern"] for d in dropped][:2] == ["lead row not eligible", "bottom line emptied"]
    assert out.startswith(ft.FALLBACK_VISUAL) and "prior period" in out and "25%" in out
    out, dropped, _ = go(text, eligible=eligible, visual=False)
    assert out.startswith(ft.FALLBACK_NONE)


def test_lead_eligibility_from_the_rows():
    rows = [ROWS[k] for k in (48603, 48604, 48601, 48602, 4782, 48422, 47815, 46472)]
    # bootstrapped asked: only the asked group's newest period; the 2024 figure and the all-company rows are out
    # K6 (round 14): an earlier period of the same eligible series (48604, 2024) is eligible too; the all-company rows are still out
    assert ft.lead_eligible(rows, {row_ident(ROWS[48603])}, set(), set(), row_ident, True) == {48603, 48604}
    # no population asked: all-company rows only, newest data period of the report
    assert ft.lead_eligible(rows, {row_ident(ROWS[48603])}, set(), set(), row_ident, False) == {48601, 48602}
    # a companion, a size-context row and an estimate never lead
    est = dict(ROWS[48422], figure_key=1, data_period="2026E", statistic="median")
    ctx = dict(ROWS[48422], figure_key=2, band_context=True, match="adjacent_band")
    assert ft.lead_eligible([est, ctx], set(), set(), set(), row_ident, False) == set()
    assert ft.lead_eligible([ROWS[48566]], {"m:other"}, set(), set(), row_ident, False) == set()
    assert ft.lead_eligible([ROWS[48566]], set(), {row_ident(ROWS[48566])}, set(), row_ident, False) == set()


def test_natural_band_and_statistic_words():
    assert ft.band_prose(">$50M") == "above $50M" and ft.band_prose("Greater than $50M") == "above $50M"
    assert ft.band_prose("<$5M") == "under $5M" and ft.band_prose("$5-20M") == "$5M\u2013$20M" and ft.band_prose("$50M+") == "$50M and above"
    assert ft.band_prose("") == "all sizes" and ft.band_prose("$10 - $20 Million") == "$10M\u2013$20M"
    assert ft.stat_prose(ROWS[47827]) == "median"
    assert ft.stat_prose(ROWS[47826]) == "top quartile" and ft.stat_prose(ROWS[47828]) == "bottom quartile"
    assert "best" not in ft.stat_prose(ROWS[47826]) + ft.stat_prose(ROWS[47828])
    # a shorter payback is better: the p25 figure is the good end, still "top quartile"
    cac = R(1, HA, "Q2 2026", "$20-50M", "", "CAC Payback", "months", "p25", 8, unit=" months", level="strong")
    assert ft.stat_prose(cac) == "top quartile"


def test_the_prompt_prefix_and_the_per_turn_mode():
    ft.begin(False)
    assert ft.prefix(ROWS[48422]) == "" and not ft.is_on()
    ft.begin(True)
    assert ft.prefix(ROWS[48422]) == "[F48422] " and ft.shown() == {48422}
    ft.begin(False)
    assert ft.shown() == set()                      # a new turn never inherits the last turn's keys


def test_markers_come_from_the_tokens_rows_one_per_report():
    out, _, _ = go("{{f:48422}} and {{f:48426}} are both {{rep:48422}} figures.[5][1]")
    assert out.endswith("figures.[2]") and "[5]" not in out and "[1]" not in out
    out, _, _ = go("{{f:47815}} against {{f:48422}}.[3]")
    assert out.endswith("[4][2]")


# --- end to end through the answer path ---------------------------------------------------------------------------------------------------------------
def _db(tmp_path, keys):
    import figures_fixtures as fx
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    by_slug: dict = {}
    for k in keys:
        by_slug.setdefault(ROWS[k]["report_slug"], []).append(ROWS[k])
    for slug, rs in by_slug.items():
        rows = [fx.frow(source=r["source"], report=r["report"], year=r["report_year"], data_period=r["data_period"],
                        basis=("ARR" if r["band"] else "none"), band=r["band"], segment=r["segment"], metric=r["metric"],
                        denominator=r["denominator"], value=str(int(r["value_num"])), unit="percent", statistic=r["statistic"], n=r["n"]) for r in rs]
        fx.load_report(lib, slug, rows)
        for i, r in enumerate(rs, start=1):
            lib.conn.execute("UPDATE benchmark_figures SET id=? WHERE report_slug=? AND row_no=?", (r["figure_key"], slug, i))
    lib.conn.commit()
    return lib


def _client(monkeypatch, first):
    from linklib import agent
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    calls = []

    def create(**kw):
        calls.append(kw)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=first, citations=None)], usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    return calls


def _ask(lib, q, tokens=True):
    from linklib import agent
    return agent.answer_question(lib, q, effort="standard", use_library=True, use_feed=False, use_web=False, figure_tokens=tokens)


def _prompt_text(call):
    parts = []
    for m in call["messages"]:
        c = m["content"]
        for b in (c if isinstance(c, list) else [{"type": "text", "text": c}]):
            parts.append(str((b.get("source") or {}).get("data") if b.get("type") == "document" else b.get("text", "")))
    return "\n".join(parts)


def test_end_to_end_turn_260_tokens_render_and_the_record_is_stored(monkeypatch, tmp_path):
    lib = _db(tmp_path, [48422, 48426, 47815, 47827, 4782])
    draft = ("Median {{m:48422}} was {{f:48422}} at {{band:48422}} in {{rep:48422}}.\n\n"
             "Emergence puts median S&M at {{f:47827}}.\n\nA 99% claim with no token.")
    calls = _client(monkeypatch, draft)
    ans = _ask(lib, "What's typical S&M spend as a percent of revenue for a $50M-$100M company?")
    assert not ans.failed, ans.error
    p = _prompt_text(calls[0])
    assert "[F48422]" in p and "[F47815]" in p and "LEAD ROWS" in p and "Figure tokens (this turn)" in str(calls[0]["system"])
    assert ans.text.startswith("Median S&M expense was 34% above $50M in KeyBanc")      # ">$50M" reads as prose, not as typed; no "at" before it
    assert "99%" not in ans.text and "Emergence puts median S&M" not in ans.text           # untokened number, and R&D key under an S&M word
    rec = ans.prestep["tokens"]
    assert rec["mode"] == "on" and rec["raw"] == draft and 48422 in rec["lead_rows"]
    dropped = [d["pattern"] for dr in rec["drafts"] for d in dr["dropped"]]
    assert "untokened number" in dropped and "unknown figure key" in dropped     # F47827 (R&D) was never shown in an S&M turn
    assert "figure tokens: sentence repair off" in json.dumps(ans.prestep.get("retry") or {}) or not (ans.prestep.get("retry") or {}).get("repairs")


# --- review fixes: "at above", the ampersand, the fallback wording ------------------------------------------------------------------------------------
def test_a_band_that_reads_above_or_under_drops_the_preceding_at_or_in():
    out, _, _ = go("{{m:48422}} was {{f:48422}} at {{band:48422}}.")
    assert "at above" not in out and out == "S&M expense was 34% above $50M.[2]"
    out, _, _ = go("{{m:48422}} was {{f:48422}} in {{band:48422}}.")
    assert out == "S&M expense was 34% above $50M.[2]"
    # a range band keeps its "at"
    out, _, _ = go("{{m:47815}} was {{f:47815}} at {{band:47815}}.")
    assert out == "S&M expense was 41% at $20M\u2013$100M.[4]"
    assert ft.band_prose("<$5M") == "under $5M" and "at" not in ft._AT_BAND.sub("", "at under $5M").split()


def test_the_metric_name_never_carries_a_bare_ampersand():
    from linklib import voice_review as vr
    # one form for every expense line: the abbreviation, all three on the voice allowlist
    for k, want in ((48422, "S&M expense"), (48426, "R&D expense"), (47815, "S&M expense")):
        got = ft.metric_prose(ROWS[k])
        assert got == want and got.split()[0] in vr.AMPERSAND_ACRONYMS
    assert ft.metric_prose({"metric": "General & Administrative expense"}) == "G&A expense" and "G&A" in vr.AMPERSAND_ACRONYMS
    assert ft.metric_prose({"metric": "Sales &amp; Marketing expense"}) == "S&M expense"
    assert ft.metric_prose({"metric": "Customer success & support"}) == "customer success and support"   # K11: prose case; a sentence start capitalises it
    out, _, _ = go("Median {{m:48422}} was {{f:48422}}.")
    assert "sales & marketing" not in out.lower()
    assert not vr.typography_findings_plain(out) if hasattr(vr, "typography_findings_plain") else True


def test_the_fallback_sentence_says_chart_or_table_and_drops_stored():
    assert ft.FALLBACK_CHART == "The figures that answer this are in the chart below."
    assert ft.FALLBACK_VISUAL == "The figures that answer this are in the table below."
    out, _, _ = ft.render("Wait, 99% stated.", ROWS, question="", eligible=set(), asked_idents=set(), ident_of=row_ident, cite=cite,
                          article_ns=set(), article_nums=set(), visual_follows=True, chart_follows=True)
    assert out.startswith(ft.FALLBACK_CHART)
    out, d, _ = ft.render("Wait, 99% stated.", ROWS, question="", eligible=set(), asked_idents=set(), ident_of=row_ident, cite=cite,
                          article_ns=set(), article_nums=set(), visual_follows=True)
    assert out.startswith(ft.FALLBACK_VISUAL) and "table below" in d[-1]["action"]


def test_end_to_end_tokens_off_is_unchanged(monkeypatch, tmp_path):
    lib = _db(tmp_path, [48422, 47815])
    calls = _client(monkeypatch, "Median S&M was 34% above $50M in KeyBanc.[1]")
    ans = _ask(lib, "What's typical S&M spend as a percent of revenue for a company above $50M ARR?", tokens=False)
    assert not ans.failed, ans.error
    assert "[F48422]" not in _prompt_text(calls[0]) and "Figure tokens (this turn)" not in str(calls[0]["system"])
    assert ans.prestep["tokens"] == {"mode": "off"} and "34%" in ans.text


def test_end_to_end_an_emptied_bottom_line_gets_the_fallback_when_a_table_follows(monkeypatch, tmp_path):
    lib = _db(tmp_path, [48422, 47815, 4782])
    _client(monkeypatch, "Median S&M was 34% above $50M.\n\n{{table:spend}}")
    ans = _ask(lib, "What's typical S&M spend as a percent of revenue for a company above $50M ARR?")
    assert not ans.failed, ans.error
    assert ans.text.startswith((ft.FALLBACK_VISUAL, ft.FALLBACK_CHART))    # a chart is drawn here, so the chart wording
    assert ans.text.startswith(ft.FALLBACK_CHART)


# --- the setting and the MCP path -----------------------------------------------------------------------------------------------------------------
def test_mode_follows_the_setting_alone(tmp_path):
    from linklib.db import Library
    lib = Library(str(tmp_path / "m.db"))
    admin = lib.create_user("boss", "pw-long-enough-1", role="admin")
    member = lib.create_user("pal", "pw-long-enough-2", role="member")
    assert not ft.mode_for(lib, admin) and not ft.mode_for(lib, member)           # off by default
    lib.set_setting(ft.SETTING_KEY, "1")
    assert ft.mode_for(lib, admin) and ft.mode_for(lib, member) and ft.mode_for(lib, None)
    lib.set_setting(ft.SETTING_KEY, "0")
    assert not ft.mode_for(lib, admin) and not ft.mode_for(lib, member) and not ft.mode_for(lib, None)


def test_an_mcp_ask_fpa_buddy_call_gets_token_mode_for_any_role(monkeypatch, tmp_path):
    """webapp.mcp_qa calls run_ask, which reads the setting per turn: an admin's and a member's call both reach
    answer_question with figure_tokens=True when it is on, and neither does when it is off."""
    from linklib.db import Library
    from webapp import ask_orchestrator as ao
    lib = Library(str(tmp_path / "q.db"))
    lib.seed_voice_prompts()
    admin = lib.create_user("boss", "pw-long-enough-1", role="admin")
    member = lib.create_user("pal", "pw-long-enough-2", role="member")
    lib.set_setting(ft.SETTING_KEY, "1")
    seen = []

    def fake(lib_, question, **kw):
        from linklib.agent import Answer
        seen.append(kw.get("figure_tokens", False))
        return Answer(text="ok", model="stub-model")
    import linklib.agent as _agent
    monkeypatch.setattr(_agent, "answer_question", fake)
    ao.run_ask(lib, admin, "What's typical ARR growth?")
    ao.run_ask(lib, member, "What's typical ARR growth?")
    assert seen == [True, True]
    lib.set_setting(ft.SETTING_KEY, "0")
    ao.run_ask(lib, admin, "What's typical ARR growth?")
    ao.run_ask(lib, member, "What's typical ARR growth?")
    assert seen == [True, True, False, False]


def test_the_admin_switch_saves_and_is_admin_only(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "a.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib
    import webapp.app as app_mod
    importlib.reload(app_mod)
    c = TestClient(app_mod.app)
    assert c.post("/admin/system/ai/tokens/save", json={"enabled": True}).status_code == 401
    assert c.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False).status_code in (200, 302, 303)
    assert c.post("/admin/system/ai/tokens/save", json={"enabled": True}).json() == {"ok": True}
    from linklib.db import Library
    assert Library(str(tmp_path / "a.db")).get_setting(ft.SETTING_KEY) == "1"
    page = c.get("/admin/system/ai").text
    assert "Figure tokens" in page and "for admin turns" not in page and 'id="tokens-enabled" checked' in page
