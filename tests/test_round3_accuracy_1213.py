"""Answer accuracy, round 3 (2026-12-13, after ask_questions 198 to 202). Invented publishers and figures; the shapes follow
the stored turns. Each test failed on origin/main 2417b46 before its fix."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from figures_fixtures import frow, load_report  # noqa: E402
from tests.test_answer_redesign import row  # noqa: E402

from linklib import benchmark_prestep as bp
from linklib import chart_render as cr
from linklib import figures as fg
from linklib.db import Library


def ctx(r, match="adjacent_band"):
    r["band_context"] = True
    r["match"] = match
    return r


# --- A1: a figures answer with a charted row draws one main chart ---------------------------------------------------

def test_a1_one_report_printing_several_bands_still_draws_a_main_chart():
    """Turn 198: only one report's rows, none in the asked band (adjacent bands plus an all-sizes row)."""
    rows = [ctx(row("kb", "Example Keys", metric="Total opex", value="88", band="All")),
            row("kb", "Example Keys", metric="Total opex", value="94", band="$10-25M", match="adjacent_band"),
            row("kb", "Example Keys", metric="Total opex", value="93", band="$25-50M", match="adjacent_band"),
            row("kb", "Example Keys", metric="Total opex", value="78", band="$50M+", match="adjacent_band")]
    spec = cr.build_chart(rows, "$20M-$50M", ("spend",))
    assert spec is not None and spec["kind"] == "range"


def test_a1_an_all_sizes_report_beside_one_report_in_the_band_draws_two_rows():
    """Turns 200 and 202: one report prints the band, the other prints only an all-sizes row (grey context)."""
    rows = [row("a", "Example A", metric="CAC ratio", value="1.6", band="$20-50M", unit="x", denom="x"),
            ctx(row("b", "Example B", metric="CAC ratio", value="2.0", band="All", unit="x", denom="x"))]
    spec = cr.build_chart(rows, "$20M-$50M", ("spend",))
    assert spec is not None and len(spec["rows"]) == 2
    assert spec["rows"][0]["hl"] is True and not spec["rows"][1].get("hl")


def test_a1_the_strict_chart_is_unchanged_when_two_reports_print_the_band():
    rows = [row("a", "Example A", metric="CAC ratio", value="1.6", band="$20-50M", unit="x", denom="x"),
            row("b", "Example B", metric="CAC ratio", value="2.0", band="$20-50M", unit="x", denom="x"),
            ctx(row("c", "Example C", metric="CAC ratio", value="2.5", band="All", unit="x", denom="x"))]
    spec = cr.build_chart(rows, "$20M-$50M", ("spend",))
    assert len(spec["rows"]) == 2                     # the context row is only a fallback


def test_a1_a_turn_with_nothing_to_chart_records_why():
    from linklib import answer_shape as ash
    plan = row("a", "Example A", metric="Headcount", value="99", unit="count")
    assert ash.chart_reason([plan])


# --- A2: "opex by function" on a first turn --------------------------------------------------------------------------

@pytest.mark.parametrize("q", [
    "What does opex look like by function for a $20M-$50M company?",
    "How does operating spend break down by department at $30M ARR?",
    "opex by function",
])
def test_a2_by_function_phrasing_detects_the_function_family(q):
    assert fg.detect_expense_families(q) == [fg.BY_FUNCTION_LABEL]


def test_a2_a_headcount_by_function_question_is_not_an_expense_family():
    assert fg.detect_expense_families("What is the headcount by function at a $20M-$50M company?") == []


SETTINGS = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}
REG = ("canonical_metric\tcard_url\tcontains\n"
       "Operating Expenses\thttps://cards.example.test/opex\tContains: opex, operating expenses\n")


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    db.seed_metric_registry(rows)
    load_report(db, "ek-2025", [
        frow(source="Example Keys", report="Example Keys Survey 2025", year="2025", data_period="2024", basis="ARR",
             band="$25M-$50M", metric=m, denominator="percent of revenue", value=v, unit="percent")
        for m, v in (("Total operating expenses", "93"), ("S&M expense", "38"), ("R&D expense", "33"), ("G&A expense", "23"))])
    return db


def _plan(lib, q):
    return bp.plan_turn(lib, q, tier="standard", settings=SETTINGS, model="m", remaining_usd=50.0)


def test_a2_a_first_turn_opex_by_function_sends_the_function_rows(lib):
    ps = _plan(lib, "What does opex look like by function for a $20M-$50M company?")
    sent = {r["metric"] for r in ps.table_rows}
    assert {"S&M expense", "R&D expense", "G&A expense"} <= sent


