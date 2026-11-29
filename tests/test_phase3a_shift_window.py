"""Phase 3a: the shift lines follow the part's recency window and compare about a year back.
Period and band strings are the real ones from the 2026-11-28 production turns; every figure is invented
("Emergence Capital 2023", "Benchmarkit CY-24" etc. are only the shapes, no third-party values)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import benchmark_prestep as bp  # noqa: E402
from linklib import figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402

M = "ARR growth rate"
REG = ("canonical_metric\tcard_url\tcontains\n"
       "ARR growth rate\thttps://c.example.test/g\tContains: arr growth, revenue growth\n")


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    db.seed_metric_registry(rows)
    yield db
    db.close()


def g(src, rep, yr, per, value, band="<$1M", seg="All", stat="median"):
    return fx.frow(metric=M, source=src, report=rep, year=str(yr), data_period=per, value=str(value), unit="%", band=band,
                   segment=seg, statistic=stat, denominator="percent year over year", basis="ARR")


def shifts(lib, window, band="<$1M"):
    res = fg.find_figures(lib, M, band=band, all_editions=True, recent_window=True, limit=500)
    rows = res["rows"]
    if window:
        for r in rows:
            r["shift_window"] = window
    return fg.compute_shifts(rows, lib.shift_rules())


# ---- period math ----
def test_period_end_month_reads_quarter_half_month_and_bare_year():
    assert fg.period_end_month("Q1 2026") == 2026 * 12 + 3
    assert fg.period_end_month("Q2 2025 to Q1 2026") == 2026 * 12 + 3
    assert fg.period_end_month("2H25") == 2025 * 12 + 12
    assert fg.period_end_month("2010-1H21") == 2021 * 12 + 6
    assert fg.period_end_month("Mar 2024") == 2024 * 12 + 3
    assert fg.period_end_month("CY-24") == 2024 * 12 + 12
    assert fg.period_end_month("historical") is None


def test_year_back_older_prefers_about_a_year_then_nearest_within_three():
    mk = lambda p: {"data_period": p}
    n = mk("Q1 2026")
    assert fg.year_back_older(n, [mk("Q1 2023"), mk("Q1 2025"), mk("Q1 2024")])["data_period"] == "Q1 2025"
    assert fg.year_back_older(n, [mk("Q1 2024"), mk("Q1 2023")])["data_period"] == "Q1 2024"      # 24 months, nearest earlier
    assert fg.year_back_older(n, [mk("Q1 2022")]) is None                                           # 48 months
    assert fg.year_back_older(n, [mk("Q1 2026")]) is None                                           # not earlier
    # tie between 11 and 13 months back: the later one
    assert fg.year_back_older(mk("Q2 2026"), [mk("Q1 2025"), mk("Q3 2025")])["data_period"] == "Q3 2025"


# ---- the real production shapes ----
def test_cross_publisher_pair_outside_the_window_is_not_made(lib):
    # "<$1M up 69 points from 31% (Emergence 2023) to 100% (Benchmarkit CY-24)"
    fx.load_report(lib, "em", [g("Emergence Capital", "Emergence 2023", 2023, "2023", 31)])
    fx.load_report(lib, "bk", [g("Benchmarkit", "Benchmarkit 2025", 2025, "CY-24", 100)])
    fx.load_report(lib, "ju", [g("Jurassic", "Jurassic 2026", 2026, "Q1 2026", 90)])
    out = shifts(lib, (2025, 2026))
    assert not [s for s in out["shifts"] if s["directional"]]
    assert out["unpaired"]


def test_cross_publisher_pair_inside_the_window_still_labelled(lib):
    fx.load_report(lib, "a", [g("Alpha", "Alpha 2025", 2025, "Q1 2025", 40)])
    fx.load_report(lib, "b", [g("Beta", "Beta 2026", 2026, "Q1 2026", 55)])
    out = shifts(lib, (2025, 2026))
    assert len(out["shifts"]) == 1 and out["shifts"][0]["directional"] is True
    assert "different surveys, directional only" in out["shifts"][0]["line"]


def test_quarterly_series_pairs_about_a_year_back_not_the_oldest(lib):
    # Jurassic prints Q1 2023 .. Q1 2026 in one report: the line is Q1 2025 to Q1 2026
    fx.load_report(lib, "ju", [g("Jurassic", "Jurassic 2026", 2026, p, v) for p, v in
                               [("Q1 2023", 90), ("Q1 2024", 70), ("Q1 2025", 60), ("Q1 2026", 50)]])
    out = shifts(lib, (2025, 2026))
    assert len(out["shifts"]) == 1
    s = out["shifts"][0]
    assert s["from"]["period"] == "Q1 2025" and s["to"]["period"] == "Q1 2026"


def test_without_a_window_the_span_is_unchanged(lib):
    fx.load_report(lib, "ju", [g("Jurassic", "Jurassic 2026", 2026, p, v) for p, v in
                               [("Q1 2023", 90), ("Q1 2024", 70), ("Q1 2025", 60), ("Q1 2026", 50)]])
    s = shifts(lib, None)["shifts"][0]          # history intent: no window, today's earliest to latest
    assert s["from"]["period"] == "Q1 2023" and s["to"]["period"] == "Q1 2026"


def test_a_two_year_old_point_gives_a_two_year_line(lib):
    fx.load_report(lib, "ju", [g("Jurassic", "Jurassic 2026", 2026, p, v) for p, v in [("Q1 2024", 80), ("Q1 2026", 50)]])
    s = shifts(lib, (2025, 2026))["shifts"]
    assert len(s) == 1 and s[0]["from"]["period"] == "Q1 2024" and "2-year span" in s[0]["line"]


def test_a_four_year_old_point_gives_no_line_and_is_counted(lib):
    fx.load_report(lib, "ju", [g("Jurassic", "Jurassic 2026", 2026, p, v) for p, v in [("Q1 2022", 80), ("Q1 2026", 50)]])
    out = shifts(lib, (2025, 2026))
    assert out["shifts"] == []
    assert out["unpaired"].get("no point within 3 years") == 1


def test_estimates_are_never_endpoints_with_a_window(lib):
    fx.load_report(lib, "ju", [g("Jurassic", "Jurassic 2026", 2026, p, v) for p, v in [("2025", 60), ("2026E", 30)]])
    assert shifts(lib, (2025, 2026))["shifts"] == []


def test_edition_to_edition_series_pairs_the_year_back(lib):
    fx.load_report(lib, "k24", [g("Keyco", "Keyco 2024", 2024, "FY2023", 80)])
    fx.load_report(lib, "k25", [g("Keyco", "Keyco 2025", 2025, "FY2024", 70)])
    fx.load_report(lib, "k26", [g("Keyco", "Keyco 2026", 2026, "FY2025", 55)])
    s = shifts(lib, (2025, 2026))["shifts"]
    assert len(s) == 1 and s[0]["from"]["period"] == "FY2024" and s[0]["to"]["period"] == "FY2025"


# ---- rider: undated rows ----
def test_historical_rows_are_left_out_when_dated_rows_exist_and_kept_when_none(lib):
    fx.load_report(lib, "kb", [g("KeyBanc", "KeyBanc 2022", 2022, "historical", 88, seg="selected public SaaS companies at revenue run-rate")])
    fx.load_report(lib, "ju", [g("Jurassic", "Jurassic 2026", 2026, "Q1 2026", 50)])
    rows = fg.find_figures(lib, M, band="<$1M")["rows"]
    kept, info = fg.apply_period_window(rows)
    assert {r["data_period"] for r in kept} == {"Q1 2026"} and info["left_out"] == 1
    only = [r for r in rows if r["data_period"] == "historical"]
    assert fg.apply_period_window(only) == (only, None)          # no readable period: today's fail-open


# ---- the part's own window reaches the shift lookup ----
def test_gather_records_the_window_and_shift_notes_use_it(lib):
    fx.load_report(lib, "em", [g("Emergence Capital", "Emergence 2023", 2023, "2023", 31)])
    fx.load_report(lib, "bk", [g("Benchmarkit", "Benchmarkit 2025", 2025, "CY-24", 100)])
    fx.load_report(lib, "ju", [g("Jurassic", "Jurassic 2026", 2026, p, v) for p, v in
                               [("Q1 2023", 90), ("Q1 2025", 60), ("Q1 2026", 50)]])
    for i, src in enumerate(("Alpha", "Beta")):         # three reports inside 2025-2026, so the window does not widen
        fx.load_report(lib, f"f{i}", [g(src, f"{src} 2026", 2026, "Q1 2026", 40 + i)])
    sub = bp.Sub(intent="benchmark", text="What is typical ARR growth?", metrics=[M], band="<$1M")
    bp.gather(lib, sub)
    assert sub.shift_window == (2025, 2026)
    ps = bp.Prestep()
    bp._shift_notes(lib, ps, [sub])
    froms = {(s["from"]["period"], s["to"]["period"]) for s in ps.shifts}
    assert ("Q1 2025", "Q1 2026") in froms
    assert not any(s["directional"] for s in ps.shifts)


def test_history_question_has_no_shift_window(lib):
    fx.load_report(lib, "ju", [g("Jurassic", "Jurassic 2026", 2026, p, v) for p, v in [("Q1 2023", 90), ("Q1 2026", 50)]])
    sub = bp.Sub(intent="benchmark", text="How has ARR growth changed?", metrics=[M], band="<$1M", year="all")
    bp.gather(lib, sub)
    assert sub.shift_window is None
    ps = bp.Prestep()
    bp._shift_notes(lib, ps, [sub])
    assert ps.shifts and ps.shifts[0]["from"]["period"] == "Q1 2023"
