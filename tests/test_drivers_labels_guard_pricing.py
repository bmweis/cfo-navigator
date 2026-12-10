"""Driver labels show only the motion or pricing term, a band-sourced motion never stamps when the segment names another split,
the motion audit leaves out known non-motion strings, and pricing has an outcome-based value. Reports and figures are invented;
the printed strings are the real ones from the 2026-12-10 production dump."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import drivers as dv, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_drivers import drow  # noqa: E402
from tests.test_sv42_profiles_motion_period import REG, load_slices  # noqa: E402


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    db.seed_metric_registry(rows)
    yield db
    db.close()


# 4. motion labels
@pytest.mark.parametrize("printed,label,scope", [
    ("distribution mode: Field sales", "Field sales", ""),
    ("mode Field Sales", "Field sales", ""),
    ("mode Web-Based Sales", "Web-based sales", ""),
    ("excl. <$10MM ARR; Field Sales", "Field sales", "Excludes companies under $10M ARR."),
    ("excl. <$5MM ARR; Mixed", "Mixed", "Excludes companies under $5M ARR."),
    ("field sales motion", "Field sales", ""),
    ("sales-led growth motion", "Sales-led", ""),
    ("sales-led GTM motion", "Sales-led", ""),
    ("SLG growth motion", "SLG", ""),
    ("primary mode: Field Sales", "Field sales", ""),
])
def test_motion_labels_show_only_the_term(printed, label, scope):
    assert dv.motion_parts(printed) == (label, scope)


def test_the_scope_goes_into_the_chart_key_and_the_printed_string_stays_in_the_row():
    rows = [drow("sk", "Skok", 24, "motion", "slg", band="excl. <$10MM ARR; Field Sales", basis="other"),
            drow("sk", "Skok", 14, "motion", "hybrid", band="excl. <$10MM ARR; Mixed", basis="other"),
            drow("sk", "Skok", 9, "motion", "plg", band="excl. <$10MM ARR; Internet Sales", basis="other")]
    for r in rows:
        r["std"]["motion_src"] = "band"
    sp = dv.find_split(rows, "motion", set())
    spec = dv.spec_for(sp, "CAC payback", "lower", set())
    assert [r["label"] for r in spec["rows"]] == ["Field sales", "Mixed", "Internet sales"]
    assert "Excludes companies under $10M ARR." in spec["key"]
    assert sp["rows"][0][1]["band"] == "excl. <$10MM ARR; Field Sales"


# 5. the band-motion guard
def mrow(value, band, seg, basis="other"):
    return fx.frow(metric="CAC payback", source="Skok", report="Skok KBCM 2017", year="2017", data_period="FY2016", value=str(value),
                   unit="months", band=band, basis=basis, statistic="median", segment=seg)


def test_a_mixed_band_stamps_under_primary_mode_and_not_under_target_customer(lib):
    load_slices(lib, "motion\tMixed\thybrid\tsafe\nmotion\tField Sales\tslg\tsafe\n")
    fx.load_report(lib, "skok2017", [mrow(14, "Mixed", "primary mode of distribution"), mrow(24, "Field Sales", "primary mode of distribution"),
                                     mrow(20, "Mixed", "target customer: Mixed")])
    rows = fg.find_figures(lib, "CAC payback", band=None, all_editions=True, limit=50, basis_hint="sales motion")["rows"]
    by = {(r["band"], r["segment"]): r["std"] for r in rows}
    assert by[("Mixed", "primary mode of distribution")]["motion"] == "hybrid"
    skipped = by[("Mixed", "target customer: Mixed")]
    assert skipped["motion"] == "" and skipped["motion_skip"] is True


@pytest.mark.parametrize("seg", ["delivery mode", "pricing model", "licensing model: x"])
def test_the_other_guarded_segments_also_skip(lib, seg):
    load_slices(lib, "motion\tMixed\thybrid\tsafe\n")
    fx.load_report(lib, "sk", [mrow(20, "Mixed", seg)])
    r = fg.find_figures(lib, "CAC payback", band=None, all_editions=True, limit=50)["rows"][0]
    assert r["std"]["motion"] == "" and r["std"]["motion_skip"]


# 6. the audit
def test_the_motion_audit_leaves_out_known_non_motion_strings_and_counts_them():
    from scripts import audit_untagged_splits as au
    def row(band, seg, basis="other"):
        return {"report_slug": "r", "source": "S", "band": band, "band_basis": basis, "segment": seg, "std": {"motion": ""}}
    keep = [row("Field Sales", "")]
    drop = [row("Hybrid pricing", ""), row("Mixed", "target customer"), row("", "subscription plus usage"), row("", "licensing model: hybrid"),
            row("", "delivery mode: hybrid"), row("", "Multi-Cloud hybrid"), row("", "Mixed team"), row("", "department: Field Marketing"),
            row("", "field marketing"), row("", "Inside Sales Representative"), row("", "zero-based hybrid")]
    out = au.untagged_by_report(keep + drop, dimension="motion")
    assert out["r"]["count"] == 1 and out["r"]["bands"] == ["Field Sales"]
    matched = [r for r in drop if dv.MOTION_PRINTED.search(r["band"] + " " + r["segment"])]
    assert len(matched) >= 8 and au.motion_excluded_count(keep + drop) == len(matched)   # a string with no motion word never matched, so is not counted


# 7. pricing labels and order
@pytest.mark.parametrize("printed,label", [
    ("primary pricing model: hybrid pricing (subscription plus variable)", "Hybrid pricing (subscription plus variable)"),
    ("licensing model: Usage-Based", "Usage-based"),
    ("subscription pricing model", "Subscription"),
    ("Usage-based pricing", "Usage-based"),
    ("Subscription invoicing businesses", "Subscription invoicing"),
    ("Consumption pricing businesses", "Consumption pricing"),
])
def test_pricing_labels_show_only_the_term(printed, label):
    assert dv.pricing_term(printed) == label


def test_a_pricing_split_reads_subscription_per_seat_hybrid_usage_outcome():
    segs = [("usage", "Usage-based pricing", 20), ("outcome", "Outcome pricing", 18), ("hybrid", "Hybrid pricing", 25),
            ("subscription", "Subscription pricing model", 30), ("per_seat", "Per-seat pricing", 28)]
    rows = []
    for k, seg, v in segs:
        r = drow("hb", "High Alpha", v, "pricing", k, segment=seg)
        r["std"]["pricing_src"] = "segment"
        rows.append(r)
    sp = dv.find_split(rows, "pricing", set())
    assert [v for v, _r in sp["rows"]] == ["subscription", "per_seat", "hybrid", "usage", "outcome"]
    assert [dv.label_of(r, "pricing", v) for v, r in sp["rows"]] == ["Subscription", "Per-seat pricing", "Hybrid pricing", "Usage-based", "Outcome pricing"]
    assert "Subscription first, then per-seat" in dv.spec_for(sp, "NRR", "higher", set())["key"]


# 8. the outcome value
def test_outcome_is_an_allowed_pricing_value_everywhere_it_is_listed(lib):
    assert "outcome" in fg.SV_ALLOWED["pricing"] and "outcome" in fg._OUT_PRICING
    assert dv.VALUE_LABELS["pricing"]["outcome"] == "Outcome-based"
    load_slices(lib, "pricing\tOutcome pricing\toutcome\tsafe\n")      # the loader accepts it
    fx.load_report(lib, "hb", [fx.frow(metric="CAC payback", source="Benchmarkit", report="Benchmarkit 2026", year="2026",
                                       data_period="FY2025", value="20", unit="months", band="$20-50M", basis="ARR", statistic="median",
                                       segment="Outcome pricing")])
    r = fg.find_figures(lib, "CAC payback", band=None, all_editions=True, limit=50, population_text="outcome-based pricing")["rows"]
    assert r and r[0]["std"]["pricing"] == "outcome"
    assert ("pricing", "outcome") in fg.row_populations(r[0])      # like every pricing value, out of a plain answer unless named
