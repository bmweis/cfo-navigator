"""Follow-up to #842 (2026-12-11 rerun, ask_questions 173 to 178). Invented publishers and figures in the stored turns' shapes."""
from linklib import chart_render as cr
from tests.test_answer_redesign import row
from tests.test_drivers import _gm


# 2. turns 176 and 177: the E7 rule applies inside every definition section
def _older(rows):
    for r in rows:
        r["older_edition"] = True
    return rows


def test_the_subscription_section_does_not_draw_the_newer_adjacent_row_beside_the_older_exact_one():
    total = _gm("mm", "Mostly Metrics", (66, 77, 88), std_denom="pct_revenue") + _gm("hb", "Harbor", (71, 79, 85), std_denom="pct_revenue")
    old = _older(_gm("bk24", "Benchmarkit", (None, 80, None), denom="percent of subscription revenue", std_denom="pct_subscription_revenue"))
    new = _gm("bk25", "Benchmarkit", (None, 83, None), denom="percent of subscription revenue", std_denom="pct_subscription_revenue", band="$5-20M")
    for r in new:
        r["match"] = "adjacent_band"
        r["data_period"] = "CY-25"
        r["report_year"] = "2027"
    for r in old:
        r["report_year"] = "2026"
    spec = cr.range_spec(total + old + new, "$20M-$50M")            # the section holds only the pair, as in turns 176 and 177
    sub = [r for r in spec["rows"] if r.get("sec") == "Subscription gross margin"]
    assert "bk25" not in spec["slugs"], spec["slugs"]
    assert any("older edition" in r["label"] for r in sub)


def test_the_newer_adjacent_row_stays_when_trimming_it_would_leave_under_two_rows():
    old = _older(_gm("bk24", "Benchmarkit", (None, 80, None), std_denom="pct_revenue"))
    new = _gm("bk25", "Benchmarkit", (None, 83, None), std_denom="pct_revenue", band="$5-20M")
    for r in new:
        r["match"] = "adjacent_band"
        r["report_year"] = "2027"
    spec = cr.range_spec(old + new, "$20M-$50M")
    assert spec and set(spec["slugs"]) == {"bk24", "bk25"}


# 3. turn 175: shift lines the chart filtered out never reach the model
import pytest  # noqa: E402

from linklib import answer_strip, benchmark_prestep as bp, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402

M = "ARR growth rate"
REG = ("canonical_metric\tcard_url\tcontains\n"
       "ARR growth rate\thttps://c.example.test/g\tContains: arr growth, revenue growth\n")


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    db.seed_metric_registry(rows)
    yield db
    db.close()


def _g(src, rep, yr, per, value, band="<$1M"):
    return fx.frow(metric=M, source=src, report=rep, year=str(yr), data_period=per, value=str(value), unit="%", band=band,
                   segment="All", statistic="median", denominator="percent year over year", basis="ARR")


def _shifts_for(lib, chart, band="<$1M"):
    fx.load_report(lib, "ju", [_g("Jurassic", "Jurassic 2026", 2026, p, v) for p, v in [("Q1 2025", 60), ("Q1 2026", 40)]])
    sub = bp.Sub(intent="benchmark", text="What is typical ARR growth?", metrics=[M], band=band)
    bp.gather(lib, sub)
    ps = bp.Prestep()
    ps.chart = chart
    block = bp._shift_notes(lib, ps, [sub])
    return ps, block


def test_a_shift_the_pair_chart_filters_out_is_not_given_to_the_model(lib):
    ps, block = _shifts_for(lib, None)
    assert ps.shifts and "Jurassic" in block                      # no chart: nothing is filtered
    ps2, block2 = _shifts_for(lib, {"kind": "pair", "rows": []})   # an AI-spread chart keeps only AI-split shifts
    assert ps2.shifts and block2.startswith("COMPUTED SHIFTS: none") and "Jurassic" not in block2
    assert any("not given to the model" in x for x in ps2.shifts_skipped)
    def _no_ids(shifts):                                           # figure ids differ between two loads of the same report (round 7)
        return [{k: ({kk: vv for kk, vv in v.items() if kk != "figure_key"} if k in ("from", "to") else v) for k, v in x.items()} for x in shifts]
    assert _no_ids(ps2.shifts) == _no_ids(ps.shifts)               # code still prints every line under "See the numbers"


def test_a_shift_outside_the_charts_band_is_not_given_to_the_model(lib):
    chart = {"kind": "range", "rows": [{"band": "$20M-$50M"}]}
    ps, block = _shifts_for(lib, chart, band="")
    assert "Jurassic" not in block and "COMPUTED SHIFTS: none" in block


@pytest.mark.parametrize("s", [
    "The Mostly Metrics shifts in particular are from private-company LTM data and do not carry a stated cause in the report.",
    "These shifts carry no stated cause.", "Churn fell without a stated cause.", "The report does not give a reason for the move.",
])
def test_close_variants_of_no_stated_cause_are_stripped(s):
    clean, rec = answer_strip.strip_no_cause("Churn fell 4 points [1]. " + s)
    assert rec and rec[0]["pattern"] == "no-cause statement" and "cause" not in clean.lower().replace("because", "") and "reason" not in clean


