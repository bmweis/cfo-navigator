"""FP&A Buddy: what moves a benchmark (2026-12-09, Phase 2 of the drivers work). A driver chart comes from one report's own
split on a dimension, never from priors and never from a number the code works out; gross margin and other metrics with two
known definitions get two labelled sections; before-and-after arrows have a minimum length; a band that contains the ask ranks
after one in the asked bucket; quartile words are flagged on lower-is-better answers. Publishers and figures are invented
(the shapes are the ones the gallery used)."""
import json
import re
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import answer_lint as al, answer_shape as sh, chart_render as cr, drivers as dv, figures as fg  # noqa: E402
from linklib import standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests.test_answer_redesign import ARR3, _ps, cite_of, row  # noqa: E402

NODE = shutil.which("node")


@pytest.fixture
def lib(tmp_path):
    return Library(str(tmp_path / "lib.db"))


def drow(slug, source, value, dim, std_value, *, band="$20-50M", period="LTM May 2026", metric="CAC payback", unit="months",
         denom="months", segment="private", basis="arr", stat="median", **std):
    r = row(slug, source, year="2026", period=period, band=band, stat=stat, value=str(value), metric=metric, unit=unit, denom=denom,
            segment=segment)
    r["band_basis"] = basis
    r["std"].update({"statistic": stat, "level": "typical", "size_bucket": "", dim: std_value, **std})
    return r


def acv_split(slug="mm", source="Mostly Metrics", vals=(26, 30, 31, 36), period="LTM May 2026", **kw):
    bands = ("<$10K", "$10K-$50K", "$50K-$100K", "$100K+")
    keys = ("<$10k", "$10-50k", "$50-100k", "$100k+")
    return [drow(slug, source, v, "deal_size", k, band=b, basis="other", period=period, **kw) for v, b, k in zip(vals, bands, keys)]


# --- the split comes from ONE report --------------------------------------------------------------------------------

def test_a_cac_turn_with_a_stored_acv_split_draws_what_moves_it_from_one_report():
    pool = acv_split("mm", "Mostly Metrics") + acv_split("zz", "Zeta Group", vals=(20, 22, 25, 29))
    sp = dv.find_split(pool, "deal_size", set())
    assert sp and sp["slug"] in ("mm", "zz") and len({r["report_slug"] for _, r in sp["rows"]}) == 1
    spec = dv.spec_for(sp, "CAC payback", "lower", set())
    assert spec["kind"] == "driver" and spec["slugs"] == [sp["slug"]]
    assert [r["label"] for r in spec["rows"]] == ["<$10K ACV", "$10K-$50K ACV", "$50K-$100K ACV", "$100K+ ACV"]   # natural order
    assert spec["title"].startswith("What moves it: ") and "by ACV" in spec["title"] and "Mostly Metrics" in spec["subtitle"]
    assert spec["dir"] == "lower" and "Lower is better" in spec["key"] and "Bar runs" not in spec["key"]
    assert [op[0] for op in spec["ops"]].count("l") == 0              # dots only, no connecting line


def test_two_reports_that_each_print_part_of_a_split_are_never_joined():
    a = acv_split("mm", "Mostly Metrics")[:2]
    b = acv_split("zz", "Zeta Group", vals=(20, 22, 25, 29))[2:]
    sp = dv.find_split(a + b, "deal_size", set())
    assert sp is not None and len({r["report_slug"] for _, r in sp["rows"]}) == 1 and len(sp["rows"]) == 2
    assert dv.spec_for(sp, "CAC payback", "lower", set()) is None      # two values: a sentence only, never a chart


def test_rows_that_differ_on_more_than_the_driver_are_not_a_split():
    rows = acv_split("mm", "Mostly Metrics")
    rows[1]["data_period"] = "LTM Feb 2026"          # a different period
    rows[2]["std"]["motion"] = "slg"                 # a different motion
    rows[3]["std"]["statistic"] = rows[3]["statistic"] = "p75"
    sp = dv.find_split(rows, "deal_size", set())
    assert sp is None


def test_a_value_printed_twice_with_two_numbers_is_ambiguous_not_a_split():
    rows = acv_split("mm", "Mostly Metrics") + [drow("mm", "Mostly Metrics", 99, "deal_size", "<$10k", band="<$10K", basis="other")]
    assert dv.find_split(rows, "deal_size", set()) is None


