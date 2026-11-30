"""SV4.1 rider (2026-11-30): two different printed segments are never the same figure when they carry a slice tag.

The segment strings and cohort are the real ones from iconiq-state-of-scaling-2026 NRR (Pacesetters, Others, cohort
performance_tier); every value and publisher is invented.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figures as fg  # noqa: E402
from linklib import standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402

NRR = "Net revenue retention"
REG = f"canonical_metric\tcard_url\tcontains\n{NRR}\thttps://c.example.test/n\tContains: net revenue retention\n"
SLICES = ("dimension\traw_name\tstd_value\tstatus\n"
          "cohort\tPacesetters\tperformance_tier\tsafe\n"
          "cohort\tOthers\tperformance_tier\tsafe\n")


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    db.seed_metric_registry(rows)
    plan = ss.plan_slice_map(db, ss.parse_slice_tsv(SLICES)[0])
    assert not plan["errors"]
    db.apply_slice_map(plan["writes"])
    yield db
    db.close()


def nrr(rep, yr, per, value, seg):
    return fx.frow(metric=NRR, source="Example Panel", report=rep, year=str(yr), data_period=per, value=str(value), unit="%",
                   band="$50M+", segment=seg, statistic="median", denominator="percent of prior ARR", basis="ARR")


def seed(lib):
    fx.load_report(lib, "ex-2025", [nrr("Example 2025", 2025, "Q2 2025", 112, "Pacesetters"), nrr("Example 2025", 2025, "Q2 2025", 96, "Others")])
    fx.load_report(lib, "ex-2026", [nrr("Example 2026", 2026, "Q2 2026", 120, "Pacesetters"), nrr("Example 2026", 2026, "Q2 2026", 102, "Others")])


def rows_of(lib):
    return fg.find_figures(lib, NRR, band="$50M+", all_editions=True, limit=500)["rows"]


def test_pacesetters_and_others_are_two_figures_not_a_conflict(lib):
    seed(lib)
    rows = [r for r in rows_of(lib) if r["report_slug"] == "ex-2026"]
    assert {r["std"]["cohort"] for r in rows} == {"performance_tier"}
    kept, folded, conflicts = fg.dedupe_std_cells(rows)
    assert (len(kept), folded, conflicts) == (2, 0, 0)
    assert not any("values differ" in g for r in kept for g in r["gaps"])


def test_the_find_figures_gap_is_gone_for_both_halves(lib):
    seed(lib)
    for r in rows_of(lib):
        assert not any("values differ" in g for g in r["gaps"]), (r["segment"], r["gaps"])


def test_each_half_pairs_with_its_own_earlier_edition(lib):
    seed(lib)
    rows = rows_of(lib)
    for r in rows:
        r["shift_window"] = (2025, 2026)
    out = fg.compute_shifts(rows, lib.shift_rules())
    pairs = sorted((s["from"]["value"].rstrip("%"), s["to"]["value"].rstrip("%")) for s in out["shifts"])
    assert pairs == [("112", "120"), ("96", "102")], [s["line"] for s in out["shifts"]]


def drow(key, value="104", segment="", **kw):
    r = fx.frow(metric=NRR, value=value)
    r.update({"report_slug": "rep", "figure_key": key, "gaps": [], "read_from": "table", "also_printed_as": [], "segment": segment,
              "std": {"metric": NRR, "variant": "", "form": "", "statistic": "median", "cohort": "", "market": "", "pricing": "",
                      "employees": "", "stage": "", "deal_size": "", "rate_period": "", "size_bucket": "$50M+"}})
    r.update(kw)
    return r


def test_untagged_blank_and_all_segments_still_fold():
    kept, folded, conflicts = fg.dedupe_std_cells([drow(1, segment=""), drow(2, segment="All")])
    assert (len(kept), folded, conflicts) == (1, 1, 0)


def test_untagged_same_key_different_values_is_still_a_conflict():
    kept, folded, conflicts = fg.dedupe_std_cells([drow(1, value="104"), drow(2, value="106")])
    assert (len(kept), folded, conflicts) == (2, 0, 1)
    assert all(any("values differ" in g for g in r["gaps"]) for r in kept)


@pytest.mark.parametrize("dim,val", [("entity", "single_company"), ("market", "fintech"), ("pricing", "usage"), ("employees", "100-500"),
                                     ("stage", "series_b"), ("deal_size", "enterprise"), ("ai_role", "core"), ("cohort", "public")])
def test_every_slice_dimension_keeps_the_printed_segment(dim, val):
    def tagged(key, seg):
        r = drow(key, segment=seg)
        r["std"][dim] = val
        return r
    kept, _, conflicts = fg.dedupe_std_cells([tagged(1, "Group A"), tagged(2, "Group B")])
    assert (len(kept), conflicts) == (2, 0)


def test_cohort_all_counts_as_untagged():
    a, b = drow(1, segment=""), drow(2, segment="All")
    a["std"]["cohort"] = b["std"]["cohort"] = "all"
    assert fg.dedupe_std_cells([a, b])[1] == 1
