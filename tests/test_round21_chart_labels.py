"""Round 21 follow-up (2026-12-28, Brian's review of #889): a chart row records a page only from the stored row it draws, matched on
report, value AND its own label (the band or group as printed). Report and value alone is the value-only match #888 removed from
prose (KeyBanc's false p. 12). Two rows that still tie record no page.

Fixtures: Mostly Metrics May 2026 CAC Payback, row 34698 as stored ($5M-$25M, median 28, "p. 16"); the twin at $25M-$50M with the
SAME value on another page is invented (key 990001, "p. 9") because production holds no such pair in the turns checked."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.dirname(__file__))
from linklib import page_tags as pt  # noqa: E402
from test_page_tags import row, MM  # noqa: E402
from test_round21_rider import _cites  # noqa: E402

MMDEN = "[(LTM S&M + COGS) / new ARR] x 12"
SMALL = row(34698, *MM, "LTM through May 2026", "$5M-$25M", "CAC Payback", MMDEN, "other", 28, "p. 16", segment="private")
TWIN = row(990001, *MM, "LTM through May 2026", "$25M-$50M", "CAC Payback", MMDEN, "other", 28, "p. 9", segment="private")
# As in the rider tests, "See the numbers" would print these rows and record their pages itself, which hides the chart's effect;
# the metric is renamed to one no table prints, so only the chart can record a page.
SMALL, TWIN = (dict(r, metric="Win rate", denominator="percent of opportunities") for r in (SMALL, TWIN))


def _spec(label):
    return {"kind": "range", "title": "CAC payback", "unit": "months", "dir": "lower", "slugs": [MM[0]],
            "rows": [{"label": label, "lo": None, "mid": 28.0, "hi": None, "hl": True}], "ops": []}


def _pages(label, rows):
    """The page a chart alone records: record_chart through the real cite, then finalize on the answer holding the block (no table
    here, so nothing else records a page)."""
    from linklib import chart_render
    cites, cite = _cites(rows)
    spec = _spec(label)
    block = chart_render.block(spec)
    pt.record_chart(cite, spec, block, rows)
    pt.finalize(cites, "Lead.\n\n" + block, rows, cite)
    return cites[0].get("pages") if cites else None


def test_same_value_at_two_bands_records_only_the_drawn_bands_page():
    assert _pages("Mostly Metrics · LTM through May 2026 · $5M-$25M", [SMALL, TWIN]) == ["16"]
    assert _pages("Mostly Metrics · LTM through May 2026 · $25M-$50M", [SMALL, TWIN]) == ["9"]


def test_a_tie_the_label_cannot_break_records_no_page():
    assert _pages("Mostly Metrics", [SMALL, TWIN]) is None


def test_a_single_candidate_with_no_band_in_the_label_still_records_its_page():
    assert _pages("Mostly Metrics", [SMALL]) == ["16"]
