"""Round 8 (2026-12-15), C1 to C10: the round 7 corroboration checks made right on REAL data. Every fixture is built from the rows the
brief quotes for ask_questions 221 to 224 (their report slugs, periods, printed segments and denominators, std stamps, values and n);
see tests/round8_fixtures.py. The assertions name what production's answer got wrong."""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import round8_fixtures as r8  # noqa: E402
from linklib import answer_lint as al, answer_repair as ar, answer_strip as ast_, citation_check as cc, corroborate as co, figures as fg  # noqa: E402
from linklib import benchmark_prestep as bp, chart_render as cr  # noqa: E402


@pytest.fixture
def lib221(tmp_path):
    return r8.lib_with(tmp_path, r8.real_rows())


# --- C1: the pattern lookup finds every report that prints the split -------------------------------------------------------------

@pytest.mark.parametrize("batch29", [False, True])
def test_c1_the_lookup_finds_the_four_reports_whatever_the_denominator_tagging(tmp_path, batch29):
    ps = r8.plan(r8.lib_with(tmp_path, r8.real_rows(), batch29=batch29), r8.Q221)
    rec = ps.corroboration
    assert rec["trigger"] == "gap" and rec["lead_pair"] == ["VC", "PE"] and rec["verdict"] == "seen"
    line = rec["line"]
    assert "Across 4 reports, mixing company sizes" in line
    assert "VC above PE in 4 of 4" in line and "gap from 4 points" in line and "to 18 points" in line
    assert "Bootstrapped above PE in 3 of 4" in line
    assert "VC vs Bootstrapped split 2 to 2" in line
    assert "No other report on file prints this split" not in line


def test_c1_an_unclassified_basis_is_named_and_a_tagged_one_is_not(tmp_path):
    (tmp_path / "a").mkdir()
    untagged = r8.plan(r8.lib_with(tmp_path / "a", r8.real_rows()), r8.Q221).corroboration["line"]
    assert "(definition not stated: KeyBanc 2024, KeyBanc 2023)" in untagged
    tagged_dir = tmp_path / "b"
    tagged_dir.mkdir()
    tagged = r8.plan(r8.lib_with(tagged_dir, r8.real_rows(), batch29=True), r8.Q221).corroboration["line"]
    assert "definition not stated" not in tagged and "definition not printed" not in tagged


def test_c1_two_mapped_denominators_that_differ_stay_apart(tmp_path):
    rows = r8.real_rows()
    for r in rows["benchmarkit-saas-performance-2025"]:
        r["denominator"] = "percent of prior-year revenue"          # a different base: mapped to its own standard value
    sl = r8.SL_BASE + "denominator\tpercent of prior-year revenue\tpct_prior_revenue\tsafe\n"
    from linklib import standard_slices as ss
    lib = r8.lib_with(tmp_path, {k: v for k, v in rows.items()}, batch29=True)
    r, _ = ss.parse_slice_tsv(sl)
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    line = r8.plan(lib, r8.Q221).corroboration["line"]
    assert "Across 3 reports" in line                                   # Benchmarkit's revenue-based growth is not ARR growth


# --- C2: wording, pooled rows, one report, names ------------------------------------------------------------------------------

def test_c2_a_growth_equity_group_is_never_called_pooled_and_is_left_out(lib221):
    ps = r8.plan(lib221, r8.Q221)
    assert "pooled" not in ps.corroboration["line"].lower()
    assert "Minority" not in json.dumps(co.record_view(ps.corroboration))
    assert not [p for p in ps.corroboration["pairs"] if "VC and PE pooled" in p["pair"]]


def test_c2_a_generic_equity_row_is_still_pooled_context_and_a_growth_equity_row_is_not():
    for seg, pooled in (("Equity-backed", True), ("VC-backed or PE-backed", True), ("VC/PE", True), ("Minority / Growth", False), ("Growth equity", False)):
        assert fg.is_generic_equity_segment(seg) is pooled, seg


def test_c2_one_report_prints_no_pairwise_counts(tmp_path):
    only = {"kbcm-2026": r8.real_rows()["kbcm-2026"]}
    rec = r8.plan(r8.lib_with(tmp_path, only), r8.Q221).corroboration
    assert rec["line"] == "No other report on file prints ARR growth for bootstrapped, VC and PE companies."
    assert "1 of 1" not in rec["line"] and "Across 1 report" not in rec["line"]