def test_public_rows_of_the_same_split_are_their_own_group_and_never_mixed_into_private():
    bt = [("horizontal", 76), ("security", 74), ("gtm", 70)]
    priv = [drow("mm", "Mostly Metrics", v, "business_type", k, metric="Gross margin", unit="percent", denom="percent of revenue",
                 segment=f"private, {k}") for k, v in bt]
    pub = [drow("mm", "Mostly Metrics", v - 10, "business_type", k, metric="Gross margin", unit="percent", denom="percent of revenue",
                segment=f"public, {k}") for k, v in bt]
    sp = dv.find_split(priv + pub, "business_type", set())
    assert sp is not None and len(sp["rows"]) == 3
    assert {r["segment"].split(",")[0] for _, r in sp["rows"]} == {"private"}      # one ownership, never a mixture
    assert sorted(cr._num(r) for _, r in sp["rows"]) == [70, 74, 76]


def test_unordered_values_sort_good_end_first_and_ordered_ones_keep_their_order():
    gm = [drow("mm", "Mostly Metrics", v, "business_type", k, metric="Gross margin", unit="percent", denom="percent of revenue",
               segment=f"private, {k}") for k, v in (("cloud_infra", 65), ("horizontal", 76), ("gtm", 70), ("fintech", 68))]
    sp = dv.find_split(gm, "business_type", set())
    spec = dv.spec_for(sp, "Gross margin", "higher", set())
    assert [r["v"] for r in spec["rows"]] == [76, 70, 68, 65]
    cac = dv.spec_for(dv.find_split(acv_split(vals=(36, 31, 30, 26)), "deal_size", set()), "CAC payback", "lower", set())
    assert [r["v"] for r in cac["rows"]] == [36, 31, 30, 26]          # natural order, whatever the values do
    # the same unordered split on a lower-is-better metric sorts the lowest (best) first
    # (motion used to be the unordered example here; it now has its own order, sales-led first, see test_drivers_motion.py)
    mot = [drow("mm", "Mostly Metrics", v, "ai_role", k) for k, v in (("core", 30), ("supporting", 20), ("none", 25))]
    spec_m = dv.spec_for(dv.find_split(mot, "ai_role", set(), allow_public=True), "CAC payback", "lower", set())
    assert [r["v"] for r in spec_m["rows"]] == [20, 25, 30]


def test_a_driver_split_never_enters_the_main_chart_or_the_tables():
    main = ARR3
    split = dv.find_split(acv_split(metric="ARR growth", unit="percent", denom="percent of prior-year ARR"), "deal_size", set())
    drawn = {"dim": "deal_size", "split": split, "spec": dv.spec_for(split, "ARR growth", "higher", set())}
    ps = _ps(main, cr.range_spec(main, "$5-20M"), [])
    ps.drivers = {"drawn": [drawn], "rows": [r for _, r in split["rows"]], "metric": "ARR growth"}
    out, info = sh.assemble_chart_answer("High Alpha puts the median at 40% [1].", ps, [], cite_of(main + ps.drivers["rows"]), note="")
    blocks = [b for b in out.split(":::chart\n")[1:]]
    assert len(blocks) == 2 and info["driver_charts"] == ["deal_size"]
    main_block = json.loads(blocks[0].split("\n:::")[0])
    assert main_block["kind"] == "range" and not any("ACV" in r["label"] for r in main_block["rows"])
    # The split's rows are printed in "See the numbers" under their own heading, with the report's citation, and nowhere else.
    see = out[out.index("::: See the numbers"):out.index("::: About these reports")]
    assert re.search(r"\*\*ARR growth by [^*]+\*\*: .*\[\d+\]", see) and see.count("ACV") >= 1
    assert "ACV" not in out[:out.index("::: See the numbers")].split(":::chart")[0]


def test_a_metric_with_no_stored_split_draws_nothing_and_names_a_driver_only_from_an_article(monkeypatch, lib):
    lib.seed_metric_drivers()
    main = [drow("mm", "Mostly Metrics", 30, "deal_size", "", metric="CAC payback")]
    main[0]["std"].update(metric="CAC payback")
    monkeypatch.setattr(fg, "find_figures", lambda *a, **k: {"rows": list(main)})
    p = dv.plan(lib, main, "What is a good CAC payback?")
    assert p and p["splits"] == [] and set(p["none"]) == {"deal_size", "motion", "pricing"}
    fin = dv.finalize(p, {(r["report_slug"], r["figure_key"]) for r in p["rows"]})
    assert fin["drawn"] == [] and dv.note(fin) == ""                   # unasked: nothing at all
    note = dv.note(fin, asked_drivers=True)
    assert "no stored report splits" in note and "cited article" in note and "no number" in note


