"""FP&A Buddy: fixes from the first live run of charts everywhere (2026-12-08, ask_questions ids 144 to 149). Publishers and
figures are invented; the shapes are the ones the live answers had."""
import json
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import chart_render as cr, figures as fg, table_render as tr  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_answer_redesign import _ps, cite_of, row  # noqa: E402

NODE = shutil.which("node")


def mm(metric, stats, band="$25-50M", seg="private", **kw):
    return [row("mm", "Mostly Metrics", year="2026", period="May 2026", band=band, stat=st, value=str(v), metric=metric,
                segment=seg, **kw) for st, v in stats]


# --- 1. Mostly Metrics reaches the range chart ---------------------------------------------------------------------

def test_a_private_segment_exact_band_row_with_performance_quartiles_is_charted_gross_margin():
    rows = mm("Gross Margin", [("bottom_quartile", 66), ("median", 77), ("top_quartile", 88)], denom="percent of revenue")
    rows += [row("ic", "ICONIQ", period="2026", band="<$100M", value="75", metric="Gross Margin", match="adjacent_band", denom="percent of revenue"),
             row("em", "Emergence", period="2025", band="$20-100M", value="72", metric="Gross Margin", match="adjacent_band", denom="percent of revenue")]
    for r in rows[:3]:
        r["match"] = "exact"
    spec = cr.range_spec(rows, "$20-50M")
    assert any(r["label"].startswith("Mostly Metrics") for r in spec["rows"])


def test_a_private_segment_exact_band_row_is_charted_cac_payback_on_the_reversed_axis():
    rows = mm("CAC payback", [("top_quartile", 31), ("median", 37), ("bottom_quartile", 104)], unit="months", denom="months")
    rows += [row("ha", "High Alpha", period="Q2 2026", band="$20-50M", stat=st, value=str(v), metric="CAC payback", unit="months", denom="months")
             for st, v in (("p25", 8), ("median", 11), ("p75", 21))]
    spec = cr.range_spec(rows, "$20-50M")
    labels = [r["label"] for r in spec["rows"]]
    assert any(x.startswith("Mostly Metrics") for x in labels) and spec["dir"] == "lower"
    mrow = next(r for r in spec["rows"] if r["label"].startswith("Mostly Metrics"))
    assert (mrow["lo"], mrow["mid"], mrow["hi"]) == (104.0, 37.0, 31.0)


def test_a_public_segment_is_still_not_charted():
    rows = mm("Gross Margin", [("median", 77)], seg="public", denom="percent of revenue") \
        + mm("Gross Margin", [("median", 70)], seg="private", denom="percent of revenue")
    rows += [row("ha", "High Alpha", period="Q2 2026", band="$25-50M", value="74", metric="Gross Margin", denom="percent of revenue")]
    spec = cr.range_spec([dict(r, std=dict(r["std"], cohort="public")) if r["segment"] == "public" else r for r in rows], "$25-50M")
    assert spec is None or all(r["mid"] != 77.0 for r in spec["rows"])


# --- 2. exact band first, one definition per chart -------------------------------------------------------------------

def test_exact_band_rows_come_before_an_adjacent_band_row_in_the_chart():
    # Revised 2026-12-08 (ids 156 to 158): adjacent reports now fill the rest of the cap, ranked after the exact ones.
    ex = [row(s, n, period="2025", band="$20-50M", value=v, metric="Gross Margin", denom="percent of revenue")
          for s, n, v in (("a", "Alpha Co", "70"), ("b", "Beta Co", "74"))]
    adj = row("c", "Gamma Co", period="2026", band="$5-20M", value="80", metric="Gross Margin", match="adjacent_band", denom="percent of revenue")
    spec = cr.range_spec(ex + [adj], "$20-50M")
    names = [r["label"].split(" · ")[0] for r in spec["rows"]]
    assert set(names[:2]) == {"Alpha Co", "Beta Co"} and names[2:] == ["Gamma Co"]


def test_adjacent_bands_fill_after_the_exact_report_up_to_the_cap():
    ex = row("a", "Alpha Co", period="2025", band="$20-50M", value="70", metric="Gross Margin", denom="percent of revenue")
    adj = [row("c", "Gamma Co", period="2026", band="$5-20M", value="80", metric="Gross Margin", match="adjacent_band", denom="percent of revenue"),
           row("d", "Delta Co", period="2024", band="$50-100M", value="66", metric="Gross Margin", match="adjacent_band", denom="percent of revenue")]
    spec = cr.range_spec([ex] + adj, "$20-50M")
    assert len(spec["rows"]) == 3 and spec["rows"][0]["label"].startswith("Alpha Co")


