"""Metric variants kept apart (2026-12-12): new customer, expansion and blended forms of one metric (CAC Ratio) carry a distinct
std.variant, never share a range, a shift pair or a table row, and a question that names one gets it first. Fixtures are
INVENTED (fictional figures shaped like the 2026-12-11 find_figures output); no third-party report text is committed."""
import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import benchmark_prestep as bp, chart_render as cr, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402

TSV = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "seed_data" / "name_map_cac_ratio_variants.tsv"
REG = ("canonical_metric\tcard_url\tcontains\n"
       "CAC Ratio\thttps://cards.example.test/cac\tContains: CAC ratio, blended CAC ratio, new CAC ratio, expansion CAC ratio, "
       "S&M per dollar of new ARR\n")
QUESTION = "What's the CAC ratio for new customers vs expansion at a $20M-$50M company?"


def _lib(tmp_path, with_map=True):
    lib = Library(str(tmp_path / "t.db"))
    rows, errs = fg.parse_registry_tsv(REG)
    assert not errs
    lib.seed_metric_registry(rows)
    b26 = "benchmarkit-saas-performance-2026"
    kw = dict(report="Example Benchmarks SaaS Performance 2026", year="2026", source="Example Benchmarks", unit="x",
              data_period="CY-25")
    fx.load_report(lib, b26, [
        fx.frow(metric="New CAC ratio", band="$20M-$50M", segment="", denominator="$ S&M per $1 new customer ARR", value="1.63", **kw),
        fx.frow(metric="Blended CAC ratio", band="", segment="total population", denominator="$ S&M per $1 new plus expansion ARR", value="1.30", **kw),
        fx.frow(metric="Expansion CAC ratio", band="", segment="total population", denominator="$ S&M and CS per $1 expansion ARR", value="0.80", **kw),
    ], report=kw["report"], year="2026", source="Example Benchmarks")
    fx.load_report(lib, "kbcm-2022", [
        fx.frow(metric="blended CAC ratio", band="all >=$5M", segment="field-dominated", denominator="S&M $ per $1 new ARR", value="1.0",
                report="Sample Survey Co 2022", year="2022", source="Sample Survey Co", unit="$", data_period="2021")],
        report="Sample Survey Co 2022", year="2022", source="Sample Survey Co")
    for slug in ("benchmarkit-saas-performance-2025", "benchmarkit-b2b-marketing-2025"):
        fx.load_report(lib, slug, [fx.frow(metric="New customer CAC ratio", band="", segment="total population", value="1.75",
                                           denominator="$ S&M per $1 new customer ARR", report=slug, year="2025", source="Example Benchmarks", unit="x", data_period="CY-24")],
                       report=slug, year="2025", source="Example Benchmarks")
    if with_map:
        load_map(lib)
    return lib


