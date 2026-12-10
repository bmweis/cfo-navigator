"""FP&A Buddy answer redesign (2026-12): a bottom line and prose, one chart built by code, "See the numbers", "About these
reports" and a source line; the four fixes from the 2026-12-07 rerun. Publishers and figures are invented."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import answer_lint as al  # noqa: E402
from linklib import answer_rules as ar  # noqa: E402
from linklib import benchmark_prestep as bp  # noqa: E402
from linklib import chart_render as cr  # noqa: E402
from linklib import figures as fg  # noqa: E402
from linklib.db import Article, Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from webapp.answer_render import render_answer_markdown  # noqa: E402

M = "ARR growth rate"
NODE = shutil.which("node")


# --- row helpers -------------------------------------------------------------------------------------------------

_n = [0]

# The display names the reports carry in production (the admin's report_override), so citations read as they do there.
NAMES = {"ha": "High Alpha SaaS Benchmarks 2026", "bk": "Benchmarkit SaaS Performance Benchmarks 2026",
         "kb": "KeyBanc Private SaaS Survey 2025", "cm": "ChartMogul SaaS Retention Report 2025",
         "em": "Emergence Beyond Benchmarks 2025"}


def row(slug="ex-a", source="Ex Capital", report=None, year="2026", period="Q2 2026", band="$5-20M", stat="median",
        value="40", metric="ARR growth", segment="", role="", note="", match="exact", unit="percent", sample_note="", denom="percent of prior-year ARR"):
    _n[0] += 1
    report = report or NAMES.get(slug) or f"{source} Growth Benchmarks {year}"
    return {"figure_key": _n[0], "report_slug": slug, "source": source, "report": report, "report_year": year, "data_period": period,
            "band_basis": "arr", "band": band, "segment": segment, "metric": metric, "canonical_metric": metric, "denominator": denom,
            "statistic": stat, "value": value, "value_num": float(value.strip("%")), "unit": unit, "n": "", "page": "", "read_from": "table",
            "note": note, "link": "", "link_note": "", "match": match, "gaps": [], "cited_source": "", "series": source,
            "also_printed_in": [], "also_printed_as": [], "series_override": "", "report_named": True, "sample_note": sample_note,
            "std": {"metric": metric, "resolved_by": "canonical", "variant": "", "form": "", "statistic": stat, "cohort": "all",
                    "ai_role": role, "level": "", "market": "b2b_saas", "entity": ""}}


def trio(slug, source, period, lo, mid, hi, year="2026", band="$5-20M", **kw):
    return [row(slug, source, year=year, period=period, band=band, stat="p25", value=lo, **kw),
            row(slug, source, year=year, period=period, band=band, stat="median", value=mid, **kw),
            row(slug, source, year=year, period=period, band=band, stat="top_quartile", value=hi, **kw)]


ARR = (trio("ha", "High Alpha", "Q2 2026", "15", "40", "100", sample_note="")
       + trio("bk", "Benchmarkit", "CY-25", "11", "26", "50", sample_note="342 companies.")
       + [row("kb", "KeyBanc", year="2025", period="2024", band="$10-25M", value="17", match="adjacent_band")])


# The same three reports with KeyBanc's figure in the asked band: the range chart takes exact-band rows first, and an
# adjacent band only to reach two reports (2026-12-08), so a three-row chart needs three exact rows.
ARR3 = ARR[:-1] + [dict(ARR[-1], match="exact")]


def cite_of(rows):
    order = {}
    for r in rows:
        order.setdefault(r["report_slug"], len(order) + 1)
    return lambda r: order.get(r["report_slug"])


# --- fix 1: the sample note reaches the answer -----------------------------------------------------------------------

@pytest.fixture
def lib(tmp_path):
    return Library(str(tmp_path / "lib.db"))


def test_find_figures_rows_carry_the_reports_sample_note(lib):
    """apply_report_overrides set it on the raw row and _row_out dropped it, so every report read "Sample not stated"."""
    fx.seed_registry(lib)
    fx.load_report(lib, "ex-a", [fx.frow(metric=M, band="$20M-$50M", data_period="FY2025", value="20", unit="%",
                                         denominator="percent year over year")])
    lib.set_report_sample_note("ex-a", "342 companies; CY-25 data.")
    res = fg.find_figures(lib, M, band="$20M-$50M")
    assert res["rows"] and all(r["sample_note"] == "342 companies; CY-25 data." for r in res["rows"])


# --- fix 2: the window clause is true; a multi-year scorecard is not current data ---------------------------------

def _seed_grace(lib):
    fx.seed_registry(lib)
    for slug, src, yr, per in [("ha-2026", "High Alpha", "2026", "Q2 2026"), ("bk-2026", "Benchmarkit", "2026", "CY-25"),
                               ("em-2025", "Emergence", "2025", "CY-24"), ("kb-2025", "KeyBanc", "2025", "2024"),
                               ("old", "Old Co", "2021", "2021")]:
        fx.load_report(lib, slug, [fx.frow(metric=M, band="$20M-$50M", denominator="percent year over year", data_period=per,
                                           value="20", unit="%", source=src, report=f"{src} {yr}", year=yr)])


def test_grace_reports_are_named_in_the_window_info(lib):
    _seed_grace(lib)
    pw = fg.find_figures(lib, M, band="$20M-$50M", period_window=True)["period_window"]
    assert pw["kept_from"] == 2025 and pw["left_out"] == 1
    assert pw["grace_reports"] == ["Emergence 2025", "KeyBanc 2025"]        # 2024 periods shown only as the newest edition


def test_the_older_data_clause_says_what_was_shown_from_older_periods():
    s = bp.Sub(text="q")
    s.window_from, s.window_left_out, s.window_grace = 2025, 31, ["Emergence 2025", "KeyBanc 2025"]
    assert bp.older_data_clause([s]) == ("Older data (before 2025) left out: 31 figures. "
                                         "Shown from older periods: the newest edition of Emergence 2025 and KeyBanc 2025.")
    s.window_grace = ["Emergence 2025"]
    assert bp.older_data_clause([s]).endswith("the newest edition of Emergence 2025.")
    s.window_grace = []
    assert bp.older_data_clause([s]) == "Older data (before 2025) left out: 31 figures."


@pytest.mark.parametrize("period,years", [("2025 scorecard (data 2013–Q2 2025)", 12), ("Q2 2024 to Q2 2025", 1), ("CY-24", 0),
                                          ("2025", 0), ("2022-2025", 3), ("FY2023-FY2024", 1), ("", 0)])
def test_period_span_years(period, years):
    assert fg.period_span_years(period) == years


def test_a_long_run_scorecard_stays_out_of_a_default_lookup_and_is_counted(lib):
    _seed_grace(lib)
    fx.load_report(lib, "ic", [fx.frow(metric=M, band="$20M-$50M", denominator="percent year over year",
                                       data_period="2025 scorecard (data 2013–Q2 2025)", value="60", unit="%",
                                       source="Iconic", report="Iconic 2025", year="2025")])
    res = fg.find_figures(lib, M, band="$20M-$50M", period_window=True)
    assert not any(r["source"] == "Iconic" for r in res["rows"]) and res["long_run_left_out"] == 1
    # ... and it is back when history, a year or every edition is asked.
    assert any(r["source"] == "Iconic" for r in fg.find_figures(lib, M, band="$20M-$50M", period_window=True, all_editions=True)["rows"])
    assert any(r["source"] == "Iconic" for r in fg.find_figures(lib, M, band="$20M-$50M")["rows"])


def test_the_long_run_clause_and_a_shift_never_use_a_scorecard():
    s = bp.Sub(text="q")
    s.long_run_left_out = 3
    assert bp.older_data_clause([s]) == "3 long-run scorecard figures left out."
    rows = [row("a", period="2013\u2013Q2 2025", value="60"), row("a", year="2026", period="Q2 2026", value="30")]
    assert fg.compute_shifts(rows)["shifts"] == []


# --- fix 3: digests -----------------------------------------------------------------------------------------------

def _digest(lib, title, source, url, tags=None):
    lib.upsert(Article(url=url, title=title, source=source, content="digest text " * 20, tags=tags or ["benchmark-digest"], enriched=True))
    return lib.get_article_by_url(url)["id"]


def test_an_unmapped_digest_that_names_an_old_year_is_left_out_but_one_naming_none_stays(lib):
    old = _digest(lib, "ChartMogul SaaS Benchmarks Report 2023", "ChartMogul", "https://x.test/a?digest=nolink-old")
    none_ = _digest(lib, "Mystery digest", "Nobody", "https://x.test/b?digest=nolink-none")
    new = _digest(lib, "Fresh Co Report 2026", "Fresh", "https://x.test/c?digest=nolink-new")
    hits = [{"id": i} for i in (old, none_, new)]
    kept, info = fg.apply_digest_window(lib, hits, 2025, set())
    assert {h["id"] for h in kept} == {none_, new} and info == {"left_out": 1, "unmapped": 2}    # the 2023 one out; a digest naming no old year stays, counted


def test_a_digest_whose_report_has_figures_in_the_window_stays(lib):
    fx.seed_registry(lib)
    fx.load_report(lib, "cm-2023", [fx.frow(report="Chart Co 2023", year="2023", source="Chart Co", data_period="FY2023")])
    did = _digest(lib, "Chart Co 2023 digest", "Chart Co 2023", "https://x.test/d?digest=cm-2023")
    kept, info = fg.apply_digest_window(lib, [{"id": did}], 2025, {"cm-2023"})
    assert [h["id"] for h in kept] == [did] and info["left_out"] == 0
    kept, info = fg.apply_digest_window(lib, [{"id": did}], 2025, set())           # none of its figures survived: out
    assert kept == [] and info["left_out"] == 1


# --- fix 4: no pulse line ---------------------------------------------------------------------------------------

def test_there_is_no_pulse_line_anywhere():
    from linklib import table_render as tr
    assert not hasattr(tr, "pulse_line")
    out, info = tr.render_tables("{{table:spend}}", ARR[:3], cite_of(ARR), band="$5M-$20M")
    assert not out.lstrip().startswith("At ") and "pulse" not in info


# --- the range chart ---------------------------------------------------------------------------------------------

def test_range_chart_rows_are_newest_first_with_a_median_only_dot():
    spec = cr.range_spec(ARR3, "$5-20M")
    assert [r["label"] for r in spec["rows"]] == ["High Alpha · Q2 2026", "Benchmarkit · CY-25", "KeyBanc · 2024 · $10-25M"]
    assert spec["rows"][0] == {"label": "High Alpha · Q2 2026", "lo": 15.0, "mid": 40.0, "hi": 100.0, "hl": True}
    assert spec["rows"][2]["lo"] is None and spec["rows"][2]["hi"] is None and "hl" not in spec["rows"][2]


def test_range_chart_is_capped_at_four_rows():
    rows = []
    for i, p in enumerate(["Q2 2026", "Q1 2026", "Q4 2025", "Q3 2025", "Q2 2025", "Q1 2025"]):
        rows += trio(f"r{i}", f"Src{i}", p, "10", "20", "30")
    assert len(cr.range_spec(rows, "$5-20M")["rows"]) == cr.RANGE_ROWS_MAX == 4


@pytest.mark.parametrize("period,note", [("CY-26E", ""), ("2026E", ""), ("CY-26 plan", ""), ("CY-26 forecast", ""), ("CY-26", "respondent expectation"),
                                         ("CY-26 expectations", "")])
def test_a_plan_or_estimate_never_enters_a_chart(period, note):
    rows = ARR + [row("pl", "Plan Co", year="2026", period=period, note=note, value="99")] + [row("pl", "Plan Co", year="2026", period=period, note=note, value="50", stat="p25")]
    spec = cr.range_spec(rows, "$5-20M")
    assert all("Plan Co" not in r["label"] for r in spec["rows"])


def test_no_chart_under_two_reports_or_for_several_metrics_or_a_non_percent():
    assert cr.range_spec(ARR[:3], "$5-20M") is None
    two = ARR[:3] + [row("zz", "Other", metric="Gross margin", value="70")]
    assert cr.build_chart(two, "$5-20M", ("spend",)) is None
    assert cr.range_spec([row(unit="count", value="5"), row("b", "B", unit="count", value="6")], "") is None


def test_a_multi_year_scorecard_is_never_charted():
    rows = trio("ha", "High Alpha", "Q2 2026", "15", "40", "100") + [row("ic", "Iconic", period="data 2013–Q2 2025", value="60")]
    assert cr.range_spec(rows, "$5-20M") is None


# --- the paired-dot chart ----------------------------------------------------------------------------------------

def _ai(slug, src, year, per, band, a, o, stat="median", orole="none", note=""):
    return [row(slug, src, year=year, period=per, band=band, stat=stat, value=a, metric="Net revenue retention", role="core", segment="AI-native", note=note),
            row(slug, src, year=year, period=per, band=band, stat=stat, value=o, metric="Net revenue retention", role=orole, segment="Other", note=note)]


NRR = (_ai("cm", "ChartMogul", "2025", "2025", "<$250K", "35.5", "58.2") + _ai("cm", "ChartMogul", "2025", "2025", "$250K-$1M", "43.5", "76.1")
       + _ai("cm", "ChartMogul", "2025", "2025", "$1-5M", "53.7", "84")
       + _ai("kb", "KeyBanc", "2025", "2024", "All sizes", "100", "102")
       + _ai("em", "Emergence", "2025", "CY-24", "All sizes", "132", "108", stat="other", orole="supporting", note="statistic not printed"))


def test_pair_chart_has_one_row_per_report_and_marks_hollow_dots():
    """E9: ChartMogul's three small-company bands no longer take three of the five rows; one row per report."""
    spec = cr.ai_spec(NRR)
    labels = [r["label"] for r in spec["rows"]]
    assert len(labels) == 3 and sum(l.startswith("ChartMogul") for l in labels) == 1
    em = next(r for r in spec["rows"] if r["label"].startswith("Emergence"))
    assert em["a"]["hollow"] and em["b"]["hollow"] and em["b"]["name"] == "AI-enabled"
    cm = next(r for r in spec["rows"] if r["label"].startswith("ChartMogul"))
    assert not cm["a"]["hollow"]


