"""SV3 (2026-11-29): answers read the standard view. The default population (all-company rows), single-company segments
never in a benchmark table, reference reports out of figures, tables read std (heading, Line item, Statistic, estimate
wording, level order), the folded dedupe, statistic intent through std. Publishers and figures are invented; the segment
and metric strings are the real ones from the production turns (Pacesetters, S-1 / IPO, public SaaS, Atlassian ...)."""
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import benchmark_prestep as bp  # noqa: E402
from linklib import figures as fg  # noqa: E402
from linklib import standard_slices as ss  # noqa: E402
from linklib import table_render as tr  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402

M = "Net revenue retention"
SLICES = ("dimension\traw_name\tstd_value\tstatus\n"
          "cohort\tPublic SaaS\tpublic\tsafe\n"
          "cohort\tS-1 / IPO companies\ts1_ipo\tsafe\n"
          "cohort\tPacesetters\tperformance_tier\tsafe\n"
          "cohort\tAtlassian\tsingle_company\tsafe\n"
          "pricing\tUsage-based\tusage\tsafe\n"
          "pricing\tHybrid\thybrid\tsafe\n"
          "pricing\tSubscription\tsubscription\tsafe\n"
          "pricing\tPer-seat\tper_seat\tsafe\n")


def load_slices(lib, text=SLICES):
    rows, errors = ss.parse_slice_tsv(text)
    assert not errors, errors
    plan = ss.plan_slice_map(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_slice_map(plan["writes"])


def row(src="Alpha", rep="Alpha 2026", yr="2026", seg="All", band="$20M-$50M", value="104", stat="median", metric=M,
        per="FY2025", read="table"):
    r = fx.frow(metric=metric, band=band, segment=seg, data_period=per, value=value, unit="%", source=src, report=rep,
                year=yr, denominator="percent of prior ARR", statistic=stat)
    r["read_from"] = read
    return r


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "lib.db"))
    fx.seed_registry(lb)
    yield lb
    lb.close()


def vals(res):
    return sorted(r["value"] for r in res["rows"])


# --- 1. default population ---------------------------------------------------------------------------------

def seed_populations(lib):
    load_slices(lib)
    fx.load_report(lib, "priv", [row(value="104")])
    fx.load_report(lib, "pub", [row("Beta", "Beta 2026", seg="Public SaaS", value="120")])
    fx.load_report(lib, "ipo", [row("Gamma", "Gamma 2026", seg="S-1 / IPO companies", value="130")])
    fx.load_report(lib, "tier", [row("Delta", "Delta 2026", seg="Pacesetters", value="140")])
    fx.load_report(lib, "use", [row("Eps", "Eps 2026", seg="Usage-based", value="150")])


def test_public_ipo_tier_and_pricing_rows_are_out_by_default(lib):
    seed_populations(lib)
    res = fg.find_figures(lib, M, population_text="What is typical net dollar retention?")
    assert vals(res) == ["104"]
    assert res["population_left_out"]["n"] == 4
    assert set(res["population_left_out"]["counts"]) == {"public", "IPO", "top-performer", "pricing-model"}


def test_every_pricing_value_is_out_of_the_default_population(lib):
    """SV4 reverses SV3's exception: a row carries a pricing tag only because the report split its companies by pricing
    model, so subscription and per_seat are subsets too. Each is kept when the question names it."""
    load_slices(lib)
    fx.load_report(lib, "base", [row(value="104")])
    fx.load_report(lib, "sub", [row("Sub", "Sub 2026", seg="Subscription", value="111")])
    fx.load_report(lib, "seat", [row("Seat", "Seat 2026", seg="Per-seat", value="112")])
    fx.load_report(lib, "use", [row("Use", "Use 2026", seg="Usage-based", value="150")])
    fx.load_report(lib, "hyb", [row("Hyb", "Hyb 2026", seg="Hybrid", value="160")])
    res = fg.find_figures(lib, M, population_text="What is typical net dollar retention?")
    assert vals(res) == ["104"]
    assert res["population_left_out"]["counts"] == {"pricing-model": 4}
    assert vals(fg.find_figures(lib, M, population_text="NRR for hybrid pricing")) == ["104", "160"]
    assert vals(fg.find_figures(lib, M, population_text="NRR for per-seat pricing")) == ["104", "112"]
    assert vals(fg.find_figures(lib, M, population_text="NRR for subscription pricing")) == ["104", "111"]


