"""Round 16: code-written lead fixes from test run 5 (turns 291 to 302). Real stored rows with their real figure ids
(tests/code_lead_rows.py, plus 34764 read from turn 291's own lead). Pure composer tests; no model call."""
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib import code_lead as cl
from code_lead_rows import (row, HA_MED, HA_GOOD, HA_WEAK, MM_CAC, BM_ALL, BM_ICONIQ, BM_MM)

N = {"high-alpha-2026": 1, "mm-benchmarking-1q26": 3, "benchmarkit-saas-performance-2026": 4, "benchmarkit-saas-performance-2025": 4,
     "iconiq-state-of-scaling-2026": 5}
cite = lambda r: N.get(r["report_slug"], 9)


def comp(rows, elig, q, band="", metric="CAC payback"):
    return cl.compose(rows, set(elig), asked_band=band, question=q, metric_name=metric, cite=cite)


# 291: Mostly Metrics' ACV "$100K+" row (id 34764, median 36 months) is a price tier, not a company size
MM_ACV = row(34764, "mm-benchmarking-1q26", "Mostly Metrics", "2026", "LTM through May 2026", "$100K+", "private", "CAC payback", "CAC Payback",
             "[(LTM S&M + COGS) / new ARR] x 12", "median", 36, "months", "median", "typical", band_basis="ACV")
Q291 = "What's a typical CAC payback for a $20M-$50M company?"


def test_291_a_size_question_never_takes_an_acv_band():
    rec = comp([HA_MED, HA_GOOD, HA_WEAK, MM_CAC, MM_ACV], {46529, 46530, 46531, 34699, 34764}, Q291, "$20-50M")
    assert "$100K" not in " ".join(rec["sentences"]) and 34764 not in rec["ids"]
    assert rec["sentences"][1].startswith("Mostly Metrics, which measures it as S&M plus COGS divided by new ARR, puts the median at 37 months")


def test_band_overlap_ranks_by_closeness_and_caps_open_ends():
    ab = {"lo": 20e6, "hi": 50e6}
    close = cl.band_overlap({"lo": 25e6, "hi": 50e6}, ab)
    wide = cl.band_overlap({"lo": 0.0, "hi": 100e6}, ab)
    assert close > wide                                     # a $25-50M band beats "<$100M" (292)
    assert cl.band_overlap({"lo": 50e6, "hi": float("inf")}, ab) == 0.0
    assert cl.band_overlap(ab, ab) == 1.0


def test_292_a_wider_band_is_named_in_words():
    wide = row(25322, "iconiq-state-of-scaling-2026", "ICONIQ", "2026", "2026 (through Q2)", "<$100M", "", "Burn multiple", "Burn Multiple",
               "FCF / net new ARR", "median", 2.2, "x", "median", "typical")
    rec = comp([wide], {25322}, "What's a typical burn multiple for a $20M-$50M company?", "$20-50M", metric="burn multiple")
    assert "a wider band that includes $20-50M" in rec["sentences"][0]


def test_a_definition_clause_needs_a_stated_basis_on_both_rows():
    assert not cl.states_basis("percent of revenue denominator not stated")
    assert not cl.states_basis("percent of prior ARR window not defined")
    assert not cl.states_basis("") and cl.states_basis("[(LTM S&M + COGS) / new ARR] x 12")
    a = dict(HA_MED, denominator="months")
    b = dict(MM_CAC, denominator="percent of revenue denominator not stated")
    assert not cl._different_definition(a, b)


def test_period_text_never_nests_parentheses():
    assert cl.period_text("2026 (through Q2)") == "2026, through Q2"
    sents = []
    for ask in ("$20-50M", ""):
        sents += comp([BM_ICONIQ, BM_MM] + list(BM_ALL), {25322, 34712, 47346, 47347, 47348}, "burn multiple?", ask, "burn multiple")["sentences"]
    for s in sents:
        assert not re.search(r"\([^()]*\(", s), s


def test_older_edition_lead_says_so():
    old = row(4782, "benchmarkit-saas-performance-2025", "Benchmarkit", "2025", "CY-24", "$50-100M", "", "S&M expense", "S&M",
              "percent of revenue", "median", 37, "%", "median", "typical", older_edition=True)
    rec = comp([old], {4782}, "typical S&M for a $50M-$100M company?", "$50-100M", metric="S&M")
    assert rec["sentences"][0].startswith("Benchmarkit's 2025 edition (CY-24, the newest that prints $50-100M) puts the median S&M")


def test_298_an_all_size_row_beats_a_size_range():
    rec = comp(list(BM_ALL) + [BM_MM], set(), "What's a typical burn multiple for a seed-stage company?", "", "burn multiple")
    assert rec["sentences"][0] == "No report on file splits burn multiple by company stage."
    assert rec["sentences"][1].startswith("For all companies, Benchmarkit's median burn multiple was 1.0x in CY-25")
    assert "runs from" not in " ".join(rec["sentences"])


def test_302_a_no_split_line_is_followed_by_a_figure_sentence():
    rec = comp([HA_MED, HA_GOOD, HA_WEAK], set(), "How does that change for product-led companies?", "$20-50M")
    assert rec["sentences"][0] == "No report on file splits CAC payback by sales motion."
    assert len(rec["sentences"]) >= 2 and rec["sentences"][1].startswith("For all companies, High Alpha's median CAC payback at $20-50M was 11 months")


def test_301_no_rows_still_gets_the_no_report_line():
    rec = comp([], set(), "What's a good LTV to CAC ratio?", "", "LTV to CAC")
    assert rec["sentences"] == ["No report on file prints LTV to CAC figures."]


def _ctx(s, **kw):
    kept, dropped = cl.filter_context(s, question=kw.pop("q", "What's typical GRR?"), asked_band="", source_texts={7: "gross dollar retention consumption easy customers scale back"},
                                      report_markers=set(), metric_name=kw.pop("metric_name", "gross dollar retention"), related=())
    return kept, dropped


def test_299_since_and_as_a_result_are_causal():
    _, d = _ctx("Retention is lower since consumption is easy for customers to scale back.[7]")
    assert d and d[0]["reason"].startswith("causal claim")
    for w in ("as a result", "because of", "thanks to", "owing to"):
        _, d = _ctx(f"Churn is higher {w} contract terms.[7]")
        assert d and d[0]["reason"].startswith("causal claim"), w


def test_299_a_sentence_about_another_metric_is_dropped():
    _, d = _ctx("Net dollar retention for usage-based companies is easy to scale back.[7]")
    assert d and d[0]["reason"].startswith("other metric")
    kept, _ = _ctx("Gross dollar retention depends on consumption easy customers scale back.[7]")
    assert kept


def test_302_block_headings_use_prose_case():
    from types import SimpleNamespace
    from linklib import answer_shape as sh
    ps = SimpleNamespace(companions=[{"metric": "CAC Ratio", "mode": "thin", "rows": [row(46670, "benchmarkit-saas-performance-2026", "Benchmarkit", "2026", "CY-25", "", "Hybrid", "Blended CAC ratio", "CAC Ratio", "$ S&M per $1 new plus expansion ARR", "median", 0.86, "x", "median", "typical")]}], companion_patterns=[])
    md = sh.companion_md(ps, lambda r: 4)
    assert "**A related metric: CAC ratio**" in md and "CAC Ratio**" not in md
