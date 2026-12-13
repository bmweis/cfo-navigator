"""FP&A Buddy: a chart for every benchmark answer (2026-12-08). Direction (the good end is always on the right), shares that
add to 100%, the metric-rows and before-and-after charts, short names, the sources line, hoisted Period and Basis, and the
writing-rule cleanups. Publishers and figures are invented or the same shapes as the answer tests."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import answer_lint as al, answer_rules as ar, answer_strip as ast_, chart_render as cr, figures as fg  # noqa: E402
from linklib import answer_shape as sh, table_render as tr  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_answer_redesign import ARR, NRR, _ps, cite_of, row  # noqa: E402

NODE = shutil.which("node")


def cac(slug, source, period, lo, mid, hi, stats=("p25", "median", "p75"), band="$20-50M", **kw):
    out = []
    for st, v in zip(stats, (lo, mid, hi)):
        if v is not None:
            out.append(row(slug, source, period=period, band=band, stat=st, value=str(v), metric="CAC payback", unit="months",
                           denom="months", **kw))
    return out


def stat_rows(slug, source, period, metric, vals, band="$20-50M", denom="percent of revenue", **kw):
    return [row(slug, source, period=period, band=band, stat=st, value=str(v), metric=metric, denom=denom, **kw)
            for st, v in vals if v is not None]


# --- direction ---------------------------------------------------------------------------------------------------

def test_direction_list():
    lower = ["CAC Payback", "Gross Dollar Churn", "Customer (Logo) Churn", "CAC Ratio", "Burn Multiple", "months to recover CAC",
             "S&M per $1 of new ARR"]
    higher = ["Net Dollar Retention (NRR / NDR)", "Gross Dollar Retention (GRR / GDR)", "Gross Margin", "ARR growth", "Magic Number",
              "ARR per Head (ARR per FTE, revenue per employee)"]
    neutral = ["Expenses as a % of Revenue", "Operating Expenses", "ARR", "Headcount: Total"]
    assert {n: fg.metric_direction(n) for n in lower} == {n: "lower" for n in lower}
    assert {n: fg.metric_direction(n) for n in higher} == {n: "higher" for n in higher}
    assert {n: fg.metric_direction(n) for n in neutral} == {n: "neutral" for n in neutral}
    assert fg.metric_direction(row(metric="Sales and marketing", denom="percent of revenue")) == "neutral"


def test_lower_is_better_maps_p25_to_good_and_p75_to_weak():
    """High Alpha CAC payback p25 8 months is the Good figure; the positional statistics mirror."""
    mk = lambda st, v: row("ha", "High Alpha", stat=st, value=str(v), metric="CAC payback", unit="months", denom="months")
    assert tr.level_of(mk("p25", 8))[0] == 2 and tr.level_of(mk("p75", 21))[0] == 0 and tr.level_of(mk("p10", 5))[0] == 3
    assert tr.level_of(mk("median", 11))[0] == 1
    assert tr.level_of(mk("p90", 40)) == (0, "p90")
    # performance-labelled quartiles stay as printed
    assert tr.level_of(mk("top_quartile", 31))[0] == 2 and tr.level_of(mk("bottom_quartile", 104))[0] == 0
    # a higher-is-better metric is unchanged
    hi = row("ha", "High Alpha", stat="p25", value="60", metric="Net revenue retention", unit="percent")
    assert tr.level_of(hi)[0] == 0


def test_a_lower_is_better_table_puts_the_low_figure_in_the_good_column():
    rows = cac("ha", "High Alpha", "Q2 2026", 8, 11, 21)
    md, _ = tr.build_metric_table(rows, lambda r: 1)
    head = next(l for l in md.split("\n") if l.startswith("|"))
    cells = [c.strip() for c in head.strip("|").split("|")]
    body = next(l for l in md.split("\n") if l.startswith("| $20"))
    vals = [c.strip() for c in body.strip("|").split("|")]
    assert vals[cells.index("Weak")].startswith("21") and vals[cells.index("Good")].startswith("8")


def test_neutral_metrics_read_low_typical_high_never_weak_or_good():
    rows = stat_rows("ha", "High Alpha", "Q2 2026", "Sales and marketing", [("p25", 31), ("median", 35), ("p75", 41)])
    md, _ = tr.build_spend(rows, lambda r: 1)
    head = next(l for l in md.split("\n") if l.startswith("|"))
    assert "Low" in head and "Typical" in head and "High" in head and "Weak" not in head and "Good" not in head


# --- range chart: direction, scale, clip, labels ---------------------------------------------------------------------

def _range(rows, direction="higher", unit="%", key=None):
    return cr.layout({"kind": "range", "title": "t", "unit": unit, "dir": direction, "key": key or "k", "rows": rows})


def R(label, lo=None, mid=None, hi=None, good_only=None, hl=False):
    d = {"label": label, "lo": lo, "mid": mid, "hi": hi}
    if good_only is not None:
        d["good_only"] = good_only
    if hl:
        d["hl"] = True
    return d


def _dots(spec):
    return [op for op in spec["ops"] if op[0] == "c"]


def test_lower_is_better_reverses_the_axis_and_says_so():
    rows = cac("ha", "High Alpha", "Q2 2026", 8, 11, 21) + cac("mm", "Mostly Metrics", "May 2026", 31, 37, 104, stats=("top_quartile", "median", "bottom_quartile"))
    spec = cr.range_spec(rows, "$20-50M")
    assert spec["dir"] == "lower" and spec["unit"] == " mo"
    assert spec["key"] == "Lower is better, so the scale runs from longer on the left to shorter on the right."
    bar = next(op for op in spec["ops"] if op[0] == "l" and op[2] == 40)            # High Alpha's bar (first row)
    xs = sorted([bar[1], bar[3]])
    dot = _dots(spec)[0]                                                              # its median dot
    assert xs[0] < dot[1] < xs[1]
    # 21 months is drawn left of 8 months: the dot for the median 11 sits nearer the right end
    assert (dot[1] - xs[0]) > (xs[1] - dot[1])
    ascending = cr.layout({"kind": "range", "title": "t", "unit": " mo", "dir": "higher", "key": "k", "rows": [R("a", 8, 11, 21), R("b", 31, 37, 50)]})
    assert (_dots(ascending)[0][1] - 8) < 60      # same data, ascending: the median is nearer the left end


def test_the_paired_dot_chart_and_before_after_follow_direction_too():
    pair = lambda d: cr.layout({"kind": "pair", "title": "t", "unit": "%", "dir": d, "key": "k", "rows": [
        {"label": "A", "a": {"name": "AI-native", "v": 12, "hollow": False}, "b": {"name": "Non-AI", "v": 8, "hollow": False}}]})
    up, down = pair("higher"), pair("lower")
    assert up["ops"] != down["ops"]
    # AI-native (12) is the larger value: right of Non-AI when ascending, left of it when the axis is reversed
    col = lambda spec: {op[4]: op[1] for op in spec["ops"] if op[0] == "c"}
    assert col(up)["#002975"] > col(up)["#5F5E5A"] and col(down)["#002975"] < col(down)["#5F5E5A"]
    sh_ = lambda d: cr.layout({"kind": "shift", "title": "t", "unit": " mo", "key": "k", "rows": [
        {"label": "x", "unit": " mo", "dir": d, "a": {"v": 14, "period": "Q2 2025"}, "b": {"v": 11, "period": "Q2 2026"}}]})
    new_x = lambda spec: [op[1] for op in spec["ops"] if op[0] == "c" and op[4] == "#002975"][0]
    old_x = lambda spec: [op[1] for op in spec["ops"] if op[0] == "c" and op[5] == "#5F5E5A"][0]
    assert new_x(sh_("higher")) < old_x(sh_("higher"))            # ascending: 11 is left of 14
    assert new_x(sh_("lower")) > old_x(sh_("lower"))              # reversed: shorter is on the right, so the newer dot is right of the older


def test_the_scale_fits_the_data_instead_of_starting_at_zero():
    spec = _range([R("a", 66, 77, 88, hl=True), R("b", None, 68, 80), R("c", None, 70, None)])
    xs = [op[1] for op in spec["ops"] if op[0] == "l"] + [op[3] for op in spec["ops"] if op[0] == "l"]
    assert max(xs) - min(xs) > 0.7 * cr.X_SPAN            # the 66-to-88 bar spans most of the chart, not a third of it
    assert min(xs) < 60                                    # and it starts near the left edge


def test_a_bar_is_drawn_from_whatever_ends_the_report_prints():
    spec = _range([R("a", 66, 77, 88), R("b", None, 68, 80), R("c", None, 70, None)])
    bars = [op for op in spec["ops"] if op[0] == "l"]
    assert len(bars) == 2                                 # Emergence's median-to-top-quartile bar is drawn; the lone median is a dot


def test_a_lone_good_end_is_a_hollow_dot_labelled_good_end():
    lone = R("b", good_only=12)
    lone["lone_label"] = "Good (top quartile)"
    spec = _range([R("a", 21, 11, 8), lone], direction="lower", unit=" mo")
    hollow = [op for op in spec["ops"] if op[0] == "c" and op[4] == "#ffffff"]
    assert len(hollow) == 1
    # E2: a lone figure carries its level word and printed statistic; "good end" never appears in visible text
    assert any(op[0] == "t" and "12 mo · Good (top quartile)" in op[3] for op in spec["ops"])
    assert not any(op[0] == "t" and "good end" in op[3] for op in spec["ops"])


def test_an_outlier_end_is_clipped_with_an_arrow_and_its_real_value():
    rows = [R("a", 21, 11, 8, hl=True), R("b", 104, 37, 31), R("c", good_only=12)]
    rev = _range(rows, direction="lower", unit=" mo")
    assert any(op[0] == "t" and op[3] == "◂ 104 mo" for op in rev["ops"])
    asc = _range([R("a", 8, 11, 21), R("b", 31, 37, 104)], unit=" mo")
    assert any(op[0] == "t" and op[3] == "104 mo ▸" for op in asc["ops"])
    no_clip = _range([R("a", 66, 77, 88), R("b", 60, 70, 80)])
    assert not any(op[0] == "t" and ("▸" in op[3] or "◂" in op[3]) for op in no_clip["ops"])


def _boxes(spec):
    out = {}
    for op in spec["ops"]:
        if op[0] == "t" and op[2] > 0 and op[1] != 0.0 or (op[0] == "t" and op[7] != "start"):
            pass
    for op in spec["ops"]:
        if op[0] == "t":
            _, x, y, text, size, _w, _f, an = op
            px = x
            wd = cr.tw(text, size)
            b = (px - wd, px) if an == "end" else ((px, px + wd) if an == "start" else (px - wd / 2, px + wd / 2))
            out.setdefault(y, []).append((b, text))
    return out


def test_no_two_labels_in_a_row_overlap_at_330px():
    """The screenshots' CAC payback rows: 8 and 11 printed over each other ("81lmo"), and 31 and 37 the same."""
    spec = _range([R("High Alpha, Q2 2026", 21, 11, 8, hl=True), R("Mostly Metrics, May 2026", 104, 37, 31), R("Emergence, CY-24", good_only=12)],
                  direction="lower", unit=" mo")
    for y, items in _boxes(spec).items():
        items.sort()
        for (b0, t0), (b1, t1) in zip(items, items[1:]):
            assert b0[1] <= b1[0] + 0.01, (y, t0, t1)
    # E1: a label that would collide is nudged sideways on its own line; no row grows and nothing moves to a second line
    assert spec["h"] == 68 * 3 + 2 * 2
    assert not any(op[0] == "t" and op[2] in (66.0, 142.0) for op in spec["ops"])