def test_a_named_population_is_kept_and_the_rest_stay_out(lib):
    seed_populations(lib)
    pub = fg.find_figures(lib, M, population_text="What is typical NRR for public SaaS companies?")
    assert vals(pub) == ["104", "120"]
    ipo = fg.find_figures(lib, M, population_text="What was NRR at IPO?")
    assert vals(ipo) == ["104", "130"]
    top = fg.find_figures(lib, M, population_text="What do top performers get?")
    assert vals(top) == ["104", "140"]
    use = fg.find_figures(lib, M, population_text="NRR for usage-based pricing")
    assert vals(use) == ["104", "150"]


def test_no_population_text_leaves_every_row(lib):
    seed_populations(lib)
    assert len(fg.find_figures(lib, M)["rows"]) == 5          # the MCP tool and every old caller


def test_a_metric_with_only_out_of_default_rows_fails_open(lib):
    load_slices(lib)
    fx.load_report(lib, "pub", [row("Beta", "Beta 2026", seg="Public SaaS", value="120")])
    res = fg.find_figures(lib, M, population_text="What is typical net dollar retention?")
    assert vals(res) == ["120"] and res["population_left_out"]["n"] == 0
    assert any("Only public figures are stored" in n for n in res["notes"])


def test_the_one_left_out_clause():
    assert fg.population_clause({"public": 50, "IPO": 10, "top-performer": 14}) == \
        "Public, IPO and top-performer figures left out: 74. Ask for them by name."
    assert fg.population_clause({"public": 3}) == "Public figures left out: 3. Ask for them by name."
    assert fg.population_clause({}) == ""


def test_gather_collects_the_clause_for_the_part(lib):
    seed_populations(lib)
    sub = bp.Sub(intent="benchmark", text="What is typical net dollar retention?", metrics=[M])
    bp.gather(lib, sub)
    assert [r["value"] for r in sub.candidates] == ["104"]
    assert bp.population_left_out_clause([sub]) == \
        "Public, IPO, top-performer and pricing-model figures left out: 4. Ask for them by name."
    assert "population_left_out" in bp.Prestep(active=True, subs=[sub]).log()["subs"][0]


def test_a_named_segment_turns_the_rule_off(lib):
    seed_populations(lib)
    res = fg.find_figures(lib, M, segment="Public SaaS", population_text="NRR for Public SaaS")
    assert len(res["rows"]) == 5 and res["population_left_out"]["n"] == 0       # narrowed by segment, nothing left out here
    assert {r["value"]: r["match"] for r in res["rows"]}["120"] == "exact"


def test_unstamped_tier_segment_keeps_todays_rule(lib):
    fx.load_report(lib, "priv", [row(value="104")])
    fx.load_report(lib, "tier", [row("Delta", "Delta 2026", seg="Others", value="140")])      # no slice map loaded
    assert vals(fg.find_figures(lib, M, population_text="typical NRR")) == ["104"]


def test_shift_rows_follow_the_same_rule(lib):
    load_slices(lib)
    for slug, src, seg, a, b in (("pr1", "Alpha", "All", "100", "106"), ("pu1", "Beta", "Public SaaS", "110", "140")):
        fx.load_report(lib, slug + "a", [row(src, f"{src} 2025", "2025", seg=seg, value=a, per="FY2024")])
        fx.load_report(lib, slug + "b", [row(src, f"{src} 2026", "2026", seg=seg, value=b, per="FY2025")])
    sub = bp.Sub(intent="benchmark", text="How has net dollar retention changed?", metrics=[M], band="$20M-$50M")
    ps = bp.Prestep(active=True, subs=[sub])
    bp._shift_notes(lib, ps, [sub])
    text = " ".join(str(s.get("line", "")) for s in ps.shifts)
    assert "Beta" not in text and "140" not in text
    ps2 = bp.Prestep(active=True, subs=[bp.Sub(intent="benchmark", text="How has NRR changed for public SaaS companies?",
                                                 metrics=[M], band="$20M-$50M")])
    bp._shift_notes(lib, ps2, ps2.subs)
    assert "Beta" in " ".join(str(s.get("line", "")) for s in ps2.shifts)


# --- 2. single-company segments -----------------------------------------------------------------------------

def test_single_company_rows_are_never_a_benchmark_unless_named(lib):
    load_slices(lib)
    fx.load_report(lib, "priv", [row(value="104")])
    fx.load_report(lib, "co", [row("Zeta", "Zeta 2026", seg="Atlassian", value="199")])
    assert vals(fg.find_figures(lib, M, population_text="typical NRR")) == ["104"]
    assert vals(fg.find_figures(lib, M, population_text="What was Atlassian's NRR?")) == ["104", "199"]


