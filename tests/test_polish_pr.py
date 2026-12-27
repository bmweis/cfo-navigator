"""FP&A Buddy polish PR: every nit left after the finish line (items 1 to 9 and the riders).

Offline tests assert on the laid-out drawing (the Python layout is the only place text is placed, both renderers serialise it)
and on the pure functions. The browser tests render the real /ask/history template with a stored answer and skip where no
Chromium exists."""
import glob
import importlib
import os
import pathlib
import re
import sys
import tempfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib import chart_render as cr
from linklib import figures as fg
from linklib.db import Library

LONG_SEC = "Gross dollar retention (GRR / GDR)\nMeasured as (beginning ARR \u2212 churn \u2212 downsell) / beginning ARR"
LONG_LABEL = "Benchmarkit and Drivetrain, CY-25 \u00b7 the B2B SaaS Performance Benchmark Report with a long title"


def _text_ops(spec, wide=False):
    ops = spec["wide"]["ops"] if wide else spec["ops"]
    w = spec["wide"]["w"] if wide else 330
    return w, ops


def _overflowing(spec):
    """Left- or middle-anchored text whose estimated width runs past the viewBox, narrow layout."""
    w, ops = _text_ops(spec)
    bad = []
    for o in ops:
        if o[0] == "t":
            _, x, y, text, size, weight, fill, anchor = o
            wd = cr.tw(text, size)
            lo, hi = (x - wd, x) if anchor == "end" else ((x - wd / 2, x + wd / 2) if anchor == "middle" else (x, x + wd))
            if hi > w + 0.5 or lo < -0.5:
                bad.append(text)
    return bad


def _specs():
    rng = {"kind": "range", "title": "T", "unit": "%", "dir": "higher", "key": "k", "slugs": [], "by": "report",
           "rows": [{"label": LONG_LABEL, "sec": LONG_SEC, "lo": 80, "mid": 90, "hi": 95},
                    {"label": LONG_LABEL, "sec": LONG_SEC, "lo": 70, "mid": 88, "hi": 99},
                    {"label": LONG_LABEL, "sec": "Gross dollar retention (GRR / GDR), percent of beginning ARR", "lo": 70, "mid": 88, "hi": 99}]}
    dotpair = {"kind": "pair", "title": "T", "unit": "%", "key": "k", "slugs": [],
               "rows": [{"label": LONG_LABEL, "sec": LONG_SEC, "a": {"v": 120, "name": "AI-native"}, "b": {"v": 110, "name": "Other SaaS"}}]}
    barpair = dict(dotpair, bars=True)
    pop = {"kind": "pop", "title": "T", "unit": "%", "key": "k", "slugs": [], "groups": ["Bootstrapped (no outside funding at all)", "Venture-backed growth equity"],
           "rows": [{"label": LONG_LABEL, "dots": [{"gi": 0, "name": "Bootstrapped (no outside funding at all)", "v": 20},
                                                      {"gi": 1, "name": "Venture-backed growth equity", "v": 30}]}]}
    stack = {"kind": "stack", "title": "T", "unit": "%", "key": "k", "slugs": [],
             "rows": [{"label": LONG_LABEL, "segs": [{"name": "Engineering", "v": 40}, {"name": "Sales", "v": 35}, {"name": "G&A", "v": 25}]}]}
    shift = {"kind": "shift", "title": "T", "unit": "%", "key": "k", "slugs": [],
             "rows": [{"label": LONG_LABEL, "unit": "%", "dir": "higher", "a": {"v": 20, "period": "Q2 2024"}, "b": {"v": 31, "period": "Q2 2025"},
                       "change": "Up 11 points over about 1 year, Mostly Metrics, private companies at $20M to $50M ARR"}]}
    driver = {"kind": "driver", "title": "T", "unit": "%", "dir": "higher", "key": "k", "slugs": [],
              "rows": [{"label": LONG_LABEL, "v": 40}, {"label": "Short", "v": 50}, {"label": "Other", "v": 30}]}
    return {"range": rng, "dotpair": dotpair, "barpair": barpair, "pop": pop, "stack": stack, "shift": shift, "driver": driver}


# --- item 1: nothing in a chart runs past its card ---------------------------------------------------------------------

@pytest.mark.parametrize("name", ["range", "dotpair", "barpair", "pop", "stack", "shift", "driver"])
def test_1_no_chart_text_is_wider_than_its_card_at_the_narrow_layout(name):
    spec = cr.layout(_specs()[name])
    assert _overflowing(spec) == [], name