# --- A3: "company" is not a metric -----------------------------------------------------------------------------------

@pytest.fixture
def lib_counts(tmp_path):
    db = Library(str(tmp_path / "c.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(
        "canonical_metric\tcard_url\tcontains\nMagic Number\thttps://cards.example.test/mn\tContains: magic number\n"
        "CAC Ratio\thttps://cards.example.test/cac\tContains: cac ratio\n")
    assert not err
    db.seed_metric_registry(rows)
    load_report(db, "ek-2022", [
        frow(source="Example Keys", report="Example Keys Survey 2022", year="2022", data_period="2021", band="$20M-$50M",
             metric=m, value="40", unit="count") for m in ("number of companies", "Customer companies")]
        + [frow(source="Example Keys", report="Example Keys Survey 2022", year="2022", data_period="2021", band="$20M-$50M",
                metric="Magic Number", value="0.8", unit="x")])
    return db


@pytest.mark.parametrize("q", ["What's a good magic number for a $20M-$50M company?",
                               "What's the new customer CAC ratio at a $20M-$50M company?"])
def test_a3_the_word_company_does_not_pull_in_a_sample_count_metric(lib_counts, q):
    names = {n.lower() for n in fg.detect_stored_metric_names(lib_counts, q)}
    assert "number of companies" not in names and "customer companies" not in names


def test_a3_a_question_that_asks_for_a_count_still_finds_it(lib_counts):
    names = {n.lower() for n in fg.detect_stored_metric_names(lib_counts, "What is the number of companies in the $20M-$50M sample?")}
    assert "number of companies" in names


# --- A4: an unlabelled remainder is not "Other" ------------------------------------------------------------------------

def _mm_rows(parts, slug="mm", src="Example Metrics"):
    return [row(slug, src, metric="Headcount mix by department", value=str(v), band="$25-50M", period="LTM through May 2026",
                denom="percent of headcount", segment=name) for name, v in parts]


MM = [("Support", 22), ("Sales", 15), ("Marketing", 8), ("Product", 8), ("Engineering", 28), ("G&A", 10)]   # adds to 91


def _segs(spec):
    return spec["rows"][0]["segs"]


def test_a4_a_remainder_the_report_does_not_print_is_not_labelled_other():
    segs, note = cr.with_balance([{"name": "S&M", "v": 23.0}, {"name": "R&D", "v": 36.0}, {"name": "Support", "v": 22.0},
                                  {"name": "G&A", "v": 10.0}])
    last = segs[-1]
    assert last["name"] == "Not labelled" and last["v"] == 9.0 and last["balance"]
    assert cr.seg_text(last) == "Not labelled 9%"                    # no "(balance)" suffix, no "Other"


def test_a4_a_printed_other_keeps_its_name_and_the_balance_joins_it():
    segs, note = cr.with_balance([{"name": "S&M", "v": 40.0}, {"name": "R&D", "v": 30.0}, {"name": "Other", "v": 10.0}])
    assert [s["name"] for s in segs].count("Other") == 1 and next(s for s in segs if s["name"] == "Other")["v"] == 30.0
    assert not any(s["name"] == "Not labelled" for s in segs)


def test_a4_one_missing_core_part_still_names_itself_the_balance():
    segs, _ = cr.with_balance([{"name": "S&M", "v": 40.0}, {"name": "R&D", "v": 40.0}])
    assert segs[-1]["name"] == "G&A" and cr.seg_text(segs[-1]) == "G&A 20% (balance)"


def test_a4_turn_201s_mostly_metrics_row_draws_five_segments_with_the_sub_split_line():
    spec = cr.stack_spec(_mm_rows(MM), "$25-50M")
    assert [(s["name"], s["v"]) for s in _segs(spec)] == [("S&M", 23.0), ("R&D", 36.0), ("Support", 22.0), ("G&A", 10.0), ("Not labelled", 9.0)]
    row0 = spec["rows"][0]
    assert row0["sub"] == "S&M: Sales 15%, Marketing 8%. R&D: Engineering 28%, Product 8%."
    assert row0["note"] == "The report's printed shares add to 91%."
    texts = [o[3] for o in spec["ops"] if o[0] == "t"]
    assert row0["sub"] in texts or any("Sales 15%" in t for t in texts)
    assert any("add to 91%" in t for t in texts)


EM = [("Customer Success", 9), ("Customer Support", 7), ("Professional Services", 5), ("Sales", 14), ("Marketing", 8),
      ("Engineering", 27), ("Product", 9), ("G&A", 21)]


def test_a4_emergences_eight_departments_keep_customer_success_support_and_professional_services_apart():
    spec = cr.stack_spec(_mm_rows(EM, "em", "Example Capital"), "$25-50M")
    by = {s["name"]: s["v"] for s in _segs(spec)}
    assert by == {"S&M": 22.0, "R&D": 36.0, "Customer success": 9.0, "Support": 7.0, "Professional Services": 5.0, "G&A": 21.0}
    assert spec["rows"][0]["sub"] == "S&M: Sales 14%, Marketing 8%. R&D: Engineering 27%, Product 9%."
    assert "note" not in spec["rows"][0] and not any(s.get("balance") for s in _segs(spec))


def test_a4_a_bucket_with_no_printed_parts_writes_nothing():
    parts = [("Support", 20), ("Customer Success", 10), ("Sales", 20), ("Engineering", 25), ("G&A", 15), ("Professional Services", 10)]
    spec = cr.stack_spec(_mm_rows(parts, "x", "Example X"), "$25-50M")
    assert "sub" not in spec["rows"][0]            # every bucket holds one printed part: nothing to name


def test_a4_support_is_never_relabelled_customer_success():
    assert cr._group_name("Support") == "Support" and cr._group_name("Customer Support") == "Support"
    assert cr._group_name("Customer Success") == "Customer success"
    assert cr._group_name("Professional Services") is None          # its own segment, printed name kept


def test_a4_the_key_says_what_the_printed_shares_add_to():
    spec = cr.stack_spec(_mm_rows(MM), "$25-50M")
    assert "The report's printed shares add to 91%." in spec["key"]
    assert spec["balance"] == "The report's printed shares add to 91%."
    texts = [o[3] for o in spec["ops"] if o[0] == "t"]
    assert "Not labelled 9%" in texts and not any("Other" in t for t in texts)


# --- A5: a mix question's lead names a share; prose has no headings -------------------------------------------------------

def _mix_rows():
    return _mm_rows(MM)


def test_a5_a_mix_lead_with_no_function_share_is_flagged():
    from linklib import answer_lint as al
    lead = "At $20-50M ARR, the median total headcount is 99 (High Alpha 2026, Q2 2026) [3].\n\nMore text."
    assert [f["phrase"] for f in al.mix_lead_problems(lead, _mix_rows())] == ["mix question, lead names no function share"]


def test_a5_a_lead_that_names_the_largest_share_is_not_flagged():
    from linklib import answer_lint as al
    lead = "Engineering is the largest function at 28% of headcount in Example Metrics' May 2026 report for $25-50M [1]."
    assert al.mix_lead_problems(lead, _mix_rows()) == []


def test_a5_a_turn_with_no_mix_rows_is_never_flagged():
    from linklib import answer_lint as al
    assert al.mix_lead_problems("The median is 99.", [row("a", "Example A", metric="Gross margin", value="70")]) == []


def test_a5_the_mix_rule_asks_for_the_largest_share_in_the_lead():
    from linklib.answer_rules import MIX_PROSE_RULE
    assert "largest function share" in MIX_PROSE_RULE


def test_a5_headings_in_the_prose_are_removed_and_recorded():
    from linklib import answer_strip as st
    text = "Lead sentence [1].\n\n## Headcount\n\nMore prose.\n\n## What shifted\n\n{{shifts}}"
    out, rec = st.strip_prose_headings(text)
    assert "## Headcount" not in out and "## What shifted" in out
    assert rec == [{"sentence": "## Headcount", "pattern": "heading in prose", "action": "removed"}]


def test_a5_a_heading_inside_a_block_is_left_alone():
    from linklib import answer_strip as st
    text = ":::chart\n# not prose\n:::\n\nBody."
    assert st.strip_prose_headings(text) == (text, [])


# --- A6: a range that mixes size scopes; a recombined restatement --------------------------------------------------------

def _mn_rows():
    return [row("em", "Example Capital", metric="Magic number", value="0.7", band="$20-100M", unit="x", denom="x"),
            ctx(row("bk", "Example Bench", metric="Magic number", value="1.37", band="All", unit="x", denom="x"))]


def test_a6_a_range_whose_ends_come_from_different_size_scopes_is_flagged():
    from linklib import answer_lint as al
    t = "The median Magic Number across surveys sits at 0.7x to 1.37x[2] for this stage."
    assert [f["phrase"] for f in al.scope_range_problems(t, _mn_rows())] == ["range mixes size scopes"]


def test_a6_a_range_that_names_both_scopes_is_not_flagged():
    from linklib import answer_lint as al
    t = "The median runs from 0.7x for $20M-$100M companies to 1.37x for all sizes [1]."
    assert al.scope_range_problems(t, _mn_rows()) == []        # no "a to b" pair of bare ends at all
    t2 = "Medians run 0.7x to 1.37x, the first for $20M-$100M companies, the second across all sizes."
    assert al.scope_range_problems(t2, _mn_rows()) == []


def test_a6_a_range_inside_one_scope_is_not_flagged():
    from linklib import answer_lint as al
    rows = [row("a", "Example A", metric="Magic number", value="0.7", band="$20-50M", unit="x", denom="x"),
            row("b", "Example B", metric="Magic number", value="1.37", band="$20-50M", unit="x", denom="x")]
    assert al.scope_range_problems("The median sits at 0.7x to 1.37x.", rows) == []


def test_a6_a_closing_caveat_that_recombines_earlier_sentences_is_dropped():
    from linklib import answer_strip as st
    text = (
        "The median Magic Number sits at 0.7x to 1.37x[2] for this stage, with the top quartile reaching 1.7x[1] to 2.14x.\n\n"
        "Emergence Beyond Benchmarks (Q4 2025) puts the median at 0.7x for the $20M-$100M band, the top quartile at 1.7x, and the top decile "
        "at 6.3x.[1] Benchmarkit (CY-25, all sizes) reports a median of 1.37x, bottom quartile of 0.68x, and top quartile of 2.14x across 132 "
        "companies.[2] Battery Ventures (2023 edition) gives a target range of 0.8x-1.0x for the adjacent $15-30M ARR band, that figure covers "
        "a narrower adjacent band, not $20M-$50M exactly.\n\n"
        "The Emergence figure covers the $20M-$100M band, which is wider than $20M-$50M; the Benchmarkit figure covers all sizes with no band.")
    out, rec = st.strip_repeats(text)
    assert [r["pattern"] for r in rec] == ["repeats an earlier sentence"]
    assert "The Emergence figure covers" not in out


# --- A7: the older-periods sentence names only reports the answer shows ---------------------------------------------------

def _grace_sub():
    s = bp.Sub(intent="benchmark", text="q")
    s.window_from, s.window_left_out = 2025, 7
    s.window_grace = ["Example Keys 2024", "Example Bench 2025"]
    return s


def test_a7_a_grace_report_with_no_shown_row_is_not_named():
    shown = [row("eb", "Example Bench", year="2025", period="CY-24", metric="Magic number")]     # no Example Keys row
    clause = bp.older_data_clause([_grace_sub()], shown)
    assert "Example Bench 2025" in clause and "Example Keys" not in clause


def test_a7_the_sentence_is_dropped_when_no_grace_report_has_a_row():
    clause = bp.older_data_clause([_grace_sub()], [row("x", "Someone Else", year="2026", period="Q1 2026")])
    assert clause == "Older data (before 2025) left out: 7 figures."


def test_a7_without_shown_rows_the_clause_is_unchanged():
    assert "Example Keys 2024 and Example Bench 2025" in bp.older_data_clause([_grace_sub()])


# --- A8: one entry per report in the source line; a cause given and denied -----------------------------------------------

def test_a8_a_digest_and_the_figures_of_one_report_are_one_source_entry_with_both_numbers():
    from linklib import answer_shape as ash
    items = [(1, "KeyBanc Private SaaS Survey 2025"), (2, "Emergence Beyond Benchmarks 2024"), (4, "KeyBanc Private SaaS Survey 2025")]
    out = ash.sources_block([], lambda r: None, extra=items)
    assert out == (":::srcline\n[1] [4] KeyBanc Private SaaS Survey 2025 · [2] Emergence Beyond Benchmarks 2024\n:::")


def test_a8_a_sentence_that_gives_a_cause_and_denies_one_is_removed():
    from linklib import answer_strip as st
    text = ("Median opex fell.[1]\n\nKeyBanc attributes the overall median decline, from 118% in 2022 to 88% in 2024, to multi-year "
            "compression across the survey period; no specific cause is stated in the report.[1]\n\nAnother plain sentence.")
    out, rec = st.strip_causal_denial(text)
    assert "attributes" not in out and "Another plain sentence." in out
    assert rec[0]["pattern"] == "causal claim that denies itself" and rec[0]["action"] == "removed"


def test_a8_a_sentence_with_only_a_cause_or_only_a_denial_is_kept():
    from linklib import answer_strip as st
    for t in ("Emergence attributes the decline to AI-driven efficiency.[1]", "No specific cause is stated in the report."):
        assert st.strip_causal_denial(t) == (t, [])


# --- A9: when no recent report prints the band, older editions that do --------------------------------------------------

@pytest.fixture
def lib_mn(tmp_path):
    db = Library(str(tmp_path / "mn.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv("canonical_metric\tcard_url\tcontains\nMagic Number\thttps://cards.example.test/mn\tContains: magic number, saas magic number\n")
    assert not err
    db.seed_metric_registry(rows)
    # 2026 edition: wider band and all sizes only (no $20-50M). 2023 edition (data 2022): prints $20-50M, three statistics.
    load_report(db, "eb-2026", [
        frow(source="Example Bench", report="Example Bench 2026", year="2026", data_period="CY-25", band="", segment="total population",
             basis="none", metric="SaaS magic number", value="1.37", unit="x", denominator="x"),
        frow(source="Example Cap", report="Example Cap 2026", year="2026", data_period="Q4 2025", band="$20M-$100M", basis="revenue",
             metric="SaaS magic number", value="0.7", unit="x", denominator="x")])
    load_report(db, "eb-2023", [
        frow(source="Example Bench", report="Example Bench 2023", year="2023", data_period="2022", band="$20M-$50M", basis="ARR",
             metric="SaaS Magic Number", statistic=st, value=v, unit="x", denominator="x")
        for st, v in (("p75", "1.1"), ("median", "0.8"), ("p25", "0.73"))])
    return db


def test_a9_older_rows_print_the_asked_band_when_no_recent_report_does(lib_mn):
    res = fg.find_figures(lib_mn, "Magic Number", band="$20M-$50M", period_window=True, default_window=True)
    old = [r for r in res["rows"] if r.get("older_fallback")]
    assert {r["value"] for r in old} == {"1.1", "0.8", "0.73"} and all(r["older_data_year"] == 2022 for r in old)
    assert any("Older data shown" in n for n in res["notes"])


def test_a9_the_older_rows_are_labelled_in_the_table_and_never_charted():
    from linklib import table_render as tr
    r = row("eb23", "Example Bench", year="2023", period="2022", band="$20-50M", metric="Magic number", value="0.8", unit="x", denom="x")
    r["older_fallback"], r["older_data_year"] = True, 2022
    assert "(older data, 2022)" in tr._report_text(r, 5)
    assert cr.build_chart([r], "$20M-$50M", ("spend",)) is None


def test_a9_the_turn_sends_the_rows_with_a_note_and_draws_no_chart_from_them(lib_mn):
    ps = _plan(lib_mn, "What's a good magic number for a $20M-$50M company?")
    fb = [r for r in ps.table_rows if r.get("older_fallback")]
    assert len(fb) == 3
    notes = " ".join(n for s in ps.subs for n in s.notes)
    assert "OLDER DATA" in notes and "data year 2022" in notes
    assert not any(c for c in [ps.chart] if c and any("Example Bench 2023" in str(x) for x in c.get("rows", [])))


def test_a9_a_report_that_prints_the_band_in_the_window_means_no_fallback(lib_mn):
    load_report(lib_mn, "eb-2026b", [frow(source="Example Cap", report="Example Cap 2026b", year="2026", data_period="Q4 2025",
                                          band="$20M-$50M", basis="ARR", metric="SaaS magic number", value="0.9", unit="x", denominator="x")])
    res = fg.find_figures(lib_mn, "Magic Number", band="$20M-$50M", period_window=True, default_window=True)
    assert not any(r.get("older_fallback") for r in res["rows"])


def test_a9_a_figure_only_an_older_row_carries_is_flagged_in_the_lead():
    from linklib import answer_lint as al
    r = row("eb23", "Example Bench", period="2022", band="$20-50M", metric="Magic number", value="0.73", unit="x", denom="x")
    r["older_fallback"] = True
    assert al.older_fallback_lead_problems("The median sits at 0.73x for $20-50M [1].", [r])[0]["phrase"] == "older data in the bottom line"
    assert al.older_fallback_lead_problems("Benchmarkit's 2023 edition (data year 2022) prints 0.73x.\n\nx", [r]) != []  # first paragraph is the lead
