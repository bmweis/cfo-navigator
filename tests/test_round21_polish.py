"""Round 21 polish nits from test run 12 (turns 383, 384, 387). Text and rows are the stored turns' own."""
from linklib import code_lead as cl
from linklib import corroborate as co

NO_SPLIT_384 = "No report on file splits burn multiple by company stage."
LEAD_384 = NO_SPLIT_384 + " For all companies, Benchmarkit's median burn multiple was 1.0x in CY-25, with the top quartile at 0.4x and the bottom quartile at 2.0x.[3]"


def _apply(text, rec):
    return cl.apply(text, rec, question="What's a typical burn multiple for a growth-stage company?", asked_band="",
                    source_texts={}, report_markers={3}, metric_name="burn multiple")


def test_383_the_no_other_split_line_names_the_metric_and_the_groups():
    # turn 383: the lead row is SaaS Capital's revenue growth; the chart compares bootstrapped, all companies and equity-backed
    row = {"canonical_metric": "Revenue growth", "metric": "Revenue growth"}
    line = co._no_other_split(row, ["Bootstrapped", "all companies", "Equity-backed"])
    assert line == "No other report on file prints revenue growth for bootstrapped and equity-backed companies."


def test_383_a_vc_pe_split_keeps_its_printed_labels():
    row = {"canonical_metric": "ARR growth"}
    assert co._no_other_split(row, ["VC", "PE"]) == "No other report on file prints ARR growth for VC and PE companies."


def test_383_without_a_metric_or_groups_it_falls_back_to_the_old_wording():
    assert co._no_other_split({}, []) == "No other report on file prints this split."


def test_384_the_no_split_sentence_prints_once_when_the_lead_has_it():
    text = (LEAD_384 + "\n\n:::chart\n{}\n:::\n\n::: See the numbers\n**Burn multiple**\n\n| a |\n|---|\n| 1 |\n\n"
            + NO_SPLIT_384 + "\n\nOlder data (before 2025) left out: 19 figures.\n:::")
    rec = {"sentences": [NO_SPLIT_384, "For all companies, Benchmarkit's median burn multiple was 1.0x in CY-25.[3]"],
           "rules": ["no split", "pool"], "ids": [], "after_chart": []}
    out, info = _apply(text, rec)
    assert out.count(NO_SPLIT_384) == 1 and out.startswith(NO_SPLIT_384)
    assert "Older data (before 2025) left out: 19 figures." in out
    assert "\n\n\n" not in out


def test_384_a_repeat_inside_a_longer_clause_loses_only_the_sentence():
    text = (LEAD_384 + "\n\n::: See the numbers\n" + NO_SPLIT_384 + " Public figures left out: 9.\n:::")
    rec = {"sentences": [NO_SPLIT_384, "x.[3]"], "rules": ["no split"], "ids": [], "after_chart": []}
    out, _ = _apply(text, rec)
    assert out.count(NO_SPLIT_384) == 1 and "Public figures left out: 9." in out


def test_384_with_no_code_lead_the_line_still_prints_once():
    text = "Benchmarkit's median burn multiple was 1.0x.[3]\n\n::: See the numbers\n" + NO_SPLIT_384 + "\n:::"
    rec = {"sentences": ["Benchmarkit's median burn multiple was 1.0x.[3]"], "rules": ["pool"], "ids": [], "after_chart": []}
    out, info = _apply(text, rec)
    assert out.count(NO_SPLIT_384) == 1 and "repeat_removed" not in info


def test_387_a_name_keeps_its_own_casing_at_a_sentence_start():
    # turn 387's kept sentence: the model wrote "...; a16z also cautions"; the back-reference cut capitalised the first letter
    # the model wrote it with a capital; the casing rule restores the name
    assert cl.keep_name_case("A16z also cautions that a static ratio is a blunt proxy.[3]").startswith("a16z also cautions")
    assert cl.keep_name_case("Another also cautions.") == "Another also cautions."


def test_387_the_filter_returns_the_kept_sentence_with_a16z_lowercase():
    src = {3: "a16z also cautions that a static ratio is a blunt proxy; efficiency typically falls as spend grows, "
              "so a ratio above 5x at $50M of CAC spend may compress toward 3x at $100M."}
    kept, _ = cl.filter_context("A16z also cautions that a static ratio is a blunt proxy and efficiency typically falls as spend grows, "
                                "so a ratio above 5x at $50M of CAC spend may compress toward 3x at $100M.[3]",
                                question="What's a good LTV to CAC ratio?", asked_band="", source_texts=src, report_markers=set(),
                                metric_name="LTV to CAC", full_texts=src)
    assert kept and kept[0].startswith("a16z also cautions")