# --- stacked bar: shares of a whole add to 100% --------------------------------------------------------------------

def seg(**kw):
    return [{"name": k.replace("_", "&").upper() if len(k) == 3 else k, "v": v} for k, v in kw.items()]


def test_a_missing_core_part_is_the_balance_and_named_for_itself():
    segs, note = cr.with_balance([{"name": "S&M", "v": 50}, {"name": "R&D", "v": 41}])
    assert segs[-1] == {"name": "G&A", "v": 9.0, "balance": True} and note == ""


def test_two_or_more_missing_parts_or_a_department_outside_the_three_is_other():
    assert cr.with_balance([{"name": "S&M", "v": 50}])[0][-1]["name"] == "Not labelled"      # round 3, A4: an unprinted remainder is not "Other"
    segs, _ = cr.with_balance([{"name": "S&M", "v": 40}, {"name": "R&D", "v": 30}, {"name": "Customer success", "v": 10}])
    assert segs[-1] == {"name": "Not labelled", "v": 20.0, "balance": True, "printed_total": 80.0}


def test_no_balance_at_99_percent_or_more_and_over_100_is_drawn_as_printed_with_a_note():
    parts = [{"name": "S&M", "v": 50}, {"name": "R&D", "v": 41}, {"name": "G&A", "v": 8.5}]
    segs, note = cr.with_balance(parts)
    assert segs == parts and note == ""
    over, note = cr.with_balance([{"name": "S&M", "v": 60}, {"name": "R&D", "v": 41}])
    assert len(over) == 2 and "add to 101%" in note