def test_rows_with_different_denominators_get_their_own_section_not_one_pool():
    # Revised 2026-12-09 (drivers Phase 2, Brian's pick b): two known definitions draw as two labelled
    # sections on one scale, larger first; they are never pooled into one set of rows.
    total = [row(s, n, period="2025", band="$20-50M", value=v, metric="Gross Margin", denom="percent of revenue")
             for s, n, v in (("a", "Alpha Co", "70"), ("b", "Beta Co", "74"))]
    sub = row("c", "Gamma Co", period="2024", band="$20-50M", value="80", metric="Gross Margin", denom="percent of subscription revenue")
    spec = cr.range_spec(total + [sub], "$20-50M")
    secs = {}
    for r in spec["rows"]:
        secs.setdefault(r.get("sec"), set()).add(r["label"].split(" · ")[0])
    assert len(secs) == 2 and {"Alpha Co", "Beta Co"} in secs.values() and {"Gamma Co"} in secs.values()
    assert "Each section is a different definition" in spec["key"]


# --- 3. direction for unregistered names -------------------------------------------------------------------------------

def test_an_unregistered_spend_name_reads_neutral_and_so_does_any_unresolved_name():
    r = {"metric": "Benchmarkit median R&D expense", "denominator": "percent of revenue", "unit": "percent",
         "std": {"metric": "", "resolved_by": "none"}}
    assert fg.metric_direction(r) == "neutral"
    assert fg.metric_direction(dict(r, metric="Some metric nobody registered")) == "neutral"
    assert fg.metric_direction(dict(r, metric="G&A expense")) == "neutral"
    assert fg.metric_direction(dict(r, metric="Customer success spend")) == "neutral"
    # a resolved higher-is-better metric and a lower-is-better one are unchanged
    assert fg.metric_direction(dict(r, metric="Gross margin", std={"metric": "Gross Margin", "resolved_by": "canonical"})) == "higher"
    assert fg.metric_direction(dict(r, metric="CAC payback", std={"metric": "CAC payback", "resolved_by": "none"})) == "lower"


# --- 4. headcount mix -------------------------------------------------------------------------------------------------

def hc(slug, src, band, fn, v, period="Q2 2025"):
    return row(slug, src, period=period, band=band, stat="mean", value=str(v), metric=f"Headcount share {fn}", unit="percent",
               denom="percent of headcount")


def test_under_100m_prefers_a_band_printed_as_under_100m():
    rows = [hc("mm", "Mostly Metrics", "$1-5M", f, v) for f, v in (("Engineering", 40), ("Sales", 30), ("G&A", 30))]
    rows += [hc("ic", "ICONIQ", "<$100M", "S&M", 50, "2026"), hc("ic", "ICONIQ", "<$100M", "R&D", 41, "2026"), hc("ic", "ICONIQ", "<$100M", "G&A", 9, "2026")]
    spec = cr.stack_spec(rows, "<$100M")
    assert [r["label"] for r in spec["rows"]] == ["ICONIQ, 2026 (<$100M)"]


def test_without_an_under_band_it_draws_one_bar_per_band_in_range_smallest_first():
    rows = []
    for b, vals in (("$25-50M", (28, 30, 42)), ("$1-5M", (40, 30, 30)), ("$5-25M", (30, 30, 40)), ("$100-250M", (10, 10, 80))):
        rows += [hc("mm", "Mostly Metrics", b, f, v) for f, v in zip(("Engineering", "Sales", "G&A"), vals)]
    spec = cr.stack_spec(rows, "<$100M")
    labels = [r["label"] for r in spec["rows"]]
    assert [x.split(",")[0] for x in labels] == ["$1-5M", "$5-25M", "$25-50M"] and len(labels) <= cr.STACK_ROWS_MAX


def test_the_iconiq_distribution_rows_are_headcount_mix_rows():
    name = "Headcount distribution by function: S&M share"
    assert fg.headcount_family_row(name)
    r = {"metric": name, "denominator": "share of total headcount (S&M, R&D, G&A)", "unit": "%"}
    assert fg.row_table_kind(r) == "headcount_share" and fg.mix_function_ok(r)


