"""Fail-first proof for round 2 (PR #848). Every test here uses only modules and call shapes that exist on the base commit
(dafafd3), so the same file runs on base and on head and each test asserts a BEHAVIOUR, not the presence of a new function.
Where head added a keyword (check_citations' weak tier, fix_bands' cite) the helper tries head's call and falls back to
base's, so base is judged on what base does. Fixtures are INVENTED, shaped like sentences from turns 182 to 197."""
import json
import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from linklib import answer_lint as al, answer_repair as ar, answer_strip as ast, chart_render as cr, citation_check as cc  # noqa: E402
from linklib import benchmark_prestep as bp, drivers as dv, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import test_answer_accuracy_repair as base  # noqa: E402
from tests.test_answer_redesign import row  # noqa: E402


# --- 1 ------------------------------------------------------------------------------------------------------------
def test_item1_a_sentence_whose_figures_each_have_one_report_source_is_not_ambiguous():
    strong = {1: {(79.0, "%"), (86.0, "%")}, 2: {(68.0, "%")}}
    weak = {3: {(68.0, "*"), (79.0, "*"), (86.0, "*")}, 4: {(68.0, "*")}}      # a digest and a driver split also print the figures
    text = "Median total gross margin runs 68% to 79% across the latest surveys, with subscription gross margin at 86%."
    try:
        out, changes, amb = cc.check_citations(text, strong, weak)             # head: tiered
    except TypeError:
        out, changes, amb = cc.check_citations(text, {**strong, **weak})       # base: one merged pool
    assert not amb, amb
    assert "68%[2] to 79%[1]" in out


# --- 2 ------------------------------------------------------------------------------------------------------------
LEAD_VAGUE = ("Sales and marketing runs 30% to 38% of revenue and margins sit in the high 70s.\n\n{{table:spend}}\n\n"
              "Gross margin is 74%.\n\n{{table:margins}}")


def test_item2_a_repair_never_lowers_the_lead_and_a_good_first_draft_is_never_fully_retried(monkeypatch, tmp_path):
    def repair(prompt):
        (i,) = base._ids_for(prompt, "high 70s")
        return json.dumps({"repairs": [{"id": i, "text": "Spend looks reasonable for this size."}]})   # no figure
    ans, _ = base.run(monkeypatch, tmp_path, LEAD_VAGUE, repair=repair)
    assert ans.text.startswith("Sales and marketing runs 30% to 38%"), ans.text[:80]
    assert not ans.prestep["retry"].get("full_retry")


# --- 3 ------------------------------------------------------------------------------------------------------------
def test_item3_no_statistic_word_beside_a_figure_the_report_does_not_label():
    rows = [row("em", "Emergence", stat="other", value="132", metric="NRR"), row("kb", "KeyBanc", stat="median", value="100", metric="NRR")]
    text = "Emergence puts AI-native median NRR at 132%, and KeyBanc puts the median at 100%."
    out, _ = ar.code_fixes(text, [], rows, [])
    assert "median NRR" not in out and "the median at 100%" in out


# --- 4 ------------------------------------------------------------------------------------------------------------
def test_item4_the_ai_spread_plan_carries_a_code_computed_direction_line(tmp_path):
    from tests.test_ai_spread_window_plans import Q, seed_emergence
    from tests import figures_fixtures as fx
    db = Library(str(tmp_path / "l.db"))
    fx.seed_registry(db)
    seed_emergence(db)
    from tests.test_ai_spread_window_plans import nrr
    fx.load_report(db, "kb-2025", [nrr("KeyBanc", "KeyBanc 2025", "2025", "2024", "", "AI-native", "100"),
                                   nrr("KeyBanc", "KeyBanc 2025", "2025", "2024", "", "Non-AI companies", "102")])
    ps = bp.plan_turn(db, Q, tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    assert ps.chart and ps.chart["kind"] == "pair"
    assert "higher by" in ps.plan_text or "lower by" in ps.plan_text, ps.plan_text[-400:]


# --- 5 ------------------------------------------------------------------------------------------------------------
P190 = ("Median ARR growth at $5-20M ARR ran 26% in CY-25, with a bottom quartile at 11% and a top quartile at 50%.[8] "
        "High Alpha's median for the band rose 9 points from Q2 2024 to Q2 2026.[1] Example ranges from 3.2x for product-led "
        "to 3.7x for hybrid.[2]")


def test_item5_a_paragraph_is_not_one_sentence_for_the_change_lint():
    shift = {"size": 9.0, "kind": "points", "from": {"value": "31"}, "to": {"value": "40"}}
    assert al.change_claim_problems(P190, [shift]) == []


# --- 6 ------------------------------------------------------------------------------------------------------------
def test_item6_a_band_the_cited_row_does_not_carry_is_replaced_in_code():
    r = row("bk", "Benchmarkit", band="$5-20M", value="26", metric="ARR growth")
    text = "Median ARR growth at $10M-$20M ARR ran 26% in CY-25.[1]"
    try:
        out, _ = ar.code_fixes(text, [], [r], [], cite=lambda x: 1)
    except TypeError:
        out, _ = ar.code_fixes(text, [], [r], [])
    assert "$5-20M" in out and "$10M-$20M" not in out


# --- 7 ------------------------------------------------------------------------------------------------------------
def test_item7_pipeline_boilerplate_is_stripped_and_the_marker_stays():
    t = ("Gross margin is 74% (derived from stored reports) for the band.[1] No computed shifts across editions are available "
         "for this metric, so no change over time is stated here. R&D has no computed change.")
    out, _ = ast.strip_pipeline_vocab(t)
    assert "derived from stored reports" not in out and "No computed shifts" not in out and "[1]" in out


# --- 8 ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("s", [
    "The expansion ratio is 0.80x, which is the typical pattern since expanding an account skips much of the sales motion.[1]",
    "The gap is largely definitional: including COGS mechanically extends payback relative to a pure S&M measure.",
])
def test_item8_an_unsourced_explanation_is_flagged(s):
    assert "unsourced explanation" in {f["phrase"] for f in al.lint_answer("Lead is 5%.\n\n" + s)}


