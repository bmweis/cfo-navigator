"""Round 15: code writes every figure sentence (setting buddy_code_lead).

Fixtures are stored rows read from production through the CFO Navigator MCP on 2026-12-19 and 2026-12-20, one row at a time, each with its
real figure id (tests/code_lead_rows.py). No stand-in ids remain."""
import sys
import pathlib

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib import code_lead as cl
from code_lead_rows import (row, HA_ARR, BM_ALL, MOTION, HA_MED, HA_GOOD, HA_WEAK, EMG_TOP, MM_CAC, ICONIQ_MED, ICONIQ_HIGH, MM_SMB, MM_MID, MM_ENT, GRR)

N = {"high-alpha-2026": 1, "emergence-beyond-benchmarks-2025": 2, "mm-benchmarking-1q26": 3, "iconiq-state-of-gtm-2026": 1,
     "mm-annual-planning-bible-2027": 2, "benchmarkit-saas-performance-2025": 4, "benchmarkit-saas-performance-2026": 4, "emergence-beyond-benchmarks-2026": 2}


def cite(r):
    return N.get(r["report_slug"], 9)


def comp(rows, elig, q, band="", metric="CAC payback", **kw):
    return cl.compose(rows, set(elig), asked_band=band, question=q, metric_name=metric, cite=cite, **kw)


# --- bottom-line rules --------------------------------------------------------------------------------------------------------------------

def test_279_full_sentences_levels_and_a_different_definition():
    rec = comp([HA_MED, HA_GOOD, HA_WEAK, EMG_TOP, MM_CAC], {46529, 46530, 46531, 34699}, "What's a typical CAC payback for a $20M-$50M company?", "$20-50M")
    assert rec["sentences"][0] == ("The median CAC payback at $20-50M was 11 months in Q2 2026, per High Alpha.[1] "
                                   "Its top quartile was 8 months and its bottom quartile 21 months.[1]")
    assert rec["sentences"][1] == ("The median CAC payback for $25-50M companies was 37 months (LTM through May 2026), per Mostly Metrics.[3] "
                                     "It measures CAC payback as LTM S&M plus COGS, divided by new ARR, times 12.[3] $25-50M is the nearest printed band.[3]")
    assert 47878 not in rec["ids"]               # Emergence prints no median, so it cannot be sentence 2
    assert ":" not in rec["sentences"][0] and ";" not in rec["sentences"][0]


def test_282_no_exact_band_is_labelled_inline_not_announced():
    r = HA_ARR
    rec = comp([r], {46451}, "What's typical ARR growth for a $10M-$20M company?", "$10-20M", metric="ARR growth")
    assert rec["sentences"][0] == ("The median ARR growth for $5-20M companies was 40% in Q2 2026, per High Alpha.[1] "
                                     "$5-20M is a wider band that includes $10-20M.[1]")
    assert "exactly" not in rec["sentences"][0]


def test_283_segmented_rows_list_the_printed_groups_and_the_heuristic_follows_the_chart():
    rec = comp([ICONIQ_MED, ICONIQ_HIGH, MM_SMB, MM_MID, MM_ENT], set(), "What's a good pipeline coverage ratio?", metric="pipeline coverage")
    s = rec["sentences"][0]
    assert "3.6x for medium/low AI adopters (AI not fully embedded in GTM)" in s and "3.9x for high AI adopters (AI fully embedded in GTM)" in s
    assert rec["ids"][:2] == [24515, 24516]
    assert rec["after_chart"] and "planning heuristic" in rec["after_chart"][0] and ("rule of " + "thumb") not in rec["after_chart"][0]


def test_287_pricing_split_missing_then_a_same_report_size_range():
    rec = comp(GRR, set(), "What's typical gross dollar retention for usage-based pricing companies?", metric="gross dollar retention")
    assert rec["sentences"][0] == "No report on file splits gross dollar retention (GRR) by pricing model."
    assert "the median gross dollar retention (GRR) runs from 89% at $1-5M to 93% at $20-50M in Q2 2026, per High Alpha." in rec["sentences"][1]
    assert "the chart below" not in " ".join(rec["sentences"])


