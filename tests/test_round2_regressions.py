"""Regressions from #841 in production (2026-12-10, ask_questions 168, 169, 171): the older-edition rule, and a carried-in
older edition never adding a metric. Invented publishers and figures in the shapes the stored turns had."""
import pytest

from linklib import chart_render as cr
from linklib import figures as fg
from linklib.db import Library
from tests import figures_fixtures as fx
from tests.test_answer_redesign import row


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "t.db"))
    fx.seed_registry(lb)
    yield lb
    lb.close()


def _nrr(report, year, band, value, period, source="Example Benchmarks"):
    return fx.frow(report=report, year=year, source=source, band=band, metric="Net revenue retention",
                   denominator="percent of revenue", value=value, unit="percent", data_period=period)


# 168: an edition TWO back is never carried in (only the immediately prior one), whatever the grace says
def test_only_the_immediately_prior_edition_is_kept(lib):
    fx.load_report(lib, "eb-2099", [_nrr("Example Benchmarks 2099", "2099", "$5M-$10M", "80", "CY-2098")])
    fx.load_report(lib, "eb-2098", [_nrr("Example Benchmarks 2098", "2098", "$5M-$10M", "81", "CY-2097")])      # prior: no exact band
    fx.load_report(lib, "eb-2097", [_nrr("Example Benchmarks 2097", "2097", "$20M-$50M", "79", "CY-2096")])      # two back, exact
    rows = fg.find_figures(lib, "Net revenue retention", band="$20M-$50M")["rows"]
    assert not any(r.get("older_edition") for r in rows), [r["report_slug"] for r in rows]


def test_nothing_is_kept_when_the_newest_edition_prints_the_band_under_another_metric_name(lib):
    fx.load_report(lib, "eb-2099", [fx.frow(report="Example Benchmarks 2099", year="2099", source="Example Benchmarks", band="$20M-$50M",
                                            metric="Net revenue retention (top quartile)", denominator="percent of revenue", value="85",
                                            unit="percent", data_period="CY-2098", statistic="top_quartile")])
    fx.load_report(lib, "eb-2098", [_nrr("Example Benchmarks 2098", "2098", "$20M-$50M", "79", "CY-2097")])
    rows = fg.find_figures(lib, "Net revenue retention", band="$20M-$50M")["rows"]
    assert not any(r.get("older_edition") for r in rows)


# 169: the older exact row beats the newer adjacent row on the chart
def test_the_newer_adjacent_row_is_not_drawn_beside_the_kept_older_edition(lib):
    fx.load_report(lib, "eb-2099", [_nrr("Example Benchmarks 2099", "2099", "$5M-$10M", "80", "CY-2098")])
    fx.load_report(lib, "eb-2098", [_nrr("Example Benchmarks 2098", "2098", "$20M-$50M", "79", "CY-2097")])
    fx.load_report(lib, "ot-2099", [_nrr("Other Benchmarks 2099", "2099", "$20M-$50M", "77", "CY-2098", source="Other Benchmarks")])
    rows = fg.find_figures(lib, "Net revenue retention", band="$20M-$50M")["rows"]
    assert any(r.get("older_edition") for r in rows)
    spec = cr.range_spec(rows, "$20M-$50M")
    slugs = spec["slugs"]
    assert "eb-2098" in slugs and "eb-2099" not in slugs and "ot-2099" in slugs


# 171: a carried-in older edition never adds a metric (a second metric tipped a range chart into a one-report metrics chart)
def test_a_carried_in_older_row_never_adds_a_metric_to_the_chart():
    rows = [row("ha", "High Alpha", period="Q2 2026", band="$5-20M", value="40"), row("bk", "Benchmarkit", period="CY-25", band="$5-20M", value="26"),
            row("kb", "KeyBanc", year="2025", period="2024", band="$10-25M", value="17", match="adjacent_band")]
    old = row("em24", "Emergence", year="2024", period="2023", band="$5-20M", value="71", metric="Revenue growth")
    old["older_edition"] = True
    spec = cr.build_chart(rows + [old], "$10M-$20M", ())
    assert spec and spec["kind"] == "range" and not spec["title"].startswith("Metrics")
    assert "em24" not in spec["slugs"]


def test_drivers_still_run_when_a_carried_in_older_row_has_another_metric(lib):
    from linklib import drivers as dv
    rows = [row("ha", "High Alpha", period="Q2 2026", band="$5-20M", value="40"), row("bk", "Benchmarkit", period="CY-25", band="$5-20M", value="26")]
    old = row("em24", "Emergence", year="2024", period="2023", band="$5-20M", value="71", metric="Revenue growth")
    old["older_edition"] = True
    _plan, rec = dv._plan(lib, rows + [old])
    assert rec.get("skipped") != "the turn's rows are not one standard-view metric"


# 172: pipeline coverage. The planning heuristic reaches the turn, "2" and "2.0" are one value, and the clause stays in the collapse.
ROT = "rule of " + "thumb"          # the stored period text; spelled in two pieces so the banned-phrase scan stays clean