# --- 9 ------------------------------------------------------------------------------------------------------------
def _cac(var, val, stat="median", band="$20M-$50M", unit="x", denom="ratio"):
    r = row("b", "Benchmarkit", stat=stat, value=str(val), metric="CAC Ratio", unit=unit, denom=denom, band=band)
    r["std"].update({"variant": var, "statistic": stat, "metric": "CAC Ratio"})
    return r


def test_item9_the_pair_chart_uses_the_median_and_prints_ratios_as_stored_with_labels_above_the_dots():
    spec = cr.variant_pair_spec([_cac("new_customer", 1.63), _cac("expansion", 1.0, stat="", band="All"),
                                 _cac("expansion", 0.80, band="All")], "$20M-$50M")
    assert spec["rows"][0]["b"]["v"] == 0.8
    desc = cr._desc(spec)
    assert "1.63x" in desc and "0.80x" in desc, desc
    for ops in (spec["ops"], spec["wide"]["ops"]):
        label_ys = [o[2] for o in ops if o[0] == "t"]
        dot_ys = [o[2] for o in ops if o[0] == "c"]
        assert max(label_ys) < min(dot_ys), (label_ys, dot_ys)


# --- 10 -----------------------------------------------------------------------------------------------------------
CAC = [row("ha", "High Alpha", metric="CAC payback", unit="months", denom="months")]


@pytest.mark.parametrize("s", [
    "The median is 11 months, with the top quartile at 8 months and the bottom quartile at 21 months (shorter is better).[1]",
    "The median is 1.63x, with a top quartile at 1.12x and a bottom quartile at 2.04x (lower is better).[1]",
])
def test_item10_correct_quartile_wording_on_a_lower_is_better_metric_is_not_flagged(s):
    assert dv.lower_quartile_problems(s, CAC) == []


# --- 12 -----------------------------------------------------------------------------------------------------------
def test_item12_a_dollar_unit_ratio_charts_beside_an_x_unit_ratio():
    new = _cac("new_customer", 1.63, unit="x", denom="x")
    exp = _cac("expansion", 0.8, band="All", unit="$", denom="S&M $ per $1 new ARR")
    assert cr.variant_pair_spec([new, exp], "$20M-$50M") is not None


# --- badge rider --------------------------------------------------------------------------------------------------
def test_badge_an_undecided_phrase_from_two_turns_reaches_the_hub_badge_map(tmp_path):
    from webapp import tasks
    lib = Library(str(tmp_path / "b.db"))
    for q in ("q1", "q2"):
        lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json) VALUES (1,?,?,?,?)",
                         (q, "a", "2026-12-12T00:00:00", json.dumps({"signals": {"leftover": ["robotics founders"]}})))
    lib.conn.commit()
    assert tasks.open_task_counts(lib).get("/admin/fpa-buddy/vocabulary") == 1


# --- 13 -----------------------------------------------------------------------------------------------------------
def test_item13_a_repair_may_not_claim_something_is_missing(monkeypatch, tmp_path):
    def repair(prompt):
        (i,) = base._ids_for(prompt, "high 70s")
        return json.dumps({"repairs": [{"id": i, "text": "That margin spread is not available in the stored rows and cannot be confirmed."}]})
    ans, _ = base.run(monkeypatch, tmp_path, base.VAGUE, repair=repair)
    assert "cannot be confirmed" not in ans.text and "not available" not in ans.text


def test_item13_the_repair_prompt_tells_the_model_it_does_not_see_every_row(monkeypatch, tmp_path):
    ans, calls = base.run(monkeypatch, tmp_path, base.VAGUE, repair=lambda p: json.dumps({"repairs": []}))
    (rc,) = base.repair_calls(calls)
    assert "Never say that something is missing" in rc["system"]


# --- 15 -----------------------------------------------------------------------------------------------------------
L197 = ("At $20M to $50M ARR, the median total headcount is 99 (High Alpha, Q2 2026), with the bottom quartile at 53 and the top "
        "quartile at 156.")


def test_item15_a_count_beside_a_level_word_is_a_figure_in_the_lead():
    flags = al.lint_answer(L197 + "\n\nBody.", rows=[row("ha", "High Alpha", value="99", unit="count", metric="Total headcount")])
    assert not [f for f in flags if f["phrase"] == "first sentence has no figure"], flags


# --- 16 -----------------------------------------------------------------------------------------------------------
def test_item16_a_repaired_lead_may_not_carry_a_figure_no_sent_row_prints(monkeypatch, tmp_path):
    first = "Spend looks healthy for this size.\n\n{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}"
    def repair(prompt):
        ids = base._ids_for(prompt, "Spend looks healthy")
        return json.dumps({"repairs": [{"id": ids[0], "text": "Spend runs 97% of revenue at this size."}]})   # 97 is on no sent row
    ans, _ = base.run(monkeypatch, tmp_path, first, repair=repair, retry=base.GOOD)
    assert "97%" not in ans.text