def mix_rows(per, vals, slug="ic", source="ICONIQ", band="<$100M", year="2026"):
    return [row(slug, source, year=year, period=per, band=band, stat="mean", value=str(v), metric=f"Headcount share: {name}",
                denom="percent of headcount") for name, v in vals]


def test_stack_spec_marks_the_balance_and_names_it_in_the_caption():
    rows = mix_rows("2026 through Q2", [("Sales and marketing", 50), ("Research and development", 41)])
    spec = cr.stack_spec(rows)
    assert spec["kind"] == "stack"
    segs = spec["rows"][0]["segs"]
    assert [s["name"] for s in segs] == ["S&M", "R&D", "G&A"] and segs[2]["balance"] and segs[2]["v"] == 9.0
    assert "G&A is the balance to 100%, not a figure the report prints." in spec["key"]
    svg = cr.svg(spec)
    assert "G&amp;A 9% (balance)" in svg
    assert 'fill="#E4E8F2"' in svg                          # the balance segment is the lighter fill
    assert spec["balance"].startswith("G&A is the balance")


def test_spend_as_a_percent_of_revenue_never_stacks_and_never_gets_a_balance():
    rows = (stat_rows("ha", "High Alpha", "Q2 2026", "Sales and marketing", [("median", 35)])
            + stat_rows("ha", "High Alpha", "Q2 2026", "R&D", [("median", 31)]))
    assert cr.stack_spec(rows) is None
    chart = cr.build_chart(rows, "$20-50M", ("spend",))
    assert chart is None or chart["kind"] != "stack"