def test_290_no_motion_split_then_the_all_company_sentence():
    rec = comp([HA_MED, HA_GOOD, HA_WEAK], {46529, 46530, 46531}, "How does that change for product-led companies?", "$20-50M")
    assert rec["sentences"][0] == "No report on file splits CAC payback by sales motion."
    assert rec["sentences"][1].startswith("For all companies, the median CAC payback at $20-50M was 11 months")


def test_286_no_stage_line_then_the_all_company_sentence():
    b = BM_ALL[1]                               # 47347: Benchmarkit 2026, CY-25, total population, median 1.0
    rec = comp([b], {47347}, "What's a typical burn multiple for a growth-stage company?", metric="burn multiple")
    assert rec["sentences"][0] == "No report on file splits burn multiple by company stage."
    assert rec["sentences"][1].startswith("For all companies, the median burn multiple was 1.0x in 2025, per Benchmarkit.")
    assert "weak" not in rec["sentences"][1]


def test_289_no_rows_says_so_and_names_no_related_number():
    rec = comp([], set(), "What's a good LTV to CAC ratio?", metric="LTV to CAC")
    assert rec["sentences"] == ["No report on file prints LTV to CAC figures."]


def test_288_exact_band_older_edition_beats_a_containing_band_from_a_newer_report():
    old_exact = row(4782, "benchmarkit-saas-performance-2025", "Benchmarkit", "2025", "CY-24", "$50-100M", "", "S&M expense", "Sales and marketing expense",
                    "percent of revenue", "median", 37, "%", "median", "typical")
    new_contain = row(47815, "emergence-beyond-benchmarks-2026", "Emergence", "2026", "Q4 2025", "$20M-$100M", "", "S&M expense", "Sales and marketing expense",
                      "percent of revenue", "median", 41, "%", "median", "typical")
    rec = comp([new_contain, old_exact], {4782, 47815}, "What's typical S&M spend as a percent of revenue for a $50M-$100M company?", "$50-100M", metric="S&M")
    assert rec["sentences"][0].startswith("The median S&M expense at $50-100M was 37% in 2024, per Benchmarkit.")
    assert "$20-100M is a wider band that includes $50-100M." in rec["sentences"][1]


def test_284_comparison_sentence_from_the_chart_rows():
    # KeyBanc AI x Software Benchmark 2026, ARR growth medians (2025A): bootstrapped 24 (id 48269), VC 25 (48266), PE / Control 7 (48268);
    # Minority / Growth 13 (48267) is a pooled stand-in, not one of the asked groups.
    spec = {"kind": "pop", "unit": "%", "groups": ["bootstrapped", "VC-backed", "PE-backed"], "slugs": ["kbcm-2026"],
            "rows": [{"label": "KeyBanc AI x Software Benchmark \u00b7 2025A", "slug": "kbcm-2026", "dots": [
                {"base": "bootstrapped", "v": 24.0}, {"base": "VC", "v": 25.0}, {"base": "PE / Control", "v": 7.0}]}]}
    rec = comp([], set(), "How does ARR growth compare for bootstrapped vs VC-backed vs PE-backed companies?", metric="ARR growth",
               group_spec=spec, cite_slug=lambda s: 5)
    assert rec["sentences"] == ["ARR growth was 24% for bootstrapped, 25% for VC, and 7% for PE / Control in 2025, per KeyBanc AI x Software Benchmark.[5]"]


# --- the context filter ----------------------------------------------------------------------------------------------------------------------
ART = ("Many folks run around thinking, we need 3.0x pipeline coverage at all times! We need to start the quarter with 3.0x pipeline coverage which is "
       "not a bad rule of "
       "thumb. As it turns out, 3.0x to-go coverage is likely an excessively high bar as you get further into the quarter. "
       "To-go coverage has dropped from 3.2x to 2.2x during the first 9 weeks of the quarter.")   # Kellblog, article 3358 (excerpt)
MMTEXT = "pipeline coverage heuristic by segment SMB 2.0x shorter cycles fewer deals slip mid-market 2.5x enterprise 3.0x big slow deals slip the most"


def keep(text, texts=None, marks=(), band=""):
    return cl.filter_context(text, question="What's a good pipeline coverage ratio?", asked_band=band, source_texts=texts or {}, report_markers=set(marks))