def test_c2_a_single_gap_reads_once(tmp_path):
    rows = r8.real_rows()
    rows["kbcm-2023"] = [r8.g("KeyBanc", "KeyBanc Private SaaS Company Survey 2023", "2023", "2022", s, v, "104", r8.D_KB24)
                         for s, v in (("VC-backed", "30"), ("Independent", "40"), ("PE-backed", "12"))]          # 18 points, like KeyBanc 2026
    rows["kbcm-2024"] = [r8.g("KeyBanc", "KeyBanc Private SaaS Company Survey 2024", "2024", "2023", s, v, "53", r8.D_KB24)
                         for s, v in (("VC-backed", "30"), ("Independent", "19"), ("PE-backed", "12"))]
    rows["benchmarkit-saas-performance-2025"] = [r8.g("Benchmarkit", "Benchmarkit SaaS Performance Metrics 2025", "2025", "CY-24", s, v, "149", r8.D_BK25)
                                                 for s, v in (("Venture Capital", "30"), ("Bootstrapped", "34"), ("Private Equity", "12"))]
    line = r8.plan(r8.lib_with(tmp_path, rows), r8.Q221).corroboration["line"]
    assert "gap of 18 points" in line and "gap from" not in line


def test_c2_the_report_is_named_once_by_its_display_name_with_the_data_period(tmp_path):
    lib = r8.lib_with(tmp_path, r8.real_rows())
    lib.conn.execute("UPDATE benchmark_reports SET report_override=? WHERE report_slug=?", ("KeyBanc AI x Software Benchmark 2026", "kbcm-2026"))
    lib.conn.commit()
    line = r8.plan(lib, r8.Q221).corroboration["line"]
    assert "KeyBanc AI x Software Benchmark 2026 (2025A)" in line
    assert "2026 2026" not in line and "2025 2025" not in line


# --- C3 / C4: a move is checked like with like; only what reaches the answer -------------------------------------------------------

def _move(ps):
    rec = ps.corroboration or {}
    return rec if rec.get("trigger") == "move" else rec.get("move") or {}


def test_c3_222_the_newer_figure_in_line_with_openview_is_not_a_finding(tmp_path):
    lib = r8.lib_with(tmp_path, r8.rows_222())
    ps = r8.plan(lib, "What's typical revenue growth for $25M-$50M SaaS companies?")
    mv = _move(ps)
    assert mv and mv["verdict"] == "seen" and mv["moves"][0]["verdict"] == "in_line"
    assert mv["moves"][0]["line"].startswith("Mostly Metrics' $25-50M median fell from 45% to 24% (LTM 2025-07 to LTM 2026-05)")
    assert "in line with OpenView 2023" in mv["line"] and "not seen elsewhere" not in mv["line"]
    assert not mv["figures"]                                           # nothing goes on the recheck list


def test_c3_223_high_alpha_at_102_is_in_line_with_the_newer_ndr(tmp_path):
    ps = r8.plan(r8.lib_with(tmp_path, r8.rows_223()), r8.Q223)
    mv = _move(ps)
    assert mv and mv["moves"][0]["verdict"] == "in_line" and "High Alpha" in mv["line"] and not mv["figures"]


def test_c3_a_move_nobody_else_prints_goes_on_the_recheck_list_for_its_newer_figure_only(tmp_path):
    rows = r8.rows_223()
    rows["ha-2026"][0]["value"] = "60"
    rows["ha-2026"][0]["value_num"] = 60.0
    mv = _move(r8.plan(r8.lib_with(tmp_path, rows), r8.Q223))
    assert mv["moves"][0]["verdict"] == "in_none" and "not seen elsewhere" in mv["line"]
    assert len(mv["figures"]) == 1 and mv["figures"][0]["value"] == "102" and mv["figures"][0]["trigger"] == "move"


def test_c3_the_older_figure_in_line_and_the_newer_not_breaks_from(tmp_path):
    rows = r8.rows_223()
    rows["ha-2026"][0]["value"] = "140"
    rows["ha-2026"][0]["value_num"] = 140.0
    mv = _move(r8.plan(r8.lib_with(tmp_path, rows), r8.Q223))
    assert mv["moves"][0]["verdict"] == "breaks_from" and "other reports print different figures" in mv["line"] and "breaks from" not in mv["line"] and not mv["figures"]


