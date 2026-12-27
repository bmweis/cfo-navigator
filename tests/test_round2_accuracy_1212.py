"""Answer accuracy, round 2 (2026-12-12, after the #845 / #846 live rerun, production turns 187 to 192).

Every fixture is INVENTED and shaped like a sentence quoted from those turns (the PR lists the turn each one stands for);
no third-party report text is committed."""
import json
import os
import pathlib
import sys
import tempfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from linklib import (  # noqa: E402
    answer_lint as al, answer_repair as ar, answer_strip as ast, chart_render as cr, citation_check as cc,
    drivers as dv, figures as fg, prose_lint as pl, ai_spread as sp,
)
try:  # new module in round 2: the file still imports on the base commit so each other test can be run there
    from linklib import definition_notes as dn  # noqa: E402
except ImportError:  # pragma: no cover
    dn = None
from linklib.db import Library  # noqa: E402
from tests import test_answer_accuracy_repair as base  # noqa: E402
from tests.test_answer_redesign import row  # noqa: E402


# --- 1: a sentence whose figures each have ONE source is not ambiguous (turn 188) ---------------------------------

LEAD_188 = ("Median total gross margin for $20M to $50M ARR companies runs 68% to 79% across the latest surveys, with "
            "subscription gross margin higher at 86%.")


def test_each_figure_is_cited_to_its_one_report_and_nothing_is_ambiguous():
    strong = {1: {(79.0, "%"), (86.0, "%")}, 2: {(68.0, "%")}}
    weak = {3: {(68.0, "*"), (79.0, "*"), (86.0, "*")}, 4: {(68.0, "*")}}     # a digest article and a driver split also print 68
    out, changes, amb = cc.check_citations(LEAD_188, strong, weak)
    assert not amb and changes
    assert "68%[2] to 79%[1]" in out
    assert [c["to"] for c in changes] == [[1, 2]]


def test_a_figure_two_reports_both_carry_is_still_ambiguous():
    out, _, amb = cc.check_citations("The median is 40%.", {1: {(40.0, "%")}, 2: {(40.0, "%")}})
    assert amb and amb[0]["phrase"] == "citation ambiguous"


def test_weak_evidence_decides_only_when_no_report_row_carries_the_figure():
    out, changes, amb = cc.check_citations("The median is 12%.", {1: {(40.0, "%")}}, {3: {(12.0, "*")}})
    assert "12%" in out and out.rstrip().endswith("[3]") and not amb


def test_a_lead_whose_figures_each_have_one_source_runs_no_repair_and_no_retry(monkeypatch, tmp_path):
    """The whole turn: the first draft's flags are empty or code-fixed, so no repair call and no full retry happen."""
    ans, calls = base.run(monkeypatch, tmp_path, base.GOOD)
    assert not base.repair_calls(calls) and len(calls) == 2
    assert not (ans.prestep["retry"].get("full_retry"))


# --- 2: a repair never lowers the lead below the rule (turn 188) ---------------------------------------------------

LEAD_VAGUE = ("Sales and marketing runs 30% to 38% of revenue and margins sit in the high 70s.\n\n{{table:spend}}\n\n"
              "Gross margin is 74%.\n\n{{table:margins}}")


def test_a_repair_that_would_strip_the_figures_from_the_lead_is_discarded_and_the_flag_kept(monkeypatch, tmp_path):
    def repair(prompt):
        assert "This is the LEAD" in prompt                                    # the prompt says so
        (i,) = base._ids_for(prompt, "high 70s")
        return json.dumps({"repairs": [{"id": i, "text": "Spend looks reasonable for this size."}]})
    ans, calls = base.run(monkeypatch, tmp_path, LEAD_VAGUE, repair=repair)
    assert ans.text.startswith("Sales and marketing runs 30% to 38%")           # the original lead stays
    rec = ans.prestep["retry"]
    assert rec["repairs_discarded"][0]["why"].startswith(("would break the lead rule", "every figure traces"))   # either guard keeps the lead
    assert not rec["full_retry"]                                               # the first draft's lead was fine: no retry
    assert any(f["phrase"] == "vague range instead of figures" for f in ans.lint_flags)


def test_a_full_retry_still_runs_when_the_first_draft_itself_failed_the_lead_rules(monkeypatch, tmp_path):
    ans, calls = base.run(monkeypatch, tmp_path, base.NOFIG, repair=json.dumps({"repairs": []}), retry=base.GOOD)
    assert ans.prestep["retry"]["full_retry"]["first_draft"].startswith("Spend looks healthy")