def test_pair_chart_has_one_row_per_report_and_the_spread_keeps_three_reports():
    rows = []
    for i in range(8):                      # one row per report; the spread keeps at most three reports (AI_SPREAD_MAX_REPORTS)
        rows += _ai(f"r{i}", f"Src{i}", str(2026 - i % 3), "2025", "All sizes", "50", "80")
    got = cr.ai_spec(rows)["rows"]
    assert len(got) == 3 <= cr.PAIR_ROWS_MAX and len({r["label"] for r in got}) == 3


def test_pair_chart_needs_two_same_report_pairs():
    assert cr.ai_spec(_ai("cm", "ChartMogul", "2025", "2025", "<$250K", "35", "58")) is None


# --- drawing: geometry, collisions, clipping -------------------------------------------------------------------

def _narrow(svg):
    """The narrow drawing of a chart's SVG markup (a chart now carries a narrow and a wide drawing, round 2)."""
    m = re.search(r'<div class="ask-chart-n">(.*?)</div><div class="ask-chart-w">', svg, re.S)
    return m.group(1) if m else svg


def _texts(svg):
    svg = _narrow(svg)
    return re.findall(r'<text x="([\d.]+)" y="([\d.]+)" text-anchor="(\w+)" font-size="(\d+)"[^>]*>([^<]*)</text>', svg)