def test_single_company_rows_are_gone_even_when_nothing_else_is_on_file(lib):
    load_slices(lib)
    fx.load_report(lib, "co", [row("Zeta", "Zeta 2026", seg="Atlassian", value="199")])
    res = fg.find_figures(lib, M, population_text="typical NRR")
    assert res["rows"] == [] and res["population_left_out"]["counts"] == {"single-company": 1}


# --- 3. reference reports -----------------------------------------------------------------------------------

def test_the_four_iconiq_template_guide_and_checklist_reports_are_seeded_reference(lib):
    slugs = ["iconiq-gtm-board-deck-template-2023", "iconiq-gtm-reporting-guide-2023",
             "iconiq-international-expansion-checklist", "iconiq-rd-board-deck-template-2024"]
    for s_ in slugs + ["iconiq-rd-reporting-guide-2025"]:
        fx.load_report(lib, s_, [row("Iconiq", s_, value="1")])
    assert sorted(lib.seed_reference_report_kinds()) == sorted(slugs)
    assert lib.get_benchmark_report("iconiq-rd-reporting-guide-2025")["kind"] == "benchmark"
    for s_ in slugs:
        assert lib.get_benchmark_report(s_)["kind"] == "reference"


def test_reference_reports_are_seeded_once_and_stay_out_of_figures(lib):
    fx.load_report(lib, "metrics-ref-saas", [row("Ref", "Metrics Reference", value="999")])
    fx.load_report(lib, "iconiq-glossary-2026", [row("Ref", "Glossary", value="998")])
    fx.load_report(lib, "alpha", [row(value="104")])
    assert sorted(lib.seed_reference_report_kinds()) == ["iconiq-glossary-2026", "metrics-ref-saas"]
    assert lib.seed_reference_report_kinds() == []                       # once
    assert lib.get_benchmark_report("alpha")["kind"] == "benchmark"
    assert vals(fg.find_figures(lib, M)) == ["104"]
    assert vals(fg.find_figures(lib, M, include_reference=True)) == ["104", "998", "999"]
    lib.set_report_kind("metrics-ref-saas", "benchmark")                 # an admin edit sticks across a re-seed
    assert lib.seed_reference_report_kinds() == []
    assert vals(fg.find_figures(lib, M)) == ["104", "999"]


def test_reference_reports_stay_available_to_definitions(lib):
    fx.load_report(lib, "metrics-ref-x", [row("Ref", "Metrics Reference")])
    lib.set_report_kind("metrics-ref-x", "reference")
    assert fg.metric_definition(lib, M)["found"] is True


def test_reference_rows_never_reach_a_lookup_or_a_shift(lib):
    for slug, per, v in (("metrics-ref-a", "FY2024", "100"), ("metrics-ref-b", "FY2025", "150")):
        fx.load_report(lib, slug, [row("Ref", "Ref " + per, per[-4:], value=v, per=per)])
        lib.set_report_kind(slug, "reference")
    sub = bp.Sub(intent="benchmark", text="How has NRR changed?", metrics=[M])
    bp.gather(lib, sub)
    assert sub.candidates == []
    ps = bp.Prestep(active=True, subs=[sub])
    bp._shift_notes(lib, ps, [sub])
    assert ps.shifts == []