# --- 3: no statistic word on a figure the report does not label (turn 189) -----------------------------------------

def _unprinted_rows():
    return [row("em", "Emergence", stat="other", value="132", metric="NRR"), row("kb", "KeyBanc", stat="median", value="100", metric="NRR")]


def test_a_statistic_word_is_removed_in_code_beside_an_unprinted_statistic_figure():
    text = "Emergence puts AI-native median NRR at 132%, and KeyBanc puts the median at 100%."
    out, fixes = ar.fix_unprinted_statistic(text, _unprinted_rows())
    assert "median NRR" not in out and "AI-native NRR at 132%" in out
    assert "the median at 100%" in out                                          # a printed statistic keeps its word
    assert fixes and fixes[0]["kind"] == "unprinted_statistic"


def test_a_sentence_that_says_not_printed_is_left_alone():
    t = "Emergence puts the median at 132% (statistic not printed)."
    assert ar.fix_unprinted_statistic(t, _unprinted_rows())[0] == t


def test_the_repair_prompt_names_the_printed_statistic_of_every_row_and_forbids_adding_one():
    line = ar.row_line(1, _unprinted_rows()[0])
    assert "statistic not printed" in line and "median" not in line.split("|")[5]
    assert "Never add a statistic word" in ar.REPAIR_SYSTEM


# --- 4: direction lines and the lead lint for the AI spread (turn 189) ---------------------------------------------

def _pair_spec():
    return {"kind": "pair", "title": "NRR: AI-native vs other SaaS", "unit": "%", "rows": [
        {"label": "Sample Survey 2025 · $1-5M", "a": {"name": "AI-native", "v": 53.7, "hollow": False},
         "b": {"name": "Non-AI", "v": 84.0, "hollow": False}, "sec": "percent of prior-year revenue"},
        {"label": "Example Benchmarks · CY-24", "a": {"name": "AI-native", "v": 132.0, "hollow": True},
         "b": {"name": "AI-enabled", "v": 108.0, "hollow": True}}]}


def test_direction_lines_say_which_group_is_higher_by_how_much_and_on_what_basis():
    lines = sp.direction_lines(_pair_spec())
    assert lines[0]["sign"] == -1 and "AI-native lower by 30.3 points" in lines[0]["line"] and "basis: percent of prior-year revenue" in lines[0]["line"]
    assert lines[1]["sign"] == 1 and "statistic not printed" in lines[1]["line"]
    assert sp.direction_lines({"kind": "range", "title": "x", "rows": []}) == []


def test_a_lead_claiming_one_direction_against_a_sent_pair_line_is_flagged_unless_it_says_they_disagree():
    d = sp.direction_lines(_pair_spec())
    bad = "AI-native companies show a wide NRR gap over the broader SaaS population."
    assert sp.lead_direction_problems(bad, d)
    ok = "The reports disagree: AI-native NRR is higher in one and lower in another."
    assert sp.lead_direction_problems(ok, d) == []
    assert any(f["phrase"].startswith("lead direction") for f in al.lint_answer(bad, pair_dirs=d))


# --- 5: the "change written by the model" false positive (turns 190 and 191) --------------------------------------

P190 = ("Median ARR growth at $5-20M ARR ran 26% in CY-25, with a bottom quartile at 11% and a top quartile at 50%.[8] "
        "High Alpha's median for the band rose 9 points from Q2 2024 to Q2 2026.[1] Example ranges from 3.2x for product-led "
        "to 3.7x for hybrid.[2]")
SHIFT_9 = {"size": 9.0, "kind": "points", "from": {"value": "31"}, "to": {"value": "40"}}


def test_the_lint_splits_after_a_citation_marker_so_one_sentence_is_not_a_paragraph():
    # Turn 190's whole paragraph used to read as ONE sentence, so this flagged on figures from five sentences.
    assert al.change_claim_problems(P190, []) == []
    assert al._SENTENCE.split("A is 1%.[8] B is 2%.[1] C.") == ["A is 1%.[8]", "B is 2%.[1]", "C."]
    bad = "High Alpha's median is 11 months, down from 20 months in Q2 2025.[1] A second sentence follows."
    flags = al.change_claim_problems(bad, [])
    assert len(flags) == 1 and flags[0]["snippet"].startswith("High Alpha's median is 11 months")
    assert flags[0]["matched"].startswith("down from")                          # the flag records what matched


