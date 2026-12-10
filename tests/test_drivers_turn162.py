"""Two driver bugs from the 2026-12-09 production rerun (ask_questions 162 and 163), through the real pre-step. Invented
publishers and figures; the band strings, bases and definitions are the ones the turns showed."""
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import benchmark_prestep as bp, drivers as dv, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_drivers import drow  # noqa: E402
from tests.test_sv42_profiles_motion_period import REG, load_slices  # noqa: E402

Q = "What's a typical CAC payback for a $20M-$50M company?"


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    db.seed_metric_registry(rows)
    db.seed_metric_drivers()
    yield db
    db.close()


def cac(src, rep, val, band, basis, den, seg="All", period="CY-25"):
    return fx.frow(metric="CAC payback", source=src, report=rep, year="2026", data_period=period, value=str(val), unit="months",
                   band=band, basis=basis, denominator=den, segment=seg, statistic="median")


def load_turn_162(lib):
    gm = "months, gross-margin adjusted"
    fx.load_report(lib, "bm26", [cac("Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2026", v, b, "ACV", gm)
                                 for b, v in (("<$5K", 11), ("$5K-$10K", 12), ("$10K-$25K", 18), ("$25K-$50K", 17), ("$50K-$100K", 22))])
    fx.load_report(lib, "mm26", [cac("Mostly Metrics", "Mostly Metrics May 2026", v, b, "ACV", "months, (S&M + COGS) / new ARR", "private", "LTM May 2026")
                                 for b, v in (("<$10K", 26), ("$10K-$50K", 30), ("$50K-$100K", 31), ("$100K+", 36))])
    fx.load_report(lib, "ha26", [cac("High Alpha", "High Alpha SaaS Benchmarks 2026", 20, "$20-50M", "ARR", gm, period="Q2 2026")])
    fx.load_report(lib, "kb26", [cac("Example Capital", "Example Capital SaaS Survey 2026", 24, "$20-50M", "ARR", gm, period="FY2025")])
    fx.load_report(lib, "mm26b", [cac("Mostly Metrics", "Mostly Metrics May 2026 ARR", 27, "$20-50M", "ARR", "months, (S&M + COGS) / new ARR", "private", "LTM May 2026")])
    load_slices(lib, "deal_size\t<$5K\t<$10k\tsafe\ndeal_size\t$5K-$10K\t<$10k\tsafe\ndeal_size\t$10K-$25K\t$10-50k\tsafe\n"
                     "deal_size\t$25K-$50K\t$10-50k\tsafe\ndeal_size\t$50K-$100K\t$50-100k\tsafe\ndeal_size\t<$10K\t<$10k\tsafe\n"
                     "deal_size\t$10K-$50K\t$10-50k\tsafe\ndeal_size\t$100K+\t$100k+\tsafe\n")


def test_a_cac_payback_turn_draws_the_benchmarkit_acv_driver_and_offers_the_other_definition(lib):
    load_turn_162(lib)
    ps = bp.plan_turn(lib, Q, tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    assert ps.chart and ps.chart["kind"] == "range"
    drawn = ps.drivers.get("drawn") or []
    assert [d["dim"] for d in drawn] == ["deal_size"]
    assert drawn[0]["split"]["slug"] == "bm26" and [r["label"] for r in drawn[0]["spec"]["rows"]][0] == "<$5K ACV"
    assert drawn[0]["alt"]["slug"] == "mm26"                     # Mostly Metrics, the other definition, goes to "See the numbers"


def test_the_drivers_record_always_names_each_registered_dimension_the_split_and_why(lib):
    load_turn_162(lib)
    ps = bp.plan_turn(lib, Q, tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    rec = ps.log()["drivers"]
    tried = {t["dim"]: t for t in rec["tried"]}
    assert set(tried) == {"deal_size", "motion", "pricing"}
    assert tried["deal_size"]["outcome"] == "drawn" and tried["deal_size"]["candidate"]["report"] == "bm26"
    assert tried["deal_size"]["candidate"]["values"][0] == "<$5K ACV"
    assert tried["motion"]["outcome"] == "dropped" and "no row" in tried["motion"]["reason"]
    assert tried["pricing"]["outcome"] == "dropped"


def test_a_turn_where_drivers_do_not_run_says_why_instead_of_an_empty_record(lib):
    load_turn_162(lib)
    ps = bp.plan_turn(lib, "What is a typical CAC payback for a company?", tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    rec = ps.log()["drivers"]
    assert rec != {} and (rec.get("skipped") or rec.get("tried"))


# --- 8. a public split is never shown as if it were general ------------------------------------------------------------
def gm_row(slug, v, key, seg, cohort=""):
    r = drow(slug, "Mostly Metrics", v, "business_type", key, metric="Gross margin", unit="percent", denom="percent of revenue", segment=seg)
    r["std"]["cohort"] = cohort
    return r


PUBLIC = [gm_row("mm", v, k, f"public, {k}", "public") for k, v in (("cloud_infra", 65), ("horizontal", 76), ("gtm", 70), ("fintech", 68))]
PRIVATE = [gm_row("mp", v, k, f"private, {k}") for k, v in (("cloud_infra", 55), ("horizontal", 72), ("gtm", 66), ("fintech", 60))]


def test_a_public_only_split_is_drawn_and_says_public_companies():
    sp = dv.find_split(PUBLIC, "business_type", set(), allow_public=True)
    spec = dv.spec_for(sp, "Gross margin", "higher", set())
    assert sp["population"] == "public" and "public companies" in spec["subtitle"] and "public companies" in spec["key"]


def test_a_private_split_wins_over_a_public_one_and_never_mixes_with_it():
    found = dv.find_splits(PUBLIC + PRIVATE, "business_type", set(), allow_public=True)
    assert found[0]["slug"] == "mp" and found[0]["population"] == ""
    assert [f["population"] for f in found] == ["", "public"]
    assert all(len({dv._pop(r) for _, r in s["rows"]}) == 1 for s in found)
    mixed = [PUBLIC[0], PUBLIC[1], PRIVATE[2], PRIVATE[3]]
    for r in mixed:
        r["report_slug"] = "mx"
    halves = dv.find_splits(mixed, "business_type", set(), allow_public=True)
    assert sorted(len(h["rows"]) for h in halves) == [2, 2]      # one report, two populations: two splits of two, never one of four


def test_without_a_public_allowance_a_public_split_is_not_drawn():
    assert dv.find_split(PUBLIC, "business_type", set()) is None


def test_the_note_tells_the_model_to_name_a_public_split_as_public():
    sp = dv.find_split(PUBLIC, "business_type", set(), allow_public=True)
    fin = {"metric": "Gross margin", "dims": ["business_type"], "direction": "higher", "main_defs": set(), "editions": {}, "families": {},
           "drawn": [{"dim": "business_type", "split": sp, "spec": None, "alt": None}], "rows": []}
    note = dv.note(fin)
    assert "PUBLIC companies" in note and "the sentence must say so" in note
