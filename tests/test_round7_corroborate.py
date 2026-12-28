"""Round 7 (2026-12-14), A1 to A6: a big gap between groups is checked against other reports; the pattern line counts, per pair,
how many reports order the groups the same way; same-size (band) comparisons inside one report come first (A6). Fixtures are
INVENTED in the shapes of the production rows quoted in the brief (ids 216 and 218)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import figures_fixtures as fx  # noqa: E402
from linklib import benchmark_prestep as bp, corroborate as co, figures as fg, standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402

SL = ("dimension\traw_name\tstd_value\tstatus\nownership_detail\tVC\tvc\tsafe\nownership_detail\tPE / Control\tpe\tsafe\n"
      "ownership_detail\tPE\tpe\tsafe\nownership\tBootstrapped\tbootstrapped\tsafe\nownership\tEquity-backed\tequity_backed\tsafe\n"
      "ownership_detail\tVenture Capital\tvc\tsafe\nownership_detail\tPrivate Equity\tpe\tsafe\n")
S = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}
REG = ("canonical_metric\tcard_url\tcontains\nARR Growth\thttps://c.test/g\tContains: arr growth\n"
       "Revenue Growth\thttps://c.test/r\tContains: revenue growth\n")


def _g(src, rep, yr, per, seg, v, n="30", metric="ARR growth", den="percent of prior-year ARR", band="", basis="none", unit="percent"):
    return fx.frow(source=src, report=rep, year=yr, data_period=per, basis=basis, band=band, segment=seg, metric=metric,
                   denominator=den, value=v, unit=unit, statistic="median", n=n)


def lib_with(tmp_path, reports: dict):
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv(REG)
    lib.seed_metric_registry(reg)
    lib.seed_companion_metrics()
    r, _e = ss.parse_slice_tsv(SL)
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    for slug, rows in reports.items():
        fx.load_report(lib, slug, rows)
    return lib


def _nosplit():
    raise RuntimeError("no splitter in tests")


def plan(lib, q):
    return bp.plan_turn(lib, q, tier="standard", settings=S, model="claude-sonnet-4-6", remaining_usd=None, client_factory=_nosplit)


Q216 = "What's typical ARR growth for bootstrapped vs VC-backed vs PE-backed SaaS companies?"


def kb(rep, yr, per, vc, boot, pe, ns=("30", "41", "8")):
    return [_g("KeyBanc", rep, yr, per, "VC", vc, ns[0]), _g("KeyBanc", rep, yr, per, "Bootstrapped", boot, ns[1]),
            _g("KeyBanc", rep, yr, per, "PE / Control", pe, ns[2])]


def four_reports():
    return {
        "kbcm-2026": kb("KeyBanc Private SaaS Survey 2026", "2026", "2025A", "25", "24", "7"),
        "bk-2025": [_g("Benchmarkit", "Benchmarkit 2025", "2025", "CY-24", "VC", "30"), _g("Benchmarkit", "Benchmarkit 2025", "2025", "CY-24", "Bootstrapped", "34"),
                    _g("Benchmarkit", "Benchmarkit 2025", "2025", "CY-24", "PE", "13")],
        "kbcm-2024": kb("KeyBanc Private SaaS Survey 2024", "2024", "2023", "25", "19", "21"),
        "kbcm-2023": kb("KeyBanc Private SaaS Survey 2023", "2023", "2022", "35", "40", "26"),
    }


def test_the_pattern_line_counts_each_pair_across_reports(tmp_path):
    ps = plan(lib_with(tmp_path, four_reports()), Q216)
    rec = ps.corroboration
    assert rec["trigger"] == "gap" and rec["lead_pair"] == ["VC", "PE"] and rec["verdict"] == "seen"
    line = rec["line"]
    assert "Across 4 reports, mixing company sizes" in line
    assert "VC above PE in 4 of 4" in line
    assert "gap from 4 points, KeyBanc 2024" in line and "to 18 points, KeyBanc 2026" in line
    assert "Bootstrapped above PE in 3 of 4" in line
    assert "VC vs Bootstrapped split 2 to 2" in line


def test_same_report_gaps_carry_points_and_the_relative_drop(tmp_path):
    ps = plan(lib_with(tmp_path, four_reports()), Q216)
    gl = " | ".join(ps.corroboration["report_gaps"])
    assert "18 points (72% lower)" in gl


def test_a_split_no_other_report_prints_says_so(tmp_path):
    ps = plan(lib_with(tmp_path, {"kbcm-2026": four_reports()["kbcm-2026"]}), Q216)
    rec = ps.corroboration
    assert rec["verdict"] == "nothing_to_check" and "No other report on file prints ARR growth for bootstrapped, VC and PE companies." in rec["line"]
    assert rec["figures"] and all(f["trigger"] == "gap" for f in rec["figures"])


def test_two_against_three_percent_never_fires():
    assert not co.fires(2, 3, "percent", 20.0)
    assert co.fires(10, 13, "percent", 20.0)
    assert co.fires(2, 6, "percent", 20.0)


def test_the_threshold_setting_changes_the_trigger(tmp_path):
    lib = lib_with(tmp_path, {"kbcm-2026": kb("KeyBanc Private SaaS Survey 2026", "2026", "2025A", "25", "24", "7")})
    assert plan(lib, Q216).corroboration
    lib.set_setting(co.SETTING_KEY, "400")                    # 25 vs 7 is 257% over the smaller: under 400
    assert not plan(lib, Q216).corroboration


def test_gap_text_is_direction_aware_for_months():
    assert co.gap_text(20, 11, "months", "lower") == "9 months longer (82% longer)"
    assert co.gap_text(25, 7, "percent", "higher") == "18 points (72% lower)"


# --- A6: same size first -----------------------------------------------------------------------------------------------
BANDS = ["Less than $1 Million", "$1 - $3 Million", "$3 - $5 Million", "$5 - $10 Million", "$10 - $20 Million", "More than $20 Million", "All sizes"]
TBL = {"2024": [(50, 31), (39, 24), (36, 15), (23, 22), (24, 16), (20, 26), (25, 23)],
       "2023": [(100, 23), (41, 31), (44, 23), (33, 23), (25, 22), (23, 12), (30, 25)]}


def saas_capital():
    rows = []
    for per, vals in TBL.items():
        for b, (eq, bo) in zip(BANDS, vals):
            for seg, v in (("Equity-backed", eq), ("Bootstrapped", bo)):
                rows.append(_g("SaaS Capital", "SaaS Capital Growth Benchmarks 2025", "2025", per, seg, str(v), n="100",
                               metric="Revenue growth", den="percent of prior-year revenue", band=b, basis="ARR"))
    return rows


QREV = "What's typical revenue growth for bootstrapped vs equity-backed SaaS companies?"


def test_same_size_comparisons_inside_one_report_come_first(tmp_path):
    ps = plan(lib_with(tmp_path, {"sc-2025": saas_capital()}), QREV)
    rec = ps.corroboration
    assert rec and rec["trigger"] == "gap"
    line = rec["line"]
    assert "SaaS Capital" in line and "(2024 data)" in line
    assert "equity-backed above bootstrapped in 5 of 6 ARR bands" in line
    assert "by up to 21 points (6 points the other way in More than $20 Million)" in line and "by -" not in line
    # round 8, C2: one report is no pattern, so its all-size "1 of 1" counts are not printed (the same-size counts are)
    assert line.startswith("At the same size") and "mixing company sizes" not in line


def test_a_named_band_uses_only_that_bands_comparisons(tmp_path):
    ps = plan(lib_with(tmp_path, {"sc-2025": saas_capital()}), QREV.replace("SaaS companies", "SaaS companies at $3-5M ARR"))
    line = (ps.corroboration or {}).get("line", "")
    assert "mixing company sizes" not in line and "of 6" not in line


def test_arr_growth_pattern_line_never_holds_revenue_growth_rows_and_the_companion_has_the_same_size_count(tmp_path):
    reports = {"kbcm-2026": kb("KeyBanc Private SaaS Survey 2026", "2026", "2025A", "25", "24", "7"), "sc-2025": saas_capital()}
    ps = plan(lib_with(tmp_path, reports), "What's typical ARR growth for bootstrapped vs VC-backed SaaS companies?")
    rec = ps.corroboration
    assert "SaaS Capital" not in rec["line"]                      # round 8, C2: one report prints no pairwise counts
    (cp,) = [c for c in ps.companion_patterns if c["metric"] == "Revenue Growth"]
    assert "SaaS Capital" in cp["line"] and "5 of 6 ARR bands" in cp["line"] and cp["line"].startswith("Revenue Growth:")


# --- A3: the lints ---------------------------------------------------------------------------------------------------------
from linklib import answer_lint as al  # noqa: E402
from linklib import answer_repair as ar  # noqa: E402


def _rec(tmp_path, reports, q=Q216):
    return plan(lib_with(tmp_path, reports), q).corroboration


def test_an_order_the_counts_do_not_support_is_flagged(tmp_path):
    rec = _rec(tmp_path, four_reports())
    bad = "VC grows fastest of the three groups across the reports."
    assert any(f["phrase"] == co.PHRASE_ORDER for f in co.order_problems(bad, rec))      # VC vs Bootstrapped splits 2 to 2
    assert any(f["phrase"] == co.PHRASE_ORDER for f in co.order_problems("Bootstrapped companies grow faster than VC-backed ones.", rec))
    assert not co.order_problems("PE-backed companies grow slower than VC-backed ones in all four reports.", rec)
    flags = al.lint_answer(bad, corroboration=rec)
    assert any(f["phrase"] == co.PHRASE_ORDER and f["pattern"] for f in flags)
    assert co.PHRASE_ORDER in ar.TRIGGER_PHRASES and co.PHRASE_ORDER in ar.RULE_TEXT


def test_the_same_size_count_outranks_the_all_size_order(tmp_path):
    reports = {"kbcm-2026": kb("KeyBanc Private SaaS Survey 2026", "2026", "2025A", "25", "24", "7"), "sc-2025": saas_capital()}
    rec = _rec(tmp_path, reports, QREV)
    assert rec["sized"] and co.authoritative_counts(rec, "Equity-backed", "Bootstrapped")[0] == 5
    bad = "Bootstrapped companies grew faster than equity-backed ones."
    assert any(f["phrase"] == co.PHRASE_ORDER for f in co.order_problems(bad, rec))
    assert not co.order_problems("Equity-backed companies grew faster than bootstrapped ones at the same size.", rec)


def test_a_gap_stated_as_a_finding_with_nothing_to_check_is_flagged(tmp_path):
    rec = _rec(tmp_path, {"kbcm-2026": four_reports()["kbcm-2026"]})
    bad = "PE-backed companies grow 7% against 25% for VC-backed ones, a gap of 18 points."
    assert any(f["phrase"] == co.PHRASE_FINDING for f in co.finding_problems(bad, rec))
    ok = "KeyBanc prints PE at 7% (n=8) and VC at 25%; no other report on file prints this split."
    assert not co.finding_problems(ok, rec)
    assert co.PHRASE_FINDING in ar.TRIGGER_PHRASES


# --- A4: "Figures to recheck" ----------------------------------------------------------------------------------------------
import importlib  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture
def adm(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SAVE_TOKEN", "savetok")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    lib = appmod._lib()
    try:
        fx.load_report(lib, "kbcm-2026", kb("KeyBanc Private SaaS Survey 2026", "2026", "2025A", "25", "24", "7"))
        reg, _ = fg.parse_registry_tsv(REG)
        lib.seed_metric_registry(reg)
        ids = [r["id"] for r in lib.conn.execute("SELECT id FROM benchmark_figures ORDER BY row_no")]
    finally:
        lib.close()
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    yield appmod, c, ids


def _fig(i, **kw):
    return dict({"figure_key": i, "trigger": "gap", "check_line": "No other report on file prints this split.", "metric": "ARR growth",
                 "band": "", "segment": "PE / Control", "report": "KeyBanc 2026"}, **kw)


def test_recheck_rows_dedupe_by_figure_and_count_once(adm):
    appmod, c, ids = adm
    lib = appmod._lib()
    try:
        lib.record_figure_rechecks([_fig(ids[2])], 11)
        lib.record_figure_rechecks([_fig(ids[2], trigger="move")], 12)
        (r,) = lib.list_figure_rechecks()
        assert r["turn_ids"] == [11, 12] and r["triggers"] == "gap,move" and r["state"] == "unchecked"
        assert lib.count_unchecked_figure_rechecks() == 1
        from webapp import tasks
        assert tasks.open_task_counts(lib)["/admin/fpa-buddy/figures/recheck"] == 1
    finally:
        lib.close()


def test_mark_checked_clears_the_badge_and_a_changed_figure_comes_back(adm):
    appmod, c, ids = adm
    lib = appmod._lib()
    try:
        lib.record_figure_rechecks([_fig(ids[2])], 11)
        rid = lib.list_figure_rechecks()[0]["id"]
    finally:
        lib.close()
    page = c.get("/admin/fpa-buddy/figures/recheck")
    assert page.status_code == 200 and "Mark checked: matches the report" in page.text and "No other report on file prints this split." in page.text
    c.post(f"/admin/fpa-buddy/figures/recheck/{rid}/check", data={"checked": "1"}, follow_redirects=False)
    lib = appmod._lib()
    try:
        r = lib.list_figure_rechecks()[0]
        assert r["state"] == "checked" and r["checked_by"] and lib.count_unchecked_figure_rechecks() == 0
        lib.conn.execute("UPDATE benchmark_figures SET value = '9' WHERE id = ?", (ids[2],))      # the figure changes on a reload
        lib.conn.commit()
        assert lib.list_figure_rechecks()[0]["state"] == "changed" and lib.count_unchecked_figure_rechecks() == 1
    finally:
        lib.close()


def test_the_page_needs_an_admin_and_the_hub_lists_it(adm):
    appmod, c, ids = adm
    from fastapi.testclient import TestClient
    anon = TestClient(appmod.app)
    assert anon.get("/admin/fpa-buddy/figures/recheck", follow_redirects=False).status_code in (302, 303, 401, 403)
    assert appmod.hub_nav_orphans() == []
    assert "/admin/fpa-buddy/figures/recheck" in c.get("/admin").text


def test_the_threshold_form_saves_and_refuses_a_bad_value(adm):
    appmod, c, ids = adm
    assert "Gap that triggers a check" in c.get("/admin/fpa-buddy/figures").text
    assert c.post("/admin/fpa-buddy/figures/corroborate-threshold", data={"gap_pct": "35"}).status_code == 200
    lib = appmod._lib()
    try:
        assert co.gap_threshold(lib) == 35.0
    finally:
        lib.close()
    assert c.post("/admin/fpa-buddy/figures/corroborate-threshold", data={"gap_pct": "-3"}).status_code == 400


# --- big moves (220 shape): a computed shift that is a large move is checked against other reports -------------------------
MQ = "What's a good CAC payback for a $25M-$50M company?"
REG2 = REG + "CAC Payback\thttps://c.test/c\tContains: cac payback\n"


def _cp(src, rep, yr, per, v, band="$25M-$50M", seg="private", den="months of gross margin"):
    return fx.frow(source=src, report=rep, year=yr, data_period=per, basis="ARR", band=band, segment=seg, metric="CAC payback",
                   denominator=den, value=v, unit="months", statistic="median", n="40")


def test_a_large_move_not_seen_elsewhere_names_what_other_reports_print(tmp_path):
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv(REG2)
    lib.seed_metric_registry(reg)
    fx.load_report(lib, "mm-feb", [_cp("Mostly Metrics", "Mostly Metrics Feb 2026", "2026", "Q1 2025", "22")])
    fx.load_report(lib, "mm-may", [_cp("Mostly Metrics", "Mostly Metrics May 2026", "2026", "Q1 2026", "37")])
    fx.load_report(lib, "ha-2026", [_cp("High Alpha", "High Alpha 2026", "2026", "Q2 2026", "11", band="$20M-$50M", seg="All", den="months of gross margin")])
    ps = plan(lib, MQ)
    rec = ps.corroboration
    assert rec and rec.get("trigger") in ("move",) or rec.get("move"), rec
    mv = rec if rec.get("trigger") == "move" else rec["move"]
    assert mv["verdict"] == "in_none" and "not seen elsewhere" in mv["line"] and "High Alpha" in mv["line"] and "11 mo" in mv["line"]
    assert mv["line"].startswith("Mostly Metrics' $25-50M median rose from 22 months to 37 months")      # the move first (round 8, C3)
    assert mv["figures"] and all(f["trigger"] == "move" for f in mv["figures"])


def test_the_pattern_line_is_placed_under_the_chart_and_cited(tmp_path):
    from linklib import answer_shape as shape
    ps = plan(lib_with(tmp_path, four_reports()), Q216)
    nums = {}

    def cite(row):
        return nums.setdefault(row.get("report_slug"), len(nums) + 1) if row.get("report_slug") else None
    text, tinfo = shape.assemble_chart_answer("KeyBanc puts VC at 25% and PE at 7%[1].", ps, ps.shifts, cite, citations=[])
    i_chart, i_line = text.index(":::chart"), text.index("Across 4 reports, mixing company sizes")
    assert i_chart < i_line and tinfo["corroboration"]["verdict"] == "seen"
    line = text[i_line:].split("\n")[0]
    assert "[" in line and line.rstrip().endswith("]")


def test_the_ai_spread_is_checked_the_same_way_across_reports(tmp_path):
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv("canonical_metric\tcard_url\tcontains\nNet Revenue Retention\thttps://c.test/n\tContains: nrr, net revenue retention\n")
    lib.seed_metric_registry(reg)
    r, _e = ss.parse_slice_tsv(SL + "ai_role\tAI-native\tcore\tsafe\nai_role\tNon-AI\tnone\tsafe\n")
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])

    def nrr(src, rep, yr, per, seg, v):
        return fx.frow(source=src, report=rep, year=yr, data_period=per, basis="none", band="", segment=seg, metric="NRR",
                       denominator="beginning ARR", value=v, unit="percent", statistic="median", n="40")
    fx.load_report(lib, "a-2026", [nrr("Alpha", "Alpha 2026", "2026", "2025", "AI-native", "130"), nrr("Alpha", "Alpha 2026", "2026", "2025", "Non-AI", "100")])
    fx.load_report(lib, "b-2025", [nrr("Beta", "Beta 2025", "2025", "2024", "AI-native", "118"), nrr("Beta", "Beta 2025", "2025", "2024", "Non-AI", "101")])
    rec = plan(lib, "What's typical NRR for AI-native vs other SaaS?").corroboration
    assert rec["trigger"] == "gap" and rec["verdict"] == "seen"
    assert "AI-native above Other SaaS in 2 of 2" in rec["line"] and "gap from 17 points, Beta 2025" in rec["line"]