def test_a_points_claim_equal_to_a_computed_line_is_not_flagged_here():
    assert al.change_claim_problems(P190, [SHIFT_9]) == []


def test_a_sentence_that_only_lists_levels_is_not_a_change():
    t = "The median is 40% (from 15% at the bottom quartile to 100% at the top quartile)."
    assert al.change_claim_problems(t, []) == []


def test_a_repair_that_returns_the_sentence_unchanged_is_recorded_not_spliced_and_the_flag_stays(monkeypatch, tmp_path):
    first = base.VAGUE
    def repair(prompt):
        (i,) = base._ids_for(prompt, "high 70s")
        return json.dumps({"repairs": [{"id": i, "text": "Margins run in the high 70s."}]})      # the same sentence back
    ans, calls = base.run(monkeypatch, tmp_path, first, repair=repair)
    rec = ans.prestep["retry"]
    assert not rec["repairs"] and rec["repair_unchanged"] == 1 and rec["repairs_discarded"][0]["why"] == "unchanged"
    assert any(f["phrase"] == "vague range instead of figures" for f in ans.lint_flags) and rec["cost_usd"] > 0


# --- 6: a band the cited row does not carry (turn 190) -------------------------------------------------------------

def test_a_band_the_cited_row_does_not_carry_is_replaced_with_the_rows_printed_band():
    r = row("bk", "Benchmarkit", band="$5-20M", value="26", metric="ARR growth")
    text = "Median ARR growth at $10M-$20M ARR ran 26% in CY-25.[1]"
    out, fixes = ar.fix_bands(text, [r], lambda x: 1)
    assert "$5-20M" in out and "$10M-$20M" not in out and fixes[0]["kind"] == "band"
    same, none = ar.fix_bands("Growth at $5M-$20M ran 26%.[1]", [r], lambda x: 1)
    assert none == [] and same.startswith("Growth at $5M-$20M")                 # the same band in another spelling stays


# --- 7: pipeline boilerplate (turns 187 and 189) -----------------------------------------------------------------

def test_pipeline_boilerplate_is_stripped_and_recorded():
    t = ("Gross margin is 74% (derived from stored reports) for the band.[1] No computed shifts across editions are available "
         "for this metric, so no change over time is stated here. R&D has no computed change.")
    out, rec = ast.strip_pipeline_vocab(t)
    assert "derived from stored reports" not in out and "No computed shifts" not in out
    assert "[1]" in out and "R&D has no computed change." in out                  # the allowed form and the marker stay
    assert {r["action"] for r in rec} == {"removed", "removed_phrase"}


# --- 8: unsourced explanations (turns 182, 187, 188, 189, 192) ------------------------------------------------------

@pytest.mark.parametrize("s", [
    "High Alpha puts it at 78%, on an ARR basis, not revenue, so this runs slightly lower than a revenue-based figure.[3]",
    "The expansion ratio is 0.80x, which is the typical pattern since expanding an account skips much of the sales motion.[1]",
    "The gap is largely definitional: including COGS mechanically extends payback relative to a pure S&M measure.",
])
def test_an_unsourced_explanation_is_flagged(s):
    assert pl.unsourced_explanation_problems(s)


@pytest.mark.parametrize("s", [
    "Example Benchmarks states that the gap is driven by COGS in the cost base, so payback runs longer.[1]",
    "Median growth was 40% since Q2 2025.[1]",
    "Median growth is 40% for the $5-20M band.[1]",
])
def test_an_attributed_or_plain_sentence_is_not_flagged(s):
    assert pl.unsourced_explanation_problems(s) == []


def test_the_explanation_flag_triggers_a_repair_and_the_rule_text_exists():
    assert "unsourced explanation" in ar.TRIGGER_PHRASES and "unsourced explanation" in ar.RULE_TEXT
    from linklib import answer_rules
    assert "A reason why figures differ" in answer_rules.ANSWER_RULES


# --- 9: the variant pair chart ---------------------------------------------------------------------------------

def _cac(var, val, stat="median", band="$20M-$50M"):
    r = row("b", "Benchmarkit", stat=stat, value=str(val), metric="CAC Ratio", unit="x", denom="ratio", band=band)
    r["std"].update({"variant": var, "statistic": stat, "metric": "CAC Ratio"})
    return r