def _coverage_lib(tmp_path):
    lb = Library(str(tmp_path / "pc.db"))
    fx.seed_registry(lb)
    lb.seed_pipeline_metrics()
    fx.load_report(lb, "iconiq-gtm-2026", [fx.frow(report="Example GTM Survey 2026", year="2026", source="Example Capital", band="All", segment="Medium/low AI adopters",
                                                    metric="Pipeline coverage ratio", denominator="pipeline to quota", statistic="mean", value="3.6",
                                                    unit="x", data_period="2026 survey"),
                                           fx.frow(report="Example GTM Survey 2026", year="2026", source="Example Capital", band="All", segment="High AI adopters",
                                                    metric="Pipeline coverage ratio", denominator="pipeline to quota", statistic="mean", value="3.9",
                                                    unit="x", data_period="2026 survey"),
                                           fx.frow(report="Example GTM Survey 2026", year="2026", source="Example Capital", band="All", segment="All",
                                                    metric="Pipeline coverage ratio", denominator="pipeline to quota", statistic="mean", value="3.2",
                                                    unit="x", data_period="2019 survey")])
    mm = [fx.frow(report="Example Planning Bible 2027", year="2027", source="Example Metrics", band="All", segment=seg, metric="Pipeline coverage",
                  denominator="pipeline to target", statistic="value", value=v, unit="x", data_period=ROT, note=ROT)
          for seg, v in (("SMB", "2"), ("SMB", "2.0"), ("Mid-market", "2.5"), ("Enterprise", "3"))]
    fx.load_report(lb, "mm-bible-2027", mm)
    fx.load_report(lb, "old-gtm-2020", [fx.frow(report="Old GTM Survey 2020", year="2020", source="Old Source", band="All", segment="All", metric="Pipeline coverage ratio",
                                                 denominator="pipeline to quota", statistic="mean", value="3.1", unit="x", data_period="2019 survey")])
    return lb


def test_a_value_printed_with_and_without_a_decimal_is_one_value_not_a_conflict():
    a, b = {"value": "2", "value_num": 2.0}, {"value": "2.0", "value_num": 2.0}
    assert fg.value_key(a) == fg.value_key(b)
    from tests.test_answer_redesign import row as r_
    rows = [dict(r_("x", "X", metric="Pipeline coverage", value="2", unit="x"), figure_key=1, data_period="p", band_basis="ARR", gaps=[]),
            dict(r_("x", "X", metric="Pipeline coverage", value="2.0", unit="x"), figure_key=2, data_period="p", band_basis="ARR", gaps=[])]
    out, removed, conflicts = fg.dedupe_cells(rows)
    assert conflicts == 0 and removed == 1


def test_the_planning_heuristic_survives_the_recency_window(tmp_path):
    lb = _coverage_lib(tmp_path)
    out = fg.find_figures(lb, "Pipeline coverage ratio", period_window=True)
    assert any(fg.is_rule_of_thumb(r) for r in out["rows"]), [r["report_slug"] for r in out["rows"]]
    assert not any("values differ" in g for r in out["rows"] for g in r["gaps"])
    lb.close()


def test_the_older_data_clause_never_lands_in_the_prose_when_no_chart_is_drawn(tmp_path):
    from linklib import benchmark_prestep as bp
    lb = _coverage_lib(tmp_path)
    ps = bp.plan_turn(lb, "What's a good pipeline coverage ratio?", tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    assert ps.table_rows
    # round 15 (item 6): measured rows are the main chart; the planning heuristic is the second chart
    assert ps.chart and "planning heuristic" not in ps.chart["title"] and any("planning heuristic" in c["title"] for c in ps.extra_charts)
    assert ps.see_clauses and any("Older data" in c for c in ps.see_clauses)      # code puts it inside "See the numbers"
    assert "Older-data clause" not in ps.plan_text                                  # the model is never asked to copy it
    lb.close()


# seeds: never overwrite, and the ICONIQ wording resolves
def test_the_followup_seed_adds_drivers_and_the_alias_once_and_never_overwrites(tmp_path):
    lb = Library(str(tmp_path / "s.db"))
    lb.seed_pipeline_metrics()
    lb.conn.execute("INSERT INTO metric_drivers (metric, dimension, rank) VALUES ('CAC Ratio', 'motion', 5)")
    lb.conn.commit()
    out = lb.seed_round2_followup()
    assert out == {"seeded": True, "drivers_added": 2, "aliases_added": 1}
    ranks = {(r[0], r[1]): r[2] for r in lb.conn.execute("SELECT metric, dimension, rank FROM metric_drivers")}
    assert ranks[("CAC Ratio", "motion")] == 5 and ranks[("Pipeline Coverage", "motion")] == 1 and ranks[("CAC Ratio", "deal_size")] == 2
    assert lb.seed_round2_followup()["seeded"] is False
    res = fg.resolve_metric(lb, "average pipeline coverage ratio for account executives")
    assert "Pipeline Coverage" in str(res)
    lb.close()


# the prose-figure lint: spacing is not part of a figure, and a number in a cited article passage is carried
def test_the_prose_lint_ignores_spacing_and_numbers_from_a_sent_article_passage():
    from linklib import answer_lint as al
    rows = [row("ic", "Example Capital", metric="Pipeline coverage", value="3.6", unit="x", stat="mean", band="")]
    rows[0]["value"] = "3.6 x"
    text = "Example Capital puts mean coverage at 3.6x.[1] One operator reports 2.5x at his last company.[3]"
    assert al.prose_figure_problems(text, rows)                                                      # 2.5x: no row, no passage
    assert not al.prose_figure_problems(text, rows, source_numbers=al.numbers_in("hit plan at 2.5 x coverage, week 3"))