def test_range_geometry_matches_the_reference_row():
    spec = cr.range_spec(ARR3, "$5-20M")
    svg = _narrow(cr.svg(spec))
    assert svg.startswith('<svg viewBox="0 0 330 208"')
    # Benchmarkit row: bar y 110, dot r 7 with a 2px white ring, gray bar and dot; High Alpha row navy.
    assert '<circle cx="72.6" cy="110" r="7" fill="#002975" stroke="#ffffff" stroke-width="2"/>' in svg      # exact-band rows are navy
    assert 'stroke="#002975" stroke-width="6" stroke-linecap="round"' in svg
    assert '<circle cx="107.4" cy="40" r="7" fill="#002975"' in svg
    assert '<circle cx="50.3" cy="180" r="7" fill="#B4B2A9"' in svg          # median-only row: single light dot
    assert any(t[4].startswith("17%") and t[2] in ("middle", "start") and t[3] == "12" for t in _texts(svg))      # its label sits above the dot


def test_the_chart_has_no_axis_grid_tick_legend_or_background():
    svg = _narrow(cr.svg(cr.range_spec(ARR, "$5-20M")))
    assert "<rect" not in svg and svg.count("<line") == 2 and "<path" not in svg and "<g " not in svg


def test_an_end_label_close_to_the_typical_label_is_kept_and_sits_on_its_own_line_below_the_bar():
    """E1 (2026-12-09): the typical label goes ABOVE its dot, the weak and good labels BELOW the bar ends; nothing is dropped."""
    rows = trio("ha", "High Alpha", "Q2 2026", "30", "32", "100") + trio("bk", "Benchmarkit", "CY-25", "10", "50", "90")
    spec = cr.range_spec(rows, "$5-20M")
    texts = _texts(cr.svg(spec))
    above = [t[4] for t in texts if float(t[1]) == 28.0]
    below = [t[4] for t in texts if float(t[1]) == 61.0]
    assert above == ["32%"] and below == ["30%", "100%"]