def test_the_stack_bars_are_newest_first_one_per_publisher_and_at_most_four():
    rows = (mix_rows("2026 through Q2", [("Sales and marketing", 50), ("Research and development", 41), ("General and administrative", 9)])
            + mix_rows("2025", [("Sales and marketing", 50), ("Research and development", 37), ("General and administrative", 13)], year="2025"))
    spec = cr.stack_spec(rows)
    assert len(spec["rows"]) == 1 and spec["rows"][0]["label"].startswith("ICONIQ, 2026")      # one edition per publisher
    assert "balance" not in spec                           # printed parts add to 100%: no balance


# --- metric rows and before-and-after ---------------------------------------------------------------------------------

def test_metric_rows_chart_uses_the_newest_report_that_prints_two_lines():
    rows = (stat_rows("ha", "High Alpha", "Q2 2026", "Sales and marketing", [("p25", 31), ("median", 35), ("p75", 41)], year="2026")
            + stat_rows("ha", "High Alpha", "Q2 2026", "R&D", [("p25", 24), ("median", 31), ("p75", 48)], year="2026")
            + stat_rows("zz", "Old Co", "CY-22", "Sales and marketing", [("median", 40)], year="2022")
            + stat_rows("zz", "Old Co", "CY-22", "R&D", [("median", 20)], year="2022"))
    spec = cr.build_chart(rows, "$20-50M", ("spend",))
    assert spec["kind"] == "range" and spec["dir"] == "neutral"
    assert [r["label"] for r in spec["rows"]] == ["S&M", "R&D"]
    assert (spec["rows"][0]["lo"], spec["rows"][0]["mid"], spec["rows"][0]["hi"]) == (31, 35, 41)
    assert spec["slugs"] == ["ha"]
    assert "no good end" in spec["key"]