def test_1_the_formula_definition_is_its_own_line_under_the_metric_name():
    row = {"denominator": "(beginning ARR - churn - downsell) / beginning ARR", "std": {}}
    label, field = cr.clean_section_label(row, "Gross dollar retention (GRR / GDR)")
    assert label == "Gross dollar retention (GRR / GDR)\nMeasured as (beginning ARR \u2212 churn \u2212 downsell) / beginning ARR"
    plain = cr.clean_section_label({"denominator": "percent of beginning ARR", "std": {}}, "Gross dollar retention (GRR / GDR)")[0]
    assert "\n" not in plain and ", (" not in label


def test_1_a_formula_heading_has_no_comma_before_its_bracket_in_the_drawing():
    spec = cr.layout(_specs()["range"])
    texts = [o[3] for o in spec["ops"] if o[0] == "t"]
    assert "Measured as (beginning ARR \u2212 churn \u2212 downsell) / beginning ARR" in " ".join(texts) or \
        any(t.startswith("Measured as") for t in texts)
    assert not any(", (" in t for t in texts)


# --- item 2: one precision per chart -----------------------------------------------------------------------------------

def test_2_multiples_always_carry_a_decimal_and_a_percent_only_where_it_has_one():
    cr._reset_x_decimals()
    assert [cr.fmt_u(v, "x") for v in (2, 1, 0.4)] == ["2.0", "1.0", "0.4"]
    assert [cr.fmt_u(v, "%") for v in (53.7, 40)] == ["53.7", "40"]
    spec = cr.layout({"kind": "range", "title": "Burn multiple", "unit": "x", "dir": "lower", "key": "k", "slugs": [], "by": "report",
                      "rows": [{"label": "A", "lo": 0.8, "mid": 2, "hi": 3.1}, {"label": "B", "lo": 0.3, "mid": 1, "hi": 1.6},
                               {"label": "C", "mid": 0.4}]})
    labels = [o[3] for o in spec["ops"] if o[0] == "t" and o[3].endswith("x")]
    assert "2.0x" in labels and "1.0x" in labels and "0.4x" in labels and "2x" not in labels and "1x" not in labels


# --- item 3: the not-charted note ---------------------------------------------------------------------------------------

def test_3_the_not_charted_clause_names_each_report_and_its_basis_once():
    one = cr._join_and([cr._basis_clause({"source": "High Alpha", "basis_group": "arr", "report": "High Alpha 2026"})])
    assert one.startswith("High Alpha") and one.endswith("which prints this as a percent of ARR") and "(" not in one
    two = cr._join_and(["High Alpha, which prints this as a percent of ARR", "Foo, which prints this as a percent of revenue"])
    assert two == "High Alpha, which prints this as a percent of ARR; and Foo, which prints this as a percent of revenue"


# --- item 5 ---------------------------------------------------------------------------------------------------------------

def test_5_medians_only_for_two_medians_means_only_for_means_figures_otherwise():
    from linklib import sm_sum
    mk = lambda st: {"std": {"statistic": st}, "statistic": st}
    assert sm_sum._stat_word([mk("median"), mk("median")]) == "medians"
    assert sm_sum._stat_word([mk("mean"), mk("mean")]) == "means"
    assert sm_sum._stat_word([mk("other"), mk("other")]) == "figures"
    assert sm_sum._stat_word([mk("median"), mk("mean")]) == "figures"
    assert sm_sum.not_added("figures") == "Sales and marketing are printed separately; their figures can't be added."


# --- item 6 ---------------------------------------------------------------------------------------------------------------

LANDING = "https://www.mostlymetrics.com/p/exclusive-takeaways-from-our-q1-private-company-benchmark-report"
REPRINT = "https://www.saastr.com/whats-truly-great-now-in-b2b-ai-per-iconiq-115-growth-at-100m-55-gross-margins-and-655k-in-revenue-per-employee/"


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "p.db"))
    lb.conn.execute("INSERT INTO benchmark_reports (report_slug, source, report, report_year, landing_url_manual, reprint_urls, loaded_at) "
                    "VALUES ('mm-benchmarking-1q26','Mostly Metrics','Mostly Metrics Benchmarking Club Q1 2026','2026',?,'','2026-01-01')", (LANDING,))
    lb.conn.execute("INSERT INTO benchmark_reports (report_slug, source, report, report_year, reprint_urls, loaded_at) "
                    "VALUES ('iconiq-state-of-scaling-2026','ICONIQ','State of Scaling 2026','2026',?,'2026-01-01')", (REPRINT,))
    lb.conn.commit()
    yield lb
    lb.close()