def test_the_pair_chart_prints_ratios_as_stored_puts_the_label_above_and_uses_the_median():
    spec = cr.variant_pair_spec([_cac("new_customer", 1.63), _cac("expansion", 1.0, stat="", band="All"),
                                 _cac("expansion", 0.80, band="All")], "$20M-$50M")      # the unlabelled row comes first, as in turn 192
    assert spec["rows"][0]["b"]["v"] == 0.8                                      # the median, not the row with no statistic
    for ops in (spec["ops"], spec["wide"]["ops"]):
        texts = [o[4][0][0] for o in ops if o[0] == "tt"]
        assert texts == ["1.63x", "0.80x"], texts
        label_ys = [o[2] for o in ops if o[0] == "t"]
        dot_ys = [o[2] for o in ops if o[0] == "c"]
        assert max(label_ys) < min(dot_ys)                                       # every label line sits above the dots
    assert "1.63x" in cr._desc(spec) and "0.80x" in cr._desc(spec)


def test_a_chart_whose_ratios_print_one_decimal_keeps_one_decimal():
    r1 = row("a", "Ex", value="2.5", metric="Pipeline coverage", unit="x", denom="ratio")
    assert cr._num_text(2.5, "x") == "2.5x" and cr.fmt_u(2.0, "x") == "2.0"
    spec = {"kind": "driver", "unit": "x", "rows": [{"label": "a", "v": 2.0}, {"label": "b", "v": 2.5}]}
    cr._set_x_decimals(spec)
    assert cr.fmt_u(2.0, "x") == "2.0"
    cr._set_x_decimals({"kind": "driver", "unit": "x", "rows": [{"v": 1.63}]})
    assert cr.fmt_u(0.8, "x") == "0.80"
    cr._set_x_decimals({"unit": "%", "rows": []})


# --- 10: the quartile lint (turns 187 and 192) --------------------------------------------------------------------

CAC = [row("ha", "High Alpha", metric="CAC payback", unit="months", denom="months")]


@pytest.mark.parametrize("s", [
    "The median is 11 months, with the top quartile at 8 months and the bottom quartile at 21 months (shorter is better).[1]",
    "The median is 1.63x, with a top quartile at 1.12x and a bottom quartile at 2.04x (lower is better).[1]",
])
def test_correct_quartile_wording_on_a_lower_is_better_metric_is_not_flagged(s):
    assert dv.lower_quartile_problems(s, CAC) == []


def test_quartile_words_on_the_wrong_end_are_flagged():
    s = "The median is 11 months, with the top quartile at 21 months and the bottom quartile at 8 months."
    assert dv.lower_quartile_problems(s, CAC)
    assert dv.lower_quartile_problems("A top quartile at 21 months while the median is 11 months.", CAC)


# --- 11: metrics with more than one definition -----------------------------------------------------------------

def _mrow(slug, key, val, metric="Magic Number"):
    r = row(slug, "Example", metric=metric, value=str(val), unit="x", denom="ratio", band="$20M-$50M")
    r["std"].update({"metric": metric, "denominator": key})
    return r


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    yield db
    db.close()


def test_the_seed_inserts_draft_notes_once_and_never_overwrites_an_edit(lib):
    assert lib.seed_definition_notes() == len(dn.SEED)
    assert {n["status"] for n in lib.list_definition_notes()} == {"draft"}
    assert lib.save_definition_note("Magic Number", "ratio_gross_new_arr", "Gross magic number", "New ARR over S&M", "To judge productivity", "bw")
    assert lib.set_definition_note_status("Magic Number", "ratio_gross_new_arr", "approved", "bw")
    assert lib.seed_definition_notes() == 0
    n = [x for x in lib.list_definition_notes() if x["definition_key"] == "ratio_gross_new_arr"][0]
    assert n["status"] == "approved" and n["how_calculated"] == "New ARR over S&M"