def test_labels_never_clip_at_the_edges():
    rows = trio("ha", "High Alpha", "Q2 2026", "1", "50", "100") + trio("bk", "Benchmarkit", "CY-25", "1", "20", "100")
    for spec in (cr.range_spec(rows, "$5-20M"), cr.ai_spec(NRR)):
        for x, _y, anchor, size, txt in _texts(cr.svg(spec)):
            w = cr.tw(txt, int(size))
            lo, hi = {"start": (float(x), float(x) + w), "end": (float(x) - w, float(x)), "middle": (float(x) - w / 2, float(x) + w / 2)}[anchor]
            assert lo >= -0.5 and hi <= 330.5, (txt, x, anchor)


def test_pair_labels_sit_outside_the_pair_and_close_values_do_not_collide():
    spec = cr.ai_spec(NRR)
    svg = _narrow(cr.svg(spec))
    low = re.search(r'<text x="([\d.]+)" y="([\d.]+)" text-anchor="(\w+)" style="fill:var\(--ink,#1a1a1a\)"><tspan font-size="12" font-weight="500">100%</tspan>', svg)
    high = re.search(r'<text x="([\d.]+)" y="([\d.]+)" text-anchor="(\w+)" style="fill:var\(--ink,#1a1a1a\)"><tspan font-size="12" font-weight="500">102%</tspan>', svg)
    # 100% against 102% (KeyBanc): the dots are within two dot widths, so the AI-native label goes above its dot and the other
    # below (E8), never side by side and never over a dot.
    assert low.group(2) != high.group(2) and float(low.group(2)) < float(high.group(2)) or float(high.group(2)) < float(low.group(2))
    assert 'fill="#ffffff" stroke="#5F5E5A" stroke-width="2"' in svg       # hollow gray dot for the unprinted pair
    assert 'fill="#ffffff" stroke="#002975" stroke-width="2"' in svg       # hollow navy dot


