"""Round 6, companion metrics (2026-12-14): ARR growth and revenue growth are related, different measures. Asking for one also
shows the other, in its own labelled block, never merged into the asked metric's chart, tables, ranges or shifts. The pair and
its "how they differ" text are admin data. Fixtures are INVENTED, shaped like turn 209 (KeyBanc 2026 ARR growth; SaaS Capital
2026 revenue growth)."""
import os
import pathlib
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import figures_fixtures as fx  # noqa: E402
from linklib import answer_shape as ash, benchmark_prestep as bp, figures as fg, prose_lint as pl, standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402

TSV = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "seed_data" / "name_map_revenue_growth.tsv"
SL = ("dimension\traw_name\tstd_value\tstatus\nownership_detail\tVC\tvc\tsafe\nownership_detail\tPE / Control\tpe\tsafe\n"
      "ownership\tBootstrapped\tbootstrapped\tsafe\nownership\tEquity-backed\tequity_backed\tsafe\n")
REG = ("canonical_metric\tcard_url\tcontains\nARR growth\thttps://c.test/a\tContains: arr growth, arr growth rate\n"
       "Revenue growth\thttps://c.test/r\tContains: revenue growth, growth in revenue\n")
S = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}
DIFF = ("ARR growth tracks the recurring run rate; revenue growth also counts non-recurring revenue and is recognised over the period.")
Q_ARR = "What's typical ARR growth for bootstrapped vs VC-backed SaaS companies?"
Q_REV = "What's typical revenue growth for bootstrapped vs equity-backed SaaS companies?"


def _row(src, rep, yr, per, seg, v, metric, n="30", den="percent of prior-year ARR"):
    return fx.frow(source=src, report=rep, year=yr, data_period=per, basis="none", band="", segment=seg, metric=metric,
                   denominator=den, value=v, unit="percent", statistic="median", n=n)