def test_6_a_web_result_that_is_a_reports_own_page_folds_and_a_reprint_is_dropped(lib):
    hits = [{"title": "Exclusive Takeaways from our Q1 Private Company Benchmark Report", "url": LANDING.replace("https://www.", "http://") + "/"},
            {"title": "What's truly great now in B2B AI", "url": REPRINT},
            {"title": "An unrelated post", "url": "https://example.com/post"}]
    kept, rec = fg.filter_web_hits(lib, hits)
    assert [h["url"] for h in kept] == ["https://example.com/post"]
    assert {r["action"] for r in rec} == {"fold", "drop"}
    by = {r["action"]: r for r in rec}
    assert by["fold"]["report_slug"] == "mm-benchmarking-1q26" and by["drop"]["report_slug"] == "iconiq-state-of-scaling-2026"


def test_6_no_loaded_report_means_nothing_is_filtered(tmp_path):
    lb = Library(str(tmp_path / "e.db"))
    hits = [{"title": "x", "url": LANDING}]
    assert fg.filter_web_hits(lb, hits) == (hits, [])
    lb.close()


# --- item 8 ---------------------------------------------------------------------------------------------------------------

def test_8_no_answer_text_or_see_the_numbers_clause_carries_the_pipeline_line():
    from linklib.answer_strip import drop_left_out_line
    clean, rec = drop_left_out_line("Lead.\n\nLeft out (not sent): Example 2099 4 rows.")
    assert clean == "Lead." and rec


# --- item 9 ---------------------------------------------------------------------------------------------------------------

def test_9_a_survey_year_with_a_data_parenthesis_ends_in_the_data_year():
    assert fg.period_end_year("2026 survey (growth 2024 to 2025)") == 2025
    assert fg.period_end_month("2026 survey (growth 2024 to 2025)") == 2025 * 12 + 12
    assert fg.period_end_year("2024 (from 2025 survey)") == 2024
    assert fg.period_end_year("2026 survey vs Q1 2025") == 2026      # respondents' change since Q1 2025, asked in the 2026 survey


# --- riders ---------------------------------------------------------------------------------------------------------------

def test_license_is_the_unmodified_agpl_text_and_the_copyright_line_lives_in_the_readme():
    root = pathlib.Path(__file__).resolve().parents[1]
    lic = (root / "LICENSE").read_text().splitlines()
    assert lic[0].strip() == "GNU AFFERO GENERAL PUBLIC LICENSE" and len(lic) >= 660
    assert not any("Brian Weisberg" in l for l in lic)
    assert "Copyright (C) 2026 Brian Weisberg" in (root / "README.md").read_text()


def test_the_retired_login_comment_no_longer_calls_it_break_glass_live():
    src = (pathlib.Path(__file__).resolve().parents[1] / "webapp" / "app.py").read_text()
    assert "Break-glass admin login with no matching" not in src


# --- item 7: the "other reports print different figures" line holds the same window and older-edition rule ----------------

def _moves(ps):
    return (ps.corroboration or {}) if hasattr(ps, "corroboration") else {}


def _mv(ps):
    for attr in ("corroborate", "corroboration", "move_check"):
        v = getattr(ps, attr, None)
        if v:
            return v
    raise AssertionError("no move check on the plan: " + str([a for a in dir(ps) if "corr" in a or "move" in a]))


def test_7_a_report_outside_the_period_window_never_reaches_the_other_reports_line(tmp_path):
    sys.path.insert(0, os.path.dirname(__file__))
    import round8_fixtures as r8
    rows = r8.rows_222()
    rows["ov-2023"][0]["data_period"] = "2022"                       # 2022 data against a May 2026 move: well past 24 months
    ps = r8.plan(r8.lib_with(tmp_path, rows), "What's typical revenue growth for $25M-$50M SaaS companies?")
    mv = _mv(ps)
    assert mv["moves"][0]["verdict"] == "nothing_to_check" and "OpenView" not in mv["line"]


def test_7_the_immediately_prior_edition_shows_only_when_the_newest_lacks_the_band_and_says_older_edition(tmp_path):
    sys.path.insert(0, os.path.dirname(__file__))
    import round8_fixtures as r8
    rows = r8.rows_222()
    rows["ov-2023"][0]["band"] = "$25M-$50M"
    rows["ov-2023"][0]["data_period"] = "2022"
    rows["ov-2024"] = [r8.g("OpenView", "OpenView SaaS Benchmarks 2024", "2024", "2023", "All", "30", "300", "percent of prior-year revenue",
                            metric="Revenue growth", band="$100M+", basis="ARR")]
    ps = r8.plan(r8.lib_with(tmp_path, rows), "What's typical revenue growth for $25M-$50M SaaS companies?")
    mv = _mv(ps)
    assert "older edition" in mv["line"] and "OpenView" in mv["line"], mv["line"]
    # an edition two back is never kept
    rows["ov-2025"] = [r8.g("OpenView", "OpenView SaaS Benchmarks 2025", "2025", "2024", "All", "28", "300", "percent of prior-year revenue",
                            metric="Revenue growth", band="$100M+", basis="ARR")]
    import tempfile
    d = pathlib.Path(tempfile.mkdtemp())
    ps2 = r8.plan(r8.lib_with(d, rows), "What's typical revenue growth for $25M-$50M SaaS companies?")
    assert "OpenView SaaS Benchmarks 2023" not in _mv(ps2)["line"] and "older edition" not in _mv(ps2)["line"]