def test_a_pair_label_that_would_leave_the_width_moves_above_or_below_its_dot():
    rows = _ai("lo", "LowCo", "2025", "2025", "All sizes", "2", "9") + _ai("hi", "HighCo", "2025", "2025", "All sizes", "40", "70")
    svg = _narrow(cr.svg(cr.ai_spec(rows)))
    # LowCo's 2% dot sits at the left edge: its left label would clip, so both of its labels go above and below the pair, inside the chart.
    for x, _y, anchor, size, txt in re.findall(r'<tspan[^>]*>', svg) and [(0, 0, "x", 12, "")]:
        pass
    m = re.search(r'<text x="([\d.]+)" y="[\d.]+" text-anchor="(middle|start)" style="fill:var\(--ink,#1a1a1a\)"><tspan font-size="12" font-weight="500">2%', svg)
    assert m and float(m.group(1)) >= 0


def test_chart_text_is_fixed_size_and_the_svg_is_capped_at_one_to_one():
    svg = cr.svg(cr.range_spec(ARR, "$5-20M"))
    assert {int(s) for _x, _y, _a, s, _t in _texts(svg)} <= {11, 12}
    assert ".ask-chart{margin:14px 0 0" in cr.CSS and "max-width:330px" in cr.CSS and "max-width:660px" in cr.CSS


def test_the_svg_names_itself_for_a_screen_reader_with_every_value():
    svg = cr.svg(cr.range_spec(ARR3, "$5-20M"))
    assert 'role="img"' in svg and "<title>ARR growth at $5-20M</title>" in svg
    assert "<desc>High Alpha · Q2 2026: weak 15%, typical 40%, good 100%. Benchmarkit · CY-25: weak 11%, typical 26%, good 50%." in svg
    assert "typical 17%" in svg


# --- block and twin ----------------------------------------------------------------------------------------------

SPECS = [cr.range_spec(ARR3, "$5-20M"), cr.ai_spec(NRR), {"kind": "range", "title": "T <&> \"q\" 'x'", "key": "k", "rows": [
    {"label": "A", "lo": None, "mid": 5.25, "hi": None}, {"label": "B <b>", "lo": 1.05, "mid": 2.5, "hi": 99.95, "hl": True}]}]


def test_block_round_trips_and_a_bad_block_is_plain_text():
    for spec in SPECS:
        assert cr.parse_block(cr.block(spec).split("\n")[1]) == json.loads(json.dumps(spec))
    assert cr.parse_block("not json") is None and cr.parse_block('{"kind":"range","rows":[]}') is None
    out = render_answer_markdown(":::chart\nnot json\n:::\n\nAfter.")
    assert "<svg" not in out and "After." in out


@pytest.mark.skipif(not NODE, reason="node not available")
@pytest.mark.parametrize("i", range(len(SPECS)))
def test_python_and_js_draw_the_same_chart(i, tmp_path):
    script = tmp_path / "c.js"
    script.write_text(cr.CHART_JS + "\nprocess.stdout.write(askChartHtml(JSON.parse(require('fs').readFileSync(0,'utf8'))));")
    live = subprocess.run([NODE, str(script)], input=json.dumps(SPECS[i]), capture_output=True, text=True, check=True).stdout
    assert live == cr.chart_html(SPECS[i])