def build(tmp_path, seed=True, kb_extra=(), sc=True):
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv(REG)
    lib.seed_metric_registry(reg)
    r, _e = ss.parse_slice_tsv(SL)
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    kb = [_row("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "VC", "25", "ARR growth"),
          _row("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "Bootstrapped", "24", "ARR growth"), *kb_extra]
    fx.load_report(lib, "kbcm-2026", kb)
    if sc:
        fx.load_report(lib, "saas-capital-2026", [
            _row("SaaS Capital", "SaaS Capital Growth Benchmarks 2026", "2026", "2025", "Equity-backed", "31", "Revenue growth", den="percent change in revenue"),
            _row("SaaS Capital", "SaaS Capital Growth Benchmarks 2026", "2026", "2025", "Bootstrapped", "18", "Revenue growth", den="percent change in revenue")])
    if seed:
        lib.seed_companion_metrics()
    return lib


def _nosplit():
    raise RuntimeError("no splitter in tests")


def plan(lib, q):
    return bp.plan_turn(lib, q, tier="standard", settings=S, model="claude-sonnet-4-6", remaining_usd=None, client_factory=_nosplit)


# --- the data: both directions, one save, a seed that never overwrites -------------------------------------------------

def test_the_seed_pairs_the_two_metrics_both_ways_with_the_stored_difference(tmp_path):
    lib = build(tmp_path)
    assert lib.get_companions("ARR growth") == [{"metric": "Revenue growth", "difference": DIFF, "mode": "always"}]
    assert lib.get_companions("Revenue growth") == [{"metric": "ARR growth", "difference": DIFF, "mode": "always"}]


def test_a_seed_never_overwrites_a_stored_value_and_runs_once(tmp_path):
    lib = build(tmp_path, seed=False)
    lib.set_related_measures("ARR growth", [], "")
    lib.conn.execute("UPDATE metric_registry SET companion_difference = 'mine' WHERE canonical_metric = 'ARR growth'")
    lib.conn.commit()
    lib.seed_companion_metrics()
    row = lib._registry_row("ARR growth")
    assert row["companion_difference"] == "mine" and row["companion_metrics"] == ""       # an edited value is left as it is
    assert lib.seed_companion_metrics()["seeded"] is False                                  # the flag is spent


def test_the_seed_waits_when_a_metric_is_not_in_the_registry_yet(tmp_path):
    lib = Library(str(tmp_path / "e.db"))
    reg, _ = fg.parse_registry_tsv("canonical_metric\tcard_url\tcontains\nARR growth\thttps://c.test/a\tContains: arr growth\n")
    lib.seed_metric_registry(reg)
    assert lib.seed_companion_metrics() == {"seeded": False, "pairs": 0}
    assert lib.get_setting("companion_metrics_seeded") != "1"


def test_saving_a_pair_writes_both_directions_and_removing_it_removes_both(tmp_path):
    lib = build(tmp_path, seed=False)
    res = lib.set_related_measures("ARR growth", ["Revenue growth"], "They differ.")
    assert res == {"added": ["Revenue growth"], "removed": []}
    assert lib.get_companions("Revenue growth") == [{"metric": "ARR growth", "difference": "They differ.", "mode": "always"}]
    assert lib.set_related_measures("ARR growth", [], "")["removed"] == ["Revenue growth"]
    assert lib.get_companions("ARR growth") == [] and lib.get_companions("Revenue growth") == []
    assert lib._registry_row("Revenue growth")["companion_difference"] == ""


def test_a_bad_save_is_refused(tmp_path):
    lib = build(tmp_path, seed=False)
    with pytest.raises(ValueError):
        lib.set_related_measures("ARR growth", ["Nope"], "")
    with pytest.raises(ValueError):
        lib.set_related_measures("ARR growth", ["arr growth"], "")
    with pytest.raises(ValueError):
        lib.set_related_measures("ARR growth", ["Revenue growth"], "x" * 401)


# --- turn 209's replay -------------------------------------------------------------------------------------------------

def test_asking_arr_growth_shows_revenue_growth_in_its_own_block_only(tmp_path):
    ps = plan(build(tmp_path), Q_ARR)
    (c,) = ps.companions
    assert c["metric"] == "Revenue growth" and {r["report_slug"] for r in c["rows"]} == {"saas-capital-2026"}
    # kept out of everything the asked metric draws or counts
    assert {r["report_slug"] for r in ps.table_rows} == {"kbcm-2026"}
    assert ps.chart["kind"] == "pop" and ps.chart["slugs"] == ["kbcm-2026"]
    assert not any(r["report_slug"] == "saas-capital-2026" for s in ps.subs for r in s.picked)
    assert "saas-capital-2026" not in (ps.drivers or {}).get("rows", [])
    # but a document is sent so the sentence can cite it
    assert any("SaaS Capital" in d["title"] for d in ps.figure_documents)


def test_the_block_is_labelled_cited_and_sits_in_see_the_numbers(tmp_path):
    ps = plan(build(tmp_path), Q_ARR)
    ps.see_clauses = []
    text, tinfo = ash.assemble_chart_answer("Bootstrapped 24% and VC 25% [1].", ps, [], lambda row: 2 if row["report_slug"] == "saas-capital-2026" else 1)
    see = text[text.index("::: See the numbers"):]
    assert "**Revenue growth (a related measure)**" in see and "SaaS Capital" in see and "[2]" in see
    assert "31%" in see and tinfo["companions"] == ["Revenue growth"]
    assert "Revenue growth" not in text[:text.index("::: See the numbers")].split(":::chart")[0]       # not in the prose or the main chart


def test_the_plan_tells_the_model_one_sentence_and_the_stored_difference_verbatim(tmp_path):
    t = plan(build(tmp_path), Q_ARR).plan_text
    assert "RELATED MEASURE: Revenue growth is a different measure from ARR growth" in t
    assert "at most ONE sentence" in t and "never explain the difference yourself" in t
    assert f'copied exactly: "{DIFF}"' in t


def test_an_empty_difference_text_leaves_the_difference_clause_out(tmp_path):
    lib = build(tmp_path)
    lib.set_related_measures("ARR growth", ["Revenue growth"], "")
    t = plan(lib, Q_ARR).plan_text
    assert "RELATED MEASURE" in t and "copied exactly" not in t and "recurring run rate" not in t


def test_the_reverse_direction_a_revenue_growth_question_shows_arr_growth(tmp_path):
    ps = plan(build(tmp_path), Q_REV)
    (c,) = ps.companions
    assert c["asked"] == "Revenue growth" and c["metric"] == "ARR growth"
    assert {r["report_slug"] for r in c["rows"]} == {"kbcm-2026"}
    assert {r["report_slug"] for r in ps.table_rows} == {"saas-capital-2026"}


def test_only_the_companion_fits_the_lead_says_so_first(tmp_path):
    lib = build(tmp_path)
    lib.conn.execute("DELETE FROM benchmark_figures WHERE metric = 'ARR growth' AND segment = 'Bootstrapped'")
    lib.conn.commit()
    ps = plan(lib, Q_ARR)
    (c,) = ps.companions
    assert c["only_companion"] and "bootstrapped" in c["asked_missing"]
    assert "No report in this window prints ARR growth for bootstrapped. Say that in the FIRST sentence" in ps.plan_text


def test_the_companion_is_capped_at_three_reports_and_four_rows_each(tmp_path):
    lib = build(tmp_path)
    for i in range(5):
        fx.load_report(lib, f"extra-{i}", [_row(f"Pub{i}", f"Pub{i} Growth 2026", "2026", "2025", seg, str(10 + i), "Revenue growth")
                                           for seg in ("Bootstrapped", "Equity-backed", "VC", "Bootstrapped")])
    (c,) = plan(lib, Q_ARR).companions
    slugs = {}
    for r in c["rows"]:
        slugs[r["report_slug"]] = slugs.get(r["report_slug"], 0) + 1
    assert len(slugs) <= bp.COMPANION_REPORTS and max(slugs.values()) <= bp.COMPANION_ROWS_PER_REPORT
    assert c["reports_dropped"] >= 1


def test_a_metric_with_no_companion_is_untouched(tmp_path):
    lib = build(tmp_path, seed=False)
    assert plan(lib, Q_ARR).companions == []


def test_the_prestep_log_records_what_was_fetched(tmp_path):
    log = plan(build(tmp_path), Q_ARR).log()
    (c,) = log["companions"]
    assert c["metric"] == "Revenue growth" and c["rows"] == 2 and c["has_difference"] and not c["none"]


# --- the lint ----------------------------------------------------------------------------------------------------------

COMP = [{"asked": "ARR growth", "metric": "Revenue growth", "values": [31.0, 18.0], "asked_values": [25.0, 24.0]}]


def test_a_companion_figure_stated_as_the_asked_metric_is_flagged():
    f = pl.companion_problems("ARR growth for equity-backed companies is 31% [2].", COMP)
    assert f and f[0]["phrase"] == "companion figure stated as the asked metric"
    assert not pl.companion_problems("Revenue growth, a different measure, is 31% for equity-backed companies [2].", COMP)


def test_a_companion_figure_inside_a_range_or_change_is_flagged():
    f = pl.companion_problems("Growth runs from 24% to 31% across the two measures [1][2].", COMP)
    assert f and f[0]["phrase"] == "companion figure inside a range or change"


def test_a_number_the_asked_metric_also_prints_is_not_a_companion_figure():
    assert not pl.companion_problems("ARR growth is 25% for VC-backed companies [1].", [dict(COMP[0], values=[25.0])])


# --- the name-map row that contradicted the decision -------------------------------------------------------------------

def _resolved(lib, name):
    return {r["canonical_metric"] for r in fg.find_figures(lib, name, population_text=None)["rows"]}


def test_a_median_revenue_growth_question_resolves_to_revenue_growth_once_the_row_is_loaded(tmp_path):
    lib = build(tmp_path)
    fx.load_report(lib, "sc-median", [_row("SaaS Capital", "SaaS Capital Median Growth 2026", "2026", "2025", "All", "20", "median revenue growth",
                                           den="percent change in revenue")])
    # production's stored global row, as found 2026-12-14: it reads revenue growth as ARR growth
    lib.apply_name_map([("median revenue growth", "ARR growth", "safe")])
    assert _resolved(lib, "median revenue growth") == {"ARR growth"}
    rows, errs = fg.parse_name_map_tsv(TSV.read_text())
    assert not errs and [(r["raw"], r["canonical"]) for r in rows][0] == ("median revenue growth", "Revenue growth")
    lib.apply_name_map(fg.plan_name_map(lib, rows)["writes"])
    assert _resolved(lib, "median revenue growth") == {"Revenue growth"}


def test_high_alpha_2024_median_revenue_growth_rows_still_resolve_to_arr_growth(tmp_path):
    """High Alpha 2024 prints ARR growth under a "Median Revenue Growth" label (denominator "% year-over-year ARR
    growth"; checked on production 2026-12-14). The report-scoped TSV row keeps it ARR growth while a bare
    "median revenue growth" question resolves to Revenue growth."""
    lib = build(tmp_path)
    slug = "high-alpha-saas-benchmarks-2024"
    fx.load_report(lib, slug, [_row("High Alpha", "High Alpha SaaS Benchmarks 2024", "2024", "2024", "All", "31", "Median Revenue Growth",
                                    den="% year-over-year ARR growth")])
    rows, errs = fg.parse_name_map_tsv(TSV.read_text())
    assert not errs and len(rows) == 2
    lib.apply_name_map(fg.plan_name_map(lib, rows)["writes"])
    arr = fg.find_figures(lib, "ARR growth", population_text=None)["rows"]
    assert [r for r in arr if r.get("report_slug") == slug], "the High Alpha rows must still be found as ARR growth"
    rev = fg.find_figures(lib, "median revenue growth", population_text=None)["rows"]
    assert not [r for r in rev if r.get("report_slug") == slug], "and must not appear for a bare revenue growth question"


# --- one scripted turn through answer_question -------------------------------------------------------------------------

def _run(monkeypatch, tmp_path, lib, q, first):
    from types import SimpleNamespace
    from linklib import agent
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def create(**kw):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=first, citations=None)], usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    monkeypatch.setattr(bp, "run_split", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no split")))
    ans = agent.answer_question(lib, q, effort="standard", use_library=True, use_feed=False, use_web=False)
    assert not ans.failed, ans.error
    return ans


def test_a_scripted_turn_prints_the_companion_block_and_records_it(monkeypatch, tmp_path):
    first = ("Bootstrapped companies grow 24% and VC-backed 25% at the median.\n\n"
             f"Revenue growth is a different measure: equity-backed companies grew 31%. {DIFF}")
    ans = _run(monkeypatch, tmp_path, build(tmp_path), Q_ARR, first)
    assert "**Revenue growth (a related measure)**" in ans.text and "SaaS Capital" in ans.text
    assert DIFF in ans.text
    assert ans.prestep["companions"][0]["metric"] == "Revenue growth"
    assert not [f for f in ans.lint_flags if f["phrase"].startswith("companion figure")]


def test_a_scripted_turn_that_states_the_companion_as_the_asked_metric_is_flagged(monkeypatch, tmp_path):
    first = "ARR growth for equity-backed companies is 31%.\n\nBootstrapped companies grow 24%."
    ans = _run(monkeypatch, tmp_path, build(tmp_path), Q_ARR, first)
    assert any(f["phrase"] == "companion figure stated as the asked metric" for f in ans.lint_flags)


def test_a_turn_where_only_the_companion_printed_still_shows_its_block(monkeypatch, tmp_path):
    lib = build(tmp_path)
    lib.conn.execute("DELETE FROM benchmark_figures WHERE metric = 'ARR growth'")
    lib.conn.commit()
    ans = _run(monkeypatch, tmp_path, lib, Q_ARR, "No report in this window prints ARR growth for these groups. Revenue growth, a different measure, is 31% for equity-backed companies.")
    assert "**Revenue growth (a related measure)**" in ans.text and ans.text.count("::: See the numbers") == 1