def test_an_edit_puts_an_approved_note_back_to_draft_and_an_empty_note_cannot_be_approved(lib):
    lib.seed_definition_notes()
    assert lib.set_definition_note_status("Rule of 40", "points_fcf", "approved", "bw")
    lib.save_definition_note("Rule of 40", "points_fcf", "Rule of 40 (free cash flow)", "Growth plus FCF margin", "For cash planning", "bw")
    assert [n for n in lib.list_definition_notes() if n["definition_key"] == "points_fcf"][0]["status"] == "draft"
    lib.save_definition_note("Rule of 40", "points_fcf", "", "", "", "bw")
    assert lib.set_definition_note_status("Rule of 40", "points_fcf", "approved", "bw") is False


def _approve_magic(lib):
    lib.seed_definition_notes()
    for k in ("ratio_gross_new_arr", "ratio_net_new_arr"):
        assert lib.set_definition_note_status("Magic Number", k, "approved", "bw")
    return lib.list_definition_notes("approved")


def test_two_definitions_get_two_labelled_sections_and_the_approved_how_these_differ_note(lib):
    notes = _approve_magic(lib)
    rows = [_mrow("a", "ratio_gross_new_arr", 1.1), _mrow("b", "ratio_gross_new_arr", 0.9),
            _mrow("c", "ratio_net_new_arr", 0.5), _mrow("d", "ratio_net_new_arr", 0.4)]
    use = dn.approved_for(notes, rows)
    assert len(use) == 2
    text, kept, rec = dn.block(use, rows, "What's a good magic number for a $20M-$50M company?")
    assert rec["mode"] == "both" and kept == rows
    assert "How these differ" in text and "Gross magic number" in text and "Net magic number" in text
    assert "Use it to judge sales and marketing productivity" in text and "Ask about one definition" in text
    for r in rows:
        r["def_label"] = {"ratio_gross_new_arr": "Gross magic number", "ratio_net_new_arr": "Net magic number"}[dn.row_key(r)]
    spec = cr.range_spec(rows, "$20M-$50M")
    assert spec and {r["sec"] for r in spec["rows"]} == {"Gross magic number", "Net magic number"}


def test_a_question_that_names_one_definition_leads_with_it_and_adds_one_line_about_the_other(lib):
    notes = _approve_magic(lib)
    rows = [_mrow("a", "ratio_gross_new_arr", 1.1), _mrow("c", "ratio_net_new_arr", 0.5)]
    text, kept, rec = dn.block(dn.approved_for(notes, rows), rows, "What is a typical gross magic number at $30M ARR?")
    assert rec["mode"] == "named" and [dn.row_key(r) for r in kept] == ["ratio_gross_new_arr"]
    assert text.startswith("A net magic number also exists") and "How these differ" not in text


def test_rule_of_40_shows_the_fcf_and_ebitda_versions_apart(lib):
    lib.seed_definition_notes()
    for k in ("points_fcf", "points_ebitda"):
        assert lib.set_definition_note_status("Rule of 40", k, "approved", "bw")
    rows = [_mrow("a", "points_fcf", 38, "Rule of 40"), _mrow("b", "points_ebitda", 42, "Rule of 40")]
    use = dn.approved_for(lib.list_definition_notes("approved"), rows)
    text, kept, rec = dn.block(use, rows, "What's the Rule of 40 for a $50M company?")
    assert rec["mode"] == "both" and "free cash flow" in text and "EBITDA" in text


def test_a_draft_note_never_renders(lib):
    lib.seed_definition_notes()
    rows = [_mrow("a", "ratio_gross_new_arr", 1.1), _mrow("c", "ratio_net_new_arr", 0.5)]
    assert dn.approved_for(lib.list_definition_notes(), rows) == []              # both drafts: nothing
    lib.set_definition_note_status("Magic Number", "ratio_gross_new_arr", "approved", "bw")
    assert dn.approved_for(lib.list_definition_notes(), rows) == []              # a half-approved pair: nothing


def test_the_new_magic_number_denominators_are_allowed_values():
    assert {"ratio_gross_new_arr", "ratio_net_new_arr"} <= set(fg.SV_ALLOWED["denominator"])


