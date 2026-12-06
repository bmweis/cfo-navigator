"""Buddy benchmark finish after #830: a figure with no printed statistic is labelled, digests of old editions leave a
windowed turn, AI answers lead with the spread, the spread shows each report's printed group label. Invented data."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import agent, answer_lint as al, answer_rules as ar  # noqa: E402
from linklib import benchmark_prestep as bp, figures as fg, table_render as tr  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_ai_spread_window_plans import M, find, load_slices, nrr, seed_emergence  # noqa: E402


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "lib.db"))
    fx.seed_registry(db)
    db.seed_voice_prompts()
    return db


# --- 1. a figure with no printed statistic is labelled -------------------------------------------------------

NOTE = "Chart title is cut off; the text discusses the top quartile."


def _unprinted_row(lib):
    fx.load_report(lib, "ic-2025", [fx.frow(source="Example Capital", report="Example Capital Enterprise Five 2025", year="2025",
                                            metric="Net revenue retention", band="<$50M", statistic="other", value="104",
                                            unit="percent", note=NOTE, data_period="2025")])
    return next(r for r in fg.find_figures(lib, M, all_editions=True)["rows"] if r["report_slug"] == "ic-2025")


def test_a_row_with_no_printed_statistic_says_so_in_the_table_and_the_model_row(lib):
    r = _unprinted_row(lib)
    assert fg.statistic_not_printed(r)
    assert tr.statistic_text(r) == "statistic not printed"
    assert "statistic not printed" in bp._row_line(r) and "| other |" not in bp._row_line(r)


def test_a_note_saying_the_statistic_is_not_printed_is_enough(lib):
    r = _unprinted_row(lib)
    r2 = dict(r, statistic="median", std={}, note="The statistic is not printed in the source.")
    assert fg.statistic_not_printed(r2)
    assert not fg.statistic_not_printed(dict(r2, note=""))


def test_a_printed_median_and_a_target_are_not_labelled_not_printed(lib):
    r = _unprinted_row(lib)
    assert not fg.statistic_not_printed(dict(r, statistic="median", std={}, note=""))
    assert not fg.statistic_not_printed(dict(r, statistic="target", std={}, note=""))


def test_quoting_an_unprinted_figure_without_the_words_is_flagged(lib):
    r = _unprinted_row(lib)
    bad = "ICONIQ Enterprise Five 2025 reports 104% for the <$50M band [1]."
    assert [f["phrase"] for f in al.unprinted_statistic_problems(bad, [r])] == ["quotes a figure whose statistic is not printed"]
    assert al.unprinted_statistic_problems("It prints 104% for the <$50M band (statistic not printed) [1].", [r]) == []
    assert any(f["phrase"].startswith("quotes a figure") for f in al.lint_answer(bad, rows=[r]))


def test_the_answer_rules_carry_the_statistic_not_printed_bullet():
    assert "statistic not printed" in ar.ANSWER_RULES


# --- 2. digests of editions outside the window leave retrieval -----------------------------------------------

def _digest_lib(lib):
    fx.load_report(lib, "cm-2023", [fx.frow(source="Chart Co", report="Chart Co Retention 2023", year="2023", data_period="FY2022")])
    fx.add_digest(lib, "cm-2023", text="quokka zebra retention churn wave", title="Chart Co 2023 digest")
    fx.load_report(lib, "ha-2026", [fx.frow(source="High Alpha", report="High Alpha 2026", year="2026", data_period="Q2 2026")])
    # a digest with no link to any report
    from linklib.db import Article, DIGEST_TAG
    lib.upsert(Article(url="https://reports.example.test/mystery?digest=mystery", title="Mystery digest", source="Nobody",
                       content="quokka zebra retention churn mystery", summary="s", tags=[DIGEST_TAG], enriched=1))


def _turn(lib):
    rows = fg.find_figures(lib, M, all_editions=True)["rows"]
    sub = bp.Sub(text="x", metrics=[M], window_from=2025, window_left_out=77,
                 candidates=[r for r in rows if r["report_slug"] == "ha-2026"])
    return bp.Prestep(active=True, subs=[sub],
                      plan_text="Older-data clause (copy):\nOlder data (before 2025) left out: 77 figures.")


def test_a_digest_of_an_old_edition_is_left_out_of_a_windowed_figures_turn_and_counted(lib):
    _digest_lib(lib)
    hits, _, _ = agent.retrieve(lib, "quokka zebra retention churn", embedded=None)
    assert "Chart Co 2023 digest" in {h["title"] for h in hits}
    ps = _turn(lib)
    kept, _ = bp.apply_digest_window(lib, ps, hits, [hits])
    titles = {h["title"] for h in kept}
    assert "Chart Co 2023 digest" not in titles
    assert ps.digests_left_out == 1
    assert "Older data (before 2025) left out: 77 figures and 1 digest." in ps.plan_text


def test_a_digest_that_maps_to_no_report_stays_in_and_is_counted(lib):
    _digest_lib(lib)
    hits, _, _ = agent.retrieve(lib, "quokka zebra retention churn", embedded=None)
    ps = _turn(lib)
    kept, _ = bp.apply_digest_window(lib, ps, hits, [hits])
    assert "Mystery digest" in {h["title"] for h in kept}
    assert ps.digests_unmapped == 1 and ps.log()["digests_unmapped"] == 1


def test_a_turn_without_the_figures_layer_still_retrieves_the_old_digest(lib):
    _digest_lib(lib)
    hits, _, _ = agent.retrieve(lib, "quokka zebra retention churn", embedded=None)
    assert "Chart Co 2023 digest" in {h["title"] for h in hits}
    ps = bp.Prestep(active=False, plan_text="")
    kept, _ = bp.apply_digest_window(lib, ps, hits, [])
    assert kept == hits and ps.digests_left_out == 0


# --- 3. AI comparisons lead with the spread ------------------------------------------------------------------

BAD_LEAD = "Median NRR for CY-24 covers all ARR bands without separation by size."


def test_an_opening_that_names_none_of_the_spread_is_flagged(lib):
    seed_emergence(lib)
    rows = find(lib)["rows"]
    assert al.spread_lead_problems(BAD_LEAD, rows)[0]["phrase"] == "opens without the AI spread"
    good = "Emergence prints 132% for AI-native and 108% for AI-enabled companies [1]."
    assert al.spread_lead_problems(good, rows) == []
    assert any(f["phrase"] == "opens without the AI spread" for f in al.lint_answer(BAD_LEAD, rows=rows))


def test_the_spread_rule_tells_the_model_to_lead_with_it():
    assert "Open with the spread" in ar.AI_SPREAD_RULE


# --- 4. the spread shows the report's own group label --------------------------------------------------------

def test_group_cell_shows_the_standard_label_then_the_printed_one(lib):
    fx.load_report(lib, "kb-2025", [
        nrr("KeyBanc", "KeyBanc Sapphire 2025", "2025", "CY-24", "$20M-$50M", "AI-native/enabled", "111"),
        nrr("KeyBanc", "KeyBanc Sapphire 2025", "2025", "CY-24", "$20M-$50M", "AI-interested", "101"),
        nrr("KeyBanc", "KeyBanc Sapphire 2025", "2025", "CY-24", "$20M-$50M", "AI-native", "125")])
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nai_role\tAI-native/enabled\tcore\tsafe\n"
                     "ai_role\tAI-interested\tnone\tsafe\n")
    rows = fg.find_figures(lib, M, default_window=True, population_text="AI-native vs other SaaS NRR")["rows"]
    md, _ = tr.build_ai_spread([r for r in rows if r["report_slug"] == "kb-2025"], lambda r: 1)
    assert "AI-native (AI-native/enabled)" in md and "Non-AI (AI-interested)" in md


def test_group_label_is_one_label_when_the_printed_one_matches():
    from linklib import ai_spread as sp
    assert sp.group_label("core", {"segment": "AI-native"}) == "AI-native"
    assert sp.group_label("core", {"segment": ""}) == "AI-native"
    assert sp.group_label("all", {"segment": "All"}) == "All companies"
