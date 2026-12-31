"""Tone pass (#870): the code-written lead reads figure first and source second, in short sentences. Only the words between the
facts changed: tone_baseline_870.json holds the figures, bands, statistic words, group labels, markers and Sources pages the
templates on origin/main (89dbbf0) produced for the twelve test-set questions (tone_questions.py). Q7 (index 6) and the extra CAC ratio
question (index 12) were taken from origin/main 234e69e's templates on 2026-12-31, when Q7 was put back to the test set's own question."""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import tone_questions as tq  # noqa: E402
from code_lead_rows import row  # noqa: E402

from linklib import chart_render as cr, code_lead as cl  # noqa: E402
from linklib.sentences import SPLITTER  # noqa: E402

BASELINE = json.load(open(os.path.join(os.path.dirname(__file__), "tone_baseline_870.json")))
REPORTS = ("High Alpha", "Mostly Metrics", "Benchmarkit", "KeyBanc", "ChartMogul", "ICONIQ", "Emergence", "SaaS Capital")
MARK = re.compile(r"\[(\d{1,3})\]")


@pytest.fixture(scope="module")
def answers(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    d = tmp_path_factory.mktemp("tone")
    out = [tq.answer(mp, d, i) for i in range(len(tq.Q))]
    mp.undo()
    return out


def _sentences(ans):
    return [s.strip() for s in SPLITTER.split(tq.lead(ans)) if s.strip()]


@pytest.mark.parametrize("i", range(len(tq.Q)))
def test_no_lead_sentence_opens_on_a_report_name(answers, i):
    for s in _sentences(answers[i]):
        assert not s.startswith(REPORTS), s


@pytest.mark.parametrize("i", range(len(tq.Q)))
def test_every_lead_sentence_with_a_figure_ends_with_its_own_reports_marker(answers, i):
    titles = {c["n"]: c["title"] for c in answers[i].citations}
    previous = None
    for s in _sentences(answers[i]):
        if not re.search(r"\d", MARK.sub("", s)):
            continue
        m = re.search(r"\[(\d{1,3})\]$", s)
        assert m, s
        n = int(m.group(1))
        named = [r for r in REPORTS if f"per {r}" in s]
        if named:
            assert titles[n].startswith(named[0]), (s, titles[n])
        else:
            assert n == previous, s                 # "Its top quartile ..." and the band note stay with their figure
        previous = n


@pytest.mark.parametrize("i", range(len(tq.Q)))
def test_lead_sentences_are_short_with_no_nested_parentheses(answers, i):
    for s in _sentences(answers[i]):
        assert len(MARK.sub("", s).split()) <= 32, s          # "about 30"
        assert not re.search(r"\([^()]*\(", s), s


@pytest.mark.parametrize("i", range(len(tq.Q)))
def test_golden_the_facts_did_not_move(answers, i):
    assert BASELINE[str(i)]["question"] == tq.Q[i][0]
    assert tq.facts(answers[i]) == BASELINE[str(i)]["facts"]


def test_the_figure_comes_first_and_the_quartile_ends_get_their_own_sentence(answers):
    s = _sentences(answers[0])
    assert s[0] == "The median CAC payback at $20-50M was 11 months in Q2 2026, per High Alpha.[1]"
    assert s[1] == "Its top quartile was 8 months and its bottom quartile 21 months.[1]"
    assert s[3] == "It measures CAC payback as LTM S&M plus COGS, divided by new ARR, times 12.[2]"
    assert s[4] == "$25-50M is the nearest printed band.[2]"


@pytest.mark.parametrize("stored,shown", [
    ("2025A", "2025"), ("CY-24", "2024"), ("CY24", "2024"), ("FY-25", "fiscal 2025"), ("FY2025", "fiscal 2025"),
    ("Q2 2026", "Q2 2026"), ("LTM through May 2026", "LTM through May 2026"), ("2026 survey", "2026 survey"),
    ("2026E", "2026E"), ("12 months ending Mar 2023", "12 months ending Mar 2023"), ("", "")])
def test_period_codes_read_in_plain_words(stored, shown):
    assert cl.lead_period(stored) == shown


def test_a_fiscal_year_follows_in_not_in_parentheses():
    r = row(1, "r", "Example", "2099", "FY-25", "", "", "Burn multiple", "Burn Multiple", "ratio", "median", 1.0, "x", "median", "typical")
    rec = cl.compose([r], {1}, asked_band="", question="What's a typical burn multiple?", metric_name="burn multiple", cite=lambda _: 1)
    assert rec["sentences"] == ["The median burn multiple was 1.0x in fiscal 2025, per Example.[1]"]


def test_an_older_edition_is_named_after_the_figure():
    r = row(1, "r", "Benchmarkit", "2025", "CY-24", "$50-100M", "", "S&M expense", "Sales and marketing expense",
            "percent of revenue", "median", 37, "%", "median", "typical", older_edition=True)
    s = cl.group_sentence(cl._groups([r])[0], 1, "$50-100M", lambda _: 1)
    assert s == "The median S&M expense was 37% in 2024, per Benchmarkit's 2025 edition, the newest that prints $50-100M.[1]"


def test_a_long_list_of_groups_splits_into_one_sentence_each_with_the_marker():
    s = cl._listed("The mean pipeline coverage ratio", ["3.6x for Medium/low AI adopters (AI not fully embedded in GTM)",
                   "3.9x for High AI adopters (AI fully embedded in GTM)"], " in Q2 2026, per ICONIQ", 1)
    assert [x.strip() for x in SPLITTER.split(s)] == [
        "The mean pipeline coverage ratio was 3.6x for Medium/low AI adopters (AI not fully embedded in GTM) in Q2 2026, per ICONIQ.[1]",
        "It was 3.9x for High AI adopters (AI fully embedded in GTM).[1]"]


@pytest.mark.parametrize("metric,expected", [("CAC payback", ["Subscription CAC payback", "Total CAC payback"]),
                                             ("Gross margin", ["Subscription gross margin", "Total gross margin"])])
def test_the_chart_section_titles_keep_an_acronym(metric, expected):
    assert cr.section_titles([(("sub",), [{}]), (("other",), [{}])], metric) == expected