def test_more_than_five_printed_parts_are_grouped_and_any_other_function_keeps_its_own_segment():
    """Round 3 (A4 revised) reverses the 2026-12 rule that folded every other printed function into "Other": a function that
    is not S&M, R&D, Customer success, Support or G&A is its own segment under its printed name."""
    rows = [hc("mm", "Mostly Metrics", "$5-25M", f, v) for f, v in (("Engineering", 30), ("Product", 10), ("Sales", 13), ("Marketing", 7),
                                                                    ("Customer success", 20), ("G&A", 11), ("Professional services", 9))]
    spec = cr.stack_spec(rows, "")
    segs = spec["rows"][0]["segs"]
    assert {s["name"] for s in segs} == {"S&M", "R&D", "Customer success", "G&A", "Professional services"}
    by = {s["name"]: s["v"] for s in segs}
    assert by["S&M"] == 20 and by["R&D"] == 40 and by["G&A"] == 11 and by["Professional services"] == 9
    assert abs(sum(s["v"] for s in segs) - 100) < 0.01
    assert spec["rows"][0]["sub"] == "S&M: Sales 13%, Marketing 7%. R&D: Engineering 30%, Product 10%." and "note" not in spec["rows"][0]
    few = cr.stack_spec(rows[:3], "")
    assert "sub" not in few["rows"][0]


# --- 5. before-and-after labels stay inside the chart ---------------------------------------------------------------

def _shift(a, pa, b, pb, **kw):
    return dict({"from": {"value": a, "period": pa}, "to": {"value": b, "period": pb}, "unit": "months", "source": "Mostly Metrics",
                 "metric": "CAC payback", "statistic": "median"}, **kw)


def test_no_before_and_after_label_crosses_the_chart_edge():
    spec = cr.shift_spec([_shift("32 mo", "LTM through May 2026", "37 mo", "LTM through Feb 2026"),
                          _shift("11 mo", "LTM through Q2 2025", "8 mo", "LTM through Q2 2026"),
                          _shift("20 mo", "LTM through May 2026", "21 mo", "LTM through Feb 2026")])
    for op in spec["ops"]:
        if op[0] != "t":
            continue
        x, text, size, anchor = op[1], op[3], op[4], op[7]
        w = cr.tw(text, size)
        lo, hi = (x, x + w) if anchor == "start" else (x - w, x) if anchor == "end" else (x - w / 2, x + w / 2)
        if text.startswith("Mostly Metrics"):
            continue                                     # the row title is left-anchored and measured by the title rules
        assert lo >= 0 and hi <= cr.W, (text, lo, hi)


# --- 6. the sources line ---------------------------------------------------------------------------------------------

def test_the_sources_line_is_the_reports_cited_in_prose_charted_or_in_a_table():
    from linklib import answer_shape as sh
    rows = [row(s, n, period="2025", band="$20-50M", value=v, metric="Gross Margin", denom="percent of revenue")
            for s, n, v in (("a", "Alpha Co", "70"), ("b", "Beta Co", "74"), ("c", "Gamma Co", "66"), ("d", "Delta Co", "60"))]
    chart = cr.range_spec(rows[:2], "$20-50M")                         # draws Alpha Co [1] and Beta Co [2]
    ps = _ps(rows, chart, [])
    cite = cite_of(rows)
    # prose cites Gamma Co [3]; Delta Co [4] is only in a table row. One numbering everywhere (2026-12-12): every [n] shown in
    # the answer, tables included, has an entry in the line.
    text = "Gross margin is near 70% [1]. Gamma Co is lower [3]."
    out, _ = sh.assemble_chart_answer(text, ps, [], cite, note="")
    # Round 4: no sources line; every shown [n] has an entry in the one Sources list (a number only a table cites gets one).
    assert ":::srcline" not in out
    cits = []
    out, _ = sh.assemble_chart_answer(text, ps, [], cite, note="", citations=cits)
    assert {c["n"] for c in cits} >= {1, 2, 4} and "Delta Co" in next(c for c in cits if c["n"] == 4)["title"]