def test_the_admin_page_lists_saves_and_approves_notes(tmp_path, monkeypatch):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "w.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib
    from fastapi.testclient import TestClient
    import webapp.app as a
    importlib.reload(a)
    c = TestClient(a.app)
    assert c.get("/admin/fpa-buddy/figures/definitions", follow_redirects=False).status_code in (302, 303, 307)
    assert c.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False).status_code in (200, 303)
    lib = a._lib(); lib.seed_definition_notes(); lib.close()
    page = c.get("/admin/fpa-buddy/figures/definitions").text
    assert "Gross magic number" in page and "Draft, never shown" in page
    r = c.post("/admin/fpa-buddy/figures/definitions/save", data={"metric": "Magic Number", "key": "ratio_gross_new_arr",
               "label": "Gross magic number", "how": "New ARR over S&M spend", "when": "To judge productivity", "action": "approve"},
               follow_redirects=False)
    assert r.status_code == 303
    lib = a._lib(); n = [x for x in lib.list_definition_notes() if x["definition_key"] == "ratio_gross_new_arr"][0]; lib.close()
    assert n["status"] == "approved" and n["decided_by"]
    too_long = c.post("/admin/fpa-buddy/figures/definitions/save", data={"metric": "Magic Number", "key": "ratio_gross_new_arr",
                      "label": "x" * 80, "how": "h", "when": "w", "action": "save"})
    assert too_long.status_code == 400 and "Nothing was saved" in too_long.text
    assert "/admin/fpa-buddy/figures/definitions" in [h for h, *_ in a._FPA_BUDDY_TOOL_PAGES]


# --- 12: ratio units across editions -------------------------------------------------------------------------------

def test_a_dollar_unit_ratio_is_the_same_unit_as_x_for_pairing_and_charting_and_the_value_is_untouched():
    old = row("bk23", "Benchmarkit", metric="CAC Ratio", value="1.9", unit="$", denom="S&M $ per $1 new ARR", year="2023", period="2022")
    new = row("bk26", "Benchmarkit", metric="CAC Ratio", value="1.63", unit="x", denom="x", year="2026", period="CY-25")
    assert fg.unit_of(old) == "x" and fg.unit_of(new) == "x"
    assert old["unit"] == "$" and old["value"] == "1.9"                          # nothing stored or converted
    assert cr.unit_suffix(fg.unit_of(old)) == "x"
    dollars = row("x", "Ex", metric="ARR per FTE", value="200000", unit="$", denom="per employee")
    assert fg.unit_of(dollars) == "$"                                            # real dollars stay dollars


# --- rider: the question vocabulary hub badge ----------------------------------------------------------------------

def _turn(lib, phrases, n=[0]):
    n[0] += 1
    lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json) VALUES (1,?,?,?,?)",
                     (f"q{n[0]}", "a", "2026-12-12T00:00:00", json.dumps({"signals": {"leftover": phrases}})))
    lib.conn.commit()


def test_badge_an_undecided_phrase_from_two_turns_counts(lib):
    _turn(lib, ["pay as you go"]); _turn(lib, ["Pay As You Go"])
    assert lib.PHRASE_BADGE_MIN_TURNS == 2 and lib.count_pending_question_phrases() == 1       # one per phrase, case-insensitive


def test_badge_a_phrase_from_one_turn_does_not_count_even_when_repeated_inside_it(lib):
    _turn(lib, ["seed stage", "seed stage"])
    assert lib.count_pending_question_phrases() == 0


def test_badge_approved_and_rejected_phrases_do_not_count_and_the_count_clears_only_on_a_decision(lib):
    for _ in range(2):
        _turn(lib, ["robotics founders", "seed stage", "pay as you go"])
    assert lib.count_pending_question_phrases() == 3
    lib.decide_question_phrase("seed stage", status="rejected", by="bw")
    lib.decide_question_phrase("pay as you go", "variant", "expansion", by="bw")
    assert lib.count_pending_question_phrases() == 1


def test_badge_is_in_the_hub_map_rolls_into_the_buddy_group_and_viewing_the_page_does_not_clear_it(tmp_path, monkeypatch):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "w.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib
    from fastapi.testclient import TestClient
    import webapp.app as a
    importlib.reload(a)
    from webapp import tasks
    c = TestClient(a.app)
    c.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False)
    lib = a._lib(); _turn(lib, ["robotics founders"]); _turn(lib, ["robotics founders"]); lib.close()
    href = "/admin/fpa-buddy/vocabulary"
    def counts():
        l = a._lib()
        try:
            return tasks.open_task_counts(l)
        finally:
            l.close()
    assert counts().get(href) == 1
    for _ in range(2):
        assert c.get(href).status_code == 200
    assert counts().get(href) == 1                                                # viewing never clears it
    assert href in [h for h, _, _ in a._FPA_BUDDY_TOOLS]                          # the group badge sums its children's hrefs