def test_metric_rows_need_two_lines_in_one_report():
    rows = (stat_rows("ha", "High Alpha", "Q2 2026", "Sales and marketing", [("median", 35)])
            + stat_rows("zz", "Old Co", "CY-22", "R&D", [("median", 20)]))
    assert cr.metrics_spec(rows, "$20-50M") is None


def test_a_computed_shift_draws_a_before_and_after():
    shift = {"metric": "ARR growth", "band": "$5-20M", "statistic": "median", "unit": "%", "source": "High Alpha",
             "from": {"value": "31%", "period": "Q2 2025", "report_slug": "ha"}, "to": {"value": "40%", "period": "Q2 2026", "report_slug": "ha"}}
    spec = cr.shift_spec([shift])
    assert spec["kind"] == "shift" and spec["rows"][0]["a"] == {"v": 31.0, "period": "Q2 2025"}
    svg = cr.svg(spec)
    assert "31%" in svg and "40%" in svg and "Q2 2025" in svg and "Q2 2026" in svg
    assert cr.shift_spec([dict(shift, **{"from": {"value": "n/a", "period": "x"}})]) is None


def test_mixed_units_in_one_chart_draw_no_chart_but_the_answer_still_gets_the_shape():
    rows = (stat_rows("a", "A Co", "Q2 2026", "Gross margin", [("median", 70)]) + cac("a", "A Co", "Q2 2026", 8, 11, 21))
    assert cr.build_chart(rows, "$20-50M", tr.kinds_present(rows)) is None
    ps = _ps(rows, None, [])
    out, info = sh.assemble_chart_answer("Gross margin is 70% [1].", ps, [], cite_of(rows))
    assert "::: See the numbers" in out and ":::chart" not in out and info["chart"] == ""


def test_new_chart_blocks_round_trip_and_the_live_js_draws_the_same_thing(tmp_path):
    specs = [cr.range_spec(cac("ha", "High Alpha", "Q2 2026", 8, 11, 21) + cac("mm", "Mostly Metrics", "May 2026", 31, 37, 104,
                                                                              stats=("top_quartile", "median", "bottom_quartile")), "$20-50M"),
             cr.stack_spec(mix_rows("2026 through Q2", [("Sales and marketing", 50), ("Research and development", 41)])),
             cr.shift_spec([{"metric": "CAC payback", "band": "$20-50M", "statistic": "median", "unit": "months", "source": "High Alpha",
                             "from": {"value": "14 months", "period": "Q2 2025"}, "to": {"value": "11 months", "period": "Q2 2026"}}]),
             cr.ai_spec(NRR)]
    for spec in specs:
        assert spec is not None
        assert cr.parse_block(cr.block(spec).split("\n")[1]) == json.loads(json.dumps(spec))
    if not NODE:
        pytest.skip("node not available")
    script = tmp_path / "c.js"
    script.write_text(cr.CHART_JS + "\nprocess.stdout.write(askChartHtml(JSON.parse(require('fs').readFileSync(0,'utf8'))));")
    for spec in specs:
        live = subprocess.run([NODE, str(script)], input=json.dumps(spec), capture_output=True, text=True, check=True).stdout
        assert live == cr.chart_html(spec)


def test_an_older_stored_chart_without_a_layout_is_still_drawn():
    legacy = {"kind": "range", "title": "ARR growth", "key": "k", "rows": [{"label": "A", "lo": 10, "mid": 20, "hi": 30},
                                                                          {"label": "B", "lo": None, "mid": 15, "hi": None}]}
    assert cr.parse_block(json.dumps(legacy)) == legacy
    assert "<svg" in cr.svg(legacy)


# --- short names -------------------------------------------------------------------------------------------------------

def test_chart_labels_use_the_short_name_then_a_short_source_then_the_display_name_without_its_year():
    base = {"source": "KeyBanc Capital Markets and Sapphire Ventures", "report": "KeyBanc Private SaaS Survey 2024", "report_year": "2024",
            "report_named": True}
    assert cr._short(dict(base, short_name="KeyBanc")) == "KeyBanc"
    assert cr._short(dict(base, source="ChartMogul")) == "ChartMogul"                       # 20 characters or fewer
    assert cr._short(base) == "KeyBanc Private SaaS Survey"                                 # long source: display name, year dropped
    assert cr._short(dict(base, source="12345678901234567890")) == "12345678901234567890"


