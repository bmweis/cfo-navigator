"""Drivers, sales motion and clean ACV labels (2026-12-09, follow-up to #838). Motion printed as a band string ("Field Sales",
"Inside Sales", "Internet Sales") is stamped and drawn as a split of printed values; ACV labels are cleaned once; a split whose
printed bands overlap keeps only the partition. Reports and figures are invented; the band strings are the real ones the
untagged-splits audit found."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import drivers as dv, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_drivers import drow  # noqa: E402
from tests.test_sv42_profiles_motion_period import HDR, REG, load_slices  # noqa: E402


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    db.seed_metric_registry(rows)
    yield db
    db.close()


def mrow(value, band, **kw):
    kw.setdefault("segment", "All")
    basis = kw.pop("basis", "other")
    return fx.frow(metric="CAC payback", source="Example Capital", report="Example Capital SaaS Survey 2099", year="2099",
                   data_period="FY2098", value=str(value), unit="months", band=band, basis=basis, statistic="median", **kw)


MOTION_TSV = ("motion\tField Sales\tslg\tsafe\nmotion\tInside Sales\tslg\tsafe\nmotion\tInternet Sales\tplg\tsafe\n"
              "motion\tMixed\thybrid\tsafe\nmotion\tprimary mode: Field Sales\tslg\tsafe\n")


def _load(lib, bands_values):
    load_slices(lib, MOTION_TSV)
    fx.load_report(lib, "ex99", [mrow(v, b) for b, v in bands_values])
    return fg.find_figures(lib, "CAC payback", band=None, all_editions=True, limit=200,
                           basis_hint="sales motion")["rows"]


# 1-2. motion printed as a band stamps when the band basis is not company size
def test_a_motion_printed_as_a_band_stamps_std_motion(lib):
    rows = _load(lib, [("Field Sales", 24), ("Inside Sales", 18), ("Internet Sales", 9)])
    assert {r["band"]: r["std"]["motion"] for r in rows} == {"Field Sales": "slg", "Inside Sales": "slg", "Internet Sales": "plg"}


def test_a_motion_string_on_a_company_size_band_never_stamps(lib):
    load_slices(lib, MOTION_TSV)
    fx.load_report(lib, "ex99", [mrow(24, "Field Sales", basis="ARR")])
    rows = fg.find_figures(lib, "CAC payback", band=None, all_editions=True, limit=50)["rows"]
    assert rows and all(not r["std"]["motion"] for r in rows)


def test_a_segment_that_names_the_motion_still_wins_over_the_band(lib):
    load_slices(lib, MOTION_TSV)
    fx.load_report(lib, "ex99", [mrow(24, "$5-20M", segment="Field Sales", basis="ARR")])
    rows = fg.find_figures(lib, "CAC payback", band=None, all_editions=True, limit=50)["rows"]
    assert rows[0]["std"]["motion"] == "slg"


# 1. one split, three printed values, sales-led first
def test_field_inside_and_internet_rows_draw_one_motion_split_ordered_sales_led_first(lib):
    rows = _load(lib, [("Internet Sales", 9), ("Inside Sales", 18), ("Field Sales", 24)])
    sp = dv.find_split(rows, "motion", set())
    assert sp is not None
    assert [dv.label_of(r, "motion", v) for v, r in sp["rows"]] == ["Field Sales", "Inside Sales", "Internet Sales"]
    spec = dv.spec_for(sp, "CAC payback", "lower", set())
    assert [r["label"] for r in spec["rows"]] == ["Field Sales", "Inside Sales", "Internet Sales"]
    assert [r["v"] for r in spec["rows"]] == [24, 18, 9] and "Sales-led first" in spec["key"]


def test_the_2018_primary_mode_label_is_printed_without_its_prefix(lib):
    rows = _load(lib, [("primary mode: Field Sales", 24), ("Inside Sales", 18), ("Internet Sales", 9)])
    sp = dv.find_split(rows, "motion", set())
    assert [dv.label_of(r, "motion", v) for v, r in sp["rows"]][0] == "Field Sales"


def test_hybrid_sits_between_sales_led_and_product_led():
    rows = [drow("kb", "KeyBanc", 9, "motion", "plg", band="Internet Sales", basis="other"),
            drow("kb", "KeyBanc", 14, "motion", "hybrid", band="Mixed", basis="other"),
            drow("kb", "KeyBanc", 24, "motion", "slg", band="Field Sales", basis="other"),
            drow("kb", "KeyBanc", 18, "motion", "slg", band="Inside Sales", basis="other")]
    for r in rows:
        r["std"]["motion_src"] = "band"
    sp = dv.find_split(rows, "motion", set())
    assert [dv.label_of(r, "motion", v) for v, r in sp["rows"]] == ["Field Sales", "Inside Sales", "Mixed", "Internet Sales"]


def test_segment_sourced_motion_keeps_its_printed_labels():
    rows = [drow("bm", "Benchmarkit", v, "motion", k, segment=s) for v, k, s in ((30, "slg", "Sales-Led"), (22, "hybrid", "Hybrid"), (12, "plg", "Product-Led"))]
    for r in rows:
        r["std"]["motion_src"] = "segment"
    sp = dv.find_split(rows, "motion", set())
    assert [dv.label_of(r, "motion", v) for v, r in sp["rows"]] == ["Sales-Led", "Hybrid", "Product-Led"]


# 4. ACV labels
@pytest.mark.parametrize("printed,label", [
    ("ACV: $26K-$50K", "$26K-$50K ACV"), ("median ACV Sub-$5K", "<$5K ACV"), ("median 2020 ACV Over $200K", ">$200K ACV"),
    ("Less than $1k", "<$1K ACV"), ("$15-$50K median ACV", "$15-$50K ACV"), ("<$1K ACV", "<$1K ACV"),
    ("Greater than $250k", ">$250K ACV"), ("Below $5K", "<$5K ACV"), ("Sub $5K", "<$5K ACV"), ("ACV <$5K ACV", "<$5K ACV"),
    ("ACV: <$1K ACV", "<$1K ACV"), ("median ACV Below $5K ACV", "<$5K ACV"), ("Over $100K", ">$100K ACV")])
def test_acv_labels_are_cleaned_and_say_acv_once(printed, label):
    r = {"band": printed}
    assert dv.label_of(r, "deal_size", None) == label


# 5. overlapping bands in one split
def test_a_split_with_cumulative_bands_keeps_only_the_partition():
    rows = [drow("ic", "ICONIQ", v, "deal_size", k, band=b, basis="acv")
            for v, k, b in ((20, "<$10k", "<$10K"), (24, "<$50k", "<$50K"), (26, "$10-50k", "$10K-$50K"), (30, "$50-100k", "$50K-$100K"))]
    sp = dv.find_split(rows, "deal_size", set())
    assert [r["band"] for _, r in sp["rows"]] == ["<$10K", "$10K-$50K", "$50K-$100K"]


def test_a_split_with_no_overlap_is_untouched():
    from tests.test_drivers import acv_split
    assert len(dv.find_split(acv_split(), "deal_size", set())["rows"]) == 4


# 6. the audit's motion mode
def test_the_audit_lists_an_unstamped_field_sales_row():
    from scripts import audit_untagged_splits as au
    rows = [{"report_slug": "kb18", "source": "KeyBanc", "band": "Field Sales", "band_basis": "other", "segment": "", "std": {"motion": ""}},
            {"report_slug": "kb18", "source": "KeyBanc", "band": "Inside Sales", "band_basis": "other", "segment": "", "std": {"motion": "slg"}},
            {"report_slug": "bm", "source": "Benchmarkit", "band": "$5-20M", "band_basis": "arr", "segment": "Sales-Led", "std": {"motion": ""}}]
    out = au.untagged_by_report(rows, dimension="motion")
    assert set(out) == {"kb18", "bm"} and out["kb18"]["count"] == 1 and out["kb18"]["bands"] == ["Field Sales"]
    assert au.untagged_by_report(rows)["kb18"]["count"] == 2      # the default dimension is still deal_size (other basis, no std.deal_size)
