"""SV4.2 (2026-11-30): report profiles, a sales-motion tag, variant denominator values, and ranges dated by their end.

The strings are the real ones from ask_questions id 121 (High Alpha's ARR growth, "Q2 2024 to Q2 2025" then "Q2 2026");
every publisher and figure is invented. Each test reaches the new behavior through what it does where it can, so it
fails on its own assertion against the old code."""
import importlib
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figures as fg  # noqa: E402
from linklib import standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402

G = "ARR growth rate"
NRR = "Net revenue retention"
REG = ("canonical_metric\tcard_url\tcontains\n"
       "ARR growth rate\thttps://c.example.test/g\tContains: arr growth\n"
       "Net revenue retention\thttps://c.example.test/n\tContains: NRR, net dollar retention\n"
       "CAC payback\thttps://c.example.test/c\tContains: cac payback\n")
BAND = "$5-20M"
HA = "High Alpha"
HDR = "dimension\traw_name\tstd_value\tstatus"


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    db.seed_metric_registry(rows)
    yield db
    db.close()


def load_slices(lib, body, header=HDR):
    rows, err = ss.parse_slice_tsv(header + "\n" + body)
    assert not err, err
    plan = ss.plan_slice_map_for_load(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_slice_map(plan["writes"])
    return plan


def nrr(report, seg, value, src, period="FY2098", year="2099", **kw):
    return fx.frow(metric=NRR, source=src, report=report, year=year, data_period=period, value=value, unit="%", band=BAND,
                   segment=seg, **kw)


def vals(out):
    return sorted(r["value"] for r in out["rows"])


# --- 4. a period printed as a range is dated by its end ------------------------------------------------------------

def g(rep, yr, per, value, den):
    return fx.frow(metric="ARR growth", source=HA, report=rep, year=str(yr), data_period=per, value=str(value), unit="%",
                   band=BAND, segment="All", statistic="median", denominator=den, basis="ARR")


def test_high_alpha_31_to_40_reads_a_one_year_span_not_two(lib):
    # id 121: the 2025 row's period is "Q2 2024 to Q2 2025" and the 2026 row's is "Q2 2026".
    rows = [dict(r) for r in (
        g("High Alpha 2025", 2025, "Q2 2024 to Q2 2025", 31, "percent of prior-year ARR"),
        g("High Alpha 2026", 2026, "Q2 2026", 40, "percent of prior-year ARR"))]
    fx.load_report(lib, "ha25", [g("High Alpha 2025", 2025, "Q2 2024 to Q2 2025", 31, "percent of prior-year ARR")])
    fx.load_report(lib, "ha26", [g("High Alpha 2026", 2026, "Q2 2026", 40, "percent of prior-year ARR")])
    found = fg.find_figures(lib, G, band=BAND, all_editions=True, limit=500)["rows"]
    for r in found:
        r["shift_window"] = (2025, 2026)
    out = fg.compute_shifts(found, lib.shift_rules())
    assert len(out["shifts"]) == 1, out
    line = out["shifts"][0]["line"]
    assert "1-year span" in line and "2-year" not in line, line
    assert rows            # (the literal rows above document the shape; the stored ones are what the lookup used)


def test_a_range_period_ends_in_its_end_part():
    # "Q2 2024 to 2025" ends in a bare year, which is read as December and is not precise enough to measure a span from.
    assert fg.period_end_month("Q2 2024 to 2025") == 2025 * 12 + 12
    assert fg.period_is_precise("Q2 2024 to 2025") is False
    assert fg.period_is_precise("Q2 2024 to Q2 2025") is True
    assert fg.period_end_month("Q2 2024 to Q2 2025") == 2025 * 12 + 6
    # an ISO date and a month-year are not ranges
    assert fg.period_end_month("2026-05-09") == 2026 * 12 + 5
    assert fg.period_end_month("12 months ending Mar 2023") == 2023 * 12 + 3


def test_ranges_order_by_their_end_year():
    a = {"report_year": "2026", "data_period": "Q2 2024 to Q2 2026", "report_slug": "a"}
    b = {"report_year": "2026", "data_period": "Q2 2025", "report_slug": "b"}
    assert fg._edition_order(a) > fg._edition_order(b)       # the first year alone would put a (2024) behind b (2025)


def test_a_short_range_pair_is_still_dropped_by_the_nine_month_floor(lib):
    # (a guard: #825 already dated the month by its end, so this holds on the old code too)
    fx.load_report(lib, "a", [g("High Alpha 2025", 2025, "Q2 2024 to Q4 2025", 31, "percent of prior-year ARR")])
    fx.load_report(lib, "b", [g("High Alpha 2026", 2026, "Q2 2025 to Q1 2026", 40, "percent of prior-year ARR")])
    found = fg.find_figures(lib, G, band=BAND, all_editions=True, limit=500)["rows"]
    out = fg.compute_shifts(found, lib.shift_rules())
    assert not out["shifts"]
    assert any("span under 9 months" in str(v) for v in (out.get("unpaired") or {}).keys()) or "span under 9 months" in str(out)


# --- 1. report profiles ----------------------------------------------------------------------------------------------

PROFILE_PUBLIC = "cohort\t@report\tpublic\tsafe\tpub-index\n"


def _slices(lib, body):
    return load_slices(lib, body, HDR + "\treport_slug")


def test_a_profile_row_tags_every_row_of_its_report_and_lists_the_inherited_dimension(lib):
    fx.load_report(lib, "pub-index", [nrr("Index 2099", "All", "120", "Index Co"), nrr("Index 2099", "Large", "130", "Index Co")])
    _slices(lib, PROFILE_PUBLIC)
    rows = fg.find_figures(lib, NRR, all_editions=True, limit=50)["rows"]
    assert rows and all(r["std"]["cohort"] == "public" for r in rows)
    assert all(r["std"]["from_profile"] == ["cohort"] for r in rows)


def test_a_rows_own_tag_wins_over_its_reports_profile_on_the_same_dimension(lib):
    fx.load_report(lib, "pub-index", [nrr("Index 2099", "Top performers", "150", "Index Co"), nrr("Index 2099", "All", "120", "Index Co")])
    _slices(lib, PROFILE_PUBLIC + "cohort\tTop performers\tperformance_tier\tsafe\t\n")
    rows = {r["segment"]: r for r in fg.find_figures(lib, NRR, all_editions=True, limit=50)["rows"]}
    assert rows["Top performers"]["std"]["cohort"] == "performance_tier"
    assert rows["Top performers"]["std"]["from_profile"] == []
    assert rows["All"]["std"]["cohort"] == "public" and rows["All"]["std"]["from_profile"] == ["cohort"]


def test_a_name_map_cohort_is_also_the_rows_own_tag(lib):
    fx.load_report(lib, "pub-index", [nrr("Index 2099", "All", "120", "Index Co")])
    _slices(lib, PROFILE_PUBLIC)
    rows_, err = fg.parse_name_map_tsv("raw_name\tcanonical_metric\tstatus\tcohort\n" + NRR + "\t" + NRR + "\tsafe\ts1_ipo\n")
    assert not err, err
    lib.apply_name_map(fg.plan_name_map(lib, rows_)["writes"])
    r = fg.find_figures(lib, NRR, all_editions=True, limit=50)["rows"][0]
    assert r["std"]["cohort"] == "s1_ipo" and "cohort" not in r["std"]["from_profile"]


def test_a_public_profile_leaves_the_report_out_and_a_question_about_public_companies_brings_it_back(lib):
    fx.load_report(lib, "all", [nrr("Alpha 2099", "All", "104", "Alpha")])
    fx.load_report(lib, "pub-index", [nrr("Index 2099", "All", "120", "Index Co")])
    _slices(lib, PROFILE_PUBLIC)
    plain = fg.find_figures(lib, NRR, population_text="typical NRR")
    assert vals(plain) == ["104"] and plain["population_left_out"]["counts"] == {"public": 1}
    assert vals(fg.find_figures(lib, NRR, population_text="NRR for public companies")) == ["104", "120"]


def test_a_motion_profile_describes_the_sample_and_never_excludes_it(lib):
    fx.load_report(lib, "all", [nrr("Alpha 2099", "All", "104", "Alpha")])
    fx.load_report(lib, "slg-survey", [nrr("SLG Survey 2099", "All", "99", "SLG Co")])
    _slices(lib, "motion\t@report\tslg\tsafe\tslg-survey\n")
    out = fg.find_figures(lib, NRR, population_text="typical NRR")
    assert vals(out) == ["104", "99"]
    assert [r["std"]["motion"] for r in out["rows"] if r["report_slug"] == "slg-survey"] == ["slg"]


@pytest.mark.parametrize("dim,value", [("pricing", "usage"), ("employees", "51-200"), ("stage", "late"), ("deal_size", "$100k+")])
def test_a_profile_on_a_non_defining_dimension_never_excludes(lib, dim, value):
    fx.load_report(lib, "all", [nrr("Alpha 2099", "All", "104", "Alpha")])
    fx.load_report(lib, "prof", [nrr("Prof 2099", "All", "99", "Prof Co")])
    _slices(lib, f"{dim}\t@report\t{value}\tsafe\tprof\n")
    assert vals(fg.find_figures(lib, NRR, population_text="typical NRR")) == ["104", "99"]


@pytest.mark.parametrize("dim,value", [("market", "b2c"), ("ai_role", "core"), ("entity", "illustrative")])
def test_a_profile_on_a_defining_dimension_excludes_like_a_row_tag(lib, dim, value):
    fx.load_report(lib, "all", [nrr("Alpha 2099", "All", "104", "Alpha")])
    fx.load_report(lib, "prof", [nrr("Prof 2099", "All", "99", "Prof Co")])
    _slices(lib, f"{dim}\t@report\t{value}\tsafe\tprof\n")
    assert vals(fg.find_figures(lib, NRR, population_text="typical NRR")) == ["104"]


def test_a_row_tagged_plg_is_out_by_default_and_kept_when_plg_is_named(lib):
    fx.load_report(lib, "all", [nrr("Alpha 2099", "All", "104", "Alpha")])
    fx.load_report(lib, "survey", [nrr("Survey 2099", "Product-led", "93", "Survey Co"), nrr("Survey 2099", "All", "99", "Survey Co")])
    _slices(lib, "motion\t@report\tslg\tsafe\tsurvey\nmotion\tProduct-led\tplg\tsafe\t\n")
    plain = fg.find_figures(lib, NRR, population_text="typical NRR")
    assert vals(plain) == ["104", "99"] and plain["population_left_out"]["counts"] == {"sales-motion": 1}
    for ask in ("NRR for PLG companies", "NRR for product-led companies", "NRR for self-serve"):
        assert vals(fg.find_figures(lib, NRR, population_text=ask)) == ["104", "93", "99"], ask


def test_profile_tags_never_make_a_row_look_tagged_for_the_segment_key(lib):
    fx.load_report(lib, "p", [nrr("P 2099", "Enterprise", "99", "P Co")])
    _slices(lib, "motion\t@report\tslg\tsafe\tp\nstage\t@report\tgrowth\tsafe\tp\n")
    r = fg.find_figures(lib, NRR, all_editions=True, limit=50)["rows"][0]
    assert sorted(r["std"]["from_profile"]) == ["motion", "stage"]
    assert fg.key_segment(r, True) == ""          # inherited tags alone do not keep the printed segment in the key


# --- the loader ------------------------------------------------------------------------------------------------------

def test_the_loader_refuses_a_profile_without_a_report_slug():
    rows, err = ss.parse_slice_tsv(HDR + "\n" + "cohort\t@report\tpublic\tsafe\n")
    assert err and "report_slug" in " ".join(err)
    rows, err = ss.parse_slice_tsv(HDR + "\treport_slug\ncohort\t@report\tpublic\tsafe\t\n")
    assert err and "report_slug" in " ".join(err)


def test_the_loader_refuses_values_off_each_list_and_dimensions_a_profile_cannot_set():
    for body in ("motion\t@report\tboth\tsafe\tr\n", "cohort\t@report\tprivate\tsafe\tr\n"):
        rows, err = ss.parse_slice_tsv(HDR + "\treport_slug\n" + body)
        assert err and "is not one of" in " ".join(err), body
    for body in ("denominator\t@report\tmonths\tsafe\tr\n", "rate_period\t@report\tannual\tsafe\tr\n"):
        rows, err = ss.parse_slice_tsv(HDR + "\treport_slug\n" + body)
        assert err and "profile" in " ".join(err), body
    rows, err = ss.parse_slice_tsv(HDR + "\treport_slug\ncohort\t@report\t\tdecision\tr\n")
    assert err and "safe" in " ".join(err)


def test_the_preview_counts_profile_rows_separately_and_an_unknown_report_is_an_error(lib):
    fx.load_report(lib, "pub-index", [nrr("Index 2099", "All", "120", "Index Co")])
    rows, err = ss.parse_slice_tsv(HDR + "\treport_slug\n" + PROFILE_PUBLIC + "market\tB2C\tb2c\tsafe\t\ncohort\t@report\tpublic\tsafe\tnope\n")
    assert not err
    plan = ss.plan_slice_map(lib, rows)
    assert plan["profiles"] == 2 and plan["new"] == 2 and len(plan["errors"]) == 1 and "nope" in plan["errors"][0]


def test_a_profile_round_trips_through_the_export(lib):
    fx.load_report(lib, "pub-index", [nrr("Index 2099", "All", "120", "Index Co")])
    _slices(lib, PROFILE_PUBLIC)
    out = ss.export_slice_map_tsv(lib)
    assert "cohort\t@report\tpublic\tsafe\tpub-index" in out
    rows, err = ss.parse_slice_tsv(out)
    assert not err and ss.plan_slice_map(lib, rows)["unchanged"] == 1


# --- 3. variant denominators -----------------------------------------------------------------------------------------

NEW_DENOMS = ("months_gm_adjusted", "pct_subscription_revenue", "pct_prior_revenue_forward", "revenue_per_fte",
              "points_fcf", "points_ebitda", "points_fcf_or_ebitda")


def test_every_new_denominator_value_loads_and_motion_is_a_dimension():
    body = "".join(f"denominator\tword {i}\t{v}\tsafe\n" for i, v in enumerate(NEW_DENOMS)) + "motion\tsales-led\tslg\tsafe\n"
    rows, err = ss.parse_slice_tsv(HDR + "\n" + body)
    assert not err, err
    assert len(rows) == len(NEW_DENOMS) + 1


PLAIN = ("months", "pct_revenue", "pct_prior_revenue", "dollars_per_fte", "points")
PAIRS = [("months_gm_adjusted", "months"), ("pct_subscription_revenue", "pct_revenue"),
         ("pct_prior_revenue_forward", "pct_prior_revenue"), ("revenue_per_fte", "dollars_per_fte"),
         ("points_fcf", "points"), ("points_ebitda", "points"), ("points_fcf_or_ebitda", "points"),
         ("points_fcf", "points_ebitda"), ("points_fcf_or_ebitda", "points_fcf")]


@pytest.mark.parametrize("variant,plain", PAIRS)
def test_a_variant_denominator_never_pairs_with_its_plain_form(lib, variant, plain):
    load_slices(lib, f"denominator\tvariant wording\t{variant}\tsafe\ndenominator\tplain wording\t{plain}\tsafe\n")
    m = "Rule of 40"
    def row(rep, yr, per, v, den):
        return fx.frow(metric=m, source="Pub", report=rep, year=str(yr), data_period=per, value=str(v), unit="%", band=BAND,
                       segment="All", denominator=den)
    fx.load_report(lib, "p24", [row("Pub 2024", 2024, "Q2 2024", 30, "plain wording")])
    fx.load_report(lib, "p26", [row("Pub 2026", 2026, "Q2 2026", 45, "variant wording")])
    found = fg.find_figures(lib, m, band=BAND, all_editions=True, limit=50)["rows"]
    assert {r["std"]["denominator"] for r in found} == {variant, plain}
    out = fg.compute_shifts(found, lib.shift_rules())
    assert not out["shifts"], [s["line"] for s in out["shifts"]]


# --- sample note -------------------------------------------------------------------------------------------------------

def test_sample_note_saves_collapses_spacing_and_reads_back(lib):
    fx.load_report(lib, "r", [nrr("R 2099", "All", "100", "R Co")])
    assert lib.set_report_sample_note("r", "  Public   cloud companies. ") is True
    assert lib.get_benchmark_report("r")["sample_note"] == "Public cloud companies."
    assert lib.set_report_sample_note("r", "") is True and not lib.get_benchmark_report("r")["sample_note"]
    assert lib.set_report_sample_note("nope", "x") is False


def test_sample_note_over_its_max_is_refused_naming_the_limit_and_writes_nothing(lib):
    fx.load_report(lib, "r", [nrr("R 2099", "All", "100", "R Co")])
    lib.set_report_sample_note("r", "kept")
    with pytest.raises(ValueError) as e:
        lib.set_report_sample_note("r", "x" * (Library.SAMPLE_NOTE_MAX + 1))
    assert str(Library.SAMPLE_NOTE_MAX) in str(e.value) or f"{Library.SAMPLE_NOTE_MAX:,}" in str(e.value)
    assert lib.get_benchmark_report("r")["sample_note"] == "kept"


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SAVE_TOKEN", "savetok")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    lib = appmod._lib()
    try:
        fx.load_report(lib, "r", [nrr("R 2099", "All", "100", "R Co")])
    finally:
        lib.close()
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    yield appmod, c


def _form(**over):
    base = {"source": "R Co", "report": "R 2099", "report_year": "2099", "landing_url": "", "cited_source": "",
            "cited_source_metric": "", "series_override": "", "kind": "benchmark", "sample_note": ""}
    base.update(over)
    return base


def test_the_edit_page_saves_a_sample_note_and_shows_amber_past_the_target(env):
    appmod, c = env
    note = "w" * (Library.SAMPLE_NOTE_TARGET + 10)
    r = c.post("/admin/fpa-buddy/figures/r/edit", data=_form(sample_note=note))
    assert r.status_code == 200 and "Sample note" in r.text
    assert f'value="{note}"' in r.text
    assert re.search(r'id="rf-sample-budget" class="char-budget char-budget-warn"', r.text)
    lib = appmod._lib()
    try:
        assert lib.get_benchmark_report("r")["sample_note"] == note
    finally:
        lib.close()


def test_the_edit_page_refuses_an_over_max_note_saves_nothing_and_names_the_limit(env):
    appmod, c = env
    r = c.post("/admin/fpa-buddy/figures/r/edit", data=_form(source="Changed Co", sample_note="x" * (Library.SAMPLE_NOTE_MAX + 5)))
    assert r.status_code == 400 and str(Library.SAMPLE_NOTE_MAX) in r.text
    lib = appmod._lib()
    try:
        rep = lib.get_benchmark_report("r")
        assert not rep["sample_note"] and rep["source"] == "R Co"          # the whole save was refused, not half of it
    finally:
        lib.close()


def test_the_audit_counts_rows_that_inherited_a_profile_tag(lib, tmp_path):
    import csv
    from scripts import audit_benchmark_alignment as aud
    fx.load_report(lib, "pub-index", [nrr("Index 2099", "All", "120", "Index Co"), nrr("Index 2099", "Large", "130", "Index Co")])
    fx.load_report(lib, "plain", [nrr("Plain 2099", "All", "104", "Plain Co")])
    _slices(lib, PROFILE_PUBLIC)
    lib.conn.commit()
    out = tmp_path / "audit"
    aud.main(["--db", str(lib.path if hasattr(lib, "path") else tmp_path / "t.db"), "--out-dir", str(out)])
    rows = {r["report_slug"]: r for r in csv.DictReader(open(out / "standard_view.csv"))}
    assert rows["pub-index"]["from_profile"] == "2" and rows["plain"]["from_profile"] == "0"