SHAPE_TEXT = ("Bottom line [1].\n\n" + cr.block(SPECS[0]) + "\n\n::: See the numbers\n| a | b |\n|---|---|\n| 1 | 2 |\n\nLine.\n:::\n\n"
              "::: About these reports (1)\n- **A [1]:** Sample.\n:::\n\n:::srcline\n[1] High Alpha SaaS Benchmarks 2026 · [2] Ex <b>\n:::")


@pytest.mark.skipif(not NODE, reason="node not available")
@pytest.mark.parametrize("text", [SHAPE_TEXT, "Plain.\n\n:::srcline\n[1] A\n:::", ":::chart\n{bad\n:::", "Lead.\n\n::: See the numbers\nunclosed"])
def test_server_twin_matches_live_js_for_the_new_blocks(text, tmp_path):
    import webapp.app as appmod
    src = pathlib.Path(appmod.__file__).read_text()
    i, j = src.index("function escapeHtml(s) {{"), src.index("// Below-answer list")
    js = src[i:j].replace("{{", "{").replace("}}", "}").replace("\\\\", "\\").replace("{_ASK_CHART_JS}", cr.CHART_JS)
    script = tmp_path / "md.js"
    script.write_text("var CITES=" + json.dumps([{"url": "https://a.test", "title": "A"}]) + ";\nvar CITE_SCOPE='';\n" + js +
                      "\nprocess.stdout.write(mdToHtml(require('fs').readFileSync(0,'utf8')));")
    live = subprocess.run([NODE, str(script)], input=text, capture_output=True, text=True, check=True).stdout
    assert render_answer_markdown(text, [{"url": "https://a.test", "title": "A"}], "") == live


def test_the_new_shape_wraps_the_answer_and_marks_the_bottom_line():
    out = render_answer_markdown(SHAPE_TEXT, [{"url": "https://a.test", "title": "A"}], "s")
    assert out.startswith('<div class="ask-sh"><p class="ask-bl">Bottom line') and out.endswith("</div>")
    assert '<div class="ask-chart">' in out and "<summary>See the numbers</summary>" in out
    assert '<p class="ask-srcline">[1] High Alpha SaaS Benchmarks 2026 · [2] Ex &lt;b&gt;</p>' in out
    assert "ask-sh" not in render_answer_markdown("Plain old answer.\n\n| a | b |\n|---|---|\n| 1 | 2 |")


# --- assembly: what "See the numbers" holds -----------------------------------------------------------------------

class _PS:
    pass


def _ps(rows, chart, clauses):
    ps = _PS()
    ps.table_rows, ps.chart, ps.see_clauses, ps.subs, ps.shifts = rows, chart, clauses, [], []
    return ps


def test_the_chart_answer_has_the_new_shape_and_the_collapse_holds_everything_else():
    from linklib import answer_shape as sh
    rows = ARR3 + [row("bk", "Benchmarkit", period="CY-26 estimate", value="35", note="plan")]
    ps = _ps(rows, cr.range_spec(ARR3, "$5-20M"),
             ["Older data (before 2025) left out: 31 figures. Shown from older periods: the newest edition of KeyBanc 2025.", "Left out (not sent): X 2 rows."])
    shift = {"line": "High Alpha median ARR growth, $5-20M, 31% to 40%, up 9 points (derived from stored reports).", "size": 9.0, "kind": "points",
             "threshold": 3, "directional": False, "metric": "ARR growth"}
    model = ("High Alpha puts the median at 40% [1].\n\n{{table:spend}}\n\nWho says: Benchmarkit 26% [2].\n\n{{shifts}}\n\n"
             "Older data (before 2025) left out: 31 figures. Shown from older periods: the newest edition of KeyBanc 2025.\n\nLeft out (not sent): X 2 rows.")
    out, info = sh.assemble_chart_answer(model, ps, [shift], cite_of(rows), note="")
    parts = out.split("\n\n")
    assert parts[0].startswith("High Alpha puts the median at 40%") and ":::chart" in out
    assert out.index(":::chart") < out.index("::: See the numbers") < out.index("::: About these reports") < out.index(":::srcline")
    see = out[out.index("::: See the numbers"):out.index("::: About these reports")]
    assert see.splitlines()[0] == "::: See the numbers"
    for needle in ("| Band |", "Plans and expectations", "**Changes between editions**", "up 9 points", "Older data (before 2025) left out",
                   "Left out (not sent): X 2 rows."):
        assert needle in see, needle
    prose = out[:out.index(":::chart")]
    assert "{{" not in out and "|" not in prose and "Left out" not in prose and "Older data" not in prose
    assert out.rstrip().endswith("[1] High Alpha SaaS Benchmarks 2026 · [2] Benchmarkit SaaS Performance Benchmarks 2026 · [3] KeyBanc Private SaaS Survey 2025\n:::")
    assert info["chart"] == "range" and not info["fallback"] and "pulse" not in info