def test_c3_no_other_report_means_nothing_to_check(tmp_path):
    only = {k: v for k, v in r8.rows_223().items() if k.startswith("mm")}
    mv = _move(r8.plan(r8.lib_with(tmp_path, only), r8.Q223))
    assert mv["moves"][0]["verdict"] == "nothing_to_check" and "no other report on file prints this band." in mv["line"] and not mv["figures"]


def test_c3_224_a_report_never_checks_itself(tmp_path):
    ps = r8.plan(r8.lib_with(tmp_path, r8.rows_224()), r8.Q224)
    mv = _move(ps)
    assert mv and mv["moves"][0]["verdict"] == "nothing_to_check"
    assert "High Alpha" in mv["moves"][0]["line"].split(";")[0]          # the move names its own series first
    assert "8 mo" not in mv["line"] and "21 mo" not in mv["line"]        # none of High Alpha's own quartile rows are used as another report
    assert not mv["figures"]


def test_c3_224_another_publisher_in_line_makes_the_move_in_line(tmp_path):
    rows = r8.rows_224()
    rows["kb-2026"] = [r8.g("KeyBanc", "KeyBanc Private SaaS Company Survey 2026", "2026", "2025A", "All", "12", "70", "months of gross margin",
                            metric="CAC payback", band="$20M-$50M", basis="ARR", unit="months")]
    mv = _move(r8.plan(r8.lib_with(tmp_path, rows), r8.Q224))
    assert mv["moves"][0]["verdict"] == "in_line" and "KeyBanc" in mv["line"] and not mv["figures"]


def test_c4_a_shift_the_chart_scope_leaves_out_is_not_checked_or_listed(tmp_path):
    lib = r8.lib_with(tmp_path, r8.rows_222())
    ps = r8.plan(lib, r8.Q222)                                         # a bootstrapped question: Mostly Metrics' private shift is another population
    assert ps.shifts and ps.shifts_given == []
    assert bp.answer_shifts(ps) == []
    assert not _move(ps)                                               # never checked, so no recheck row either
    assert any("not given to the model" in x for x in ps.shifts_skipped)


def test_c4_the_answer_keeps_the_lines_that_reach_it(tmp_path):
    ps = r8.plan(r8.lib_with(tmp_path, r8.rows_222()), "What's typical revenue growth for $25M-$50M SaaS companies?")
    assert ps.shifts and bp.answer_shifts(ps) == ps.shifts


# --- C5: the one-time cleanup of recheck rows ----------------------------------------------------------------------------------

def _turn(lib, question):
    return lib.record_ask_question(1, question, "a", "m", "standard", True, False, False)


def _fid(lib, slug):
    return lib.conn.execute("SELECT id FROM benchmark_figures WHERE report_slug=? ORDER BY row_no LIMIT 1", (slug,)).fetchone()[0]


def test_c5_cleanup_removes_what_no_longer_qualifies_keeps_checked_rows_and_records_each_removal(tmp_path):
    lib = r8.lib_with(tmp_path, {**r8.rows_222(), **{k: v for k, v in r8.rows_223().items() if k.startswith("ha")}})
    t = _turn(lib, "What's typical revenue growth for $25M-$50M SaaS companies?")
    older, newer = _fid(lib, "mm-2025-07"), _fid(lib, "mm-2026-05")
    lib.record_figure_rechecks([{"figure_key": older, "trigger": "move", "metric": "LTM revenue growth", "band": "$25M-$50M", "check_line": "x"},
                                {"figure_key": newer, "trigger": "move", "metric": "LTM revenue growth", "band": "$25M-$50M", "check_line": "y"}], t)
    rows = lib.list_figure_rechecks()
    checked_id = next(r["id"] for r in rows if str(r["row_no"]) and r["report_slug"] == "mm-2026-05")
    # a human already checked the newer row: it stays whatever the rules say
    assert lib.set_figure_recheck_checked(checked_id, "brian", True)
    out = co.cleanup_rechecks(lib, replan=lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("no plan")))
    assert out["ran"] and [x["report_slug"] for x in out["removed"]] == ["mm-2025-07"]
    assert "older endpoint" in out["removed"][0]["reason"]
    assert {r["report_slug"] for r in lib.list_figure_rechecks()} == {"mm-2026-05"}
    log = json.loads(lib.get_setting(co.CLEANUP_LOG))
    assert log[0]["metric"] == "LTM revenue growth" and log[0]["date"] and log[0]["reason"]
    again = co.cleanup_rechecks(lib)
    assert again["ran"] is False                                       # once, behind the flag
    assert json.loads(lib.get_setting(co.CLEANUP_LOG)) == log