def test_a_prose_marker_for_an_article_is_named_from_its_sources_entry():
    from linklib import answer_shape as sh
    rows = [row(s, n, period="2025", band="$20-50M", value=v, metric="Gross Margin", denom="percent of revenue")
            for s, n, v in (("a", "Alpha Co", "70"), ("b", "Beta Co", "74"))]
    ps = _ps(rows, cr.range_spec(rows, "$20-50M"), [])
    cites = [{"n": 9, "title": "A digest of a report", "label": "Benchmark Review 2025"}]
    out, _ = sh.assemble_chart_answer("Text [9].", ps, [], cite_of(rows), note="", citations=cites)
    assert ":::srcline" not in out


# --- 7. one unknown block must not break the answer ----------------------------------------------------------------------

ANSWER = ("Lead sentence.\n\n:::mystery\n{\"x\":1}\n:::\n\nMiddle prose.\n\n::: See the numbers\n| A | B |\n|---|---|\n| 1 | 2 |\n:::\n\n"
          ":::srcline\n[1] Alpha Co\n:::")   # an answer stored before round 4


def _render_py(text):
    from webapp.answer_render import render_answer_markdown
    return render_answer_markdown(text, [], "")


def test_an_unknown_block_becomes_a_reload_note_and_the_rest_renders():
    html = _render_py(ANSWER)
    assert html.count("This chart needs a page reload.") == 1 and "location.reload()" in html
    assert "Middle prose." in html and "See the numbers" in html and "<table" in html and "ask-srcline" not in html


def test_a_chart_block_that_does_not_parse_is_a_reload_note_too():
    html = _render_py("Lead.\n\n:::chart\n{\"kind\":\"newkind\",\"rows\":[{\"label\":\"x\"}]}\n:::\n\nAfter.")
    assert "This chart needs a page reload." in html and "After." in html


def test_a_block_format_newer_than_the_page_adds_one_note_at_the_top():
    from linklib import chart_render as c
    spec = c.range_spec([row(s, n, period="2025", band="$20-50M", value=v, metric="Gross Margin", denom="percent of revenue")
                         for s, n, v in (("a", "Alpha Co", "70"), ("b", "Beta Co", "74"))], "$20-50M")
    spec["v"] = c.BLOCK_VERSION + 1
    html = _render_py("Lead.\n\n" + c.block(spec) + "\n\nAfter.")
    assert html.count("uses a newer format") == 1 and html.index("uses a newer format") < html.index("Lead.")
    assert "<svg" in html
    assert json.loads(c.block(c.range_spec([row(s, n, period="2025", band="$20-50M", value=v, metric="Gross Margin", denom="percent of revenue")
                                            for s, n, v in (("a", "Alpha Co", "70"), ("b", "Beta Co", "74"))], "$20-50M")).split("\n")[1])["v"] == c.BLOCK_VERSION


# The live-JS twin of these cases is two more fixtures in tests/test_answer_history_render.py::test_server_twin_matches_live_js.


# --- 8. the report names file ------------------------------------------------------------------------------------------

def test_a_short_name_only_file_changes_nothing_but_short_name(tmp_path):
    from linklib import report_meta as rm
    lib = Library(str(tmp_path / "t.db"))
    fx.seed_registry(lib)
    fx.load_report(lib, "ha-2026", [fx.frow(metric="ARR growth", band="$20M-$50M", data_period="FY2025", value="20", unit="%")])
    rows, err = rm.parse_meta_tsv("report_slug\tdisplay_name\tseries\tsample_note\tkind\treprint_urls\tshort_name\n"
                                  "ha-2026\tHigh Alpha SaaS Benchmarks 2026\tHigh Alpha\t100 companies.\tbenchmark\thttps://a.example.test/x\t\n")
    plan = rm.plan_meta(lib, rows)
    assert not plan["errors"]
    lib.apply_report_meta(plan["writes"])
    before = dict(lib.get_benchmark_report("ha-2026"))
    rows, err = rm.parse_meta_tsv("report_slug\tdisplay_name\tseries\tsample_note\tkind\treprint_urls\tshort_name\nha-2026\t\t\t\t\t\tHA\n")
    plan = rm.plan_meta(lib, rows)
    assert plan["writes"] == [{"slug": "ha-2026", "short_name": "HA"}]
    lib.apply_report_meta(plan["writes"])
    after = dict(lib.get_benchmark_report("ha-2026"))
    changed = {k for k in after if after[k] != before.get(k)}
    assert changed == {"short_name"}
    assert after["sample_note"] == "100 companies." and after["reprint_urls"] == "https://a.example.test/x" and after["series_override"] == "High Alpha"