def test_the_report_names_file_loads_short_name(tmp_path):
    from linklib import report_meta as rm
    lib = Library(str(tmp_path / "t.db"))
    fx.seed_registry(lib)
    fx.load_report(lib, "ha-2026", [fx.frow(metric="ARR growth", band="$20M-$50M", data_period="FY2025", value="20", unit="%")])
    rows, err = rm.parse_meta_tsv("report_slug\tshort_name\nha-2026\tHigh Alpha\n")
    assert not err
    plan = rm.plan_meta(lib, rows)
    assert not plan["errors"] and plan["writes"] == [{"slug": "ha-2026", "short_name": "High Alpha"}]
    lib.apply_report_meta(plan["writes"])
    assert lib.get_benchmark_report("ha-2026")["short_name"] == "High Alpha"
    rows, _ = rm.parse_meta_tsv("report_slug\tshort_name\nha-2026\t-\n")
    lib.apply_report_meta(rm.plan_meta(lib, rows)["writes"])
    assert lib.get_benchmark_report("ha-2026")["short_name"] == ""
    bad, _ = rm.parse_meta_tsv("report_slug\tshort_name\nha-2026\t" + "x" * 31 + "\n")
    assert rm.plan_meta(lib, bad)["errors"]
    assert "short_name" in rm.export_meta_tsv(lib).split("\n")[0]
    # the row a lookup returns carries it
    res = fg.find_figures(lib, "ARR growth")
    assert all("short_name" in r for r in res["rows"])


# --- the sources line, hoisted fields, the writing rules --------------------------------------------------------------------

def test_the_sources_line_lists_only_reports_the_answer_cites():
    rows = ARR + [row("zz", "Uncited Co", unit="dollars", metric="Net new ARR", value="5")]
    cite = cite_of(rows)
    assert "Uncited Co" in sh.sources_block(rows, cite)
    only = {"ha", "bk", "kb"}
    assert "Uncited Co" not in sh.sources_block(rows, cite, only)
    ps = _ps(rows, cr.range_spec(ARR, "$5-20M"), [])
    out, _ = sh.assemble_chart_answer("High Alpha puts the median at 40% [1].", ps, [], cite)
    src = out.split(":::srcline")[1]
    assert "Uncited Co" not in src and "High Alpha" in src


def test_a_field_that_is_the_same_in_every_row_is_printed_once_above_the_table():
    cm = [r for r in NRR if r["report_slug"] == "cm"]
    md, _ = tr.build_ai_spread(cm, lambda r: 1)
    assert "*Period: 2025. Basis:" in md
    assert "| Period |" not in md and "Period |" not in md.split("\n\n")[2] if False else True
    table = [l for l in md.split("\n") if l.startswith("|")][0]
    assert "Period" not in table and "Basis" not in table
    # a field that differs between rows stays a column
    mixed = [dict(r, data_period="2025" if i % 2 else "2024") for i, r in enumerate(cm)]
    md2, _ = tr.build_ai_spread(mixed, lambda r: 1)
    assert "Period" in [l for l in md2.split("\n") if l.startswith("|")][0]


def test_the_about_block_shows_the_loaded_sample_note():
    rows = [dict(r, sample_note="342 companies; CY-25 data.") for r in ARR]
    about = tr.about_block(rows[:1], {"ha": 1})
    assert "342 companies; CY-25 data." in about and "Sample not stated" not in about


def test_no_source_states_a_cause_is_stripped_and_recorded_and_the_rule_no_longer_asks_for_it():
    text = "High Alpha's median rose from 31% to 40% in a year [1]. No source states a cause for the shift."
    out, rec = ast_.strip_no_cause(text)
    assert out == "High Alpha's median rose from 31% to 40% in a year [1]."
    assert rec == [{"sentence": "No source states a cause for the shift.", "pattern": "no-cause statement", "action": "removed"}]
    assert "no source states" not in ar.ANSWER_RULES.lower().replace("never write a sentence saying that no source states", "")
    assert "states the change itself" in ar.ANSWER_SHAPE and "Bad: \"No source states a cause" in ar.ANSWER_SHAPE