def test_c5_an_unchecked_newer_figure_in_line_with_another_report_is_removed(tmp_path):
    lib = r8.lib_with(tmp_path, r8.rows_222())
    t = _turn(lib, "What's typical revenue growth for $25M-$50M SaaS companies?")
    lib.record_figure_rechecks([{"figure_key": _fid(lib, "mm-2026-05"), "trigger": "move", "metric": "LTM revenue growth", "band": "$25M-$50M"}], t)
    out = co.cleanup_rechecks(lib, replan=lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("no plan")))
    assert out["removed"] and "in line with another report" in out["removed"][0]["reason"]
    assert lib.list_figure_rechecks() == []


def test_c5_a_gap_row_is_removed_only_when_the_turn_planned_again_no_longer_lists_it(tmp_path):
    lib = r8.lib_with(tmp_path, r8.real_rows())
    t = _turn(lib, r8.Q221)
    kb = _fid(lib, "kbcm-2026")
    lib.record_figure_rechecks([{"figure_key": kb, "trigger": "gap", "metric": "ARR growth", "band": "", "check_line": "No other report on file prints this split."}], t)
    out = co.cleanup_rechecks(lib, replan=lambda lb, q: r8.plan(lb, q))
    assert out["removed"] and out["removed"][0]["reason"] == "the gap is now seen in other reports"
    # a turn that cannot be planned again is never judged: the row stays
    (tmp_path / "x").mkdir()
    lib2 = r8.lib_with(tmp_path / "x", r8.real_rows())
    t2 = _turn(lib2, r8.Q221)
    lib2.record_figure_rechecks([{"figure_key": _fid(lib2, "kbcm-2026"), "trigger": "gap", "metric": "ARR growth", "check_line": "z"}], t2)
    co.cleanup_rechecks(lib2, replan=lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("down")))
    assert len(lib2.list_figure_rechecks()) == 1


# --- C6: a universal claim over a count below n of n ---------------------------------------------------------------------------

REC_AI = {"trigger": "gap", "names": ["AI-native", "Other SaaS"], "line": "", "sized": [],
          "pairs": [{"pair": ["AI-native", "Other SaaS"], "i_above": 1, "j_above": 3, "ties": 0, "n": 4, "text": ""}]}


def test_c6_223s_lead_claims_every_band_where_the_count_is_3_of_4():
    lead = "ChartMogul puts AI-native companies below other B2B SaaS in every size band it covers."
    assert al.lint_answer("", None) is not None
    assert co.order_problems(lead, REC_AI)
    assert not co.order_problems("ChartMogul puts AI-native companies below other B2B SaaS in 3 of 4 size bands.", REC_AI)


def test_c6_every_over_n_of_n_is_fine():
    full = dict(REC_AI, pairs=[{"pair": ["AI-native", "Other SaaS"], "i_above": 0, "j_above": 4, "ties": 0, "n": 4, "text": ""}])
    assert not co.order_problems("ChartMogul puts AI-native companies below other B2B SaaS in every size band it covers.", full)


def test_c6_a_name_that_carries_capitals_keeps_them():
    assert co._lc("AI-native") == "AI-native" and co._lc("SaaS") == "SaaS" and co._lc("VC") == "VC"
    assert co._lc("Bootstrapped") == "bootstrapped" and co._lc("Other SaaS") == "other SaaS"


# --- C7: one population, one report: the main chart is still drawn ----------------------------------------------------------------

def test_c7_222_one_report_one_figure_draws_no_single_dot_chart(tmp_path):
    """Round 12 (G6b) reverses round 8 C7: SaaS Capital's one bootstrapped figure was drawn as one grey dot (turn 245). A chart of a
    single figure is not drawn; the sentence carries it."""
    ps = r8.plan(r8.lib_with(tmp_path, r8.rows_222()), r8.Q222)
    assert ps.chart is None