def test_the_note_lets_the_model_name_only_the_dimension_the_split_prints(monkeypatch, lib):
    lib.seed_metric_drivers()
    pool = acv_split()
    main = [drow("mm", "Mostly Metrics", 30, "deal_size", "", metric="CAC payback")]
    monkeypatch.setattr(fg, "find_figures", lambda *a, **k: {"rows": pool + main})
    p = dv.plan(lib, main, "What is a good CAC payback?")
    sent = {(r["report_slug"], r["figure_key"]) for r in p["rows"]}
    fin = dv.finalize(p, sent)
    note = dv.note(fin)
    assert "Name only ACV" in note and "<$10K ACV 26 mo" in note and "$100K+ ACV 36 mo" in note
    assert "sales motion" in note and "Do not name or infer any other driver" in note


def test_a_dimension_the_question_named_is_not_drawn_again(monkeypatch, lib):
    lib.seed_metric_drivers()
    main = [drow("mm", "Mostly Metrics", 30, "deal_size", "", metric="CAC payback")]
    monkeypatch.setattr(fg, "find_figures", lambda *a, **k: {"rows": acv_split() + main})
    p = dv.plan(lib, main, "What is CAC payback for sales-led companies?")
    assert "motion" not in p["dims"]


# --- the driver sentence is flag-only linted ------------------------------------------------------------------------

def test_a_driver_sentence_naming_a_dimension_the_split_does_not_is_flagged():
    bad = "Payback rises with ACV because higher-priced, sales-led deals take longer to close [1]."
    flags = dv.driver_dimension_problems(bad, ["deal_size"])
    assert flags and "sales motion" in flags[0]["snippet"]
    assert dv.driver_dimension_problems("Payback rises with ACV, from 26 months under $10K to 36 months above $100K [1].", ["deal_size"]) == []
    assert dv.driver_dimension_problems(bad, []) == []                  # no split drawn: nothing to bind it to
    assert any(f["phrase"].startswith("driver sentence") for f in al.lint_answer(bad, driver_dims=["deal_size"]))


def test_quartile_words_are_flagged_on_a_lower_is_better_answer_and_not_on_a_higher_one():
    cac = [row("ha", "High Alpha", metric="CAC payback", unit="months", denom="months")]
    nrr = [row("ha", "High Alpha", metric="Net revenue retention", unit="percent")]
    prose = "A bottom-quartile top performer sits at 8 months and a top-quartile laggard at 21 months [1]."
    assert dv.lower_quartile_problems(prose, cac)
    assert dv.lower_quartile_problems(prose, nrr) == []
    assert dv.lower_quartile_problems("| Top quartile | 8 |", cac) == []
    assert any(f["phrase"].startswith("quartile words") for f in al.lint_answer(prose, rows=cac))


# --- two labelled definition sections -------------------------------------------------------------------------------

def _gm(slug, source, vals, *, metric="Gross margin", denom="percent of revenue", std_denom="", band="$20-50M", **kw):
    out = []
    for st, v in zip(("p25", "median", "top_quartile"), vals):
        if v is None:
            continue
        r = row(slug, source, year="2026", period="CY-24", band=band, stat=st, value=str(v), metric=metric, denom=denom, **kw)
        if std_denom:
            r["std"]["denominator"] = std_denom
        r["std"]["metric"] = "Gross margin"
        if std_denom == "pct_subscription_revenue":
            r["form_asked"] = True      # round 17: the subscription form is drawn only when the question names it
        out.append(r)
    return out


def test_gross_margin_shows_total_and_subscription_as_two_sections_on_one_scale():
    total = _gm("mm", "Mostly Metrics", (66, 77, 88), std_denom="pct_revenue") + _gm("bk", "Benchmarkit", (71, 79, 85), std_denom="pct_revenue")
    sub = _gm("ha", "High Alpha", (71, 78, 84), denom="percent of subscription revenue", std_denom="pct_subscription_revenue") \
        + _gm("bk2", "Benchmarkit 2", (None, 86, None), denom="percent of subscription revenue", std_denom="pct_subscription_revenue")
    spec = cr.range_spec(total + sub, "$20M-$50M")
    assert [r["sec"] for r in spec["rows"]] == ["Total gross margin"] * 2 + ["Subscription gross margin"] * 2   # the larger section first
    assert spec["key"].count("Each section is a different definition")
    ops = spec["ops"]
    heads = [o for o in ops if o[0] == "t" and o[3] in ("Total gross margin", "Subscription gross margin")]
    assert len(heads) == 2 and heads[0][4] == 13 and heads[0][5] == 600
    # one scale: the 86 sits to the right of the 84 and the 88 is the right-most end of the whole chart
    xs = [o[1] for o in ops if o[0] == "c"]
    assert max(xs) <= cr.W