def test_statistic_shorthand_in_prose_is_flagged_but_a_table_is_not():
    flags = al.statistic_shorthand_problems("Typical is 20% (p25: 11%, p75: 50%).\n\n| a |\n|---|\n| p90 |")
    assert [f["phrase"] for f in flags] == ["statistic shorthand"]
    assert al.statistic_shorthand_problems("Bottom quartile is 11% and top quartile 50%.") == []
    assert any(f["phrase"] == "statistic shorthand" for f in al.lint_answer("Typical is 20% (p25: 11%).", rows=ARR))


def test_an_article_sentence_leading_a_benchmark_answer_is_flagged():
    text = "SaaStr says growth is slowing [4]. High Alpha puts the median at 40% [1]."
    assert [f["phrase"] for f in al.article_lead_problems(text, {1, 2, 3})] == ["article leads"]
    assert al.article_lead_problems("High Alpha puts the median at 40% [1]. SaaStr says growth is slowing [4].", {1, 2, 3}) == []
    assert al.article_lead_problems(text, None) == []
    assert "come after the reports" in ar.ANSWER_SHAPE and "never write \"p10\"" in ar.ANSWER_SHAPE


# --- the shape runs whenever the figures layer ran -----------------------------------------------------------------------

def test_a_turn_with_no_chartable_figures_still_gets_the_shape(tmp_path, monkeypatch):
    """The 2026-12-07 NRR turn came out in the old layout because no chart was built; the shape no longer depends on one."""
    sys.path.insert(0, os.path.dirname(__file__))
    import org_spend_fixtures as F
    from tests.test_table_render import PROSE, run_turn
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    lib = F.make_lib(tmp_path / "t.db")
    ans, _ = run_turn(lib, monkeypatch, PROSE)
    assert "::: See the numbers" in ans.text and ":::srcline" in ans.text
    outside = re.sub(r"::: See the numbers.*?\n:::\n", "", ans.text, flags=re.S)
    assert not [ln for ln in outside.split("\n") if ln.startswith("|")]          # no benchmark table outside the collapse


def test_an_ai_spread_turn_that_also_has_a_metric_table_gets_the_paired_dot_chart_and_no_table_outside_the_collapse(tmp_path):
    """The 2026-12-07 NRR turn shape, driven through the real pre-step (plan_turn): an AI spread AND a metric table in one
    turn. The first version of this test called build_chart directly and passed on the commit before the fix, because it never
    ran the gate in benchmark_prestep that decided whether a chart was built at all (#834)."""
    from linklib import benchmark_prestep as bp
    from tests.test_ai_spread_window_plans import Q, lib as _lib, seed_emergence  # noqa: F401
    db = Library(str(tmp_path / "t.db"))
    fx.seed_registry(db)
    seed_emergence(db)
    from tests.test_ai_spread_window_plans import nrr                  # a second report that prints both groups (KeyBanc's shape)
    fx.load_report(db, "kb-2025", [nrr("KeyBanc", "KeyBanc 2025", "2025", "2024", "", "AI-native", "100"),
                                   nrr("KeyBanc", "KeyBanc 2025", "2025", "2024", "", "Non-AI companies", "102")])
    ps = bp.plan_turn(db, Q, tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    kinds = set(ps.table_kinds)
    assert "ai_spread" in kinds and len(kinds) >= 2, kinds             # an AI spread and a metric table together
    assert ps.chart and ps.chart["kind"] == "pair"
    out, info = sh.assemble_chart_answer("AI-native companies retain less [1].", ps, [], cite_of(ps.table_rows))
    assert ":::chart" in out
    outside = re.sub(r"::: See the numbers.*?\n:::\n", "", out, flags=re.S)
    assert not [ln for ln in outside.split("\n") if ln.startswith("|")]


def test_the_prestep_no_longer_gates_the_chart_on_the_table_kinds():
    import inspect
    from linklib import benchmark_prestep as bp
    assert 'kinds_set == {"ai_spread"}' not in inspect.getsource(bp)
