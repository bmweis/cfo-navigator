"""Lint: a gap or trend claim with no figure (#857, 2027-01-01). Turn 213's lead said "the gap widens when you look at
top-quartile or AI-native cuts": no number, so no other check caught it and no sent row supported it. Flag only,
never stripped. Fixtures are INVENTED except the turn 213 sentence."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib import answer_lint as al  # noqa: E402

PHRASE = "gap or trend claim with no figure"


def _flags(text):
    return [f for f in al.lint_answer(text, shifts=[], rows=[]) if f["phrase"] == PHRASE]


def test_turn_213_lead_is_flagged():
    text = "Median S&M is 38% of revenue [1]. The gap widens when you look at top-quartile or AI-native cuts."
    f = _flags(text)
    assert len(f) == 1 and "gap widens" in f[0]["snippet"]


def test_other_figure_free_trend_claims_are_flagged():
    for s in ("The spread between bands keeps growing.", "Growth is accelerating for AI-native companies.",
              "Churn trends down as companies get larger.", "The difference is shrinking at the top quartile."):
        assert _flags(s), s


def test_a_claim_with_its_figure_is_not_flagged():
    assert not _flags("The gap widens to 12 points at the top quartile [2].")
    assert not _flags("Growth is accelerating, from 18% to 24% [3].")


def test_a_year_quartile_or_citation_is_not_a_figure():
    assert _flags("In 2025 the gap widens for top-quartile companies [4].")


def test_adjectives_quotes_tables_and_what_shifted_are_skipped():
    assert not _flags("Values sit in a narrow range across reports.")
    assert not _flags('The report "Why the Gap Widens" has no band split.')
    assert not _flags("| Band | Trend |\n|---|---|\n| $20-50M | widens |")
    assert not _flags("**What shifted**\n- The gap widens at the top quartile.\n\nMore text here.")


def test_flag_is_recorded_not_stripped():
    text = "The gap widens when you look at top-quartile cuts."
    assert al.gap_trend_problems(text)[0]["matched"].lower() == "widens"