def test_citation_fit_scores_calibrate_the_threshold():
    good = "A flat 3.0x coverage target becomes an excessively high bar late in the quarter, so to-go coverage matters more."
    wrong = "The to-go coverage was 2.2x late in the quarter and an excessively high bar for week 12."
    assert cl.fit_score(good, ART) >= 0.5 > cl.FIT_MIN > cl.fit_score(wrong, MMTEXT)
    assert cl.FIT_MIN == 0.40


def test_283_to_go_sentence_passes_against_the_article_and_fails_against_the_report():
    s = "A flat 3.0x coverage target becomes an excessively high bar late in the quarter, so to-go coverage matters more.[4]"
    kept, dropped = keep(s, {4: ART})
    assert kept == [s]
    kept, dropped = keep(s.replace("[4]", "[2]"), {2: MMTEXT}, marks={2})
    assert not kept and "code-written" in dropped[0]["reason"]


def test_a_number_the_source_lacks_is_dropped():
    kept, dropped = keep("Coverage of 4.5x is the usual bar in the quarter.[4]", {4: ART})
    assert not kept and dropped[0]["reason"].startswith("number not in the cited source")


@pytest.mark.parametrize("s,why", [
    ("Hybrid companies run higher coverage than product-led ones.[4]", "unasked group"),
    ("Coverage runs high because deals slip.[4]", "causal"),
    ("The figures were excluded per lookup instructions.[4]", "internal wording"),
    ("Coverage of 3.0x is the bar at $50-100M.[4]", "band other than the asked"),
    ("Coverage is a bar late in the quarter.", "exactly one citation"),
])
def test_context_drop_reasons(s, why):
    kept, dropped = keep(s, {4: ART})
    assert not kept and why in dropped[0]["reason"]


def test_287_battery_sentence_cannot_ride_a_high_alpha_report_marker():
    kept, dropped = keep("Battery Ventures' State of the Open Cloud report cites 90% GDR as a long-term operating target.[1]", {}, marks={1})
    assert not kept


def test_at_most_two_context_sentences_survive():
    s = " ".join(["Coverage of 3.0x is a planning heuristic to start the quarter.[4]"] * 3)
    kept, dropped = keep(s, {4: ART})
    assert len(kept) == 2 and dropped[-1]["reason"] == "over the two-sentence limit"


# --- putting it into an answer ---------------------------------------------------------------------------------------------------------------
def test_apply_replaces_the_lead_and_moves_context_after_the_chart():
    text = ("The figures that answer this are in the chart below.\n\nCoverage of 3.0x is a planning heuristic to start the quarter.[4] Hybrid is best.[4]\n\n"
            ":::chart\n{}\n:::\n\n::: See the numbers\nx\n:::")
    rec = {"sentences": ["No report on file prints X figures."], "after_chart": [], "ids": [], "rules": ["no rows"]}
    out, info = cl.apply(text, rec, question="q", asked_band="", source_texts={4: ART}, report_markers=set())
    parts = out.split("\n\n")
    assert parts[0] == "No report on file prints X figures."
    assert parts[1].startswith(":::chart") and parts[2].startswith("Coverage of 3.0x")
    # round 18, item 1: with "no rows" the model's own first paragraph is a context candidate too, so its (uncited) sentence is the first drop
    assert info["context_kept"] and any(d["reason"].startswith("names an unasked group") for d in info["context_dropped"])


def test_290_real_motion_rows_list_the_printed_groups_and_never_pick_one():
    """Benchmarkit 2026 blended CAC ratio, ids 46666 to 46671: the report prints sales-led and hybrid, nothing for product-led. The
    sales-led rows are not lead-eligible for a product-led question, so the bottom line is the printed-groups sentence."""
    rec = comp(MOTION, set(), "How does CAC ratio compare for product-led companies?", metric="CAC ratio")
    assert rec["sentences"] == ["The median CAC ratio was 1.46x for sales-led companies and 0.86x for hybrid (product-led and sales-led) companies, per Benchmarkit.[4]"]
    assert rec["rules"] == ["segmented groups"]
