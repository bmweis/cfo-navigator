"""2026-12-05 follow-ups to #827 and #828: every same-report AI split (up to three reports), one citation format for
shift lines and Sources entries, unasked segment rows kept out of the general table, one more speculative-inference
phrase in the lint. Publishers and figures are invented; the shapes are the ones from the 2026-12-05 live rerun."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import answer_lint as al, answer_rules as ar  # noqa: E402
from linklib import ai_spread as sp, figures as fg, table_render as tr  # noqa: E402
from linklib import benchmark_prestep as bp  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_ai_spread_window_plans import M, find, load_slices, nrr, seed_emergence, spread_block  # noqa: E402


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "lib.db"))
    fx.seed_registry(db)
    return db


def name_report(lib, slug, display):
    lib.conn.execute("UPDATE benchmark_reports SET report_override=? WHERE report_slug=?", (display, slug))
    lib.conn.commit()


def seed_chartmogul(lib):
    mrr = "percent of prior MRR (monthly revenue retention)"
    fx.load_report(lib, "chartmogul-retention-ai-churn-2025", [
        nrr("ChartMogul", "ChartMogul Retention and AI churn 2025", "2025", "Q3 2024", "", "AI-native", "98", denominator=mrr),
        nrr("ChartMogul", "ChartMogul Retention and AI churn 2025", "2025", "Q3 2024", "", "B2B SaaS", "101", denominator=mrr)])
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nai_role\tB2B SaaS\tnone\tsafe\n")


# --- 1. every same-report split, up to three reports ---------------------------------------------------------

def test_two_reports_that_both_print_a_split_both_show_emergence_first_with_their_own_basis(lib):
    seed_emergence(lib)
    seed_chartmogul(lib)
    rows = find(lib)["rows"]
    md, info = tr.render_tables("{{table:ai_spread}}", rows, lambda r: 1)
    block = spread_block(md)
    assert "132%" in block and "108%" in block            # Emergence 2025: AI-native, AI-enabled
    assert "98%" in block and "101%" in block             # ChartMogul 2025: AI-native, non-AI
    assert block.index("132%") < block.index("98%")       # Emergence (period CY-24, ends Dec 2024) before ChartMogul (Q3 2024)
    assert "percent of starting ARR" in block and "percent of prior MRR" in block   # each row its own basis, never merged
    assert info["rendered"]["ai_spread"]["reports"] == 2
    assert "directional, two reports" not in block


def test_a_report_stays_together_and_at_most_three_reports_show(lib):
    for i, per in enumerate(("CY-24", "Q3 2024", "Q2 2024", "Q1 2024")):
        fx.load_report(lib, f"r{i}-2025", [nrr(f"Pub{i}", f"Pub{i} Report 2025", "2025", per, "", "AI-native", str(130 - i)),
                                           nrr(f"Pub{i}", f"Pub{i} Report 2025", "2025", per, "", "Non-AI companies", str(100 - i))])
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nai_role\tAI-native\tcore\tsafe\nai_role\tNon-AI companies\tnone\tsafe\n")
    rows = find(lib)["rows"]
    cells = sp.cells(rows)
    assert [c["slug"] for c in cells] == ["r0-2025", "r1-2025", "r2-2025"]        # the fourth report is cut, newest first
    md, _ = tr.render_tables("{{table:ai_spread}}", rows, lambda r: 1)
    assert md.count("**Pub") == 3 and "Pub3" not in spread_block(md)
    # each report's rows sit under its own heading: Pub0's two rows come before Pub1's heading
    assert md.index("**Pub0") < md.index("130%") < md.index("100%") < md.index("**Pub1") < md.index("129%") < md.index("99%")


def test_the_single_table_layout_puts_the_report_first(lib):
    seed_emergence(lib)
    seed_chartmogul(lib)
    md, _ = tr.build_ai_spread(find(lib)["rows"], lambda r: 1, layout="single")
    assert md.split("\n")[2].startswith("| Report and period | Group |")


# --- 2. one citation format ------------------------------------------------------------------------------------

def test_a_shift_line_cites_an_older_named_edition_by_display_name_alone(lib):
    fx.load_report(lib, "kb-2024", [fx.frow(source="KeyBanc", report="KBCM 2024", year="2024", data_period="Q4 2023", value="100", band="$20M-$50M")])
    fx.load_report(lib, "kb-2025", [fx.frow(source="KeyBanc", report="KBCM 2025", year="2025", data_period="Q4 2024", value="110", band="$20M-$50M")])
    name_report(lib, "kb-2024", "KeyBanc Private SaaS Survey 2024")
    name_report(lib, "kb-2025", "KeyBanc Private SaaS Survey 2025")
    rows = fg.find_figures(lib, M, all_editions=True, population_text="NRR trend")["rows"]
    shifts = fg.compute_shifts(rows)["shifts"]
    assert shifts and shifts[0]["from"]["report_named"] and shifts[0]["to"]["report_named"]
    citations: list = []
    cite = bp.table_cite(citations, [], extra=bp.unsent_report_source(lib))       # neither edition was sent: Sources entries come from the shift
    text = tr.shift_line(shifts[0], cite)
    titles = [c["title"] for c in citations]
    assert titles == ["KeyBanc Private SaaS Survey 2024", "KeyBanc Private SaaS Survey 2025"] or set(titles) == {
        "KeyBanc Private SaaS Survey 2024", "KeyBanc Private SaaS Survey 2025"}, titles
    for c in citations:
        assert "KeyBanc," not in c["title"] and "(2024)" not in c["title"] and "(2025)" not in c["title"]
        assert c["label"]["org"] == "" and c["label"]["year"] == ""
    assert "[1]" in text and "[2]" in text


def test_a_report_with_no_display_name_keeps_the_old_format(lib):
    fx.load_report(lib, "plain-2024", [fx.frow(source="Plain Co", report="Plain Survey", year="2024", data_period="Q4 2023")])
    rows = fg.find_figures(lib, M, all_editions=True)["rows"]
    assert fg.report_cite_name(rows[0]) == "Plain Co, Plain Survey (2024)"


# --- 3. unasked segment rows stay out when the report prints an all-company row -------------------------------

def seed_solution(lib):
    p = dict(source="Benchmarkit", report="Benchmarkit SaaS Performance Benchmarks 2026", year="2026", data_period="CY-25", band="All")
    fx.load_report(lib, "bm-2026", [
        fx.frow(segment="All", value="20", **p), fx.frow(segment="Horizontal", value="19", **p),
        fx.frow(segment="Vertical", value="24", **p), fx.frow(segment="Other", value="20", **p)])


def test_solution_type_rows_leave_when_the_report_prints_an_all_company_row(lib):
    seed_solution(lib)
    res = fg.find_figures(lib, M, band="$10M-$20M", default_window=True, period_window=True,
                          population_text="What's typical NRR for a $10M-$20M company?")
    assert {r["segment"] for r in res["rows"]} == {"All"}
    assert res["population_left_out"]["counts"] == {"solution-type": 3}
    assert "Solution-type figures left out: 3. Ask for them by name." == fg.population_clause(res["population_left_out"]["counts"])


def test_asking_for_vertical_saas_keeps_the_segment_rows(lib):
    seed_solution(lib)
    res = fg.find_figures(lib, M, band="$10M-$20M", default_window=True, period_window=True,
                          population_text="What's typical NRR for vertical SaaS at $10M-$20M?")
    assert {"Vertical", "Horizontal", "Other"} <= {r["segment"] for r in res["rows"]}


def test_a_report_with_only_segment_rows_for_the_band_keeps_them(lib):
    p = dict(source="Seg Co", report="Seg Co 2026", year="2026", data_period="CY-25", band="$10M-$20M")
    fx.load_report(lib, "seg-2026", [fx.frow(segment="Horizontal", value="19", **p), fx.frow(segment="Vertical", value="24", **p)])
    res = fg.find_figures(lib, M, band="$10M-$20M", default_window=True, period_window=True,
                          population_text="What's typical NRR for a $10M-$20M company?")
    assert {r["segment"] for r in res["rows"]} == {"Horizontal", "Vertical"}
    assert res["population_left_out"]["counts"] == {}


# --- 4. speculative inference lint ----------------------------------------------------------------------------

def test_a_guess_about_who_a_reports_companies_are_is_flagged():
    s = "The Emergence/Benchmarkit figures above almost certainly reflect enterprise AI-native companies."
    flags = al.lint_answer(s)
    assert any("speculative inference" in f["phrase"] for f in flags), flags
    for phrase in ("These probably reflect larger firms.", "That likely reflects a mix of stages.", "Presumably these are enterprise buyers."):
        assert al.speculative_population_problems(phrase), phrase
    assert al.speculative_population_problems("Emergence prints 132% for AI-native companies [1].") == []
    assert al.speculative_population_problems("| Group | almost certainly |") == []          # table rows are not prose


def test_the_rules_carry_the_population_bullet():
    assert "Never infer who a report's companies are" in ar.HARD_RULES + ar.ANSWER_RULES
