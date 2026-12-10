"""Turn 165 (2026-12-10): a gross margin split of public companies must say so, and the record's `drawn` list must name only the
dimensions that were really drawn. Invented figures; the field values are the ones the turn showed."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import benchmark_prestep as bp, drivers as dv, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_drivers import drow  # noqa: E402
from tests.test_sv42_profiles_motion_period import REG, load_slices  # noqa: E402

Q = "What's a typical gross margin for a $20M-$50M company?"
SEGS = [("Horizontal SaaS and back office", "horizontal", 76), ("Vertical SaaS", "vertical", 70),
        ("Cloud platforms and infra", "cloud_infra", 65), ("Fintech and payments", "fintech", 68)]


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG + "Gross Margin\thttps://c.example.test/gm\tContains: gross margin\n")
    assert not err
    db.seed_metric_registry(rows)
    db.seed_metric_drivers()
    yield db
    db.close()


def gm(report, source, seg, v, band="$20M-$50M", basis="none"):
    return fx.frow(metric="Gross Margin", source=source, report=report, year="2026", data_period="LTM Mar 2026", value=str(v),
                   unit="%", band=band, basis=basis, denominator="percent of revenue", segment=seg, statistic="median")


def load(lib, public_stamped=True):
    fx.load_report(lib, "mm-benchmarking-1q26", [gm("Mostly Metrics 1Q26", "Mostly Metrics", "public, " + s, v) for s, _k, v in SEGS])
    fx.load_report(lib, "ha26", [gm("High Alpha 2026", "High Alpha", "All", 74), ])
    fx.load_report(lib, "bk26", [gm("Example Capital 2026", "Example Capital", "All", 72)])
    body = "".join(f"business_type\tpublic, {s}\t{k}\tsafe\n" + (f"cohort\tpublic, {s}\tpublic\tsafe\n" if public_stamped else "")
                   for s, k, _v in SEGS)
    load_slices(lib, body)


def test_a_row_whose_standard_view_says_public_is_public_with_or_without_the_segment_prefix():
    r = drow("mm-benchmarking-1q26", "Mostly Metrics", 76, "business_type", "horizontal", metric="Gross Margin", unit="percent",
             denom="percent of revenue", segment="public, Horizontal SaaS and back office")
    r["std"]["cohort"] = "public"
    assert dv._pop(r) == "public" and dv.pop_label(r) == "public"
    r["segment"] = "Horizontal SaaS and back office"
    assert dv._pop(r) == "public"                       # the cohort stamp alone is enough
    r["std"]["cohort"] = ""
    r["segment"] = "public, Horizontal SaaS and back office"
    assert dv._pop(r) == "public"                       # the prefix alone is enough
    r["segment"] = "Horizontal SaaS and back office"
    assert dv._pop(r) == "" and dv.pop_label(r) == "all"
    r["segment"] = "private, Horizontal SaaS and back office"
    assert dv.pop_label(r) == "private"


@pytest.mark.parametrize("stamped", [True, False])
def test_the_turn_165_split_is_recorded_and_titled_as_public(lib, stamped):
    load(lib, stamped)
    ps = bp.plan_turn(lib, Q, tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    rec = ps.log()["drivers"]
    bt = next(t for t in rec["tried"] if t["dim"] == "business_type")
    assert bt["candidate"]["population"] == "public"
    if bt["outcome"] == "drawn":
        d = next(x for x in ps.drivers["drawn"] if x["dim"] == "business_type")
        assert "public companies" in (d["spec"]["title"] + " " + d["spec"].get("subtitle", ""))


def test_drawn_lists_only_the_dimensions_that_were_drawn(lib):
    load(lib)
    ps = bp.plan_turn(lib, Q, tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    rec = ps.log()["drivers"]
    drawn = set(rec.get("drawn") or [])
    outcome = {t["dim"]: t["outcome"] for t in rec["tried"]}
    assert drawn == {d for d, o in outcome.items() if o == "drawn"}


def test_a_planned_split_with_too_few_values_is_not_in_drawn():
    ps = bp.Prestep()
    ps.active = True
    ps.drivers = {"dims": ["business_type", "size"], "none": [], "drawn": [{"dim": "business_type", "spec": {"title": "t"}},
                                                                          {"dim": "size", "spec": None}]}
    assert ps.log()["drivers"]["drawn"] == ["business_type"]