def test_an_unstated_denominator_with_subscription_in_the_metric_name_is_the_subscription_definition():
    total = _gm("mm", "Mostly Metrics", (66, 77, 88), std_denom="pct_revenue") + _gm("bk", "Benchmarkit", (71, 79, 85), std_denom="pct_revenue")
    unstated = _gm("bm", "Benchmarkit 2026", (None, 82, None), metric="Subscription gross margin", denom="")
    unstated += _gm("ha", "High Alpha", (71, 78, 84), metric="Software gross margin", denom="not stated")
    spec = cr.range_spec(total + unstated, "$20M-$50M")
    assert {r["sec"] for r in spec["rows"] if "Benchmarkit 2026" in r["label"] or "High Alpha" in r["label"]} == {"Subscription gross margin"}
    assert {r["sec"] for r in spec["rows"] if "Mostly" in r["label"]} == {"Total gross margin"}
    # a row with no definition and no such word is compatible with either, and joins the larger group
    plain = _gm("pp", "Plain Co", (None, 80, None), denom="")
    spec2 = cr.range_spec(total + plain, "$20M-$50M")
    assert all("sec" not in r for r in spec2["rows"])                  # one definition only: no sections


def test_cac_payback_with_two_known_definitions_gets_two_sections_the_larger_first():
    base = dict(metric="CAC payback", unit="months")
    a = [row("ha", "High Alpha", period="Q2 2026", band="$20-50M", stat="median", value="11", denom="months", **base),
         row("bk", "Benchmarkit", period="CY-25", band="$20-50M", stat="median", value="14", denom="months", **base)]
    b = [row("mm", "Mostly Metrics", period="LTM May 2026", band="$20-50M", stat="median", value="30",
             denom="months, (LTM S&M + COGS) / new ARR", **base)]
    for r in a:
        r["std"]["denominator"] = "months"
    b[0]["std"]["denominator"] = "months_gm_adjusted"
    spec = cr.range_spec(a + b, "$20M-$50M")
    secs = [r["sec"] for r in spec["rows"]]
    assert secs[0].startswith("CAC payback") and secs[-1].startswith("CAC payback") and secs[0] != secs[-1]
    assert "COGS" in secs[-1] and "Not charted" not in spec["key"]


# --- before-and-after arrows ----------------------------------------------------------------------------------------

def _shift(a, b):
    return cr.shift_spec([{"from": {"value": f"{a}%", "period": "CY-23", "source": "Benchmarkit"},
                           "to": {"value": f"{b}%", "period": "CY-24", "source": "Benchmarkit"}, "unit": "%",
                           "statistic": "median", "metric": "total gross margin", "band": ""}])


def _shift_lower(a, b):
    return cr.shift_spec([{"from": {"value": f"{a} months", "period": "CY-23", "source": "Benchmarkit"},
                           "to": {"value": f"{b} months", "period": "CY-24", "source": "Benchmarkit"}, "unit": "months",
                           "statistic": "median", "metric": "CAC payback", "band": ""}])


def _arrow_geometry(spec):
    """(open dot x, filled dot x, shaft start, shaft end, arrowhead tip, arrowhead base) of the first row."""
    dots = [o for o in spec["ops"] if o[0] == "c"]
    open_x = next(o[1] for o in dots if o[4] == "#ffffff")
    fill_x = next(o[1] for o in dots if o[4] != "#ffffff")
    line = next(o for o in spec["ops"] if o[0] == "l")
    head = next(o for o in spec["ops"] if o[0] == "p")
    nums = [float(x) for x in __import__("re").findall(r"-?\d+(?:\.\d+)?", head[1])]
    base, tip = nums[0], nums[2]
    return open_x, fill_x, line[1], line[3], tip, base


@pytest.mark.parametrize("make", [lambda: _shift(72, 76), lambda: _shift(10, 60), lambda: _shift(40, 41), lambda: _shift(72, 72)])
def test_the_arrow_leaves_a_gap_at_both_dots_and_keeps_a_shaft(make):
    open_x, fill_x, start, _end, tip, base = _arrow_geometry(make())
    d = 1 if fill_x >= open_x else -1
    assert (start - open_x) * d >= cr.SHIFT_OPEN_EDGE + cr.SHIFT_TAIL_GAP - 0.6      # about 4px clear of the open dot's edge
    assert (fill_x - tip) * d >= cr.SHIFT_FILL_EDGE + cr.SHIFT_TIP_GAP - 0.6         # about 6px short of the filled dot's edge
    assert (base - start) * d >= cr.SHIFT_MIN_SHAFT - 0.6                            # the visible shaft is at least 24px
    assert (fill_x - open_x) * d >= cr.SHIFT_MIN_GAP - 0.01