def test_the_link_label_is_always_just_see_the_numbers():
    """A longer label ("See the numbers (3 reports, plans, what's left out)") wrapped on a phone."""
    from linklib import answer_shape as sh
    assert sh.see_title(3, True, True) == sh.see_title(1, False, False) == sh.see_title() == "See the numbers"
    assert len("See the numbers") < 20


def test_prestep_builds_a_chart_only_for_one_metric_or_the_ai_spread():
    assert cr.build_chart(ARR, "$5-20M", ("spend",))["kind"] == "range"
    assert cr.build_chart(NRR, "", ("ai_spread",))["kind"] == "pair"
    assert cr.build_chart(ARR, "$5-20M", ("spend", "margins")) is not None            # the caller (benchmark_prestep) refuses mixed kinds


# --- the bottom-line number lint ---------------------------------------------------------------------------------

def test_bottom_line_number_lint_flags_a_percent_no_sent_figure_or_shift_carries():
    shifts = [{"size": 9.0, "from": {"value": "31%"}, "to": {"value": "40%"}}]
    ok = "Typical ARR growth runs 26% to 40% in the latest surveys, up 9 points from 31%.\n\nMore."
    assert al.bottom_line_problems(ok, ARR, shifts) == []
    bad = "Typical ARR growth is about 33% (the average of 26% and 40%).\n\nMore."
    assert [f["phrase"] for f in al.bottom_line_problems(bad, ARR, shifts)] == ["bottom line number matches no sent figure"]
    assert al.bottom_line_problems(bad, [], shifts) == []                              # no lookup, no check
    assert al.bottom_line_problems("26%.\n\n99% later.", ARR) == []                      # only the first paragraph
    assert any(f["phrase"] == "bottom line number matches no sent figure" for f in al.lint_answer(bad, shifts=shifts, rows=ARR))


# --- rules --------------------------------------------------------------------------------------------------------

def test_the_writing_rules_describe_the_new_shape_and_drop_the_obsolete_ones():
    assert "Bottom line" in ar.ANSWER_SHAPE and "Who says what" in ar.ANSWER_SHAPE and "What's changing" in ar.ANSWER_SHAPE
    assert "no headings and no lists" in ar.ANSWER_SHAPE and "never a range you work out" in ar.ANSWER_SHAPE
    assert "See the numbers" in ar.CHART_NOTE and "no table" in ar.CHART_NOTE
    assert "one small table per topic" not in ar.ANSWER_RULES and "pulse" not in (ar.ANSWER_RULES + ar.HARD_RULES).lower()
    assert "prints" in ar.HARD_RULES and "pipeline vocabulary" in ar.HARD_RULES


# --- the five fixes from the screenshots ---------------------------------------------------------------------------

def test_the_sources_line_and_about_block_use_the_citation_display_names():
    from linklib import answer_shape as sh
    from linklib import table_render as tr
    cite = cite_of(ARR)
    assert sh.sources_block(ARR, cite) == (":::srcline\n[1] High Alpha SaaS Benchmarks 2026 · [2] Benchmarkit SaaS Performance Benchmarks 2026 "
                                           "· [3] KeyBanc Private SaaS Survey 2025\n:::")
    about = tr.about_block(ARR, {"ha": 1, "bk": 2, "kb": 3})
    assert "- **High Alpha SaaS Benchmarks 2026 [1]:**" in about and "Growth Benchmarks" not in about
    assert all(fg.report_cite_name(r) == r["report"] for r in ARR)                 # the same name a citation shows
    # A report still under the name its file printed keeps "<Source>, <Report> (<year>)" (report_cite_name's own rule).
    assert fg.report_cite_name(dict(ARR[0], report_named=False)) == "High Alpha, High Alpha SaaS Benchmarks 2026 (2026)"


def _label_rows(svg):
    """[(y, anchor, text)] for every text element, in document order."""
    return [(float(y), a) for _x, y, a, *_ in re.findall(r'<text x="([\d.]+)" y="([\d.]+)" text-anchor="(\w+)"', svg)]