# --- addendum 13: a repair sees every rendered row and never claims something is missing (turn 196) ------------------

S196 = ("On the new customer CAC basis, ACV drives the spread: the median runs from 1.17x at under $5K ACV up to 2.81x at "
        "$50K to $100K ACV for CY-25.")


def _drv_rows():
    return [row("b", "Benchmarkit", value="1.17", unit="x", metric="CAC Ratio", denom="ratio"),
            row("b", "Benchmarkit", value="2.81", unit="x", metric="CAC Ratio", denom="ratio")]


def _items(text, phrase="change written by the model with no computed line"):
    return ar.build_items(text, [{"phrase": phrase, "snippet": S196[:90]}])


def test_a_repair_may_not_claim_something_is_missing():
    for t in ("No ACV-band breakdown appears in the stored rows for CY-25, so that spread can't be confirmed here.",
              "That split isn't available.", "The figure cannot be confirmed."):
        assert ar.claims_missing(t), t
    assert not ar.claims_missing("The median runs from 1.17x to 2.81x.")


def test_a_sentence_whose_figures_all_trace_to_rendered_rows_is_not_dropped_or_rewritten_without_its_figures():
    text = "Lead sentence with 30% of revenue.\n\n" + S196
    items = _items(text)
    keep = ar.protected(_drv_rows())
    bad = "No ACV-band breakdown appears in the stored rows for CY-25, so that spread can't be confirmed here."
    disc: list = []
    out, reps = ar.splice(text, items, {items[0]["id"]: bad}, keep=keep, discarded=disc)
    assert out == text and not reps and disc[0]["why"] == "claims something is missing"
    disc = []
    out, reps = ar.splice(text, items, {items[0]["id"]: "ACV drives the spread."}, keep=keep, discarded=disc)
    assert out == text and disc[0]["why"] == "every figure traces to a rendered row"
    out, reps = ar.splice(text, items, {items[0]["id"]: None}, keep=keep, discarded=[])
    assert out == text
    ok = "ACV drives the spread: 1.17x at under $5K ACV up to 2.81x at $50K to $100K ACV."
    out, reps = ar.splice(text, items, {items[0]["id"]: ok}, keep=keep, discarded=[])
    assert ok in out and reps                                              # the figures are kept, so a rewrite is allowed


def test_a_sentence_with_an_untraced_figure_can_still_be_repaired():
    keep = ar.protected(_drv_rows())
    assert keep(S196) is True and keep("The median runs 99% across the board.") is False


def test_the_repair_prompt_lists_every_rendered_row_not_only_the_main_table(monkeypatch, tmp_path):
    ans, calls = base.run(monkeypatch, tmp_path, base.VAGUE, repair=lambda p: json.dumps({"repairs": []}))
    (rc,) = base.repair_calls(calls)
    assert "Never say that something is missing" in rc["system"] and "STORED ROWS" in rc["messages"][0]["content"]


# --- addendum 14: a digest is a report source, not an article (turn 194) -----------------------------------------------

def test_a_digest_citation_counts_as_a_report_for_the_article_rules():
    cites = [{"n": 1, "label": {"kind": "report"}}, {"n": 2, "label": {"kind": "article"}}, {"n": 4, "label": {"kind": "report"}}]
    assert cc.report_citation_numbers(cites) == {1, 4}
    s = "KeyBanc shows the $10M to $25M band at S&M 41%, R&D 29%, G&A 25% of public company comps.[4]"
    assert pl.article_scope_problems(s, "S&M spend at $20M", report_numbers={1}) != []             # as an article: deleted
    assert pl.article_scope_problems(s, "S&M spend at $20M", report_numbers=cc.report_citation_numbers(cites)) == []
    assert al.article_lead_problems("Digest figure is 41%.[4]", {4}) == []


# --- addendum 15: a count with a level word is a figure (turn 197) -----------------------------------------------------

L197 = ("At $20M to $50M ARR, the median total headcount is 99 (High Alpha, Q2 2026), with the bottom quartile at 53 and the top "
        "quartile at 156.")


def test_a_plain_number_beside_a_level_word_is_a_figure_in_the_lead():
    assert al.has_figure(L197)
    assert al.lead_without_figure_problems(L197 + "\n\nMore.") == []
    flags = al.lint_answer(L197 + "\n\nBody.", rows=[row("ha", "High Alpha", value="99", unit="count", metric="Total headcount")])
    assert not [f for f in flags if f["phrase"] == "first sentence has no figure"]


