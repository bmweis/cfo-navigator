"""Turn 266 (2026-12-18, first live figure-token turn): the model copied the prompt's "F" prefix into its tokens ({{f:F46529}}), nothing
parsed, every sentence was "kept plain" and 14 raw tokens reached the reader. The two drafts below are turn 266's `tokens.raw` and
`tokens.retry_raw`, and the rows are the stored rows the turn sent, read through the read-only MCP on 2026-12-18 (benchmark_figures
ids 46529-46531, 47878, 46600-46602, 46628, 46640, 34699). Only the report display names and the std fields are set by hand."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figure_tokens as ft  # noqa: E402
from linklib.figure_source import row_ident  # noqa: E402
from test_figure_tokens import R, HA, EM, BK26  # noqa: E402

MM = ("mm-benchmarking-1q26", "Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", "2026")
CAC = "CAC Payback"
HAD = "months of subscription gross margin"
ROWS = {r["figure_key"]: r for r in [
    R(46529, HA, "Q2 2026", "$20-50M", "", "CAC payback", HAD, "median", 11, unit="months", canon=CAC),
    R(46530, HA, "Q2 2026", "$20-50M", "", "CAC payback", HAD, "p25", 8, unit="months", canon=CAC, level="strong"),
    R(46531, HA, "Q2 2026", "$20-50M", "", "CAC payback", HAD, "p75", 21, unit="months", canon=CAC, level="weak"),
    R(47878, EM, "CY-24", "$20M-$50M", "", "CAC payback period", "months", "top quartile", 12, unit="months", canon=CAC, level="strong"),
    R(46601, BK26, "CY-25", "", "total population", "CAC payback period", "months", "median", 16, n="198", unit="months", canon=CAC),
    R(46600, BK26, "CY-25", "", "total population", "CAC payback period", "months", "p25", 10, n="198", unit="months", canon=CAC, level="strong"),
    R(46602, BK26, "CY-25", "", "total population", "CAC payback period", "months", "p75", 24, n="198", unit="months", canon=CAC, level="weak"),
    R(46628, BK26, "CY-25", "ACV <$5K", "", "CAC payback period", "months", "median", 11, n="198", unit="months", canon=CAC),
    R(46640, BK26, "CY-25", "ACV $50K-$100K", "", "CAC payback period", "months", "median", 22, n="198", unit="months", canon=CAC),
    R(34699, MM, "LTM through May 2026", "$25M-$50M", "private", "CAC Payback", "[(LTM S&M + COGS) / new ARR] x 12", "median", 37,
      unit="months", canon=CAC),
]}
LEAD = {46529, 46530, 46531, 47878}
QUESTION = "What's a typical CAC payback for a $20M-$50M company?"

RAW = ("At $20M\u2013$50M ARR, the reports give a wide spread depending on methodology\u2014High Alpha's median sits at {{f:F46529}} ({{per:F46529}}), "
       "while Emergence puts the top quartile at {{f:F47878}} for CY-24, both measured in months of gross margin recovery.\n\n"
       "High Alpha SaaS Benchmarks 2026 reports a median {{m:F46529}} of {{f:F46529}} at {{band:F46529}}, with the top quartile at {{f:F46530}} and "
       "the bottom quartile at {{f:F46531}} ({{per:F46529}}); shorter is better here.[1] Emergence Beyond Benchmarks 2025 puts the top quartile "
       "for the same band at {{f:F47878}} for {{per:F47878}}.[2] Benchmarkit SaaS Performance Benchmarks 2026 has no size-band figure for "
       "$20M\u2013$50M, but across its full population (all sizes, CY-25) the median is {{f:F46601}}, the top quartile {{f:F46600}}, and the "
       "bottom quartile {{f:F46602}} (no size band stated).[3] Within Benchmarkit's ACV cuts, {{m:F46628}} runs from {{f:F46628}} at "
       "{{band:F46628}} up to {{f:F46640}} at {{band:F46640}} ({{per:F46628}})\u2014ACV is the clearest in-report driver.[3]\n\n"
       "The two computed shifts move in opposite directions: High Alpha's $20\u201350M median fell from 20 months (Q2 2025) to {{f:F46529}} "
       "(Q2 2026), while Mostly Metrics' $25\u201350M median rose from 21 months (LTM July 2025) to {{f:F34699}} (LTM May 2026). Mostly Metrics "
       "notes that some of the shift in its cohort reflects sample mix, as a broader group filled out the survey, though it says most of the "
       "move is real.[4] The two reports point in opposite directions for the same period, so no single trend can be stated.")
RETRY_RAW = ("Median CAC payback at $20M\u2013$50M ARR was {{f:F46529}} in {{per:F46529}}, with the top quartile at {{f:F46530}} and the bottom "
             "quartile at {{f:F46531}} (High Alpha SaaS Benchmarks 2026; shorter is better).[1]\n\n"
             "High Alpha SaaS Benchmarks 2026 reports those figures at {{band:F46529}} for {{per:F46529}}.[1] Emergence Beyond Benchmarks 2025 puts "
             "the top quartile for the same band at {{f:F47878}} for {{per:F47878}}.[2] Benchmarkit SaaS Performance Benchmarks 2026 has no "
             "size-band cut for $20M\u2013$50M; across its full population (all sizes, CY-25) the median is {{f:F46601}}, the top quartile "
             "{{f:F46600}}, and the bottom quartile {{f:F46602}}.[3] Within Benchmarkit's ACV cuts, median payback runs from {{f:F46628}} at "
             "{{band:F46628}} up to {{f:F46640}} at {{band:F46640}} for {{per:F46628}}\u2014payback rises with ACV across that range.[3]\n\n"
             "The two computed shifts move in opposite directions: High Alpha's $20\u201350M median fell from 20 months (Q2 2025) to {{f:F46529}} "
             "(Q2 2026), while Mostly Metrics' $25\u201350M median rose from 21 months (LTM July 2025) to {{f:F34699}} (LTM May 2026). Mostly "
             "Metrics notes that some of the shift reflects sample mix, as a broader cohort filled out the survey, though it says most of the "
             "move is real.[4] The two reports point in opposite directions for the same period, so no single directional trend can be stated.")


def cite(row):
    return {"high-alpha-2026": 1, "emergence-beyond-benchmarks-2026": 2, "benchmarkit-saas-performance-2026": 3, "mm-benchmarking-1q26": 4}.get(row["report_slug"])


def go(text, visual=True, chart=True, question=QUESTION, eligible=None, rows=None):
    return ft.render(text, rows or ROWS, question=question, eligible=LEAD if eligible is None else eligible, asked_idents={row_ident(ROWS[46529])},
                     ident_of=row_ident, cite=cite, article_ns={4}, article_nums=set(), visual_follows=visual, chart_follows=chart)


def pats(dropped):
    return [d["pattern"] for d in dropped]


def test_turn_266_raw_draft_renders_with_no_raw_token_and_a_real_lead():
    out, dropped, counts = go(RAW)
    assert "{{" not in out and "}}" not in out, out
    lead = out.split("\n\n")[0]
    assert "11 months" in lead and "12 months" in lead, lead
    assert counts["tokens"] > 10
    # the sentence that types the shift's old value is dropped and recorded; the count-free sentence is kept
    assert "shift value typed" in pats(dropped)
    assert "The two reports point in opposite directions for the same period, so no single trend can be stated." in out
    assert "untokened count" not in pats(dropped)


def test_turn_266_retry_draft_renders_the_same_way():
    out, dropped, counts = go(RETRY_RAW)
    assert "{{" not in out and "}}" not in out, out
    assert out.startswith("Median CAC payback at $20M\u2013$50M ARR was 11 months in Q2 2026"), out
    assert "shift value typed" in pats(dropped)
    assert "so no single directional trend can be stated." in out
    assert "untokened count" not in pats(dropped)


def test_the_key_renders_with_or_without_the_prefix():
    a, _, _ = go("Median CAC payback was {{f:F46529}} at {{band:F46529}}.", eligible={46529})
    b, _, _ = go("Median CAC payback was {{f:46529}} at {{band:46529}}.", eligible={46529})
    assert a == b and "11 months" in a and "{{" not in a, (a, b)


def test_an_unparsed_token_never_reaches_the_reader():
    out, dropped, _ = go("Median CAC payback was {{x:46529}}.\n\nThe median is {{f:}} in {{per:abc}}.\n\nA plain sentence stays.", visual=True, chart=False)
    assert "{{" not in out and "}}" not in out, out
    assert "A plain sentence stays." in out
    assert pats(dropped).count("unparsed token") == 2, dropped
    assert ft.FALLBACK_VISUAL in out                     # the bottom line emptied and a table follows


def test_the_final_guard_drops_what_is_left_and_uses_the_fallback():
    out, dropped = ft.guard_unrendered("Median is {{f:99}}.\n\n:::chart\n{}\n:::\n\nKept.\n\n{{table:spend}}", visual_follows=True, chart_follows=True)
    assert "{{" not in out and "Kept." in out and ":::chart" in out, out      # a leftover placeholder is a failed render too
    assert out.startswith(ft.FALLBACK_CHART), out
    assert pats(dropped) == ["unparsed token", "unparsed token", "bottom line emptied"], dropped


def test_the_count_rule_strips_a_count_used_as_a_figure_and_nothing_else():
    for bad in ("Three of five reports put it above 20%.", "In 4 of 5 surveys the median is higher.", "Two of the three reports agree."):
        out, dropped, _ = go(bad + "\n\nPlain.")
        assert "untokened count" in pats(dropped), bad
    for ok in ("The two reports point in opposite directions for the same period, so no single trend can be stated.",
               "Both surveys measure it differently.", "Each report names its own sample."):
        out, dropped, _ = go(ok + "\n\nPlain.")
        assert "untokened count" not in pats(dropped) and ok in out, ok


def test_numbers_inside_a_token_are_not_untokened_numbers():
    out, dropped, _ = go("Median {{m:F46529}} was {{f:F46529}} at {{band:F46529}}.", eligible={46529})
    assert "untokened number" not in pats(dropped) and "11 months" in out


# --- end to end through answer_question ----------------------------------------------------------------------------------------------------------------
def test_end_to_end_a_prefixed_key_renders(monkeypatch, tmp_path):
    from test_figure_tokens import _db, _client, _ask
    lib = _db(tmp_path, [48422, 48426, 47815, 4782])
    _client(monkeypatch, "Median {{m:F48422}} was {{f:F48422}} at {{band:F48422}} in {{rep:F48422}}.")
    ans = _ask(lib, "What's typical S&M spend as a percent of revenue for a company above $50M ARR?")
    assert not ans.failed, ans.error
    assert ans.text.startswith("Median S&M expense was 34% above $50M in KeyBanc"), ans.text
    assert "{{" not in ans.text and ans.prestep["tokens"]["drafts"][0]["counts"]["tokens"] == 4


def test_end_to_end_a_failed_render_never_returns_a_raw_token(monkeypatch, tmp_path):
    from test_figure_tokens import _db, _client, _ask
    lib = _db(tmp_path, [48422, 48426, 47815, 4782])
    _client(monkeypatch, "Median is {{f:F48422}}.\n\nA plain sentence stays.")

    def boom(*a, **k):
        raise RuntimeError("render broke")
    monkeypatch.setattr(ft, "render", boom)
    ans = _ask(lib, "What's typical S&M spend as a percent of revenue for a company above $50M ARR?")
    assert not ans.failed, ans.error
    assert "{{" not in ans.text and "}}" not in ans.text, ans.text
    assert "A plain sentence stays." in ans.text
    assert any(d["pattern"] == "unparsed token" for d in ans.stripped), ans.stripped
    assert ans.prestep["tokens"]["guard"], ans.prestep["tokens"]


def test_token_drops_reach_stripped_json_not_just_the_tokens_record(monkeypatch, tmp_path):
    """Turn 266's shape: the draft's shift sentence retypes 20 and 21 months. The drop is in `stripped` (stripped_json), beside the
    other strips, and also in prestep_json.tokens."""
    import figures_fixtures as fx
    import test_figure_tokens as tft
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    by_slug: dict = {}
    for k in (46529, 46530, 46531, 47878):
        by_slug.setdefault(ROWS[k]["report_slug"], []).append(ROWS[k])
    for slug, rs in by_slug.items():
        fx.load_report(lib, slug, [fx.frow(source=r["source"], report=r["report"], year=r["report_year"], data_period=r["data_period"],
                                           basis="ARR", band=r["band"], segment=r["segment"], metric=r["metric"], denominator=r["denominator"],
                                           value=str(int(r["value_num"])), unit="months", statistic=r["statistic"], n=r["n"]) for r in rs])
        for i, r in enumerate(rs, start=1):
            lib.conn.execute("UPDATE benchmark_figures SET id=? WHERE report_slug=? AND row_no=?", (r["figure_key"], slug, i))
    lib.conn.commit()
    draft = ("Median CAC payback at $20M\u2013$50M ARR was {{f:F46529}} in {{per:F46529}}.\n\n"
             "The shift: High Alpha's $25\u201350M median rose from 21 months (Q2 2025) to {{f:F46529}} (Q2 2026).")
    tft._client(monkeypatch, draft)
    ans = tft._ask(lib, QUESTION)
    assert not ans.failed, ans.error
    assert "{{" not in ans.text, ans.text
    assert "rose from 21 months" not in ans.text
    assert any(d.get("pattern") == "shift value typed" for d in ans.stripped), ans.stripped
    assert any(d.get("pattern") == "shift value typed" for dr in ans.prestep["tokens"]["drafts"] for d in dr["dropped"])