def test_kind_is_edited_on_the_report_edit_page(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SAVE_TOKEN", "savetok")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    lb = appmod._lib()
    try:
        fx.load_report(lb, "eb-2099", [row()])
    finally:
        lb.close()
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    page = c.get("/admin/fpa-buddy/figures/eb-2099/edit").text
    assert 'name="kind"' in page and 'value="reference"' in page
    form = {"source": "Alpha", "report": "Alpha 2026", "report_year": "2026", "landing_url": "", "cited_source": "",
            "cited_source_metric": "", "kind": "reference"}
    r = c.post("/admin/fpa-buddy/figures/eb-2099/edit", data=form)
    assert r.status_code == 200 and "Kind" in r.text
    lb = appmod._lib()
    try:
        assert lb.get_benchmark_report("eb-2099")["kind"] == "reference"
    finally:
        lb.close()


# --- 4. tables read the standard view ----------------------------------------------------------------------

def srow(key, metric="Net revenue retention", std_metric=None, variant="", form="", stat="median", std_stat=None,
         level=None, per="FY2025", value="104", band="$20M-$50M", **kw):
    std_stat = std_stat if std_stat is not None else stat
    r = {"figure_key": key, "report_slug": f"ex-{key}", "source": f"Ex{key}", "report": "Ex 2099", "report_year": "2099",
         "data_period": per, "band": band, "metric": metric, "canonical_metric": std_metric or metric,
         "denominator": "percent of prior ARR", "unit": "%", "statistic": stat, "value": value, "value_num": float(value),
         "match": "exact", "gaps": [], "segment": "", "series": f"Ex{key}", "cited_source": "", "note": "", "band_basis": "ARR",
         "std": {"metric": std_metric or "", "variant": variant, "form": form, "statistic": std_stat,
                 "level": level if level is not None else {"median": "typical", "mean": "typical", "top_quartile": "strong",
                                                           "p90": "elite", "bottom_quartile": "weak", "p10": "lagging"}.get(std_stat, "")}}
    r.update(kw)
    return r


def build(rows):
    return tr.build_metric_table(rows, lambda r: r["figure_key"])[0]


def head(md):
    line = next(l for l in md.splitlines() if l.startswith("| ") and "---" not in l)
    return [c.strip() for c in line.strip("|").split("|")]


def test_heading_is_the_standard_metric_and_the_printed_name_is_gone():
    rows = [srow(1, metric="NDR (cohort basis)", std_metric="Net Dollar Retention"),
            srow(2, metric="Net $ retention", std_metric="Net Dollar Retention", value="105")]
    md = build(rows)
    assert md.splitlines()[0] == "**Net dollar retention**"
    assert "Line item" not in head(md) and "cohort basis" not in md and "Net $ retention" not in md


def test_line_item_shows_only_when_variant_or_form_differs():
    rows = [srow(1, std_metric="ARR", variant="MRR"), srow(2, std_metric="ARR", variant="", value="105", per="FY2024")]
    md = build(rows)
    assert head(md)[0] == "Line item" and "| MRR |" in md
    churn = [srow(1, std_metric="Gross Dollar Retention", form="churn"), srow(2, std_metric="Gross Dollar Retention", form="retention", value="95")]
    md2 = build(churn)
    assert head(md2)[0] == "Line item" and "| churn |" in md2 and "| retention |" in md2


def test_a_shared_variant_goes_in_the_heading_not_a_column():
    md = build([srow(1, std_metric="ARR", variant="MRR"), srow(2, std_metric="ARR", variant="MRR", value="105", per="FY2024")])
    assert md.splitlines()[0] == "**ARR (MRR)**" and "Line item" not in head(md)


def test_statistic_column_is_the_standard_statistic():
    md = build([srow(1, std_metric="Net Dollar Retention", stat="other", std_stat="top_quartile"),
                srow(2, std_metric="Net Dollar Retention", stat="p75", std_stat="top_quartile", value="106", per="FY2024"),
                srow(3, std_metric="Net Dollar Retention", stat="Median", std_stat="median", value="101", per="FY2023")])
    cells = [[c.strip() for c in l.strip("|").split("|")] for l in md.splitlines() if l.startswith("| ") and "---" not in l][1:]
    assert "Statistic" not in head(md)                     # the standard statistic is the level column (2026-12-07)
    assert head(md)[1:3] == ["Typical", "Good"] and len(cells) == 3
    assert sum(c[2] != "\u2014" for c in cells) == 2 and sum(c[1] != "\u2014" for c in cells) == 1


def test_unstamped_rows_render_as_before():
    r = srow(1, metric="ARR growth", std_metric="", stat="p75")
    r["std"] = {}
    r["canonical_metric"] = "ARR Growth"
    md = build([r])
    assert md.splitlines()[0] == "**ARR growth**" and "| Good |" in md


def test_an_estimate_period_says_estimate_once():
    r = srow(1, std_metric="ARR Growth", per="Q2 2026 (estimate)")
    assert tr._report_text(r, 3).count("estimate") == 1
    assert tr._report_text(r, 3) == "Ex1 2099, Q2 2026 (estimate) [3]"
    r2 = srow(2, std_metric="ARR Growth", per="2026E")
    assert tr._report_text(r2, None).endswith("2026E, estimate")


def test_rows_in_one_edition_and_band_run_typical_strong_elite_weak_lagging():
    rows = [srow(i, std_metric="Net Dollar Retention", stat=s, std_stat=s, value=str(100 + i))
            for i, s in enumerate(["p10", "bottom_quartile", "p90", "top_quartile", "median"], 1)]
    for r in rows:
        r["report_slug"] = "same"
        r["source"] = "Same"
    order = [r["std"]["level"] for r in sorted(rows, key=tr.row_order_key)]
    assert order == ["typical", "strong", "elite", "weak", "lagging"]


def test_margins_use_the_standard_name():
    rows = [srow(1, metric="gross margin %", std_metric="Gross Margin", per="FY2025"),
            srow(2, metric="Gross Margin (GAAP)", std_metric="Gross Margin", per="FY2024", value="70")]
    md = tr.build_margins(rows, lambda r: r["figure_key"])[0]
    labels = {l.strip("|").split("|")[0].strip() for l in md.splitlines() if l.startswith("| ") and "---" not in l}
    assert labels == {"Metric", "Gross margin"}


# --- 5. statistic intent reads std -------------------------------------------------------------------------

def test_statistic_intent_reads_the_standard_statistic():
    rows = [{"statistic": "median", "std": {"statistic": "median"}, "x": 1},
            {"statistic": "other", "std": {"statistic": "median"}, "x": 2},          # printed "other", standard median
            {"statistic": "p75", "std": {"statistic": "top_quartile"}, "x": 3}]
    kept, gone = fg.apply_statistic_intent(rows, {})
    assert [r["x"] for r in kept] == [1, 2] and gone == 1
    assert fg.stat_of({"statistic": "x"}) == "x" and fg.stat_of({"statistic": "p75", "std": {"statistic": ""}}) == "p75"


# --- 6. folded dedupe ----------------------------------------------------------------------------------------

def drow(key, label, value="104", read="table", **kw):
    r = fx.frow(metric=label, value=value)
    r.update({"report_slug": "rep", "figure_key": key, "gaps": [], "read_from": read, "also_printed_as": [],
              "canonical_metric": "Net Dollar Retention",
              "std": {"metric": "Net Dollar Retention", "variant": "", "form": "", "statistic": "median", "cohort": "", "market": "",
                      "pricing": "", "employees": "", "stage": "", "deal_size": "", "rate_period": "", "size_bucket": "$20-50M"}})
    r.update(kw)
    return r


def test_two_labels_for_one_figure_fold_to_one_and_record_the_other():
    rows = [drow(7, "Net Dollar Retention (NDR)", read="text"), drow(5, "NDR", read="chart"), drow(9, "Net Dollar Retention", read="table")]
    kept, n, conflicts = fg.dedupe_std_cells(rows)
    assert (len(kept), n, conflicts) == (1, 2, 0)
    assert kept[0]["figure_key"] == 9                                    # table before chart before text
    assert sorted(kept[0]["also_printed_as"]) == ["NDR", "Net Dollar Retention (NDR)"]


def test_among_equal_reads_the_label_without_a_suffix_then_the_lowest_key_wins():
    a = drow(8, "NDR - cohort basis")
    b = drow(9, "NDR")
    c = drow(4, "NDR (LTM)")
    kept, _, _ = fg.dedupe_std_cells([a, b, c])
    assert kept[0]["figure_key"] == 9
    d, e = drow(6, "NDR"), drow(3, "Net NDR")
    assert fg.dedupe_std_cells([d, e])[0][0]["figure_key"] == 3


def test_same_key_with_different_values_is_a_conflict_and_both_stay():
    rows = [drow(1, "NDR", value="104"), drow(2, "Net Dollar Retention", value="106")]
    kept, n, conflicts = fg.dedupe_std_cells(rows)
    assert (len(kept), n, conflicts) == (2, 0, 1)
    assert all(any("values differ" in g for g in r["gaps"]) for r in kept)


def test_different_slices_or_unmapped_segments_never_fold():
    rows = [drow(1, "NDR"), drow(2, "NDR", segment="Enterprise"), drow(3, "NDR", segment="SMB")]
    assert len(fg.dedupe_std_cells(rows)[0]) == 3
    pub = drow(4, "NDR")
    pub["std"] = dict(pub["std"], cohort="public")
    assert len(fg.dedupe_std_cells([drow(1, "NDR"), pub])[0]) == 2
    bare = drow(5, "NDR")
    bare["std"] = {}
    assert len(fg.dedupe_std_cells([bare, dict(bare, figure_key=6)])[0]) == 2     # no standard metric: left alone


def test_find_figures_counts_the_folded_rows(lib):
    fx.load_report(lib, "rep", [row(metric="Net revenue retention", value="104"), row(metric="NRR", value="104")])
    res = fg.find_figures(lib, M)
    assert res["std_duplicates"] == 1 and len(res["rows"]) == 1
    assert res["rows"][0]["also_printed_as"] in (["NRR"], ["Net revenue retention"])
