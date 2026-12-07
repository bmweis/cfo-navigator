"""Level columns, pulse line, "About these reports", and the 2026-12-07 riders (Brian's Phase 2 spec).
Invented fixtures only ("Ex Capital", "Sample Survey Co"); every figure is made up."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.dirname(__file__))
from linklib import answer_lint as al  # noqa: E402
from linklib import answer_strip as ast_  # noqa: E402
from linklib import figures as fg  # noqa: E402
from linklib import table_render as tr  # noqa: E402
from webapp.answer_render import render_answer_markdown  # noqa: E402


def row(key, slug="ex-a", source="Ex Capital", stat="median", value="40", band="$5M-$20M", period="Q2 2026", year="2026",
        segment="", **kw):
    r = {"figure_key": key, "report_slug": slug, "source": source, "report": "Growth Benchmarks", "report_year": year,
         "data_period": period, "band": band, "metric": "ARR growth", "canonical_metric": "ARR Growth",
         "denominator": "percent year over year", "unit": "%", "statistic": stat, "value": value, "match": "exact",
         "gaps": [], "segment": segment, "series": source, "cited_source": "", "note": "", "band_basis": "ARR",
         "sample_note": ""}
    r["value_num"] = float(value)
    r.update(kw)
    return r


def cite(r):
    return {"ex-a": 1, "ex-b": 2, "ex-c": 3}.get(r.get("report_slug"))


def table(md):
    lines = [l for l in md.split("\n") if l.startswith("|")]
    head = [c.strip() for c in lines[0].strip("|").split("|")]
    body = [[c.strip() for c in l.strip("|").split("|")] for l in lines[2:]]
    return head, body


def build(rows):
    return tr.build_metric_table(rows, cite)[0]


# --- 1. level mapping -----------------------------------------------------------------------------------------

def test_statistics_fill_their_level_column():
    md = build([row(1, stat="p25", value="15"), row(2, stat="median", value="40"), row(3, stat="p75", value="100"),
                row(4, stat="p90", value="150")])
    head, body = table(md)
    assert head[:5] == ["Band", "Weak", "Typical", "Good", "Better"] and "Statistic" not in head
    assert body == [["$5-20M", "15%", "40%", "100%", "150%", "Ex Capital 2026, Q2 2026 [1]"]]


def test_a_mean_sits_in_typical_and_a_p10_alone_in_weak_each_labelled():
    md = build([row(1, stat="mean", value="101"), row(2, stat="p10", value="40")])
    head, body = table(md)
    assert head[1:3] == ["Weak", "Typical"] and body[0][1:3] == ["40% (p10)", "101% (mean)"]


def test_top_quartile_and_p75_are_the_same_good_level_with_no_label():
    _, body = table(build([row(1, stat="top_quartile", value="111")]))
    assert body[0][1] == "111%"


def test_an_empty_level_column_is_dropped_and_the_note_says_only_typical():
    md = build([row(1, stat="median", value="40")])
    head, _ = table(md)
    assert head == ["Band", "Typical", "Report and period"]
    assert "*Only typical figures in these reports.*" in md


def test_no_note_when_other_levels_are_missing():
    md = build([row(1, stat="p25", value="15"), row(2, stat="median", value="40"), row(3, stat="p75", value="100")])
    assert "figures in these reports" not in md
    md = build([row(1, stat="p25", value="15"), row(2, stat="p75", value="100"), row(3, stat="p90", value="150")])
    assert "figures in these reports" not in md


def test_no_note_names_best_in_class():
    md = build([row(1, stat="median", value="40")])
    assert "best in class" not in md.lower()
    md = build([row(1, stat="p25", value="15"), row(2, stat="median", value="40")])
    assert "best in class" not in md.lower() and "figures in these reports" not in md


def test_cells_with_no_figure_show_a_dash_and_two_reports_are_two_rows():
    md = build([row(1, stat="median", value="26", slug="ex-b", source="Sample Survey Co"),
                row(2, stat="p25", value="15"), row(3, stat="median", value="40")])
    head, body = table(md)
    other = next(b for b in body if b[-1].startswith("Sample Survey"))
    assert len(body) == 2 and other[1:3] == ["\u2014", "26%"]


# --- 2. statistic not printed stays out of the level columns ------------------------------------------------------

def test_a_statistic_not_printed_row_is_listed_under_the_table_not_in_a_column():
    md = build([row(1, stat="median", value="40"), row(2, stat="other", value="132", slug="ex-b", source="Sample Survey Co")])
    head, body = table(md)
    assert len(body) == 1 and "132" not in " ".join(body[0])
    assert "Statistic not printed (not placed in a level column): $5-20M, 132% in Sample Survey Co 2026, Q2 2026 [2]." in md


# --- 3. Best in class ---------------------------------------------------------------------------------------------

def test_a_performance_tier_row_fills_best_in_class_in_its_own_reports_row_only():
    rows = [row(1, stat="median", value="40", slug="ex-a"), row(2, stat="median", value="26", slug="ex-b", source="Sample Survey Co"),
            row(3, stat="median", value="180", slug="ex-a", segment="Pacesetters")]
    head, body = table(build(rows))
    assert head[1:3] == ["Typical", "Best in class"]
    mine = next(b for b in body if b[-1].startswith("Ex Capital"))
    other = next(b for b in body if b[-1].startswith("Sample Survey"))
    assert mine[2] == "180% (Pacesetters)" and other[2] == "—"


def test_a_performance_tier_row_with_no_all_company_row_gets_its_own_row():
    _, body = table(build([row(1, stat="median", value="26", slug="ex-b", source="Sample Survey Co"),
                           row(2, stat="median", value="180", slug="ex-a", segment="Pacesetters")]))
    own = next(b for b in body if b[-1].startswith("Ex Capital"))
    assert "180% (Pacesetters)" in own and not any("180" in c for c in next(b for b in body if b[-1].startswith("Sample")))


def test_others_is_not_best_in_class():
    md = build([row(1, stat="median", value="40"), row(2, stat="median", value="102", segment="Others")])
    assert "Best in class" not in md


# --- 4. the other builders carry level columns too ------------------------------------------------------------------

def test_spend_margins_headcount_and_ai_spread_have_no_statistic_column():
    sm = dict(row(1), metric="S&M % of Revenue", denominator="percent of revenue", canonical_metric="", basis_group="revenue",
              unit="percent")
    assert "Statistic" not in tr.build_spend([sm], cite)[0]
    gm = dict(row(2), metric="Gross Margin", denominator="total revenue", canonical_metric="", unit="percent")
    assert "Statistic" not in tr.build_margins([gm], cite)[0]


# --- 5. pulse line ------------------------------------------------------------------------------------------------------

def test_pulse_quotes_the_newest_report_with_its_own_level_figures_cited():
    rows = [row(1, stat="p25", value="15"), row(2, stat="median", value="40"), row(3, stat="p75", value="100"),
            row(4, stat="median", value="26", slug="ex-b", source="Sample Survey Co", period="CY-25", year="2026")]
    line, why = tr.pulse_line(rows, "$5M-$20M", cite)
    assert line == "At $5-20M (Ex Capital, Growth Benchmarks (2026), Q2 2026): weak 15%, typical 40%, good 100% [1]." and not why


def test_pulse_newest_means_latest_period_end_then_latest_edition():
    rows = [row(1, value="40", period="Q2 2026", slug="ex-a"), row(2, value="26", period="Q1 2026", slug="ex-b", source="Sample Survey Co"),
            row(3, value="30", period="Q2 2026", slug="ex-c", source="Third Co", year="2027")]
    line, _ = tr.pulse_line(rows, "$5M-$20M", cite)
    assert "Third Co" in line and "30%" in line


def test_pulse_is_never_a_range_across_reports():
    rows = [row(1, value="40"), row(2, value="26", slug="ex-b", source="Sample Survey Co", period="Q1 2026")]
    line, _ = tr.pulse_line(rows, "$5M-$20M", cite)
    assert " to " not in line and "26%" not in line


@pytest.mark.parametrize("band,rows,why", [
    ("", [row(1)], "no band asked"),
    ("$5M-$20M", [row(1, match="adjacent_band")], "no figure for the asked band"),
    ("$5M-$20M", [row(1, stat="other", value="132")], "no figure for the asked band"),
    ("$5M-$20M", [row(1, period="2026E", note="respondent expectation")], "no figure for the asked band"),
])
def test_no_pulse_line_without_a_band_or_an_actual_figure_for_it(band, rows, why):
    line, reason = tr.pulse_line(rows, band, cite)
    assert line == "" and reason == why


def test_a_not_printed_row_never_feeds_the_pulse_line():
    rows = [row(1, stat="other", value="132", period="Q4 2026", slug="ex-b", source="Sample Survey Co"), row(2, value="40")]
    line, _ = tr.pulse_line(rows, "$5M-$20M", cite)
    assert "132" not in line and "40%" in line


def test_render_tables_puts_the_pulse_line_first_and_hands_back_the_about_block():
    rows = [row(1, stat="median", value="40", sample_note="Startup survey; 63% US."),
            row(2, stat="median", value="26", slug="ex-b", source="Sample Survey Co", period="Q1 2026")]
    out, info = tr.render_tables("{{table:spend}}", rows, cite, band="$5M-$20M")
    assert out.startswith("At $5-20M (Ex Capital, Growth Benchmarks (2026), Q2 2026): typical 40% [1].")
    assert info["pulse"] and info["about"].startswith("::: About these reports (2)\n")
    assert "- **Ex Capital, Growth Benchmarks (2026) [1]:** Startup survey; 63% US." in info["about"]
    assert "- **Sample Survey Co, Growth Benchmarks (2026) [2]:** Sample not stated." in info["about"]


def test_the_about_block_lists_each_cited_report_once():
    rows = [row(1, value="40"), row(2, stat="p25", value="15"), row(3, stat="median", value="26", slug="ex-b", source="Sample Survey Co")]
    block = tr.about_block(rows, {"ex-a": 1, "ex-b": 2})
    assert block.count("\n- ") == 2 and block.endswith("\n:::")


# --- 6. renderer: "-" cells and the details block ---------------------------------------------------------------------

def test_a_dash_cell_carries_the_nil_class_and_other_cells_do_not():
    html = render_answer_markdown("| Band | Weak | Typical |\n|---|---|---|\n| $5-20M | — | 40% |")
    assert '<td data-label="Weak" class="ask-nil">' in html and '<td data-label="Typical">' in html


def test_the_about_block_renders_as_a_collapsed_details_never_raw_html():
    html = render_answer_markdown("Lead.\n\n::: About these reports (1)\n- **A [1]:** Sample <b>x</b>.\n:::\n\nAfter.")
    assert html.startswith("<p>Lead.</p><details class=\"ask-src-disc ask-about\"><summary>About these reports (1)</summary>")
    assert "open" not in html.split("<summary>")[0] and "&lt;b&gt;" in html and "<b>" not in html and html.endswith("<p>After.</p>")


def test_an_unclosed_block_is_ordinary_text():
    html = render_answer_markdown("::: About these reports (1)\n- a")
    assert "<details" not in html and "About these reports" in html


# --- 7. sample_note attached on read -----------------------------------------------------------------------------------

def test_apply_report_overrides_attaches_the_sample_note(tmp_path):
    from figures_fixtures import frow, load_report
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    load_report(lib, "ex-a", [frow(report="Ex 2099", source="Ex")])
    lib.set_report_sample_note("ex-a", "342 companies.")
    rows = [{"report_slug": "ex-a"}, {"report_slug": "ex-zzz"}]
    fg.apply_report_overrides(lib, rows)
    assert rows[0]["sample_note"] == "342 companies." and "sample_note" not in rows[1]


# --- 8. riders ----------------------------------------------------------------------------------------------------------

def test_lead_without_a_figure_is_flagged_and_a_figure_lead_is_not():
    bad = "Figures for the $5M–$20M band cover Q2 2026 as the newest actual period."
    ok = "Typical ARR growth at $5-20M runs 26% to 40%."
    assert al.lead_without_figure_problems(bad)[0]["phrase"] == "first sentence has no figure"
    assert al.lead_without_figure_problems(ok) == []
    assert al.lead_without_figure_problems("{{table:spend}}\n\n| a |") == []


def test_the_lead_flag_runs_only_on_a_turn_with_figure_rows():
    assert not any(f["phrase"] == "first sentence has no figure" for f in al.lint_answer("No numbers here at all."))
    assert any(f["phrase"] == "first sentence has no figure" for f in al.lint_answer("No numbers here at all.", rows=[row(1)]))


def test_a_spaced_em_dash_in_an_answer_is_normalized_and_recorded():
    text, rec = ast_.normalize_spaced_em_dashes("Spread is wide [2] — a wide spread.\n| a | — |")
    assert "[2]—a wide spread" in text and "| a | — |" in text          # the table cell value is untouched
    assert rec == [{"sentence": "Spread is wide [2] — a wide spread.", "pattern": "spaced em dash", "action": "normalized"}]
    assert ast_.normalize_spaced_em_dashes("Unspaced—fine.") == ("Unspaced—fine.", [])


def test_the_answer_rules_tell_the_model_about_the_pulse_line():
    from linklib import answer_rules as ar
    note = ar.table_placeholder_note(["spend"])
    assert "one cited line above your answer" in note and "never repeat its figures" in note
    assert "level columns" not in ar.table_placeholder_note(["mix"])


# --- 9. what a plain question keeps, and the row cap ----------------------------------------------------------------

def test_a_plain_question_keeps_level_figures_and_drops_min_max_target_other():
    rows = [row(1, stat="median", value="40"), row(2, stat="p25", value="15"), row(3, stat="p75", value="100"),
            row(4, stat="min", value="2"), row(5, stat="max", value="300")]
    keep, gone = tr.table_statistic_intent(rows, {})
    assert [r["figure_key"] for r in keep] == [1, 2, 3] and gone == 2
    assert tr.table_statistic_intent(rows, {"extreme": True}) == (rows, 0)


def test_the_row_cap_counts_table_rows_not_figures():
    rows = []
    for i in range(20):                        # 20 reports, each printing 3 levels: 60 figures, 20 table rows
        for k, (st, v) in enumerate((("p25", "10"), ("median", "20"), ("p75", "30"))):
            rows.append(row(i * 10 + k, slug=f"r{i}", source=f"S{i}", stat=st, value=v))
    cites = lambda r: None
    md, meta = tr.build_metric_table(rows, cites)
    _, body = table(md)
    assert len(body) == tr.SPEND_ROW_CAP and meta["capped"] == 60 - 3 * tr.SPEND_ROW_CAP
    assert all(b[1:4] != ["—"] * 3 and "—" not in b[1:4] for b in body)       # no row lost a level to the cap