def test_a_pair_row_grows_when_a_label_moves_beside_its_dot_so_it_never_touches_the_next_row():
    spec = cr.ai_spec(NRR)
    svg = _narrow(cr.svg(spec))
    marks = [(float(y), float(x)) for x, y in re.findall(r'<text x="([\d.]+)" y="([\d.]+)" text-anchor="start" font-size="12" style="fill:var\(--ink,#1a1a1a\)">[^<]*\(?[^<]*</text>', svg) if float(x) == 0.0]
    assert len(marks) == len(spec["rows"])
    ys = [y for y, _x in marks]
    all_y = [float(y) for y in re.findall(r'<text x="[\d.]+" y="([\d.]+)"', svg)]
    for k, top in enumerate(ys):
        nxt = ys[k + 1] if k + 1 < len(ys) else None
        inside = [y for y in all_y if y > top and (nxt is None or y < nxt)]
        if nxt is not None:
            assert max(inside) <= nxt - 14, (k, max(inside), nxt)
    for under in ("53.7%", "132%"):
        assert f'>{under}</tspan>' in svg


def test_the_rows_in_the_screenshots_no_longer_overlap():
    svg = _narrow(cr.svg(cr.ai_spec(NRR)))
    texts = re.findall(r'<text x="([\d.]+)" y="([\d.]+)" text-anchor="start" font-size="12" style="fill:var\(--ink,#1a1a1a\)">', svg)
    labels = [(x, float(y)) for x, y in texts if float(x) == 0.0]
    under = [float(y) for x, y in re.findall(r'<text x="([\d.]+)" y="([\d.]+)"', svg) if (x, float(y)) not in labels]
    for y in under:
        nxt = [ly for _x, ly in labels if ly > y]
        if nxt:
            assert min(nxt) - y >= 26        # an under-dot label baseline sits 16px under the dot line; the next row label is 26px or more below


def test_with_no_band_asked_a_report_uses_its_widest_band_and_with_one_asked_the_nearest():
    """E9: no band asked, ChartMogul's widest printed band ($1-5M here; its all-sizes row when it prints one); a band asked, the
    band nearest the ask."""
    none = cr.ai_spec(NRR)
    cm = next(r for r in none["rows"] if r["label"].startswith("ChartMogul"))
    assert cm["label"].endswith("$1-5M") and cm["a"]["v"] == 53.7
    near = cr.ai_spec(NRR, "$250K-$1M")
    cm2 = next(r for r in near["rows"] if r["label"].startswith("ChartMogul"))
    assert cm2["label"].endswith("$250K-$1M") and cm2["a"]["v"] == 43.5
    assert sum(r["label"].startswith("ChartMogul") for r in near["rows"]) == 1


def test_reports_on_different_definitions_get_their_own_sections():
    """E9: ChartMogul's NRR is annualised from monthly MRR (pct_prior_mrr); beginning-ARR NRR is another definition."""
    rows = list(NRR)
    for r in rows:
        if r["report_slug"] == "cm":
            r["std"]["denominator"] = "pct_prior_mrr"
            r["denominator"] = "annualized from monthly MRR"
        else:
            r["std"]["denominator"] = "pct_prior_arr"
            r["denominator"] = "beginning ARR"
    spec = cr.ai_spec(rows)
    secs = {r["sec"] for r in spec["rows"]}
    assert len(secs) == 2 and "Each section is a different definition" in spec["key"]
    assert next(r for r in spec["rows"] if r["label"].startswith("ChartMogul"))["sec"] != next(r for r in spec["rows"] if r["label"].startswith("KeyBanc"))["sec"]


def test_a_computed_line_is_labelled_derived_once_and_only_inside_see_the_numbers():
    from linklib import answer_shape as sh
    from linklib import table_render as tr
    for raw in ("High Alpha median ARR growth, 31% to 40%, up 9 points; derived from stored reports",
                "High Alpha median ARR growth, 31% to 40%, up 9 points (derived from stored reports).",
                "High Alpha median ARR growth, 31% to 40%, up 9 points"):
        line = tr.shift_line({"line": raw, "from": {}, "to": {}}, lambda r: None)
        assert line.count("derived from stored reports") == 1 and line.endswith("(derived from stored reports).")
    ps = _ps(ARR, cr.range_spec(ARR, "$5-20M"), [])
    shift = {"line": "High Alpha median ARR growth, $5-20M, 31% to 40%, up 9 points; derived from stored reports", "size": 9.0,
             "kind": "points", "threshold": 3, "directional": False, "metric": "ARR growth"}
    out, _ = sh.assemble_chart_answer("Median moved up 9 points (derived from stored reports).\n\n{{shifts}}", ps, [shift], cite_of(ARR))
    assert out.count("derived from stored reports") == 1
    assert out.index("derived from stored reports") > out.index("::: See the numbers")
    assert "derived from stored reports" in ar.CHART_NOTE