@pytest.mark.parametrize("s", ["NRR rose because expansion grew.", "The reports do not carry data for 2025.", "The report gives the reason: hiring."])
def test_a_real_sentence_is_not_stripped_as_no_cause(s):
    assert answer_strip.strip_no_cause(s)[1] == []


# 4. turn 173: a heuristic is never in a range with measured figures, and keeps its own printed segment
from linklib import answer_lint as al, answer_rules  # noqa: E402


def _cov():
    h = [row("mm", "Example Metrics", metric="Pipeline coverage", value=v, unit="x", segment=seg, stat="value", denom="",
             note="planning heuristic", period="2026", match="exact") for v, seg in (("2.0", "SMB"), ("2.5", "Mid-market"), ("3.0", "Enterprise"))]
    a = row("ic", "Example Capital", metric="Pipeline coverage", value="3.9", unit="x", stat="mean", denom="")
    return h + [a]


def test_a_range_from_a_heuristic_to_a_survey_mean_is_flagged_for_the_right_reason():
    rows = _cov()
    s = "The range across current sources runs from 2.0x to 3.9x, with 3.0x the most commonly cited starting-quarter heuristic for mid-market."
    flags = {f["phrase"] for f in al.lint_answer(s, shifts=[], rows=rows)}
    assert "heuristic mixed with measured figures" in flags
    assert "change written by the model with no computed line" not in flags            # the old, wrong reason


def test_a_heuristic_given_another_segments_label_is_flagged():
    rows = _cov()
    flags = {f["phrase"] for f in al.lint_answer("Example Metrics gives a heuristic of 3.0x for mid-market [1].", shifts=[], rows=rows)}
    assert "heuristic attributed to another segment" in flags


def test_a_heuristic_with_its_own_printed_segment_and_a_measured_range_on_their_own_are_clean():
    rows = _cov()
    assert al.heuristic_problems("Example Metrics gives a heuristic of 2.5x for mid-market [1].", rows) == []
    assert al.heuristic_problems("The survey mean is 3.9x [2].", rows) == []
    assert al.heuristic_problems("The range across surveys runs from 3.1x to 3.9x [2].", rows) == []


def test_a_range_sentence_is_not_a_change_claim_but_a_change_still_is():
    assert al.change_claim_problems("The range runs from 2.0x to 3.9x.", []) == []
    assert al.change_claim_problems("Coverage fell from 3.9x to 3.1x.", [])


def test_the_answer_rules_keep_heuristics_out_of_the_lead_and_ranges():
    assert "The lead and any range use measured figures only" in answer_rules.ANSWER_RULES


# 5. turn 173: ICONIQ prints "average" in the metric name, the statistic column says "other", so the motion split was dropped
from linklib import drivers as dv  # noqa: E402
from tests.test_sv42_profiles_motion_period import HDR, load_slices  # noqa: E402

COV_REG = ("canonical_metric\tcard_url\tcontains\n"
           "Pipeline Coverage\thttps://c.example.test/p\tContains: pipeline coverage ratio, average pipeline coverage ratio for account executives\n")
AVG_NAME = "average pipeline coverage ratio for account executives"


def _cov_lib(tmp_path):
    db = Library(str(tmp_path / "c.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(COV_REG)
    assert not err
    db.seed_metric_registry(rows)
    load_slices(db, "motion\tsales-led growth motion\tslg\tsafe\nmotion\thybrid growth motion\thybrid\tsafe\nmotion\tproduct-led growth motion\tplg\tsafe\n")
    fx.load_report(db, "ex-gtm", [fx.frow(metric=AVG_NAME, source="Example Capital", report="Example GTM 2099", year="2099", data_period="2098 survey",
                                          value=v, unit="x", band="", basis="none", segment=seg, statistic="other", denominator="x (unweighted pipeline / quota)")
                                  for seg, v in (("sales-led growth motion", "3.5"), ("hybrid growth motion", "3.7"), ("product-led growth motion", "3.2"))])
    return db


def test_average_in_the_metric_name_reads_as_mean_when_the_statistic_column_says_other(tmp_path):
    db = _cov_lib(tmp_path)
    rows = fg.find_figures(db, "Pipeline Coverage", all_editions=True, limit=50)["rows"]
    assert rows and {r["std"]["statistic"] for r in rows} == {"mean"} and rows[0]["std"]["statistic_note"] == "from_metric_name"
    assert not any(fg.statistic_not_printed(r) for r in rows)
    sp = dv.find_split(rows, "motion", set())
    assert sp is not None and sorted(dv.label_of(r, "motion", v) for v, r in sp["rows"]) == ["Hybrid", "Product-led", "Sales-led"]
    db.close()


def test_a_statistic_the_report_prints_is_never_overridden_by_the_name(tmp_path):
    db = Library(str(tmp_path / "d.db"))
    db.seed_voice_prompts()
    rows, _ = fg.parse_registry_tsv(COV_REG)
    db.seed_metric_registry(rows)
    fx.load_report(db, "ex-gtm", [fx.frow(metric=AVG_NAME, source="Example Capital", report="Example GTM 2099", year="2099", data_period="2098 survey",
                                          value="3.5", unit="x", band="", basis="none", segment="All", statistic="median", denominator="x")])
    r = fg.find_figures(db, "Pipeline Coverage", all_editions=True, limit=5)["rows"][0]
    assert r["std"]["statistic"] == "median" and r["std"]["statistic_note"] == ""
    db.close()