def test_labels_years_and_bands_are_still_not_figures():
    assert not al.has_figure("Figures for the $5M-$20M band cover Q2 2026 as the newest actual period.")
    assert not al.has_figure("The top 10 companies in CY-25 are shown [1].")
    assert al.has_figure("Gross margin was 74%.") and al.has_figure("CAC payback runs 11 months.")


# --- addendum 16: a repaired lead is judged by the sent figures, statistic-not-printed ones included ---------------

def test_a_statistic_not_printed_figure_is_a_sent_figure_for_the_bottom_line_check():
    rows = [row("em", "Emergence", stat="other", value="132", metric="NRR")]
    assert al.bottom_line_problems("Emergence reports 132% (statistic not printed).", rows) == []
    assert al.bottom_line_problems("Emergence reports 140%.", rows)


def test_the_lead_guard_refuses_a_repair_that_adds_a_figure_no_row_carries_and_accepts_one_a_row_carries():
    rows = [row("em", "Emergence", stat="other", value="132", metric="NRR")]
    g = ar.lead_guard(rows)
    old = "Spend looks healthy for this size."
    assert g(old, "NRR is 140% at Emergence (statistic not printed).").startswith("would break the lead rule")
    assert g(old, "NRR is 132% at Emergence (statistic not printed).") == ""


# --- magic number: four mapped rows, two reports left unmapped on purpose -------------------------------------------

def test_the_magic_number_seed_file_has_exactly_the_four_mapped_rows_and_no_blanket_x_row():
    from linklib import standard_slices as ss
    text = (pathlib.Path(__file__).resolve().parent.parent / "scripts/seed_data/slice_map_magic_number_denominators.tsv").read_text()
    rows, err = ss.parse_slice_tsv(text)
    assert not err, err
    got = {(r["report_slug"], r["raw"], r["value"]) for r in rows}
    assert got == {("kbcm-2024", "new ARR / S&M spend", "ratio_gross_new_arr"),
                   ("kbcm-2025", "new ARR per $ of S&M", "ratio_gross_new_arr"),
                   ("emergence-beyond-benchmarks-2026", "new annualized revenue per $1 of prior-quarter S&M", "ratio_gross_new_arr"),
                   ("battery-opencloud-2024", "net new ARR / S&M expense", "ratio_net_new_arr")}
    assert not [r for r in rows if r["raw"].strip().lower() == "x"]            # a row on "x" would tag every x row of a report


def test_a_report_that_prints_no_definition_draws_under_definition_not_stated_never_in_gross_or_net(lib):
    notes = _approve_magic(lib)
    mapped = [_mrow("kbcm-2024", "ratio_gross_new_arr", 1.1), _mrow("kbcm-2025", "ratio_gross_new_arr", 0.9),
              _mrow("emergence-beyond-benchmarks-2026", "ratio_gross_new_arr", 1.0), _mrow("battery-opencloud-2024", "ratio_net_new_arr", 0.5)]
    unmapped = [_mrow("benchmarkit-2026", "", 0.8), _mrow("battery-2023", "", 0.6)]
    for r in unmapped:
        r["denominator"] = "x"
        r["std"]["denominator"] = ""                                               # no slice row on the raw "x"
    rows = mapped + unmapped
    use = dn.approved_for(notes, rows)
    assert dn.mark_unstated(use, rows) == 2
    text, kept, rec = dn.block(use, rows, "What's a good magic number for a $20M-$50M company?")
    assert "Definition not stated" in text and "not part of either one" in text
    lab = {"ratio_gross_new_arr": "Gross magic number", "ratio_net_new_arr": "Net magic number"}
    for r in rows:
        k = dn.row_key(r, use)
        r["def_label"] = lab[k] if k else dn.NOT_STATED
    spec = cr.range_spec(rows, "$20M-$50M")
    secs = list(dict.fromkeys(r["sec"] for r in spec["rows"]))
    assert secs[-1] == dn.NOT_STATED and set(secs[:-1]) <= {"Gross magic number", "Net magic number"}
    from collections import Counter
    assert Counter(r["sec"] for r in spec["rows"]) == {"Gross magic number": 3, "Net magic number": 1, dn.NOT_STATED: 2}