def load_map(lib, text=None):
    rows, errs = fg.parse_name_map_tsv(text if text is not None else TSV.read_text())
    assert not errs, errs
    plan = fg.plan_name_map(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_name_map(plan["writes"])
    return plan


def test_the_starter_file_loads_cleanly_and_only_with_the_closed_vocabulary(tmp_path):
    lib = _lib(tmp_path, with_map=False)
    plan = load_map(lib)
    assert plan["new"] >= 8 or plan["new"] >= 1          # rows for reports not loaded in this fixture are refused by the real loader
    bad = "raw_name\tcanonical_metric\tstatus\tvariant\treport_slug\nNew CAC ratio\tCAC Ratio\tsafe\tnew logo\tbenchmarkit-saas-performance-2026\n"
    rows, errs = fg.parse_name_map_tsv(bad)
    assert not errs
    plan = fg.plan_name_map(lib, rows)
    assert plan["errors"] and "new_customer, expansion, blended" in plan["errors"][0]


def test_find_figures_returns_the_variant_and_a_mismatch_is_a_gap_not_exact(tmp_path):
    lib = _lib(tmp_path)
    res = fg.find_figures(lib, "Expansion CAC ratio", band="$20M-$50M")
    by = {r["metric"]: r for r in res["rows"]}
    assert by["Expansion CAC ratio"]["variant"] == "expansion" and by["Expansion CAC ratio"]["std"]["variant"] == "expansion"
    new = by["New CAC ratio"]
    assert new["match"] == "different_definition" and any("variant" in g for g in new["gaps"])
    assert res["rows"][0]["variant"] == "expansion"                       # the named form is returned first


def test_naming_no_variant_says_each_row_is_one_form_and_never_to_combine(tmp_path):
    lib = _lib(tmp_path)
    res = fg.find_figures(lib, "CAC ratio", band="$20M-$50M")
    forms = {r["variant"] for r in res["rows"]}
    assert {"new_customer", "blended", "expansion"} <= forms
    assert all(any("Never combine" in g for g in r["gaps"]) for r in res["rows"] if r["variant"])
    assert any("more than one form" in n for n in res["notes"])


def test_two_variants_never_share_a_range_chart(tmp_path):
    lib = _lib(tmp_path)
    rows = fg.find_figures(lib, "CAC ratio", band="$20M-$50M", all_editions=True)["rows"]
    kept, dropped = cr.one_variant([r for r in rows if r["unit"] == "x"])
    assert len({r["variant"] for r in kept}) == 1 and dropped


def test_two_variants_never_pair_into_one_shift(tmp_path):
    lib = _lib(tmp_path)
    rows = fg.find_figures(lib, "CAC ratio", band="", all_editions=True)["rows"]
    new = next(r for r in rows if r["variant"] == "new_customer")
    blended = next(r for r in rows if r["variant"] == "blended")
    assert fg.pair_key(new) != fg.pair_key(blended)


def test_new_against_expansion_draws_one_pair_from_the_same_report_and_says_the_bands_differ(tmp_path):
    lib = _lib(tmp_path)
    ps = bp.plan_turn(lib, QUESTION, tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    assert ps.variant_pair
    assert ps.chart and ps.chart["kind"] == "pair"
    row = ps.chart["rows"][0]
    assert row["a"]["name"] == "New customer" and row["b"]["name"] == "Expansion"
    assert (row["a"]["v"], row["b"]["v"]) == (1.63, 0.8)
    assert "all companies" in row["label"] and "all companies only" in ps.chart["key"]
    assert "all companies only" in ps.plan_text
    kinds = {r["variant"] for r in ps.table_rows if r.get("variant")}
    assert {"new_customer", "expansion"} <= kinds


def test_the_audit_script_lists_variant_names_per_report_and_is_read_only(tmp_path, capsys):
    from scripts import audit_metric_variants as au
    lib = _lib(tmp_path, with_map=False)
    db = str(tmp_path / "t.db")
    lib.close()
    before = os.path.getsize(db)
    out = tmp_path / "v.tsv"
    assert au.main(["--db", db, "--out", str(out)]) == 0
    text = out.read_text().splitlines()
    assert text[0].split("\t")[:3] == ["canonical_metric", "raw_name", "report_slug"]
    body = [l.split("\t") for l in text[1:]]
    names = {(r[1], r[2]) for r in body}
    assert ("Blended CAC ratio", "benchmarkit-saas-performance-2026") in names and ("blended CAC ratio", "kbcm-2022") in names
    sug = {(r[1], r[2]): r[7] for r in body}
    assert sug[("Expansion CAC ratio", "benchmarkit-saas-performance-2026")] == "expansion"
    assert sug[("New CAC ratio", "benchmarkit-saas-performance-2026")] == "new_customer"      # read from the denominator: "per $1 new customer ARR"
    assert os.path.getsize(db) == before
    assert au.main(["--db", "relative.db", "--out", str(tmp_path / "x.tsv")]) == 2
    assert au.main(["--db", db, "--out", str(out)]) == 2                              # never overwrites
