"""Round 21 rider (2026-12-28, after turn 386): a guard line records the page of the row it prints, and a chart records the pages of
the rows it draws, each tied to its own text so a line or chart that is not in the final answer leaves no page.

Fixtures are real stored rows of production turn 386, read through the read-only MCP on 2026-12-28: Mostly Metrics May 2026 rows
34599 (Marketing, 10, "p. 26") and 34598 (Sales, 14, "p. 26"); ICONIQ State of Scaling 2026 row 25072 (S&M spend <$100M, 58.9, "p. 37")
and the stored guard lines of that turn. The model is stubbed."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.dirname(__file__))
from linklib import answer_shape as sh, page_tags as pt  # noqa: E402
from linklib.benchmark_prestep import _row_identity, table_cite  # noqa: E402
from test_page_tags import row, MM  # noqa: E402

DEN = "percent of revenue"
MKT = row(34599, *MM, "LTM through May 2026", "$50M+", "Spend as % of Revenue: Marketing", DEN, "other", 10, "p. 26", unit="%", segment="private")
SAL = row(34598, *MM, "LTM through May 2026", "$50M+", "Spend as % of Revenue: Sales", DEN, "other", 14, "p. 26", unit="%", segment="private")
ICO = row(25072, "iconiq-state-of-scaling-2026", "ICONIQ", "ICONIQ State of Scaling 2026", "2026", "2026 (through Q2)", "<$100M", "S&M spend",
          DEN, "other", 58.9, "p. 37", unit="%")
# Row 25072 as stored is tabled by "See the numbers", which would record its page itself and hide the chart's effect. The chart tests
# use the same row with the metric renamed to one no table prints, so only the chart can record its page.
ICO_CH = dict(ICO, metric="Win rate", denominator="percent of opportunities")
GUARDS = [
    {"series": "Mostly Metrics", "report_slug": MM[0], "source": MM[1], "report": MM[2], "report_year": "2026", "report_named": True,
     "edition": "May 2026", "page": "p. 26",
     "line": "Mostly Metrics' May 2026 edition prints 10% for marketing spend at $50M+, against 19% to 20% in its three earlier editions."},
    {"series": "Mostly Metrics", "report_slug": MM[0], "source": MM[1], "report": MM[2], "report_year": "2026", "report_named": True,
     "edition": "May 2026", "page": "p. 26",
     "line": "Mostly Metrics' May 2026 edition prints 14% for sales spend at $50M+, against 38% to 40% in its three earlier editions."}]


class _PS(SimpleNamespace):
    def __getattr__(self, k):
        return None


def _cites(rows):
    docs, seen = [], set()
    for r in rows:
        if r["report_slug"] in seen:
            continue
        seen.add(r["report_slug"])
        docs.append({"title": r["report"], "url": "https://example.test/" + r["report_slug"], "type": "library", "figures": True,
                     "identity": tuple(_row_identity(r)), "label": {"org": "", "work": r["report"], "year": "", "kind": "report"}})
    cites: list = []
    return cites, table_cite(cites, docs)


def _ps(rows, chart=None, guards=None):
    ps = _PS()
    ps.table_rows, ps.chart, ps.see_clauses, ps.subs, ps.shifts = rows, chart, [], [], []
    ps.shift_guards = guards or []
    return ps


def test_386_guard_lines_record_the_may_2026_page():
    cites, cite = _cites([MKT, SAL])
    out, _ = sh.assemble_chart_answer("Lead.", _ps([], None, GUARDS), [], cite, citations=cites)
    pt.finalize(cites, out, [MKT, SAL], cite)
    assert "marketing spend at $50M+" in out
    assert cites[0]["pages"] == ["26"]


def test_a_guard_row_with_no_stored_page_leaves_the_entry_without_one():
    g = [dict(GUARDS[0], page="")]
    cites, cite = _cites([MKT])
    out, _ = sh.assemble_chart_answer("Lead.", _ps([], None, g), [], cite, citations=cites)
    pt.finalize(cites, out, [MKT], cite)
    assert "pages" not in cites[0]


def _spec():
    # the chart draws ICONIQ's stored row; the tables do not print it (as in turn 386, where [3] was sent but not tabled)
    return {"kind": "range", "title": "S&M", "unit": "%", "dir": "neutral", "slugs": ["iconiq-state-of-scaling-2026"],
            "rows": [{"label": "ICONIQ", "lo": None, "mid": 58.9, "hi": None, "hl": True}], "ops": []}


def test_386_a_chart_records_the_pages_of_the_rows_it_draws():
    """ICONIQ's row 25072 (p. 37) is drawn here; in turn 386's own final chart ICONIQ was not drawn, so it listed no page."""
    cites, cite = _cites([ICO_CH])
    out, _ = sh.assemble_chart_answer("Lead.\n\nMore.", _ps([ICO_CH], _spec()), [], cite, citations=cites)
    pt.finalize(cites, out, [ICO_CH], cite)
    assert ":::chart" in out and cites[0]["pages"] == ["37"]


def test_a_chart_that_is_not_in_the_final_answer_leaves_no_page():
    cites, cite = _cites([ICO_CH])
    sh.assemble_chart_answer("Lead.\n\nMore.", _ps([ICO_CH], _spec()), [], cite, citations=cites)
    pt.finalize(cites, "A different answer.", [ICO_CH], cite)
    assert "pages" not in cites[0]


def test_a_row_the_chart_does_not_draw_records_no_page():
    spec = _spec()
    spec["rows"][0]["mid"] = 12.0
    cites, cite = _cites([ICO_CH])
    out, _ = sh.assemble_chart_answer("Lead.\n\nMore.", _ps([ICO_CH], spec), [], cite, citations=cites)
    pt.finalize(cites, out, [ICO_CH], cite)
    assert "pages" not in cites[0]