def test_a_lower_is_better_row_points_left_with_the_same_gaps():
    spec = _shift_lower(20, 14)                                            # a fall in a lower-is-better metric: good end on the right
    open_x, fill_x, start, _end, tip, base = _arrow_geometry(spec)
    assert fill_x > open_x
    spec = _shift_lower(14, 20)                                            # a rise: the arrow points left
    open_x, fill_x, start, _end, tip, base = _arrow_geometry(spec)
    assert fill_x < open_x
    assert (open_x - start) >= cr.SHIFT_OPEN_EDGE + cr.SHIFT_TAIL_GAP - 0.6
    assert (tip - fill_x) >= cr.SHIFT_FILL_EDGE + cr.SHIFT_TIP_GAP - 0.6
    assert (start - base) >= cr.SHIFT_MIN_SHAFT - 0.6


def test_the_live_page_draws_the_arrow_rows_string_for_string(tmp_path):
    if not NODE:
        pytest.skip("node not available")
    script = tmp_path / "c.js"
    script.write_text(cr.CHART_JS + "\nprocess.stdout.write(askChartHtml(JSON.parse(require('fs').readFileSync(0,'utf8'))));")
    for spec in (_shift(72, 76), _shift(10, 60), _shift_lower(14, 20)):
        live = subprocess.run([NODE, str(script)], input=json.dumps(spec), capture_output=True, text=True, check=True).stdout
        assert live == cr.chart_html(spec)


def test_each_before_and_after_row_has_its_own_scale_with_a_minimum_axis_span():
    """Revised 2026-12-09: a per-row scale plus a minimum span (20 points, 12 months, else 20% of the larger value), so a
    4-point change draws a short arrow, a 50-point change a long one, and a 1-point change sits on the minimum gap."""
    gap = lambda sp: (lambda d: d[1] - d[0])(sorted(o[1] for o in sp["ops"] if o[0] == "c"))
    wide, small, tiny = _shift(10, 60), _shift(72, 76), _shift(40, 41)
    assert gap(wide) >= 2 * gap(small)                                   # the 50-point arrow is at least twice the 4-point one
    mid = _shift(72, 82)
    assert gap(mid) > cr.SHIFT_MIN_GAP + 15 and gap(wide) > gap(mid)     # 10 points of a 20-point span: a clearly longer arrow
    # at the 190px plot width 4 points of the 20-point span is 38px, under the minimum gap, so 4 points and 1 point both sit on it
    assert abs(gap(tiny) - cr.SHIFT_MIN_GAP) < 0.5 and abs(gap(small) - cr.SHIFT_MIN_GAP) < 0.5
    assert [o[1] for o in small["ops"] if o[0] == "c"][0] < [o[1] for o in small["ops"] if o[0] == "c"][1]


def test_the_minimum_axis_span_follows_the_unit():
    assert cr._shift_min_span("%", 72, 76) == 20
    assert cr._shift_min_span("mo", 10, 11) == 12
    assert cr._shift_min_span("x", 3.0, 4.0) == pytest.approx(0.8)       # 20% of the larger value


# --- row order ------------------------------------------------------------------------------------------------------

def test_rows_in_the_asked_size_bucket_lead_the_range_chart_and_carry_the_highlight():
    gm = dict(metric="Gross margin", denom="percent of revenue")
    ic = [row("ic", "ICONIQ", year="2026", period="Q3 2026", band="<$100M", stat="median", value="77", match="exact", **gm)]
    mm = [row("mm", "Mostly Metrics", year="2026", period="LTM May 2026", band="$25M-$50M", stat=st, value=str(v), **gm)
          for st, v in (("p25", 66), ("median", 77), ("top_quartile", 88))]
    ha = [row("ha", "High Alpha", year="2025", period="Q2 2025", band="$20-50M", stat="median", value="78", **gm)]
    for r in mm + ic + ha:
        r["std"]["metric"] = "Gross margin"
    spec = cr.range_spec(ic + mm + ha, "$20M-$50M")
    labels = [r["label"] for r in spec["rows"]]
    assert labels[0].startswith("Mostly Metrics") and labels[-1].startswith("ICONIQ")
    assert [bool(r.get("hl")) for r in spec["rows"]] == [True, True, False]      # navy: the asked band or one inside it; grey: a wider band


