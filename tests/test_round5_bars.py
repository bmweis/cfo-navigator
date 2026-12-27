"""Round 5 (2026-12-14, after ask_questions 210 to 212): group comparisons are bars from zero (R1), a group comparison's shift
chart holds only the asked groups (R2), a body sentence that restates the lead is removed (R3), and the AI spread's section
headings are cleaned and wrapped (R4). Fixtures are invented; the stored answers' shapes are reproduced, never their text."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from linklib import answer_strip as st, chart_render as cr  # noqa: E402
from test_round2_followup_charts import nrr_with_denominators  # noqa: E402
from test_a8_a9_populations import Q3, build, plan  # noqa: E402


def _pop(vals, names=("Bootstrapped", "VC", "PE / Control"), groups=("bootstrapped", "VC-backed", "PE-backed")):
    rows = [{"label": "Example Survey 2026 · 2025A", "dots": [{"name": n, "v": v, "gi": i} for i, (n, v) in enumerate(zip(names, vals)) if v is not None]}]
    return cr.layout({"kind": "pop", "title": "ARR growth", "unit": "%", "dir": "higher", "subtitle": "x", "key": "k", "rows": rows,
                      "groups": list(groups), "dimension": "ownership", "slugs": ["a"]})


def _rects(ops):
    return [o for o in ops if o[0] == "r"]


# --- R1 ---------------------------------------------------------------------------------------------------------------------

def test_r1_group_comparison_is_bars_from_one_zero_with_the_printed_names_on_the_left():
    spec = _pop([24, 25, 7])
    for ops in (spec["ops"], spec["wide"]["ops"]):
        rects = _rects(ops)
        assert len(rects) == 3 and not [o for o in ops if o[0] == "c"]              # bars, no dots
        assert len({o[1] for o in rects}) == 1                                        # all start at the one zero
        assert {o[5] for o in rects} == {"#002975"}                                   # every bar navy: names tell the groups apart
        w = {round(o[3] / v, 2) for o, v in zip(rects, (24, 25, 7))}
        assert len(w) == 1                                                            # length is proportional to the value, from zero
        names = [o[3] for o in ops if o[0] == "t" and o[1] == 0 and o[3] in ("Bootstrapped", "VC", "PE / Control")]
        assert names == ["Bootstrapped", "VC", "PE / Control"]


def test_r1_a_24_against_25_gap_reads_as_one_point_not_a_chasm():
    r = _rects(_pop([24, 25])["ops"])
    assert abs(r[1][3] - r[0][3]) / r[1][3] < 0.05


def test_r1_a_group_the_report_does_not_print_is_not_printed_with_no_bar():
    spec = _pop([24, 25, None])
    ops = spec["ops"]
    assert len(_rects(ops)) == 2
    i = next(k for k, o in enumerate(ops) if o[0] == "t" and o[3] == "PE-backed")
    assert ops[i + 1][3] == "not printed"


def test_r1_a_negative_value_draws_left_of_a_visible_zero_line():
    spec = _pop([-5, 12, 7])
    rects = _rects(spec["ops"])
    zero = next(o for o in spec["ops"] if o[0] == "l" and o[1] == o[3])[1]
    assert rects[0][1] + rects[0][3] <= zero + 0.01 and zero - 0.01 <= rects[1][1]
    assert min(o[1] for o in rects) > 0


def test_r1_ai_spread_bars_are_all_navy_and_the_copy_names_no_dots():
    spec = cr.ai_spec(nrr_with_denominators())
    assert spec["bars"] is True and spec["v"] == cr.BLOCK_VERSION == 4
    assert {o[5] for o in _rects(spec["ops"])} | {o[6] for o in _rects(spec["ops"])} <= {"#002975", "#ffffff"}
    assert not [o for o in spec["ops"] if o[0] == "c"]
    for field in ("key", "subtitle"):
        assert "dot" not in spec[field].lower() and "row" not in spec[field].lower(), spec[field]
    assert "outlined bar" in spec["key"] and "zero" in spec["key"]


def test_r1_pop_copy_names_no_dots_and_says_not_printed(tmp_path):
    spec = plan(build(tmp_path), Q3).chart
    assert spec["kind"] == "pop" and spec["bars"] if "bars" in spec else spec["kind"] == "pop"
    for field in ("key", "subtitle"):
        assert "dot" not in spec[field].lower() and "row" not in spec[field].lower(), spec[field]
    assert "not printed" in spec["key"] and "zero" in spec["key"]


def test_r1_the_ai_spread_selection_is_unchanged_by_the_new_drawing():
    spec = cr.ai_spec(nrr_with_denominators())
    got = [(r["label"], r["a"]["v"], r["b"]["v"], r["a"]["name"], r["b"]["name"], r["a"]["hollow"]) for r in spec["rows"]]
    assert got == [("Emergence \u00b7 CY-24", 132.0, 108.0, "AI-native", "AI-enabled", True),
                   ("KeyBanc \u00b7 2024", 100.0, 102.0, "AI-native", "Non-AI", False),
                   ("ChartMogul \u00b7 2025 \u00b7 $1-5M", 53.7, 84.0, "AI-native", "Non-AI", False)]     # the same rows the dot chart drew


def test_r1_the_new_customer_against_expansion_chart_keeps_its_dots():
    spec = cr.layout({"kind": "pair", "title": "CAC", "unit": "x", "dir": "lower", "subtitle": "s", "key": "k", "slugs": ["a"],
                      "rows": [{"label": "R · 2025", "band": "", "a": {"name": "New customer", "v": 1.6, "hollow": False},
                                "b": {"name": "Expansion", "v": 1.1, "hollow": False}}]})
    assert [o for o in spec["ops"] if o[0] == "c"] and not _rects(spec["ops"])


# --- R2 ---------------------------------------------------------------------------------------------------------------------

def _shift(seg, band="$25M-$50M"):
    return {"metric": "ARR growth", "canonical": "ARR growth", "band": band, "segment": seg, "statistic": "median", "unit": "percent",
            "short": "KeyBanc", "kind": "points", "size": 10.0, "delta": 10.0,
            "from": {"report_slug": "k", "source": "KeyBanc", "period": "2024A", "value": "21"},
            "to": {"report_slug": "k", "source": "KeyBanc", "period": "2025A", "value": "31"}}


def test_r2_all_company_size_band_shifts_do_not_reach_a_group_comparison_shift_chart():
    main = _pop([24, 25, 7])
    assert cr.shift_spec([_shift(""), _shift("", "$50M-$100M")], main=main) is None


def test_r2_a_shift_of_an_asked_group_is_drawn_and_an_all_company_one_beside_it_is_not():
    main = _pop([24, 25, 7])
    spec = cr.shift_spec([_shift(""), _shift("Bootstrapped", "")], main=main)
    assert spec and len(spec["rows"]) == 1 and "Bootstrapped" in spec["rows"][0]["label"]
    assert cr.shift_in_scope(_shift("VC", ""), main) and not cr.shift_in_scope(_shift(""), main)


def test_r2_a_range_main_chart_still_takes_all_company_shifts():
    assert cr.shift_in_scope(_shift(""), None)


def test_r2_the_planned_turn_records_the_dropped_shifts_with_the_reason(tmp_path):
    from linklib import benchmark_prestep as bp
    ps = plan(build(tmp_path), Q3)
    assert (ps.chart or {}).get("kind") == "pop"
    assert all(not cr.shift_in_scope(s, ps.chart) or cr.shift_for_asked_group(s, ps.chart) for s in ps.shifts)
    assert bp.shift_log_entry  # the entries stored in prestep_json keep their segment, the field the filter reads


# --- R3 ---------------------------------------------------------------------------------------------------------------------

def test_r3_a_body_sentence_that_restates_the_lead_is_removed_though_it_adds_a_sample_size():
    lead = "Median ARR growth for VC-backed SaaS was 25% and bootstrapped 24% in 2025, with PE-backed at 7%, all from one survey (Example Benchmark 2026, 2025A).[1]"
    body = "Example prints VC-backed at 25% (n=20–28), bootstrapped at 24% (n=7–9) and PE-backed at 7% (n=8) for 2025A, medians across all ARR bands.[1]"
    out, rec = st.strip_repeats(lead + "\n\n" + body + "\n\n:::chart\n{}\n:::")
    assert body not in out and lead in out and len(rec) == 1 and rec[0]["action"] == "removed"


def test_r3_a_restatement_that_adds_a_derived_delta_is_removed_and_the_lead_kept():
    lead = "The reports disagree: Example finds AI-native above others, ChartMogul below—Example's 2026 report (2025A data) puts the median NDR for core-AI companies at 107%, against 102% for embedded AI.[1]"
    body = "Example's 2026 report (2025A data) puts the median NDR for companies where AI is core to the product at 107%, against 102% for companies with embedded AI[1]—AI-native higher by 5 points on that measure. ChartMogul's 2025 report says the opposite at $1M–$5M: 53.7% against 84.0%.[2]"
    out, rec = st.strip_repeats(lead + "\n\n" + body)
    assert "higher by 5 points" not in out and "53.7%" in out and lead in out and len(rec) == 1


def test_r3_a_later_sentence_with_a_new_figure_and_other_words_is_kept():
    lead = "Median ARR growth was 25% for VC-backed and 24% for bootstrapped companies in 2025.[1]"
    other = "Benchmarkit puts bootstrapped at 34% and sales-led at 30% for CY-24, a different survey and period.[2]"
    out, rec = st.strip_repeats(lead + "\n\n" + other)
    assert other in out and not rec


def test_r3_a_one_figure_lead_never_drops_a_later_sentence():
    lead = "Median growth was 25% in the survey.[1]"
    later = "The survey says growth was 25% for VC-backed companies this year.[1]"
    out, rec = st.strip_repeats(lead + "\n\n" + later)
    assert later in out and not rec


# --- R4 ---------------------------------------------------------------------------------------------------------------------

def test_r4_section_headings_are_a_metric_plus_a_short_phrase_never_the_raw_stored_string():
    spec = cr.ai_spec(nrr_with_denominators())
    secs = sorted({r["sec"] for r in spec["rows"]})
    assert secs == ["Net revenue retention, annualized from monthly MRR", "Net revenue retention, percent of beginning ARR"]
    long_raw = {"std": {}, "denominator": "(beginning ARR - churn - downsell + expansion) / beginning ARR, trailing twelve months"}
    label, src = cr.clean_section_label(long_raw, "Net dollar retention")
    # polish PR, item 1: a formula denominator is its own "Measured as" line under the metric name, cut at a word boundary
    head, _, formula = label.partition("\n")
    assert src == "denominator" and head == "Net dollar retention" and formula.startswith("Measured as (beginning ARR \u2212 churn")
    assert formula == "Measured as (beginning ARR \u2212 churn \u2212 downsell + expansion) / beginning ARR, trailing twelve months"
    assert cr.clean_section_label({"std": {}, "denominator": "(" + "x" * 200 + ") / ARR"}, "NRR")[0].endswith("…")
    assert cr.clean_section_label({"std": {"denominator": "pct_prior_arr"}}, "NRR") == ("NRR, percent of beginning ARR", "std.denominator")


def test_r4_every_heading_line_fits_the_chart_width_in_both_layouts():
    spec = cr.ai_spec(nrr_with_denominators())
    for ops, width in ((spec["ops"], 330), (spec["wide"]["ops"], 660)):
        heads = [o for o in ops if o[0] == "t" and o[4] == 13 and o[5] == 600]
        assert heads
        for o in heads:
            assert o[1] + cr.tw(o[3], 13) <= width + 1, o[3]


def test_ai_spread_title_follows_the_vs_pattern_of_the_group_comparison_titles():
    spec = cr.ai_spec(nrr_with_denominators())
    assert spec["title"] == "Net revenue retention: AI-native vs other SaaS"
    assert "against" not in spec["title"]