# --- C8: companion citation and the dash join ----------------------------------------------------------------------------------------

def test_c8_a_pinned_companion_sentence_is_never_repointed():
    text = "KeyBanc puts revenue growth at 17%[4], rather than ARR growth."
    carriers = {2: {(17.0, "%")}, 4: set()}                  # [4] was not a carrier of the companion row before; [2] prints 17% too
    moved, ch, _a = cc.check_citations(text, carriers, None)
    assert "[2]" in moved                                     # the old behaviour: re-pointed to the coincidence
    pinned = [(re.compile(r"\brevenue growth\b", re.I), {4})]
    kept, ch2, _a2 = cc.check_citations(text, carriers, None, pinned=pinned)
    assert kept == text and not ch2


def test_c8_the_difference_text_is_its_own_sentence_never_a_dash_join():
    d = "ARR growth tracks ARR over the period."
    text = f"KeyBanc puts revenue growth at 17%, rather than revenue growth— {d}[2]"
    out, rec = ast_.fix_difference_markers(text, [d])
    assert "— [2]" not in out and "—" not in out.split(d)[0][-6:]
    assert f". {d}" in out and out.endswith(d)


# --- C9: a causal claim ------------------------------------------------------------------------------------------------------------

def test_c9_helps_explain_is_flagged_and_a_repair_trigger():
    s = "Bootstrapped companies grew 24% against 7% for PE-backed ones, which helps explain the growth gap between the two groups."
    flags = al.causal_claim_problems(s)
    assert flags and flags[0]["phrase"] == al.PHRASE_CAUSAL
    assert al.PHRASE_CAUSAL in ar.TRIGGER_PHRASES and al.PHRASE_CAUSAL in ar.RULE_TEXT
    assert not al.causal_claim_problems("KeyBanc writes that slower sales cycles explain the 7% growth of PE-backed companies.")
    assert not al.causal_claim_problems("Bootstrapped companies grew 24% and PE-backed ones 7%.")


# --- C10: a range end that is not a current figure, and strip residue ----------------------------------------------------------------

def test_c10_224s_range_ends_on_an_older_editions_figure():
    ps_shift = {"from": {"value": "20"}, "to": {"value": "11"}}
    rows = [{"value_num": 11.0}]
    bad = "A median falls between 11 and 20 months across the reports on file."
    flags = al.range_end_problems(bad, rows, [ps_shift])
    assert flags and flags[0]["phrase"] == al.PHRASE_RANGE_END and al.PHRASE_RANGE_END in ar.TRIGGER_PHRASES
    assert not al.range_end_problems("A median falls between 8 and 11 months.", rows, [ps_shift])


def test_c10_a_strip_leaves_no_dangling_dash_comma():
    out, rec = ast_.collapse_dangling_punctuation("The median is 11 months (Q2 2026)[1]—, not a confirmed market-wide move.")
    assert out == "The median is 11 months (Q2 2026)[1], not a confirmed market-wide move." and rec
    assert ast_.collapse_dangling_punctuation("It was 11,.")[0] == "It was 11."
    assert ast_.collapse_dangling_punctuation("| a — , b |")[0] == "| a — , b |"          # a table row is never touched


# --- C5, page: the cleanup is visible, never quiet -------------------------------------------------------------------------------

from test_round7_corroborate import adm  # noqa: E402,F401  (the admin-session fixture)


def test_c5_the_recheck_page_says_what_the_cleanup_removed(adm):
    appmod, c, ids = adm
    lib = appmod._lib()
    try:
        lib.set_setting(co.CLEANUP_LOG, json.dumps([{"report_slug": "mm-2025-07", "metric": "LTM revenue growth", "band": "$25M-$50M", "value": "45",
                                                     "reason": "the older endpoint of its move; only the newer figure is rechecked", "date": "2026-12-16T00:00:00+00:00"}]))
        lib.set_setting(co.CLEANUP_FLAG, "2026-12-16T00:00:00+00:00")
    finally:
        lib.close()
    page = c.get("/admin/fpa-buddy/figures/recheck").text
    assert "the list was cleaned once: 1 unchecked figure no longer met the rules" in page and "older endpoint of its move" in page