def test_band_pref_has_three_tiers_in_the_bucket_then_containing_then_adjacent():
    mk = lambda band, match="exact": dict(row("x", "X", band=band, match=match), band_basis="arr")
    t = lambda r: cr._band_pref(r, "$20M-$50M")[0]
    assert (t(mk("$25M-$50M")), t(mk("<$100M")), t(mk("$5-20M", "adjacent_band"))) == (0, 1, 2)
    assert t(mk("$20M-$50M")) == 0


# --- the driver chart's twin, and the admin loaders -----------------------------------------------------------------

def test_the_live_page_draws_the_driver_chart_string_for_string(tmp_path):
    if not NODE:
        pytest.skip("node not available")
    sp = dv.find_split(acv_split(), "deal_size", set())
    specs = [dv.spec_for(sp, "CAC payback", "lower", set())]
    script = tmp_path / "c.js"
    script.write_text(cr.CHART_JS + "\nprocess.stdout.write(askChartHtml(JSON.parse(require('fs').readFileSync(0,'utf8'))));")
    for spec in specs:
        live = subprocess.run([NODE, str(script)], input=json.dumps(spec), capture_output=True, text=True, check=True).stdout
        assert live == cr.chart_html(spec)
        assert cr.parse_block(json.dumps(spec)) == spec


def test_business_type_is_a_slice_dimension_and_a_row_carrying_it_is_out_of_the_default_population():
    assert "business_type" in fg.SLICE_DIMENSIONS and "vertical" in fg.SV_ALLOWED["business_type"]
    r = row("mm", "Mostly Metrics")
    r["std"]["business_type"] = "cloud_infra"
    assert ("business_type", "cloud_infra") in fg.row_populations(r)
    assert fg.row_populations(row("mm", "Mostly Metrics")) == []


def test_the_slice_loader_refuses_a_business_type_value_off_the_list_naming_the_row():
    head = "dimension\traw_name\tstd_value\tstatus\treport_slug\n"
    rows, errors = ss.parse_slice_tsv(head + "business_type\tprivate, Cloud platforms and infra\tcloud_infra\tsafe\tmm\n"
                                      "business_type\tpublic, Quantum widgets\tquantum\tsafe\tmm\n")
    assert len(rows) == 1 and len(errors) == 1
    assert "Line 3" in errors[0] and "public, Quantum widgets" in errors[0] and "quantum" in errors[0] and "cloud_infra" in errors[0]


def test_the_batch_17_shape_stamps_business_type_from_the_segment(lib):
    for slug in ("mm",):
        lib.conn.execute("INSERT INTO benchmark_reports (report_slug, report, loaded_at) VALUES (?, ?, ?)", (slug, "Mostly Metrics", "2026-01-01"))
    lib.conn.commit()
    body = ("dimension\traw_name\tstd_value\tstatus\treport_slug\n"
            "business_type\tprivate, Cloud platforms and infra\tcloud_infra\tsafe\tmm\n"
            "business_type\tpublic, Vertical SaaS\tvertical\tsafe\tmm\n")
    rows, errors = ss.parse_slice_tsv(body)
    assert not errors
    plan = ss.plan_slice_map(lib, rows)
    assert not plan["errors"]
    lib.apply_slice_map(plan["writes"])
    slices = ss.load_slices(lib)
    got = ss.slice_values({"report_slug": "mm", "segment": "private, Cloud platforms and infra", "band": "", "denominator": ""}, slices)
    assert got["business_type"] == "cloud_infra"
    assert ss.slice_values({"report_slug": "mm", "segment": "public, Vertical SaaS", "band": "", "denominator": ""}, slices)["business_type"] == "vertical"


def test_metric_drivers_seed_once_loader_and_export_round_trip(lib):
    assert lib.seed_metric_drivers() > 0 and lib.seed_metric_drivers() == 0          # flagged, not an emptiness check
    table = ss.load_drivers(lib)
    assert table["gross margin"] == ["business_type", "size"]
    assert table["cac payback"] == ["deal_size", "motion", "pricing"]
    assert table["expenses as a % of revenue"][0] == "size" and table["operating expenses"][0] == "size"
    lib.conn.execute("DELETE FROM metric_drivers WHERE metric = 'Burn Multiple'")
    lib.conn.commit()
    lib.seed_metric_drivers()
    assert "burn multiple" not in ss.load_drivers(lib)                                # a row deleted on purpose stays deleted
    assert ss.drivers_for(table, "CAC payback") == ["deal_size", "motion", "pricing"]
    for name in ("Gross Margin", "CAC Payback", "Net Dollar Retention (NRR / NDR)"):
        lib.conn.execute("INSERT OR IGNORE INTO metric_registry (canonical_metric, card_url) VALUES (?, '')", (name,))
    lib.conn.commit()
    tsv = ss.export_drivers_tsv(lib)
    rows, errors = ss.parse_driver_tsv(tsv)
    assert not errors
    plan = ss.plan_drivers(lib, [r for r in rows if r["metric"] in ("Gross Margin", "CAC Payback")])
    assert not plan["errors"] and plan["writes"] == [] and plan["unchanged"] > 0


