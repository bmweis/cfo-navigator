"""FP&A Buddy: three bugs from the live rerun after #835 (ask_questions ids 150 to 155). Publishers and figures are
invented; the shapes are the ones the live answers had."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import answer_shape as ash, chart_render as cr  # noqa: E402
from tests.test_answer_redesign import row  # noqa: E402


# --- 1. the sources line never prints a dict -----------------------------------------------------------------------

def test_an_article_citation_is_named_publisher_and_title():
    c = {"n": 3, "url": "https://x.test/a", "title": "t",
         "label": {"org": "SaaStr", "work": "Why NRR matters", "year": "2025", "kind": "article"}}
    nm = ash.citation_name(c)
    assert nm.startswith("SaaStr, ") and "Why NRR matters" in nm and "{" not in nm


def test_a_digest_citation_is_named_by_the_reports_display_name():
    c = {"n": 1, "url": "https://bmweis.com/d?digest=bk-2025",
         "label": {"org": "Benchmarkit (digest)", "work": "Benchmarkit 2025 digest: gross margin", "year": "2025", "kind": "report"}}
    assert ash.citation_name(c, {"bk-2025": "Benchmarkit SaaS Performance Benchmarks 2025"}) == "Benchmarkit SaaS Performance Benchmarks 2025"


def test_no_rendered_sources_line_contains_a_dict():
    from linklib import table_render as tr  # noqa: F401
    labs = [{"org": "High Alpha (digest)", "work": "High Alpha 2025 (digest)", "year": "2025", "kind": "report"},
            {"org": "SaaStr", "work": "NRR", "year": "", "kind": "article"}]
    cites = [{"n": i + 1, "url": "https://x.test/%d" % i, "title": "t", "label": lab} for i, lab in enumerate(labs)]
    extra = [(c["n"], ash.citation_name(c)) for c in cites]
    out = ash.sources_block([], lambda r: None, set(), extra)
    assert "[1]" in out and "[2]" in out and "{" not in out and "'org'" not in out


# --- 2. an unstated denominator is compatible with any definition ---------------------------------------------------

def _g(slug, name, period, denom, std_den=None, band="$20-50M", v="70"):
    r = row(slug, name, period=period, band=band, value=v, metric="Gross Margin", denom=denom)
    if std_den:
        r["std"] = dict(r["std"], denominator=std_den)
    return r


def test_a_not_stated_denominator_shares_a_chart_with_any_group():
    rows = [_g("a", "Alpha Co", "2025", "percent of revenue", "pct_revenue"),
            _g("b", "Beta Co", "2025", "percent of revenue", "pct_revenue"),
            _g("i", "Iconic", "2026", "percent of revenue (denominator not stated)")]
    kept, dropped = cr.one_definition(rows)
    assert dropped == [] and len(kept) == 3


def test_two_known_standard_denominators_still_split_and_the_newest_report_wins():
    rows = [_g("a", "Alpha Co", "2024", "x", "pct_prior_arr"), _g("b", "Beta Co", "2024", "x", "pct_prior_arr"),
            _g("c", "Gamma Co", "2026", "y", "pct_arr")]
    kept, dropped = cr.one_definition(rows)
    assert [r["report_slug"] for r in kept] == ["c"] and dropped == ["Alpha Co", "Beta Co"]


def test_the_larger_group_wins_when_the_newest_report_ties():
    rows = [_g("a", "Alpha Co", "2026", "x", "pct_prior_arr"), _g("b", "Beta Co", "2026", "x", "pct_prior_arr"),
            _g("c", "Gamma Co", "2026", "y", "pct_arr")]
    kept, _ = cr.one_definition(rows)
    assert {r["report_slug"] for r in kept} == {"a", "b"}


# --- 3. a report's best band for the ask ---------------------------------------------------------------------------

def test_the_report_band_in_the_asked_bucket_beats_an_adjacent_band():
    def mm(band, v):
        return [row("mm", "Mostly Metrics", period="May 2026", band=band, stat=st, value=str(x), metric="Gross Margin",
                    segment="private", match="adjacent_band", denom="percent of revenue")
                for st, x in zip(("bottom_quartile", "median", "top_quartile"), v)]
    low, hit = mm("$5-25M", (62, 75, 86)), mm("$25-50M", (66, 77, 88))
    for r in low:
        r["std"] = dict(r["std"], size_bucket="")
    for r in hit:
        r["std"] = dict(r["std"], size_bucket="$20-50M")
    other = [row("ha", "High Alpha", period="Q2 2026", band="$20-50M", value="74", metric="Gross Margin", denom="percent of revenue")]
    spec = cr.range_spec(low + hit + other, "$20-50M")
    mrow = next(r for r in spec["rows"] if r["label"].startswith("Mostly Metrics"))
    assert (mrow["lo"], mrow["mid"], mrow["hi"]) == (66.0, 77.0, 88.0)


def test_among_adjacent_bands_the_larger_overlap_wins():
    a = [row("mm", "Mostly Metrics", period="2026", band="$5-25M", value="70", metric="Gross Margin", match="adjacent_band", denom="percent of revenue")]
    b = [row("mm", "Mostly Metrics", period="2026", band="$10-20M", value="60", metric="Gross Margin", match="adjacent_band", denom="percent of revenue")]
    for r in a + b:
        r["std"] = dict(r["std"], size_bucket="")
    assert cr._band_pref(a[0], "$20-50M") < cr._band_pref(b[0], "$20-50M")
