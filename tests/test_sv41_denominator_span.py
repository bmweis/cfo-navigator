"""SV4.1 (2026-11-30): a standard denominator for shift pairing, and a 9-month minimum span.

The denominator strings and periods are the real ones from ask_questions id 120 (High Alpha's ARR growth) and the
Mostly Metrics quarterly panel; every publisher figure is invented. Tests refer to the new behavior only through
what it does (never through a new name), so each one fails on its own assertion against the old code.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figures as fg  # noqa: E402
from linklib import standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402

G = "ARR growth rate"
REG = ("canonical_metric\tcard_url\tcontains\n"
       "ARR growth rate\thttps://c.example.test/g\tContains: arr growth\n"
       "Gross margin\thttps://c.example.test/gm\tContains: gross margin\n")
BAND = "$5-20M"
HA = "High Alpha"
D24 = "% change in ARR Q2 2024 vs Q2 2023"
D25 = "percent of prior-year ARR"
D26 = "percent change in ARR, Q2 2026 vs Q2 2025"
WINDOW = (2025, 2026)


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    db.seed_metric_registry(rows)
    yield db
    db.close()


def load_slices(lib, text):
    rows, err = ss.parse_slice_tsv(text)
    assert not err, err
    plan = ss.plan_slice_map(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_slice_map(plan["writes"])


def map_denoms(lib, *pairs):
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\n"
                + "".join(f"denominator\t{raw}\t{val}\tsafe\n" for raw, val in pairs))


def g(rep, yr, per, value, den, name="ARR growth", metric="ARR growth", stat="median", band=BAND, src=HA):
    return fx.frow(metric=name or metric, source=src, report=rep, year=str(yr), data_period=per, value=str(value), unit="%",
                   band=band, segment="All", statistic=stat, denominator=den, basis="ARR")


def seed_ha(lib):
    fx.load_report(lib, "ha24", [g("High Alpha 2024", 2024, "Q2 2023 to Q2 2024", 30, D24)])
    fx.load_report(lib, "ha25", [g("High Alpha 2025", 2025, "Q2 2024 to Q2 2025", 31, D25)])
    fx.load_report(lib, "ha26", [g("High Alpha 2026", 2026, "Q2 2025 to Q2 2026", 40, D26)])


def shifts(lib, metric=G, band=BAND, window=WINDOW, rows=None):
    if rows is None:
        rows = fg.find_figures(lib, metric, band=band, all_editions=True, recent_window=True, limit=500)["rows"]
    if window:
        for r in rows:
            r["shift_window"] = window
    return fg.compute_shifts(rows, lib.shift_rules())


def pair(out):
    assert len(out["shifts"]) == 1, [s["line"] for s in out["shifts"]]
    s = out["shifts"][0]
    return s["from"]["value"], s["to"]["value"], s["line"]


# --- the loader ---------------------------------------------------------------------------------------------------

def test_the_loader_accepts_the_denominator_dimension_and_stamps_it(lib):
    map_denoms(lib, (D25, "pct_prior_arr"))
    seed_ha(lib)
    rows = fg.find_figures(lib, G, band=BAND, all_editions=True, limit=500)["rows"]
    by = {r["denominator"]: r["std"].get("denominator") for r in rows}
    assert by[D25] == "pct_prior_arr"
    assert not by[D24] and not by[D26]


def test_the_loader_refuses_a_denominator_value_off_the_list():
    rows, err = ss.parse_slice_tsv("dimension\traw_name\tstd_value\tstatus\ndenominator\tpercent of prior-year ARR\tpct_nonsense\tsafe\n")
    assert err and "pct_nonsense" in " ".join(err)
    ok, err = ss.parse_slice_tsv("dimension\traw_name\tstd_value\tstatus\n" + "".join(
        f"denominator\tx{i}\t{v}\tsafe\n" for i, v in enumerate(
            ("pct_prior_arr", "pct_prior_mrr", "pct_prior_revenue", "pct_revenue", "pct_arr", "pct_headcount", "months",
             "ratio", "dollars", "dollars_per_fte", "count", "points"))))
    assert not err and len(ok) == 12


# --- pairing -------------------------------------------------------------------------------------------------------

def test_high_alpha_pairs_31_to_40_over_one_year_once_the_wordings_are_mapped(lib):
    map_denoms(lib, (D25, "pct_prior_arr"), (D26, "pct_prior_arr"))
    seed_ha(lib)
    a, b, line = pair(shifts(lib))
    assert (a, b) == ("31", "40") or (a, b) == ("31%", "40%"), line
    assert "Q2 2025" in line and "1-year span" in line and "2-year" not in line


def test_with_neither_string_mapped_pairing_is_exactly_as_before(lib):
    seed_ha(lib)
    rows = fg.find_figures(lib, G, band=BAND, all_editions=True, limit=500)["rows"]
    new = shifts(lib, rows=[dict(r) for r in rows])
    old_rows = [{k: v for k, v in r.items() if k != "std"} for r in rows]
    old = shifts(lib, rows=old_rows)
    assert [s["line"] for s in new["shifts"]] == [s["line"] for s in old["shifts"]]
    a, b, line = pair(new)
    assert (a.rstrip("%"), b.rstrip("%")) == ("30", "40") and "2-year span" in line      # today's behavior: 2025 is stranded


def test_with_one_mapped_and_one_not_the_old_group_decides(lib):
    map_denoms(lib, (D25, "pct_prior_arr"))          # only the 2025 wording is mapped; 2024 and 2026 are not
    seed_ha(lib)
    a, b, line = pair(shifts(lib))
    assert (a.rstrip("%"), b.rstrip("%")) == ("30", "40"), line      # the 2025 row cannot pair with an unmapped one in another group


def test_a_partial_map_never_removes_a_pair_that_pairs_today(lib):
    # 2024 and 2026 print wordings that share one denominator group today; mapping only the 2026 wording must keep them paired.
    fx.load_report(lib, "ha24", [g("High Alpha 2024", 2024, "Q2 2023 to Q2 2024", 30, D24)])
    fx.load_report(lib, "ha26", [g("High Alpha 2026", 2026, "Q2 2025 to Q2 2026", 40, D26)])
    before = pair(shifts(lib))
    map_denoms(lib, (D26, "pct_prior_arr"))
    after = pair(shifts(lib))
    assert after[:2] == before[:2] and after[0].rstrip("%") == "30"


def test_two_different_standard_denominators_never_pair(lib):
    # the same group today, but the map says one is a share of revenue and the other a change against prior ARR
    fx.load_report(lib, "ha24", [g("High Alpha 2024", 2024, "Q2 2023 to Q2 2024", 30, D24)])
    fx.load_report(lib, "ha26", [g("High Alpha 2026", 2026, "Q2 2025 to Q2 2026", 40, D26)])
    map_denoms(lib, (D24, "pct_revenue"), (D26, "pct_prior_arr"))
    out = shifts(lib)
    assert not out["shifts"]


# --- the 9-month minimum span -------------------------------------------------------------------------------------

def gm(rep, yr, per, value, den="revenue"):
    return fx.frow(metric="Gross margin", source="Example Panel", report=rep, year=str(yr), data_period=per, value=str(value),
                   unit="%", band="$50M+", segment="All", statistic="median", denominator=den, basis="ARR")


def test_a_three_month_pair_is_dropped_and_counted_and_a_ten_month_pair_is_kept(lib):
    fx.load_report(lib, "mm-feb", [gm("Example Panel February 2026", 2026, "February 2026", 70)])
    fx.load_report(lib, "mm-may", [gm("Example Panel May 2026", 2026, "May 2026", 60)])
    out = shifts(lib, metric="Gross margin", band="$50M+")
    assert not out["shifts"]
    assert out["unpaired"].get("span under 9 months") == 1, out["unpaired"]
    fx.load_report(lib, "mm-jul25", [gm("Example Panel July 2025", 2025, "July 2025", 75)])
    out = shifts(lib, metric="Gross margin", band="$50M+")
    a, b, line = pair(out)
    assert a.rstrip("%") == "75" and b.rstrip("%") == "60", line          # July 2025 to May 2026: 10 months


def test_the_older_figure_closest_to_twelve_months_back_wins(lib):
    fx.load_report(lib, "p1", [gm("Example Panel May 2025", 2025, "May 2025", 80)])             # 12 months before May 2026
    fx.load_report(lib, "p2", [gm("Example Panel July 2025", 2025, "July 2025", 75)])           # 10 months
    fx.load_report(lib, "p3", [gm("Example Panel February 2026", 2026, "February 2026", 70)])   # 3 months: never an endpoint
    fx.load_report(lib, "p4", [gm("Example Panel May 2026", 2026, "May 2026", 60)])
    a, b, line = pair(shifts(lib, metric="Gross margin", band="$50M+"))
    assert a.rstrip("%") == "80" and "May 2025" in line, line


def test_a_within_report_pair_under_nine_months_is_dropped_without_a_window(lib):
    fx.load_report(lib, "one", [gm("Example Panel 2026", 2026, "Q3 2025", 70), gm("Example Panel 2026", 2026, "Q1 2026", 60)])
    out = shifts(lib, metric="Gross margin", band="$50M+", window=None)
    assert not out["shifts"] and out["unpaired"].get("span under 9 months") == 1, out["unpaired"]


def test_a_bare_year_period_keeps_todays_behavior(lib):
    fx.load_report(lib, "y25", [gm("Example Panel 2025", 2025, "2025", 70)])
    fx.load_report(lib, "y26", [gm("Example Panel 2026", 2026, "2026", 60)])
    a, b, line = pair(shifts(lib, metric="Gross margin", band="$50M+", window=None))
    assert a.rstrip("%") == "70" and b.rstrip("%") == "60"


# --- the audit script ---------------------------------------------------------------------------------------------

def test_the_audit_writes_denominator_splits_and_counts_short_spans(tmp_path):
    import csv
    from scripts import audit_shift_pairs as audit
    p = str(tmp_path / "lib.db")
    lib = Library(p)
    rows, err = fg.parse_registry_tsv(REG)
    lib.seed_metric_registry(rows)
    seed_ha(lib)
    fx.load_report(lib, "mm-feb", [gm("Example Panel February 2026", 2026, "February 2026", 70)])
    fx.load_report(lib, "mm-may", [gm("Example Panel May 2026", 2026, "May 2026", 60)])
    lib.close()
    out = tmp_path / "audit"
    assert audit.main(["--db", p, "--out-dir", str(out)]) == 0
    splits = list(csv.DictReader(open(out / "denominator_splits.csv", encoding="utf-8")))
    got = {(r["denominator_a"], r["denominator_b"]) for r in splits}
    assert (D24, D25) in got or (D25, D24) in got, got           # the 2025 wording is the one the old group stranded
    assert all(r["count"] and r["group_a"] != r["group_b"] for r in splits)
    text = (out / "summary.txt").read_text()
    assert "Pairs dropped for a span under 9 months: 1" in text, text
    assert "span under 9 months" in {r["reason"] for r in csv.DictReader(open(out / "unpaired.csv"))}
    # mapping the strings removes the split
    lib = Library(p)
    map_denoms(lib, (D24, "pct_prior_arr"), (D25, "pct_prior_arr"), (D26, "pct_prior_arr"))
    lib.close()
    out2 = tmp_path / "audit2"
    assert audit.main(["--db", p, "--out-dir", str(out2)]) == 0
    assert not [r for r in csv.DictReader(open(out2 / "denominator_splits.csv", encoding="utf-8"))]