def test_the_driver_loader_refuses_an_unknown_dimension_a_bad_rank_and_an_unregistered_metric(lib):
    head = "metric\tdimension\trank\n"
    _, e1 = ss.parse_driver_tsv(head + "Gross Margin\tcolour\t1\n")
    _, e2 = ss.parse_driver_tsv(head + "Gross Margin\tsize\t0\n")
    assert "colour" in e1[0] and "rank" in e2[0]
    rows, errors = ss.parse_driver_tsv(head + "Not A Metric\tsize\t1\n")
    assert not errors
    plan = ss.plan_drivers(lib, rows)
    assert plan["errors"] and "Not A Metric" in plan["errors"][0] and plan["writes"] == []


# --- addendum 2026-12-09: dated splits, matching definition, printed bands, untagged-row audit -----------------------------

def bm_split(vals=(11, 12, 18, 17, 22), period="CY-25", slug="bm26", source="Benchmarkit", **kw):
    """Benchmarkit-shaped ACV split: <$5K and $5K-$10K share ONE std bucket (<$10k), so only the printed band tells them apart."""
    bands = ("<$5K", "$5K-$10K", "$10K-$25K", "$25K-$50K", "$50K-$100K")
    keys = ("<$10k", "<$10k", "$10-50k", "$10-50k", "$50-100k")
    kw.setdefault("denom", "months, gross-margin adjusted")
    return [drow(slug, source, v, "deal_size", k, band=b, basis="acv", period=period, denominator=None, **kw) if False else
            drow(slug, source, v, "deal_size", k, band=b, basis="acv", period=period, **kw)
            for v, b, k in zip(vals, bands, keys)]


def test_two_printed_bands_in_one_std_bucket_are_two_values_not_an_ambiguous_one():
    sp = dv.find_split(bm_split(), "deal_size", set())
    assert sp is not None and len(sp["rows"]) == 5
    spec = dv.spec_for(sp, "CAC payback", "lower", set())
    assert [r["label"] for r in spec["rows"]] == ["<$5K ACV", "$5K-$10K ACV", "$10K-$25K ACV", "$25K-$50K ACV", "$50K-$100K ACV"]
    assert [r["v"] for r in spec["rows"]] == [11, 12, 18, 17, 22]       # printed bands in lower-bound order, the report's own numbers


def test_the_same_printed_band_with_two_numbers_is_still_ambiguous():
    rows = bm_split() + [drow("bm26", "Benchmarkit", 99, "deal_size", "<$10k", band="<$5K", basis="acv", period="CY-25",
                              denom="months, gross-margin adjusted")]
    assert dv.find_split(rows, "deal_size", set()) is None


def test_bands_are_ordered_by_their_lower_bound_whatever_order_the_rows_arrive_in():
    rows = list(reversed(bm_split()))
    sp = dv.find_split(rows, "deal_size", set())
    assert [fg.parse_band(r["band"])["lo"] for _, r in sp["rows"]] == sorted(fg.parse_band(r["band"])["lo"] for _, r in sp["rows"])


def _series_pool(top_slug, top_year, newer=None):
    """Benchmarkit 2026 (CY-25) prints the split; `newer` is a newer edition of the SAME series that does not."""
    rows = bm_split(slug=top_slug)
    for r in rows:
        r["report_year"] = str(top_year)
        r["report"] = "Benchmarkit SaaS Metrics " + str(top_year)
        r["source"] = "Benchmarkit"
    if newer:
        o = drow("bm27", "Benchmarkit", 30, "deal_size", "$10-50k", band="$20-50M", basis="arr", period="CY-26")
        o.update({"report_year": str(newer), "report": "Benchmarkit SaaS Metrics " + str(newer), "source": "Benchmarkit"})
        rows.append(o)
    return rows


def _older(pool, slug):
    plan_ = {"editions": fg.report_editions(pool), "families": {r["report_slug"]: fg._family(r) for r in pool}}
    sp = dv.find_split([r for r in pool if r["report_slug"] == slug], "deal_size", set())
    return dv.spec_for(sp, "CAC payback", "lower", set(), dv.is_older(plan_, sp["top"]))


