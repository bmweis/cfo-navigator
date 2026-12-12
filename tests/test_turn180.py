"""Turn 180 (2026-12-11): pipeline coverage, no band asked. The motion split (ICONIQ State of GTM 2025) was found and then dropped because the
turn's only main chart was the planning-heuristic chart, not a one-metric range chart. Invented publishers and figures."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import answer_lint as al, answer_rules, answer_shape as ash, benchmark_prestep as bp, drivers as dv, figures as fg, table_render as tr  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_sv42_profiles_motion_period import load_slices  # noqa: E402
from tests.test_rerun_1211 import COV_REG, AVG_NAME  # noqa: E402

Q = "What pipeline coverage should I plan for?"


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(COV_REG)
    assert not err
    db.seed_metric_registry(rows)
    db.seed_metric_drivers()
    load_slices(db, "motion\tsales-led growth motion\tslg\tsafe\nmotion\thybrid growth motion\thybrid\tsafe\nmotion\tproduct-led growth motion\tplg\tsafe\n")
    fx.load_report(db, "ex-gtm", [fx.frow(metric=AVG_NAME, source="Example Capital", report="Example GTM 2099", year="2099", data_period="2098 survey",
                                          value=v, unit="x", band="", basis="none", segment=seg, statistic="other", denominator="x (unweighted pipeline / quota)")
                                  for seg, v in (("All", "3.4"), ("sales-led growth motion", "3.5"), ("hybrid growth motion", "3.7"), ("product-led growth motion", "3.2"))])
    fx.load_report(db, "ex-mm", [fx.frow(metric="Pipeline coverage", source="Example Metrics", report="Example Metrics 2099", year="2099", data_period="2099",
                                         value=v, unit="x", band="", basis="none", segment=seg, statistic="other", denominator="", note="planning heuristic")
                                 for seg, v in (("SMB", "2.0"), ("Mid-market", "2.5"), ("Enterprise", "3.0"))])
    yield db
    db.close()


def _turn(lib):
    return bp.plan_turn(lib, Q, tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)



def _assemble(ps, text="Example Capital reports an average of 3.5x for sales-led, 3.7x for hybrid and 3.2x for product-led [1]."):
    cites = {r["report_slug"]: i for i, r in enumerate(sorted({r["report_slug"]: r for r in ps.table_rows + list(ps.drivers.get("rows") or [])}.values(),
                                                              key=lambda r: r["report_slug"]), 1)}
    return ash.assemble_chart_answer(text, ps, [], lambda r: cites.get(r.get("report_slug")), note="")


def test_the_motion_split_is_drawn_when_the_only_main_chart_is_the_heuristic_chart(lib):
    ps = _turn(lib)
    assert ps.chart["kind"] == "driver" and "planning heuristic" in ps.chart["title"]          # the turn's only main chart
    assert [d["dim"] for d in ps.drivers.get("drawn", []) if d.get("spec")] == ["motion"]
    tried = {t["dim"]: t for t in ps.log()["drivers"]["tried"]}
    assert tried["motion"]["outcome"] == "drawn" and "reason" not in tried["motion"]


def test_the_driver_chart_and_its_rows_are_in_the_answer_with_their_citation(lib):
    ps = _turn(lib)
    out, info = _assemble(ps)
    assert info["driver_charts"] == ["motion"] and out.count(":::chart") >= 2        # the heuristic chart and the motion chart
    see = out.split("::: See the numbers")[1].split("\n:::")[0]
    assert "| Sales-led | Mean |" in see or ("Sales-led" in see and "3.5x" in see and "3.7x" in see and "3.2x" in see)
    assert re.search(r"Pipeline Coverage by sales motion.*\[\d+\]", see)           # each driver table names the report and cites it


def test_a_drawn_driver_is_not_also_counted_as_left_out(lib):
    ps = _turn(lib)
    assert not any("Sales-motion" in c for c in ps.see_clauses), ps.see_clauses


def test_the_prose_figure_lint_counts_the_driver_rows_as_sent(lib):
    from linklib.answer_lint import prose_figure_problems
    ps = _turn(lib)
    prose = "Example Capital reports an average of 3.5x for sales-led and 3.7x for hybrid [1]."
    picked = [r for sb in ps.subs for r in sb.picked]
    assert prose_figure_problems(prose, picked)                                   # the picked rows alone do not carry 3.7x
    assert prose_figure_problems(prose, picked + list(ps.drivers["rows"])) == []


def test_at_most_two_driver_charts_and_no_driver_under_a_multi_line_chart(lib):
    ps = _turn(lib)
    assert len([d for d in ps.drivers.get("drawn", []) if d.get("spec")]) <= dv.DRIVER_CHARTS_MAX == 2
    rec = {"tried": [{"dim": "motion", "outcome": "drawn"}]}
    fin = {"drawn": [{"dim": "motion", "spec": {"kind": "driver"}}]}
    for kind in ("pair", "stack", "cost", "metrics"):
        r = dv.settle_record({"tried": [{"dim": "motion", "outcome": "drawn"}]}, fin, kind)
        assert r["tried"][0]["outcome"] == "dropped" and kind in r["tried"][0]["reason"]
    for kind in (None, "range", "driver"):
        assert dv.settle_record({"tried": [{"dim": "motion", "outcome": "drawn"}]}, fin, kind)["tried"][0]["outcome"] == "drawn"


# --- nit 1: a heuristic has no statistic ---------------------------------------------------------------------------------
def test_statistic_not_printed_never_attaches_to_a_heuristic_row(lib):
    ps = _turn(lib)
    heur = [r for r in ps.table_rows if fg.is_rule_of_thumb(r)]
    assert heur and not any(fg.statistic_not_printed(r) for r in heur)
    assert all("statistic not printed" not in bp._row_line(r) and "planning heuristic" in bp._row_line(r) for r in heur)
    assert tr.statistic_text(heur[0]) == "planning heuristic"
    # a measured row whose statistic is missing still says so
    measured = dict(heur[0], note="", data_period="2098 survey", statistic="other", std={})
    assert fg.statistic_not_printed(measured)


def test_the_answer_rule_has_the_model_say_planning_heuristic():
    assert "A planning heuristic has no statistic" in answer_rules.ANSWER_RULES
    assert "a planning heuristic" in answer_rules.ANSWER_RULES


# --- nit 2: the heuristic lint reads one claim at a time -----------------------------------------------------------------
def test_a_paragraph_with_a_measured_clause_and_a_heuristic_clause_is_clean(lib):
    from tests.test_rerun_1211 import _cov
    rows = _cov()
    para = ("Example Capital reports a mean of 3.9x [2]; Example Metrics gives a planning heuristic of 2.0x for SMB, "
            "2.5x for mid-market and 3.0x for enterprise [1].")
    assert al.heuristic_problems(para, rows) == []
    assert al.heuristic_problems("The range runs from 2.0x to 3.9x [1] while Example Metrics gives 3.0x for enterprise.", rows)  # one claim: still flagged
