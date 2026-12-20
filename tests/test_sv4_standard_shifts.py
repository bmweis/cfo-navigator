"""SV4 (2026-11-30): shifts read the standard view, per-level shifts, and the population fixes (every pricing value out,
infrastructure, ai_role, entity). Strings are the real ones from ask_questions ids 115 and 118 (High Alpha's renamed
ARR growth metric, Jurassic's per-seat NRR row); every publisher figure is invented."""
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figures as fg  # noqa: E402
from linklib import standard_slices as ss  # noqa: E402
from linklib import table_render as tr  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402

G = "ARR growth rate"
NRR = "Net revenue retention"
REG = ("canonical_metric\tcard_url\tcontains\n"
       "ARR growth rate\thttps://c.example.test/g\tContains: arr growth\n"
       "Net revenue retention\thttps://c.example.test/n\tContains: NRR, net dollar retention\n")
BAND = "$5-20M"
HA = "High Alpha"


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    db.seed_metric_registry(rows)
    yield db
    db.close()


def load_name_map(lib, text):
    rows, err = fg.parse_name_map_tsv(text)
    assert not err, err
    plan = fg.plan_name_map(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_name_map(plan["writes"])


def load_slices(lib, text):
    rows, err = ss.parse_slice_tsv(text)
    assert not err, err
    plan = ss.plan_slice_map(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_slice_map(plan["writes"])


def g(rep, yr, per, value, name="ARR growth", stat="median", band=BAND, seg="All", src=HA, metric=G):
    return fx.frow(metric=name or metric, source=src, report=rep, year=str(yr), data_period=per, value=str(value), unit="%",
                   band=band, segment=seg, statistic=stat, denominator="percent year over year", basis="ARR")


def lookup(lib, metric=G, band=BAND, window=None, text=None):
    res = fg.find_figures(lib, metric, band=band, all_editions=True, recent_window=True, limit=500)
    rows = res["rows"]
    if window:
        for r in rows:
            r["shift_window"] = window
    return rows


def compute(lib, rows):
    return fg.compute_shifts(rows, lib.shift_rules())


def seed_ha(lib, name_2025="year-over-year ARR growth"):
    load_name_map(lib, f"raw_name\tcanonical_metric\tstatus\n{name_2025}\t{G}\tsafe\n")
    fx.load_report(lib, "ha24", [g("High Alpha 2024", 2024, "Q2 2024", 30)])
    fx.load_report(lib, "ha25", [g("High Alpha 2025", 2025, "Q2 2025", 31, name=name_2025)])
    fx.load_report(lib, "ha26", [g("High Alpha 2026", 2026, "Q2 2026", 40)])


WINDOW = (2025, 2026)


# --- 1. the shift key reads the standard view ---------------------------------------------------------------------

def test_a_renamed_metric_pairs_through_the_standard_view(lib):
    seed_ha(lib)
    rows = lookup(lib, window=WINDOW)
    assert all(r["std"]["metric"] == G for r in rows) and len(rows) == 3
    out = compute(lib, rows)
    assert len(out["shifts"]) == 1
    sh = out["shifts"][0]
    assert (sh["from"]["period"], sh["to"]["period"]) == ("Q2 2025", "Q2 2026"), sh["line"]
    assert sh["from"]["value"] == "31" and sh["to"]["value"] == "40" and sh["delta"] == 9
    assert "1-year span" in sh["line"], sh["line"]


def test_under_the_printed_name_the_renamed_edition_never_paired(lib):
    """The contrast: with no standard view (unstamped rows) the 2025 edition prints under another name and is skipped, so
    the line runs Q2 2024 to Q2 2026 (a 2-year span), as in ask_questions id 115."""
    seed_ha(lib)
    rows = lookup(lib, window=WINDOW)
    for r in rows:
        r.pop("std")
    out = compute(lib, rows)
    assert [(s["from"]["period"], s["to"]["period"]) for s in out["shifts"]] == [("Q2 2024", "Q2 2026")], out


def test_unstamped_rows_pair_exactly_as_before(lib):
    fx.load_report(lib, "ha25", [g("High Alpha 2025", 2025, "Q2 2025", 31)])
    fx.load_report(lib, "ha26", [g("High Alpha 2026", 2026, "Q2 2026", 40)])
    stamped = compute(lib, lookup(lib, window=WINDOW))
    rows = lookup(lib, window=WINDOW)
    for r in rows:
        r.pop("std")
    assert [s["line"] for s in compute(lib, rows)["shifts"]] == [s["line"] for s in stamped["shifts"]]
    assert len(stamped["shifts"]) == 1


def test_a_stamped_row_never_pairs_with_an_unstamped_one(lib):
    fx.load_report(lib, "ha25", [g("High Alpha 2025", 2025, "Q2 2025", 31)])
    fx.load_report(lib, "ha26", [g("High Alpha 2026", 2026, "Q2 2026", 40)])
    rows = lookup(lib, window=WINDOW)
    old = next(r for r in rows if r["report_year"] == "2025")
    old.pop("std")
    assert fg.pair_key(old) != fg.pair_key(next(r for r in rows if r is not old))
    out = compute(lib, rows)
    assert out["shifts"] == []


def test_pair_key_separates_the_standard_dimensions(lib):
    fx.load_report(lib, "a", [g("A 2026", 2026, "Q2 2026", 40, seg="Usage-based")])
    fx.load_report(lib, "b", [g("B 2026", 2026, "Q2 2026", 41, seg="Hybrid")])
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\npricing\tUsage-based\tusage\tsafe\npricing\tHybrid\thybrid\tsafe\n")
    rows = lookup(lib)
    assert len({fg.pair_key(r) for r in rows}) == 2


# --- 2. per-level shifts ------------------------------------------------------------------------------------------

def levels(lib, med=(30, 35), top=(46, 42), name="ARR growth"):
    fx.load_report(lib, "p25", [g("High Alpha 2025", 2025, "Q2 2025", med[0]), g("High Alpha 2025", 2025, "Q2 2025", top[0], stat="top quartile")])
    fx.load_report(lib, "p26", [g("High Alpha 2026", 2026, "Q2 2026", med[1]), g("High Alpha 2026", 2026, "Q2 2026", top[1], stat="top quartile")])
    return compute(lib, lookup(lib, window=WINDOW))


def test_levels_never_pair_across_each_other(lib):
    fx.load_report(lib, "p25", [g("High Alpha 2025", 2025, "Q2 2025", 30)])
    fx.load_report(lib, "p26", [g("High Alpha 2026", 2026, "Q2 2026", 40, stat="top quartile")])
    out = compute(lib, lookup(lib, window=WINDOW))
    assert out["shifts"] == []


def test_every_line_carries_its_level(lib):
    out = levels(lib)
    by_level = {s["level"] for s in out["shifts"] if not s.get("divergence")}
    assert by_level == {"typical", "strong"}


def test_typical_and_strong_moving_opposite_ways_make_one_divergence_line(lib):
    out = levels(lib)
    div = [s for s in out["shifts"] if s.get("divergence")]
    assert len(div) == 1
    line = div[0]["line"].lower()
    assert "median rose 5 points while top quartile fell 4" in line and "high alpha" in line and "q2 2025 to q2 2026" in line
    assert div[0]["level"] == "typical" and div[0]["other_level"] == "strong"


def test_same_direction_makes_no_divergence_line(lib):
    out = levels(lib, med=(30, 35), top=(45, 51))
    assert not [s for s in out["shifts"] if s.get("divergence")]


def test_the_divergence_line_replaces_the_typical_line_and_the_level_line_stays_out_unless_asked(lib):
    out = levels(lib)
    chosen, note = fg.rank_shifts(out["shifts"], 4, text="how has arr growth changed", wants=fg.statistic_wants("how has arr growth changed"))
    assert [bool(s.get("divergence")) for s in chosen] == [True]
    assert note["quartile_left_out"] == 1
    asked = "how has top quartile arr growth changed"
    chosen, _ = fg.rank_shifts(out["shifts"], 4, text=asked, quartile_asked=bool(fg.QUARTILE_ASK.search(asked)),
                               levels_asked=fg.asked_levels(asked), wants=fg.statistic_wants(asked))
    assert {s["level"] for s in chosen} == {"typical", "strong"} and not any(s.get("divergence") for s in chosen)


def test_asked_levels_reads_the_pulse_words():
    assert fg.asked_levels("what do laggards see") == {"weak"} or "weak" in fg.asked_levels("what do laggards see")
    assert fg.asked_levels("elite growth") == {"elite"}
    assert fg.asked_levels("what is typical growth") == set()
    assert fg.asked_levels("show the quartiles") == {"strong", "weak"}
    assert fg.asks_for_tiers("bottom quartile growth") is False       # the performance-tier population is not pulled in


def test_level_lines_respect_the_cap(lib):
    out = levels(lib)
    many = [dict(out["shifts"][0], line=f"Metric {i}: line {i}", metric=f"Metric {i}", divergence=False,
                 covered_by_divergence=False, level="typical", statistic="median") for i in range(9)]
    chosen, note = fg.rank_shifts(many + out["shifts"], 4, text="")
    assert len(chosen) == 4 and note["over_cap"] >= 1


def test_the_level_is_stored_in_the_prestep_log(lib):
    from linklib import benchmark_prestep as bp
    out = levels(lib)
    entry = bp.shift_log_entry(out["shifts"][0])
    assert entry["level"] in ("typical", "strong")
    div = next(s for s in out["shifts"] if s.get("divergence"))
    assert bp.shift_log_entry(div)["divergence"] is True
    assert not bp.same_shift(div, next(s for s in out["shifts"] if s.get("covered_by_divergence")))


# --- 3. pricing: every value is out of the default ----------------------------------------------------------------

PRICING = ("dimension\traw_name\tstd_value\tstatus\n"
           "pricing\tPer-seat pricing\tper_seat\tsafe\n"
           "pricing\tSubscription\tsubscription\tsafe\n"
           "pricing\tUsage-based\tusage\tsafe\n"
           "pricing\tHybrid\thybrid\tsafe\n")


def nrr(rep, seg, value, src="Jurassic Capital", yr="2026"):
    return fx.frow(metric=NRR, source=src, report=rep, year=yr, segment=seg, value=value, unit="%", band=BAND,
                   data_period="FY2025", statistic="median", denominator="percent of prior ARR")


def test_jurassic_per_seat_row_is_out_by_default_and_kept_when_named(lib):
    load_slices(lib, PRICING)
    fx.load_report(lib, "all", [nrr("Alpha 2026", "All", "104", src="Alpha")])
    fx.load_report(lib, "ps", [nrr("Jurassic 2026", "Per-seat pricing", "98")])
    plain = fg.find_figures(lib, NRR, population_text="What is typical net revenue retention?")
    assert [r["value"] for r in plain["rows"]] == ["104"]
    assert plain["population_left_out"]["counts"] == {"pricing-model": 1}
    named = fg.find_figures(lib, NRR, population_text="What is NRR for per-seat pricing companies?")
    assert sorted(r["value"] for r in named["rows"]) == ["104", "98"]


@pytest.mark.parametrize("seg,ask", [("Per-seat pricing", "per-seat"), ("Subscription", "subscription pricing"),
                                     ("Usage-based", "usage-based"), ("Hybrid", "hybrid pricing")])
def test_every_pricing_value_is_out_and_kept_when_named(lib, seg, ask):
    load_slices(lib, PRICING)
    fx.load_report(lib, "all", [nrr("Alpha 2026", "All", "104", src="Alpha")])
    fx.load_report(lib, "p", [nrr("P 2026", seg, "98", src="P")])
    assert [r["value"] for r in fg.find_figures(lib, NRR, population_text="typical NRR")["rows"]] == ["104"]
    assert len(fg.find_figures(lib, NRR, population_text=f"NRR for {ask}")["rows"]) == 2


# --- 4. infrastructure, ai_role ----------------------------------------------------------------------------------

def test_infrastructure_market_is_out_by_default_and_kept_when_named(lib):
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nmarket\tAI infrastructure providers\tinfrastructure\tsafe\n")
    fx.load_report(lib, "all", [nrr("Alpha 2026", "All", "104", src="Alpha")])
    fx.load_report(lib, "inf", [nrr("Beta 2026", "AI infrastructure providers", "140", src="Beta")])
    plain = fg.find_figures(lib, NRR, population_text="typical NRR")
    assert [r["value"] for r in plain["rows"]] == ["104"] and plain["population_left_out"]["counts"] == {"infrastructure": 1}
    for ask in ("NRR for AI infrastructure companies", "NRR for GPU clouds", "NRR for model providers", "NRR for cloud infrastructure"):
        assert len(fg.find_figures(lib, NRR, population_text=ask)["rows"]) == 2, ask


def test_ai_role_is_out_by_default_and_kept_when_named(lib):
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nai_role\tAI-native companies\tcore\tsafe\nai_role\tAI-enabled companies\tsupporting\tsafe\n")
    fx.load_report(lib, "all", [nrr("Alpha 2026", "All", "104", src="Alpha")])
    fx.load_report(lib, "core", [nrr("Beta 2026", "AI-native companies", "140", src="Beta")])
    fx.load_report(lib, "sup", [nrr("Gamma 2026", "AI-enabled companies", "120", src="Gamma")])
    assert [r["value"] for r in fg.find_figures(lib, NRR, population_text="typical NRR")["rows"]] == ["104"]
    # 2026-12: naming an AI group brings the comparison groups of the split too (the AI spread), so both questions keep all three.
    assert sorted(r["value"] for r in fg.find_figures(lib, NRR, population_text="NRR for AI-native companies")["rows"]) == ["104", "120", "140"]
    assert sorted(r["value"] for r in fg.find_figures(lib, NRR, population_text="NRR for AI as a feature")["rows"]) == ["104", "120", "140"]


# --- 5. entity ----------------------------------------------------------------------------------------------------

ENTITY = ("dimension\traw_name\tstd_value\tstatus\n"
          "cohort\tS-1 / IPO companies\ts1_ipo\tsafe\n"
          "entity\tAcme Example Co\tillustrative\tsafe\n")


def company_slices(names):
    out = ENTITY
    for n in names:
        out += f"cohort\t{n}\ts1_ipo\tsafe\nentity\t{n}\tsingle_company\tsafe\n"
    return out


def test_an_illustrative_company_is_never_shown_even_when_asked(lib):
    load_slices(lib, ENTITY)
    fx.load_report(lib, "all", [nrr("Alpha 2026", "All", "104", src="Alpha")])
    fx.load_report(lib, "ill", [nrr("Beta 2026", "Acme Example Co", "199", src="Beta")])
    for ask in ("typical NRR", "NRR for Acme Example Co", "show the illustrative example"):
        res = fg.find_figures(lib, NRR, population_text=ask, include_illustrative=True)
        assert [r["value"] for r in res["rows"]] == ["104"], ask
    assert "Acme Example Co" not in str(fg.population_clause(res["population_left_out"]["counts"]))


def test_a_single_company_is_kept_when_the_company_is_named(lib):
    load_slices(lib, company_slices(["Atlassian"]))
    fx.load_report(lib, "all", [nrr("Alpha 2026", "All", "104", src="Alpha")])
    fx.load_report(lib, "co", [nrr("Beta 2026", "Atlassian", "130", src="Beta")])
    assert [r["value"] for r in fg.find_figures(lib, NRR, population_text="typical NRR")["rows"]] == ["104"]
    named = fg.find_figures(lib, NRR, population_text="What is Atlassian's NRR?")
    assert sorted(r["value"] for r in named["rows"]) == ["104", "130"]


def test_company_rows_come_in_with_their_group_capped_at_five_and_sorted_after_the_aggregate(lib):
    names = [f"Company {c}" for c in "GFEDCBA"]
    load_slices(lib, company_slices(names))
    fx.load_report(lib, "ipo", [nrr("Gamma 2026", "S-1 / IPO companies", "111", src="Gamma")])
    for i, n in enumerate(names):
        fx.load_report(lib, f"c{i}", [nrr(f"Co{i} 2026", n, str(120 + i), src=f"Pub{i}")])
    res = fg.find_figures(lib, NRR, population_text="What was NRR at IPO?")
    rows = res["rows"]
    assert rows[0]["segment"] == "S-1 / IPO companies"                     # the group's aggregate first
    comp = [r["segment"] for r in rows[1:]]
    assert len(comp) == fg.COMPANY_ROW_CAP == 5
    assert comp == sorted(comp)                                            # same edition: sorted by source, one report each
    assert {r["segment"] for r in rows[1:]} == {f"Company {c}" for c in "ABCDE"}   # the cap keeps the first five BY NAME
    assert res["population_left_out"]["counts"] == {"single-company": 2}
    # a plain question shows none of them
    plain = fg.find_figures(lib, NRR, population_text="typical NRR")
    assert plain["rows"] == [] or all(not fg.is_company_row(r) for r in plain["rows"])


def test_the_segment_column_names_the_company(lib):
    load_slices(lib, company_slices(["Atlassian"]))
    fx.load_report(lib, "ipo", [nrr("Gamma 2026", "S-1 / IPO companies", "111", src="Gamma")])
    fx.load_report(lib, "co", [nrr("Beta 2026", "Atlassian", "130", src="Beta")])
    rows = fg.find_figures(lib, NRR, population_text="What was NRR at IPO?")["rows"]
    assert {tr._segment_text(r) for r in rows} == {"S-1 / IPO companies", "Atlassian"}
    ranked = sorted(rows, key=tr._hygiene_rank)
    assert ranked[-1]["segment"] == "Atlassian" and tr._hygiene_rank(ranked[-1])[2] == 1


def test_a_companys_shift_pairs_only_with_itself(lib):
    load_slices(lib, company_slices(["Atlassian", "Stripe"]))
    rows_a = [g("Beta 2025", 2025, "Q2 2025", 30, seg="Atlassian", src="Beta"), g("Beta 2026", 2026, "Q2 2026", 40, seg="Atlassian", src="Beta")]
    rows_s = [g("Beta 2025", 2025, "Q2 2025", 60, seg="Stripe", src="Beta"), g("Beta 2026", 2026, "Q2 2026", 70, seg="Stripe", src="Beta")]
    fx.load_report(lib, "b25", [rows_a[0], rows_s[0]])
    fx.load_report(lib, "b26", [rows_a[1], rows_s[1]])
    out = compute(lib, lookup(lib, window=WINDOW))
    pairs = sorted((s["segment"], s["from"]["value"], s["to"]["value"]) for s in out["shifts"])
    assert pairs == [("Atlassian", "30", "40"), ("Stripe", "60", "70")]


# --- 6. the deprecated cohort single_company alias ---------------------------------------------------------------

ALIAS = "dimension\traw_name\tstd_value\tstatus\ncohort\tAtlassian\tsingle_company\tsafe\n"


def test_the_alias_behaves_exactly_like_entity_single_company(lib):
    load_slices(lib, ALIAS)
    fx.load_report(lib, "all", [nrr("Alpha 2026", "All", "104", src="Alpha")])
    fx.load_report(lib, "co", [nrr("Beta 2026", "Atlassian", "130", src="Beta")])
    row = next(r for r in fg.find_figures(lib, NRR, population_text="Atlassian NRR")["rows"] if r["segment"] == "Atlassian")
    assert row["std"]["entity"] == "single_company" and fg.is_company_row(row)
    assert [r["value"] for r in fg.find_figures(lib, NRR, population_text="typical NRR")["rows"]] == ["104"]
    assert len(fg.find_figures(lib, NRR, population_text="What is Atlassian's NRR?")["rows"]) == 2


def test_a_new_load_of_the_alias_is_refused_and_names_entity(lib):
    rows, err = ss.parse_slice_tsv(ALIAS)
    assert not err
    errs = ss.plan_slice_map_for_load(lib, rows)["errors"]
    assert errs and "entity" in errs[0] and "deprecated" in errs[0]
    # the plain planner still accepts it (an export round trip, and every pre-SV4 caller)
    assert not ss.plan_slice_map(lib, rows)["errors"]


def test_an_unchanged_stored_alias_row_loads_back_and_is_counted(lib):
    load_slices(lib, ALIAS)
    assert ss.deprecated_alias_count(lib) == 1
    rows, _ = ss.parse_slice_tsv(ss.export_slice_map_tsv(lib))
    assert ss.plan_slice_map_for_load(lib, rows)["errors"] == []
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nentity\tAtlassian\tsingle_company\tsafe\ncohort\tAtlassian\tpublic\tsafe\n")
    assert ss.deprecated_alias_count(lib) == 0


def test_entity_and_ai_role_load_through_the_preview_and_the_figures_page_shows_the_alias_count(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SAVE_TOKEN", "savetok")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    lb = appmod._lib()
    try:
        load_slices(lb, ALIAS)
    finally:
        lb.close()
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    page = c.get("/admin/fpa-buddy/figures").text
    assert "deprecated cohort single_company value: <strong>1</strong>" in page
    assert "<code>ai_role</code> (core, supporting, none = non-AI)" in page and "infrastructure" in page
    bad = c.post("/admin/fpa-buddy/figures/slice-map-preview",
                 files={"tsv": ("s.tsv", "dimension\traw_name\tstd_value\tstatus\ncohort\tStripe\tsingle_company\tsafe\n", "text/tab-separated-values")})
    assert bad.status_code == 400 and "entity" in bad.text
    ok = c.post("/admin/fpa-buddy/figures/slice-map-preview",
                files={"tsv": ("s.tsv", "dimension\traw_name\tstd_value\tstatus\nentity\tStripe\tsingle_company\tsafe\nai_role\tAI-native\tcore\tsafe\n", "text/tab-separated-values")})
    assert ok.status_code == 200