def test_a_split_from_the_newest_edition_of_its_series_is_not_labelled_older_even_when_another_publisher_is_newer():
    pool = _series_pool("bm26", 2026) + [drow("ha26", "High Alpha", 20, "deal_size", "<$10k", period="Q2 2026")]
    pool[-1].update({"report": "High Alpha SaaS Benchmarks", "report_year": "2026"})
    spec = _older(pool, "bm26")
    assert "(older edition)" not in spec["subtitle"] and "CY-25" in spec["subtitle"]


def test_a_split_whose_series_has_a_newer_edition_that_does_not_print_it_is_labelled_older_with_its_period():
    spec = _older(_series_pool("bm26", 2026, newer=2027), "bm26")
    assert "(older edition)" in spec["subtitle"] and "CY-25" in spec["subtitle"]


def test_a_split_whose_definition_matches_the_main_charts_first_section_is_preferred_over_a_newer_one():
    mm = acv_split("mm", "Mostly Metrics")                                 # newer, COGS-inclusive "months"
    for r in mm:
        r["std"]["denominator"] = "months"
    bm = bm_split()                                                        # older, gross-margin adjusted
    for r in bm:
        r["std"]["denominator"] = "months_gm_adjusted"
    first = cr._def_key(bm[0], True)
    best, alt = dv._pick(mm + bm, "deal_size", set(), first)
    assert best["slug"] == "bm26" and alt is not None and alt["slug"] == "mm"
    # with no first definition known, the newest wins as before
    assert dv.find_split(mm + bm, "deal_size", set())["slug"] == "mm"


def test_with_no_matching_split_the_other_one_is_used_and_names_its_definition():
    mm = acv_split("mm", "Mostly Metrics")
    for r in mm:
        r["std"]["denominator"] = "months"
    first = ("std", "months_gm_adjusted")
    best, alt = dv._pick(mm, "deal_size", set(), first)
    assert best["slug"] == "mm" and alt is None
    spec = dv.spec_for(best, "CAC payback", "lower", {first})
    assert "Basis:" in spec["key"]


def test_a_split_on_another_definition_goes_to_see_the_numbers_named_with_its_definition():
    mm = acv_split("mm", "Mostly Metrics")
    for r in mm:
        r["std"]["denominator"] = "months"
    bm = bm_split()
    for r in bm:
        r["std"]["denominator"] = "months_gm_adjusted"
    first = cr._def_key(bm[0], True)
    best, alt = dv._pick(mm + bm, "deal_size", set(), first)
    plan_ = {"metric": "CAC payback", "direction": "lower"}
    md = dv.alt_table(plan_, {"alt": alt}, lambda r: 7)
    assert "different definition" in md and "Mostly Metrics" in md and "[7]" in md and "| $100K+ |" in md
    assert dv.alt_table(plan_, {"alt": None}, lambda r: 7) == ""


def test_the_audit_lists_untagged_split_rows_by_report(tmp_path):
    from scripts import audit_untagged_splits as au
    rows = [{"report_slug": "bm26", "source": "Benchmarkit", "band": "<$5K", "band_basis": "acv", "std": {"deal_size": ""}},
            {"report_slug": "bm26", "source": "Benchmarkit", "band": "$5K-$10K", "band_basis": "acv", "std": {"deal_size": ""}},
            {"report_slug": "bm26", "source": "Benchmarkit", "band": "$10K-$25K", "band_basis": "acv", "std": {"deal_size": "$10-50k"}},
            {"report_slug": "xx", "source": "Other", "band": "$20-50M", "band_basis": "arr", "std": {"deal_size": ""}}]
    out = au.untagged_by_report(rows)
    assert list(out) == ["bm26"] and out["bm26"]["count"] == 2 and out["bm26"]["bands"] == ["<$5K", "$5K-$10K"]


def test_an_acronym_metric_keeps_its_capitals_in_the_driver_title():
    spec = dv.spec_for(dv.find_split(acv_split(), "deal_size", set()), "CAC payback", "lower", set())
    assert spec["title"].startswith("What moves it: CAC payback by ACV")
    gm = [drow("mm", "Mostly Metrics", v, "business_type", k, metric="Gross margin", unit="percent", denom="percent of revenue",
               segment=f"private, {k}") for k, v in (("cloud_infra", 65), ("horizontal", 76), ("gtm", 70))]
    assert dv.spec_for(dv.find_split(gm, "business_type", set()), "Gross margin", "higher", set())["title"].startswith("What moves it: gross margin by")
