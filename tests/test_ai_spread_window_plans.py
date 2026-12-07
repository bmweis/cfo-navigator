"""2026-12-05: reference digests stay out, the newest edition stays in the window, an asked AI group shows its spread,
actuals come before plans, and four answer-rule fixes. Shapes are the real ones from the 2026-12-04 retest (Emergence
2025 prints CY-24 NRR for AI-native and adopted-AI; a 2026 High Alpha edition sets the anchor); publishers and figures
are invented where a real figure is not needed."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import agent, answer_lint as al, answer_rules as ar  # noqa: E402
from linklib import figures as fg, standard_slices as ss, table_render as tr  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402

M = "Net revenue retention"
Q = "What's typical NRR for AI-native vs other SaaS?"


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "lib.db"))
    fx.seed_registry(db)
    return db


def nrr(src, rep, yr, per, band, seg, val, **kw):
    return fx.frow(metric=kw.pop("metric", M), source=src, report=rep, year=yr, data_period=per, band=band, segment=seg,
                   value=val, unit="%", denominator=kw.pop("denominator", "percent of starting ARR"), basis="ARR", **kw)


def load_slices(lib, text):
    rows, err = ss.parse_slice_tsv(text)
    assert not err, err
    plan = ss.plan_slice_map(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_slice_map(plan["writes"])


def seed_emergence(lib):
    fx.load_report(lib, "emergence-beyond-benchmarks-2025", [
        nrr("Emergence Capital", "Emergence Beyond Benchmarks 2025", "2025", "CY-24", "", "AI-native", "132"),
        nrr("Emergence Capital", "Emergence Beyond Benchmarks 2025", "2025", "CY-24", "", "Adopted or adopting AI", "108"),
        nrr("Emergence Capital", "Emergence Beyond Benchmarks 2025", "2025", "CY-24", "$20M-$50M", "All", "102")])
    fx.load_report(lib, "ha-2026", [nrr("High Alpha", "High Alpha 2026", "2026", "Q2 2026", "$20M-$50M", "All", "101")])
    fx.load_report(lib, "bm-2026", [nrr("Bench", "Bench 2026", "2026", "Q1 2026", "$20M-$50M", "All", "99")])
    fx.load_report(lib, "cm-2025", [nrr("Chart", "Chart AI churn 2025", "2025", "2025", "$1M-$5M", "AI-native", "53.7")])
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nai_role\tAI-native\tcore\tsafe\n"
                     "ai_role\tAdopted or adopting AI\tsupporting\tsafe\nai_role\tNon-AI companies\tnone\tsafe\n")


def spread_block(md: str) -> str:
    """Only the AI spread (its report headings, tables and note); the general table for the other rows follows it."""
    if "**AI spread**" not in md:
        return ""
    parts = md.split("**AI spread**")[1].split("\n\n**")
    keep = [parts[0]]
    for part in parts[1:]:
        head = next((ln for ln in part.split("\n") if ln.startswith("|")), "")
        if "Group |" not in head:
            break
        keep.append(part)
    return "\n\n**".join(keep)


def find(lib, **kw):
    return fg.find_figures(lib, M, default_window=True, period_window=True, population_text=kw.pop("q", Q), **kw)


# --- 2. current editions stay in the window -----------------------------------------------------------------

def test_newest_edition_cy24_row_survives_a_2026_anchor(lib):
    seed_emergence(lib)
    res = find(lib)
    got = {(r["report_slug"], r["segment"]) for r in res["rows"]}
    assert ("emergence-beyond-benchmarks-2025", "AI-native") in got
    assert ("emergence-beyond-benchmarks-2025", "All") in got


def test_an_older_edition_cy24_row_is_still_left_out(lib):
    seed_emergence(lib)
    fx.load_report(lib, "emergence-beyond-benchmarks-2024", [
        nrr("Emergence Capital", "Emergence Beyond Benchmarks 2024", "2024", "CY-23", "", "AI-native", "120")])
    # 2024 edition is older than the 2025 edition of the same series: it is not the newest edition, so no grace
    rows = fg.find_figures(lib, M, all_editions=True, recent_window=True, limit=200)["rows"]
    kept, info = fg.apply_period_window(rows)
    assert not [r for r in kept if r["report_slug"] == "emergence-beyond-benchmarks-2024"]
    assert any(r["report_slug"] == "emergence-beyond-benchmarks-2025" for r in kept)


def test_a_newest_edition_thirty_months_old_is_left_out(lib):
    fx.load_report(lib, "old-2024", [nrr("Old Co", "Old Co 2024", "2024", "CY-23", "$20M-$50M", "All", "90")])
    fx.load_report(lib, "ha-2026", [nrr("High Alpha", "High Alpha 2026", "2026", "Q2 2026", "$20M-$50M", "All", "101")])
    fx.load_report(lib, "bm-2026", [nrr("Bench", "Bench 2026", "2026", "Q1 2026", "$20M-$50M", "All", "99")])
    fx.load_report(lib, "k-2026", [nrr("Key", "Key 2026", "2026", "Q1 2026", "$20M-$50M", "All", "97")])
    res = find(lib)
    assert "old-2024" not in {r["report_slug"] for r in res["rows"]}      # Dec 2023 to Jun 2026 is 30 months
    assert fg.NEWEST_EDITION_GRACE_MONTHS == 24


# --- 3. asked groups show their spread ----------------------------------------------------------------------

def test_ai_role_has_a_none_value_and_phrases_for_it():
    assert "none" in fg.SV_ALLOWED["ai_role"]
    for q in ("typical NRR for non-AI SaaS", "traditional SaaS retention", "legacy software companies churn"):
        assert ("ai_role", "none") in fg.asked_populations(q), q
    assert ("ai_role", "*") in fg.asked_populations("NRR for AI-native companies")


def test_replay_the_emergence_pair_arrives_as_an_ai_spread(lib):
    seed_emergence(lib)
    res = find(lib)
    rows = res["rows"]
    segs = {r["segment"] for r in rows}
    assert {"AI-native", "Adopted or adopting AI"} <= segs
    assert res["population_left_out"]["counts"] == {}
    md, info = tr.render_tables("{{table:ai_spread}}", rows, lambda r: 1)
    assert "**AI spread**" in md and "132" in md and "108" in md
    assert md.index("AI-native") < md.index("AI-enabled")
    assert "Group | Typical | Period | Basis" in md or "Group | Period | Basis" in md      # one small table per report (2026-12-05)
    assert "directional, two reports" not in md          # a same-report split is not cross-report


def test_non_ai_question_keeps_none_rows(lib):
    seed_emergence(lib)
    fx.load_report(lib, "emergence-beyond-benchmarks-2026", [
        nrr("Emergence Capital", "Emergence Beyond Benchmarks 2026", "2026", "Q4 2025", "", "AI companies", "130", metric="Gross margin"),
        nrr("Emergence Capital", "Emergence Beyond Benchmarks 2026", "2026", "Q4 2025", "", "Non-AI companies", "70", metric="Gross margin")])
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nai_role\tAI companies\tcore\tsafe\n")
    res = fg.find_figures(lib, "Gross margin", default_window=True, period_window=True, population_text="gross margin for non-AI SaaS")
    assert "Non-AI companies" in {r["segment"] for r in res["rows"]}


def test_a_cross_report_pair_is_labelled_and_only_when_no_report_splits_the_metric(lib):
    fx.load_report(lib, "a-2026", [nrr("A Co", "A Co 2026", "2026", "Q1 2026", "$20M-$50M", "AI-native", "125")])
    fx.load_report(lib, "b-2026", [nrr("B Co", "B Co 2026", "2026", "Q1 2026", "$20M-$50M", "All", "101")])
    fx.load_report(lib, "c-2026", [nrr("C Co", "C Co 2026", "2026", "Q1 2026", "$50M-$100M", "All", "99")])
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nai_role\tAI-native\tcore\tsafe\n")
    rows = find(lib)["rows"]
    md, _ = tr.render_tables("{{table:ai_spread}}", rows, lambda r: 1)
    assert "directional, two reports" in spread_block(md)
    assert "101" in spread_block(md) and "99" not in spread_block(md)          # same band only: the $50M-$100M all-company row is not paired
    # once any report splits the metric itself, no cross-report pair is built
    fx.load_report(lib, "d-2026", [nrr("D Co", "D Co 2026", "2026", "Q1 2026", "$20M-$50M", "AI-native", "120"),
                                   nrr("D Co", "D Co 2026", "2026", "Q1 2026", "$20M-$50M", "Adopted or adopting AI", "100")])
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nai_role\tAdopted or adopting AI\tsupporting\tsafe\n")
    md2, _ = tr.render_tables("{{table:ai_spread}}", find(lib)["rows"], lambda r: 1)
    assert "directional, two reports" not in spread_block(md2) and "120" in md2 and "100" in md2


def test_the_spread_never_computes_a_gap(lib):
    seed_emergence(lib)
    md, _ = tr.render_tables("{{table:ai_spread}}", find(lib)["rows"], lambda r: 1)
    spread = spread_block(md)
    for bad in ("24%", "24 points", "points", "gap", "minus", "higher"):
        assert bad not in spread, bad


# --- 4. actuals before plans --------------------------------------------------------------------------------

def test_a_plan_never_takes_an_actuals_place_and_lands_on_the_plans_line(lib):
    g = "ARR growth rate"
    rep = ("Benchmarkit", "Benchmarkit 2026", "2026")
    fx.load_report(lib, "bi-2026", [
        fx.frow(metric=g, source=rep[0], report=rep[1], year=rep[2], data_period="CY-25", band="$20M-$50M", value="22", unit="%",
                denominator="percent year over year", statistic="median"),
        fx.frow(metric=g, source=rep[0], report=rep[1], year=rep[2], data_period="CY-26", band="$20M-$50M", value="31", unit="%",
                denominator="percent year over year, expected next 12 months", statistic="median", note="respondent expectation")])
    rows = fg.find_figures(lib, g, band="$20M-$50M", default_window=True, period_window=True)["rows"]
    assert fg.is_estimate([r for r in rows if r["data_period"] == "CY-26"][0])
    assert not fg.is_estimate([r for r in rows if r["data_period"] == "CY-25"][0])
    assert [r["data_period"] for r in rows][0] == "CY-25"                     # the actual sorts first
    md, info = tr.render_tables("{{table:spend}}", rows, lambda r: 1)
    table, _, plans = md.partition("Plans and expectations (not actuals):")
    assert "CY-25" in table and "CY-26" not in table
    assert "CY-26" in plans and "31" in plans


def test_a_forward_standard_denominator_is_a_plan():
    r = {"data_period": "CY-26", "metric": "Revenue growth", "std": {"denominator": "pct_prior_revenue_forward"}}
    assert fg.is_estimate(r)
    assert not fg.is_estimate({"data_period": "CY-25", "metric": "Revenue growth", "std": {}})


# --- 1. reference means out, digests included ---------------------------------------------------------------

def test_a_reference_reports_digest_is_not_retrieved_and_a_benchmark_digest_still_is(lib):
    fx.load_report(lib, "recaps-2026", [nrr("Recap Co", "Session recaps 2026", "2026", "2026", "", "All", "50")])
    fx.load_report(lib, "real-2026", [nrr("Real Co", "Real Co 2026", "2026", "2026", "", "All", "60")])
    fx.add_digest(lib, "recaps-2026", text="zebra retention quokka insights recap", title="Recap digest")
    fx.add_digest(lib, "real-2026", text="zebra retention quokka insights benchmark", title="Real digest")
    lib.set_report_kind("recaps-2026", "reference")
    hits, _, _ = agent.retrieve(lib, "zebra retention quokka insights", embedded=None)
    titles = {h["title"] for h in hits}
    assert "Real digest" in titles and "Recap digest" not in titles
    assert len(fg.reference_article_ids(lib)) == 1


# --- 5. answer rules and lint -------------------------------------------------------------------------------

def test_arithmetic_across_reports_is_flagged_unless_it_is_a_computed_line():
    bad = "The two groups diverge by 12 points (113% minus 101%) [1]."
    assert [f for f in al.lint_answer(bad) if f["phrase"] == "arithmetic across reports"]
    assert not [f for f in al.lint_answer("AI-native 132% and adopted-AI 108% [1].") if f["phrase"] == "arithmetic across reports"]
    ok = "S&M is down 12 points (computed above) [1]."
    assert not [f for f in al.lint_answer(ok, shifts=[{"size": 12, "kind": "points"}]) if f["phrase"] == "arithmetic across reports"]


def test_a_cause_from_an_article_is_flagged_unless_attributed():
    bad = "The gap is consistent with methodological variation [2]."
    assert [f for f in al.lint_answer(bad) if f["phrase"] == "cause from an article without attribution"]
    ok = "Example Review says the gap is consistent with pricing changes [2]."
    assert not [f for f in al.lint_answer(ok) if f["phrase"] == "cause from an article without attribution"]


def test_a_size_band_opener_is_flagged_only_when_no_size_was_asked():
    text = "For companies at $20M-$50M ARR, median NRR was 102% [1]."
    assert [f for f in al.lint_answer(text, question=Q) if "size band" in f["phrase"]]
    assert not [f for f in al.lint_answer(text, question="NRR at $20M-$50M ARR") if "size band" in f["phrase"]]


def test_the_rules_say_all_four_things_and_ranges_are_gone():
    text = ar.HARD_RULES + ar.ANSWER_RULES
    assert "No arithmetic across reports" in text and "never write \"consistent with\"" in text
    assert "never open on a size band" in text and "Actuals before plans" in text
    assert "Ranges across the sent points" not in open(tr.__file__).read()
    assert "AI spread table" in ar.table_placeholder_note(["ai_spread"])
