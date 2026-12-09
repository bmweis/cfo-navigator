"""FP&A Buddy: two bugs from the 2026-12-08 morning rerun (ask_questions ids 156 to 158). Publishers and figures are invented;
the shapes are the ones the live answers had."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import answer_shape as ash, chart_render as cr  # noqa: E402
from tests.test_answer_redesign import row  # noqa: E402


# --- 1. the range chart does not stop at two reports when none is exact ----------------------------------------------

def _gm(slug, name, period, band, vals, bucket="", segment=""):
    rows = [row(slug, name, period=period, band=band, stat=st, value=str(v), metric="Gross Margin", segment=segment,
                match="adjacent_band", denom="percent of revenue")
            for st, v in zip(("bottom_quartile", "median", "top_quartile"), vals)]
    for r in rows:
        r["std"] = dict(r["std"], size_bucket=bucket)
    return rows


def _live():
    return (_gm("ic", "ICONIQ", "Q1 2026", "<$100M", (60, 70, 78))
            + _gm("em", "Emergence", "CY-25", "$20M-$100M", (68, 74, 80))
            + _gm("mm", "Mostly Metrics", "May 2026", "$25M-$50M", (66, 77, 88), bucket="$20-50M", segment="private"))


def test_a_report_in_the_asked_bucket_is_charted_and_first_though_every_row_is_adjacent():
    spec = cr.range_spec(_live(), "$20-50M")
    labels = [r["label"] for r in spec["rows"]]
    assert labels[0].startswith("Mostly Metrics"), labels
    assert len(labels) == 3, labels


def test_adjacent_reports_fill_to_the_cap_not_to_two():
    extra = _gm("x1", "Alpha Co", "2025", "$10-30M", (50, 60, 70)) + _gm("x2", "Beta Co", "2024", "$40-90M", (50, 60, 70))
    spec = cr.range_spec(_live() + extra, "$20-50M")
    assert len(spec["rows"]) == cr.RANGE_ROWS_MAX == 4
    assert spec["rows"][0]["label"].startswith("Mostly Metrics")


def test_a_narrow_band_beats_a_wide_one_at_equal_overlap():
    narrow = _gm("n", "Narrow Co", "2026", "$20M-$50M", (1, 2, 3))[0]
    wide = _gm("w", "Wide Co", "2026", "$20M-$100M", (1, 2, 3))[0]
    assert cr._band_pref(narrow, "$20-50M") < cr._band_pref(wide, "$20-50M")


# --- 2. a digest is named by its report ----------------------------------------------------------------------------

LAB = {"org": "High Alpha (digest)", "work": "High Alpha SaaS Benchmarks Report 2025 (digest: CAC payback rule of 40 and fundraising)",
       "year": "2025", "kind": "report"}


def test_a_digest_is_named_by_its_report_through_the_article_id():
    c = {"n": 1, "article_id": 77, "url": "https://x.test/ha?digest=cac-payback-rule-of-40-and-fundraising", "label": LAB}
    assert ash.citation_name(c, {"ha-2025": "High Alpha SaaS Benchmarks 2025"},
                             {77: "High Alpha SaaS Benchmarks 2025"}) == "High Alpha SaaS Benchmarks 2025"


def test_an_unmapped_digest_is_shown_without_the_digest_tag():
    c = {"n": 1, "url": "https://x.test/ha?digest=cac-payback", "label": LAB}
    nm = ash.citation_name(c)
    assert nm == "High Alpha SaaS Benchmarks Report 2025" and "digest" not in nm.lower()


def test_a_digest_with_a_report_slug_parameter_still_resolves():
    c = {"n": 1, "url": "https://x.test/d?digest=bk-2025", "label": LAB}
    assert ash.citation_name(c, {"bk-2025": "Benchmarkit 2025"}) == "Benchmarkit 2025"
