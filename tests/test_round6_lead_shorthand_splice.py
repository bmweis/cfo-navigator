"""Round 6 (2026-12-14): B1 the lead is at most two sentences, B2 statistic shorthand in prose, B3 a sentence is never
spliced into the middle of another. Fixtures are INVENTED and shaped like the sentences of production turns 200 to 215;
none is a production row. The scripted-turn tests use only entry points that exist on main, so they fail there."""
import json

from linklib import answer_repair as ar
from tests.test_answer_accuracy_repair import repair_calls, run, _ids_for


def _lead_sentences(text: str) -> list[str]:
    from linklib.answer_strip import lead_stats
    return lead_stats(text)


# --- B1 ------------------------------------------------------------------------------------------------------------

FOUR = ("Sales and marketing runs 30% to 38% of revenue at this size. Gross margin is 74%. "
        "The reports cover different survey periods. Sample sizes differ by report.")


def test_b1_a_four_sentence_lead_is_trimmed_to_two_and_the_rest_moves_to_the_body(monkeypatch, tmp_path):
    first = FOUR + "\n\n{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}"
    ans, _ = run(monkeypatch, tmp_path, first, setting="0")
    sents, _w = _lead_sentences(ans.text)
    assert sents == 2
    assert "The reports cover different survey periods." in ans.text and "Sample sizes differ by report." in ans.text
    assert ans.text.index("Sample sizes differ") > ans.text.index("Gross margin is 74%.")      # after the lead
    assert [r["action"] for r in ans.stripped if r["pattern"].startswith("lead trimmed")] == ["moved", "moved"]


def test_b1_a_lead_sentence_that_restates_the_body_is_dropped_instead(monkeypatch, tmp_path):
    first = ("Sales and marketing runs 30% to 38% of revenue at this size. Gross margin is 74%. "
             "Larger customers spend a smaller share of revenue on sales and marketing.\n\n{{table:spend}}\n\n"
             "Larger customers spend a smaller share of revenue on sales and marketing, per the table.\n\n{{table:margins}}")
    ans, _ = run(monkeypatch, tmp_path, first, setting="0")
    assert _lead_sentences(ans.text)[0] == 2
    assert any(r["pattern"].startswith("lead trimmed") and r["action"] == "removed" for r in ans.stripped)


def test_b1_a_repair_never_lengthens_the_lead(monkeypatch, tmp_path):
    vague = "Sales and marketing runs 30% to 38% of revenue at this size. Margins run in the high 70s.\n\n{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}"

    def repair(prompt):
        (i,) = _ids_for(prompt, "high 70s")
        return json.dumps({"repairs": [{"id": i, "text": "Gross margin runs at 74%. Sample sizes differ by report. Periods differ too."}]})
    ans, calls = run(monkeypatch, tmp_path, vague, repair=repair)
    assert repair_calls(calls)
    assert _lead_sentences(ans.text)[0] <= 2
    assert "Periods differ too." not in ans.text.split("{{table")[0].split("\n\n")[0]


# --- B2 ------------------------------------------------------------------------------------------------------------

def test_b2_shorthand_in_prose_becomes_level_words_and_tables_are_untouched(monkeypatch, tmp_path):
    first = ("Sales and marketing runs 30% to 38% of revenue at this size. The p75 company spends 38% and the p25 company 30%.\n\n"
             "{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}")
    ans, _ = run(monkeypatch, tmp_path, first, setting="0")
    prose = ans.text.split("{{table")[0]
    assert "p75" not in prose and "p25" not in prose
    assert "top quartile" in prose and "bottom quartile" in prose
    assert not [f for f in ans.lint_flags if f["phrase"] == "statistic shorthand"]


def test_b2_on_a_lower_is_better_metric_p25_is_the_good_end():
    out, fixes = ar.code_fixes("CAC payback is 8 months at p25 and 21 months at p75 [1].", [], [], [])
    # no rows given: the sentence itself names CAC payback
    assert "p25" not in out and "p75" not in out
    assert "best quartile" in out and "worst quartile" in out
    assert [f["kind"] for f in fixes] == ["shorthand", "shorthand"]
    assert "top quartile" not in out and "bottom quartile" not in out


def test_b2_a_table_row_is_left_alone():
    t = "Intro sentence has no shorthand.\n\n| Metric | Statistic |\n| --- | --- |\n| NRR | p75 |"
    out, fixes = ar.code_fixes(t, [], [], [])
    assert out == t and not fixes


# --- B3 ------------------------------------------------------------------------------------------------------------

LEAD_215 = ("The reports disagree on direction: KeyBanc finds AI-native companies at 107%[1] NDR versus AI-enabled "
            "companies at 102%[2] in 2025.")


def test_b3_an_added_sentence_lands_after_the_whole_sentence_not_inside_it():
    items = [{"id": 1, "kind": "add", "sentence": "", "rules": ["x"], "note": ""}]
    new = "KeyBanc AI x Software Benchmark 2026 reports a median NDR of 102% overall.[1]"
    out, _ = ar.splice(LEAD_215 + "\n\nBody.", items, {1: new})
    first_par = out.split("\n\n")[0]
    assert first_par.startswith(LEAD_215)                       # the original sentence is whole
    assert first_par.endswith(new)


def test_b3_a_repair_that_breaks_a_sentence_open_is_refused_by_the_lead_guard():
    guard = ar.lead_guard([], [])
    old = "AI-native NDR is 107% [1]. AI-enabled NDR is 102% [2].\n\nBody."
    new = "AI-native NDR is 107%[1] AI-enabled NDR is 102% [2].\n\nBody."
    assert "inside a sentence" in guard(old, new)


def test_b3_a_clean_repair_is_not_refused():
    guard = ar.lead_guard([], [])
    old = "AI-native NDR is 107% [1]. AI-enabled NDR is 102% [2].\n\nBody."
    assert guard(old, old.replace("102% [2]", "102% [2]")) == ""


# --- turn 215: an unsourced explanation is removed, not replaced by commentary about missing sources --------------------

def _expl_items():
    return [{"id": 1, "kind": "replace", "sentence": "That gap is likely driven by survey mix.", "rules": ["unsourced explanation"],
             "snippet": "That gap is likely driven by survey mix."}]


def test_an_unsourced_explanation_replaced_by_filler_is_dropped_instead():
    text = "NDR is 107% [1].\n\nThat gap is likely driven by survey mix.\n\nOther text."
    out, reps = ar.splice(text, _expl_items(), {1: "The figures across reports vary without a single cited explanation."})
    assert "survey mix" not in out and "vary without" not in out and "Other text." in out
    assert reps and reps[0]["after"] in (None, "")


def test_a_repair_that_keeps_a_figure_is_still_spliced():
    text = "NDR is 107% [1].\n\nThat gap is likely driven by survey mix.\n\nOther text."
    out, _ = ar.splice(text, _expl_items(), {1: "AI-enabled NDR is 102% [2]."})
    assert "AI-enabled NDR is 102% [2]." in out


def test_the_rule_text_forbids_commentary_about_missing_sources():
    assert "Never replace it with a comment about missing sources" in ar.RULE_TEXT["unsourced explanation"]