def test_1_a_bar_charts_group_name_wraps_inside_its_name_column_and_never_runs_into_the_bar():
    spec = cr.layout(_specs()["pop"])
    ctx_bx = None
    for o in spec["ops"]:
        if o[0] == "t" and o[4] == 11 and o[7] == "start" and o[1] == 0:       # a group name (11px, left edge)
            assert cr.tw(o[3], 11) <= 0.42 * 330 + 1, o[3]


# --- browser: the real /ask/history template with a stored answer holding every chart kind (skips without Chromium) --------

def _launch():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    pw = sync_playwright().start()
    try:
        return pw, pw.chromium.launch()
    except Exception:
        pass
    for path in glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome"):
        try:
            return pw, pw.chromium.launch(executable_path=path)
        except Exception:
            continue
    pw.stop()
    return None


@pytest.fixture
def history_html(monkeypatch):
    db = tempfile.mktemp(suffix=".db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    lb = Library(db)
    lb.seed_voice_prompts()
    uid = lb.create_user("reader", "supersecret", role="user")
    specs = _specs()
    text = "Retention is about 90% [1].\n\n" + "\n\n".join(cr.block(cr.layout(s)) for s in specs.values()) + \
        "\n\n::: See the numbers\nFigures [1][2].\n:::\n\n::: About these reports (2)\nBenchmarkit, KeyBanc.\n:::"
    cites = [{"n": 1, "title": "Benchmarkit 2025", "url": "https://example.com/b", "type": "figures"},
             {"n": 2, "title": "KeyBanc 2025", "url": "https://example.com/k", "type": "figures"}]
    lb.record_ask_question(uid, "What's typical gross dollar retention?", text, "claude-sonnet-4-6", "standard", True, False, True,
                           cost_usd=0.03, citations=cites)
    lb.close()
    import webapp.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    assert c.post("/login", data={"username": "reader", "password": "supersecret"}, follow_redirects=False).status_code in (302, 303)
    yield c.get("/ask/history").text
    for ext in ("", "-shm", "-wal"):
        if os.path.exists(db + ext):
            os.remove(db + ext)


@pytest.mark.parametrize("width", [390, 1280])
def test_browser_1_no_chart_text_is_wider_than_its_card(history_html, width):
    launched = _launch()
    if launched is None:
        pytest.skip("no Chromium available")
    pw, browser = launched
    try:
        pg = browser.new_context(viewport={"width": width, "height": 844}).new_page()
        pg.route("**/*", lambda r: r.abort() if not r.request.url.startswith(("data:", "about:")) else r.continue_())
        pg.set_content(history_html)
        assert pg.locator(".ask-chart svg").count() >= 7
        bad = pg.evaluate("""()=>{const o=[];document.querySelectorAll('.ask-chart svg').forEach(s=>{const r=s.getBoundingClientRect();
          if(!r.width)return;s.querySelectorAll('text').forEach(t=>{const b=t.getBoundingClientRect();
          if(b.width&&(b.right>r.right+1||b.left<r.left-1))o.push(t.textContent.slice(0,40));});});return o;}""")
        assert bad == []
    finally:
        browser.close()
        pw.stop()


def test_browser_4_all_three_answer_disclosures_share_one_chevron(history_html):
    launched = _launch()
    if launched is None:
        pytest.skip("no Chromium available")
    pw, browser = launched
    try:
        pg = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        pg.route("**/*", lambda r: r.abort() if not r.request.url.startswith(("data:", "about:")) else r.continue_())
        pg.set_content(history_html)
        info = pg.evaluate("""()=>[...document.querySelectorAll('details.ask-src-disc > summary')].map(s=>{const c=getComputedStyle(s,'::before');
          return [s.textContent.trim().slice(0,10),c.width,c.height,c.borderBottomWidth,c.backgroundImage,c.marginTop,c.transform]})""")
        assert {i[0] for i in info} >= {"See the nu", "About thes", "Go deeper:"}
        assert len({tuple(i[1:]) for i in info}) == 1, info          # identical box, image, offset and rotation
        assert info[0][1] == "14px" and "svg" in info[0][4]   # the shared chevron image at --indicator-size
    finally:
        browser.close()
        pw.stop()
