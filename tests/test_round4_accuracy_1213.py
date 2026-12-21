"""Answer accuracy, round 4 (2026-12-13, after ask_questions 204 to 208). Invented publishers and figures; the shapes follow
the stored turns. Each test failed on origin/main 29b1861 before its fix."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from figures_fixtures import frow, load_report, seed_registry  # noqa: E402
from tests.test_answer_redesign import row  # noqa: E402

from linklib import figures as fg
from linklib.db import Library


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    seed_registry(db)
    yield db
    db.close()


# --- A5: a whole-sample segment is all companies, not a segment ------------------------------------------------------

@pytest.mark.parametrize("seg", ["Overall", "overall survey group", "All respondents", "All companies", "Total population",
                                 "total respondents", ""])
def test_a5_whole_sample_segments_read_as_all(seg):
    assert fg.segment_is_all(seg)


def test_a5_a_real_segment_is_still_a_segment():
    assert not fg.segment_is_all("Enterprise")
    assert not fg.segment_is_all("growth <10%")


@pytest.mark.parametrize("seg", ["overall survey group", "All respondents"])
def test_a5_an_unbanded_whole_sample_row_is_kept_as_context_not_left_out(lib, seg):
    """Turn 208: KeyBanc printed the magic number for its whole sample, band_basis none, segment 'overall survey group'. It was
    counted as a segment left out; it is an all-company context row."""
    load_report(lib, "kb-2026", [frow(report="Sample Keys 2026", year="2026", source="Sample Keys", basis="none", band="",
                                      segment=seg, value="104", data_period="2025")])
    load_report(lib, "eb-2026", [frow(report="Example Benchmarks 2026", year="2026", band="$20M-$50M", value="101", data_period="2025")])
    res = fg.find_figures(lib, "Net revenue retention", band="$20M-$50M",
                          population_text="what is a good nrr for a $20M-$50M company?")
    slugs = {r["report_slug"] for r in res["rows"]}
    assert "kb-2026" in slugs, res["population_left_out"]
    assert res["population_left_out"]["counts"].get("segment", 0) == 0


# --- A3: basis words follow the rows ---------------------------------------------------------------------------------

def _spend(slug, source, line, value, denom, **kw):
    r = row(slug, source, metric=line, value=value, band="$20-50M", denom=denom, stat="median", **kw)
    return r


def _levels(slug, source, line, lo, mid, hi, denom):
    return [dict(_spend(slug, source, line, v, denom), statistic=st, std=dict(_spend(slug, source, line, v, denom)["std"], statistic=st,
            level=lv)) for v, st, lv in ((lo, "p25", "weak"), (mid, "median", "typical"), (hi, "top_quartile", "strong"))]


def test_a3_a_percent_of_arr_chart_is_not_titled_percent_of_revenue():
    from linklib import chart_render as cr
    rows = (_levels("ha", "High Alpha", "S&M", "31", "35", "41", "percent of ending ARR")
            + _levels("ha", "High Alpha", "R&D", "24", "31", "48", "percent of ending ARR"))
    spec = cr.build_chart(rows, "$20M-$50M", ("spend",))
    assert spec is not None and spec["kind"] == "range"
    assert "revenue" not in spec["title"].lower() and "ARR" in spec["title"], spec["title"]


def test_a3_a_percent_of_revenue_chart_still_says_revenue():
    from linklib import chart_render as cr
    rows = (_levels("bk", "Benchmarkit", "R&D", "17", "22", "27", "percent of revenue")
            + _levels("bk", "Benchmarkit", "G&A", "7", "15", "20", "percent of revenue"))
    spec = cr.build_chart(rows, "$20M-$50M", ("spend",))
    assert spec is not None and "percent of revenue" in spec["title"]


def test_a3_prose_basis_must_match_each_named_report():
    """Turn 204: 'High Alpha and Benchmarkit, both measured as a percent of ARR', Benchmarkit being percent of revenue."""
    from linklib import answer_lint as al
    rows = [_spend("ha", "High Alpha", "S&M", "35", "percent of ending ARR"),
            _spend("bk", "Benchmarkit", "R&D", "22", "percent of revenue")]
    bad = "High Alpha and Benchmarkit, both measured as a percent of ARR, put the median R&D at 22%."
    ok = "High Alpha measures percent of ARR and Benchmarkit percent of revenue."
    assert [f["phrase"] for f in al.basis_word_problems(bad, rows)] == ["basis stated for a report whose rows carry the other basis"]
    assert al.basis_word_problems(ok, rows) == []
    assert al.basis_word_problems("High Alpha puts S&M at 35% of ARR.", rows) == []


# --- A4: a lead number no sent figure carries is repaired, or the full retry runs -------------------------------------

LEAD_OLD = ("At $20M-$50M ARR, the typical operating expense stack runs well above 100% of revenue across recent surveys, "
            "with S&M and R&D each consuming the largest shares.")
LEAD_KEEPS = ("At $20M-$50M ARR, the combined opex load runs well above 100% of revenue; High Alpha puts S&M at a median 35%[1].")
LEAD_CLEAN = "At $20M-$50M ARR, High Alpha puts S&M at a median 35% and R&D at 31% of ARR[1]."


def _rows204():
    return [_spend("ha", "High Alpha", "S&M", "35", "percent of ending ARR"), _spend("ha", "High Alpha", "R&D", "31", "percent of ending ARR")]


def test_a4_the_lead_number_flag_is_structural_so_a_failed_repair_falls_to_the_full_retry():
    from linklib import answer_repair as ar
    flag = [{"phrase": ar.LEAD_NUMBER, "snippet": LEAD_OLD}]
    assert ar.structural(flag) == flag and ar.triggering(flag) == flag


def test_a4_a_repair_that_keeps_the_unmatched_lead_number_is_refused():
    from linklib import answer_repair as ar
    g = ar.lead_guard(_rows204())
    assert "no sent figure" in g(LEAD_OLD, LEAD_KEEPS)           # it added 35% but kept "100%": the same flag would ship
    assert g(LEAD_OLD, LEAD_CLEAN) == ""


def test_a4_splice_leaves_the_text_and_records_the_refusal_when_the_repair_keeps_the_number():
    from linklib import answer_repair as ar
    text = LEAD_OLD + "\n\nBody sentence."
    flags = [{"phrase": ar.LEAD_NUMBER, "snippet": LEAD_OLD}]
    items = ar.build_items(text, flags)
    disc: list = []
    out, reps = ar.splice(text, items, {items[0]["id"]: LEAD_KEEPS}, guard=ar.lead_guard(_rows204()), discarded=disc)
    assert out == text and reps == [] and disc and "no sent figure" in disc[0]["why"]
    out2, reps2 = ar.splice(text, items, {items[0]["id"]: LEAD_CLEAN}, guard=ar.lead_guard(_rows204()))
    assert out2.startswith(LEAD_CLEAN) and len(reps2) == 1


# --- A1/A2: a which-line-moves-most question is answered by ranking the computed changes ------------------------------

from linklib import benchmark_prestep as bp  # noqa: E402
from linklib import table_render as trr  # noqa: E402
from linklib import answer_lint as al  # noqa: E402
from linklib import answer_repair as ar  # noqa: E402

RANK_Q = "Which of S&M, R&D, and G&A is growing fastest at $20M-$50M ARR?"
SETTINGS = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}


def _pct(report, year, period, band, metric, denom, value, source, basis="ARR"):
    return frow(source=source, report=report, year=year, data_period=period, basis=basis, band=band, segment="All",
                metric=metric, denominator=denom, value=value, unit="percent")


@pytest.fixture
def lib205(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    # Alpha prints S&M as percent of ARR in two editions: up 6 points. Beta prints R&D and G&A as percent of revenue:
    # R&D down 14, G&A unchanged (no computed line).
    load_report(db, "al-2025", [_pct("Alpha Benchmarks 2025", "2025", "Q2 2025", "$20-50M", "S&M spend", "percent of ending ARR", "29", "Alpha")])
    load_report(db, "al-2026", [_pct("Alpha Benchmarks 2026", "2026", "Q2 2026", "$20-50M", "S&M spend", "percent of ending ARR", "35", "Alpha")])
    load_report(db, "be-2025", [_pct("Beta Benchmarks 2025", "2025", "CY-24", "$20M-$50M", m, "percent of revenue", v, "Beta", "Revenue")
                                for m, v in (("R&D expense", "36"), ("G&A expense", "15"))])
    load_report(db, "be-2026", [_pct("Beta Benchmarks 2026", "2026", "CY-25", "$20M-$50M", m, "percent of revenue", v, "Beta", "Revenue")
                                for m, v in (("R&D expense", "22"), ("G&A expense", "15"))])
    return db


def _plan(db, q=RANK_Q):
    def _no_split():
        raise RuntimeError("no split call in this test")
    return bp.plan_turn(db, q, tier="standard", settings=SETTINGS, model="claude-sonnet-4-6", remaining_usd=None, client_factory=_no_split)


@pytest.mark.parametrize("q,intent", [("Which of those lines is growing fastest?", "up"), (RANK_Q, "up"),
                                      ("Which line fell the most?", "down"), ("Which items changed most?", "abs"),
                                      ("What is the median NRR?", ""), ("Which cohort is growing fastest?", "")])
def test_a1_ranking_intent(q, intent):
    assert fg.ranking_intent(q) == intent


def test_a2_a_ranking_question_that_names_the_lines_looks_up_every_one_of_them():
    """Turn 205: the rewrite named S&M, R&D and G&A; the splitter kept two and no family was detected, so S&M was never looked up."""
    assert fg.detect_expense_families(RANK_Q) == ["Sales and marketing expense", "Research and development expense",
                                                  "General and administrative expense"]
    assert fg.detect_expense_families("S&M and R&D headcount, which is growing fastest") == []


def test_a1_the_turn_ranks_one_computed_change_per_line_largest_rise_first(lib205):
    ps = _plan(lib205)
    assert ps.ranking["intent"] == "up"
    order = [fg.shift_line_label(x) for x in ps.ranking["shifts"]]
    assert order == ["S&M", "R&D"], order
    assert ps.ranking["none_lines"] == ["G&A"]
    assert "RANKING QUESTION" in ps.plan_text and "No change was computed for G&A" in ps.plan_text
    assert ps.shifts[0] is ps.ranking["shifts"][0]


def _ranked():
    sm = {"metric": "sales and marketing spend", "band": "$20-50M", "statistic": "median", "kind": "points", "size": 6.0, "delta": 6.0, "unit": "percent", "basis": "arr", "line_item": "sm",
          "line": "sales and marketing spend at $20-50M (median): up 6 points, from 29% (Alpha 2025, Q2 2025) to 35% (Alpha 2026, Q2 2026), a 1-year span; one series: Alpha; derived from stored reports",
          "from": {"report_slug": "al-2025", "source": "Alpha", "report": "Alpha Benchmarks 2025", "year": "2025", "period": "Q2 2025", "value": "29", "report_named": True},
          "to": {"report_slug": "al-2026", "source": "Alpha", "report": "Alpha Benchmarks 2026", "year": "2026", "period": "Q2 2026", "value": "35", "report_named": True}}
    rd = {"metric": "R&D expense", "band": "$20M-$50M", "statistic": "median", "kind": "points", "size": 14.0, "delta": -14.0, "unit": "percent", "basis": "revenue", "line_item": "rd",
          "line": "R&D expense at $20M-$50M (median): down 14 points, from 36% (Beta 2025, CY-24) to 22% (Beta 2026, CY-25), a 1-year span; one series: Beta; derived from stored reports",
          "from": {"report_slug": "be-2025", "source": "Beta", "report": "Beta Benchmarks 2025", "year": "2025", "period": "CY-24", "value": "36", "report_named": True},
          "to": {"report_slug": "be-2026", "source": "Beta", "report": "Beta Benchmarks 2026", "year": "2026", "period": "CY-25", "value": "22", "report_named": True}}
    return sm, rd


def test_a1_a_rising_line_ranks_ahead_of_a_bigger_fall_when_the_question_asks_what_grows_fastest():
    sm, rd = _ranked()
    assert [x["line_item"] for x in fg.rank_by_intent([rd, sm], "up")] == ["sm", "rd"]
    assert [x["line_item"] for x in fg.rank_by_intent([sm, rd], "down")] == ["rd", "sm"]
    assert [x["line_item"] for x in fg.rank_by_intent([sm, rd], "abs")] == ["rd", "sm"]


def test_a1_the_ranking_sentence_names_size_span_report_and_basis_and_says_the_bases_differ():
    sm, rd = _ranked()
    cite = lambda r: {"al-2025": 2, "al-2026": 1, "be-2025": 4, "be-2026": 3}.get(r["report_slug"])
    out = trr.ranking_sentence([sm, rd], "up", cite, none_lines=["G&A"])
    first = out.split(". ")[0]
    assert "S&M rose 6 points" in first and "29% to 35% of ARR" in first and "Alpha" in first and "Q2 2025 to Q2 2026" in first
    assert "R&D fell 14 points" in first and "36% to 22% of revenue" in first
    assert "[2] [1]" in out and "[4] [3]" in out
    assert "different reports and bases" in out and "No change was computed for G&A." in out


def test_a1_a_lead_that_does_not_rank_is_flagged_and_replaced_in_code_not_by_a_model():
    """Turn 205's first draft opened "G&A is the only line with no computed change in the data." (no figure), and the repair that
    followed invented 'G&A held at 15% from CY-22 to CY-25'."""
    sm, rd = _ranked()
    ranking = {"intent": "up", "shifts": [sm, rd], "none_lines": ["G&A"]}
    draft = "G&A is the only line with no computed change in the data.\n\nSecond paragraph."
    flags = al.ranking_lead_problems(draft, ranking)
    assert [f["phrase"] for f in flags] == [ar.RANKING_FLAG]
    text, fixes = ar.code_fixes(draft, flags, [], [sm, rd], cite=lambda r: 1, ranking=ranking)
    assert fixes and fixes[0]["kind"] == "ranking lead"
    assert text.startswith("Ranked from the fastest-growing line") and "S&M rose 6 points" in text
    assert al.ranking_lead_problems(text, ranking) == []
    assert "Second paragraph." in text


def test_a1_a_lead_that_ranks_with_the_largest_line_first_passes():
    sm, rd = _ranked()
    ok = "S&M is the line growing fastest, up 6 points from 29% to 35% of ARR at Alpha; R&D fell 14 points."
    assert al.ranking_lead_problems(ok, {"intent": "up", "shifts": [sm, rd]}) == []
    assert al.ranking_lead_problems(ok, None) == [] and al.ranking_lead_problems(ok, {}) == []


def test_a1_the_ranking_flag_is_structural_and_triggers_repair():
    assert ar.RANKING_FLAG in ar.TRIGGER_PHRASES and ar.RANKING_FLAG in ar.STRUCTURAL


def test_a1_a_line_said_to_have_held_over_two_periods_is_flagged():
    """Turn 205's repaired lead: 'G&A median held at 15% of revenue from CY-22 to CY-25', no computed line behind it."""
    bad = "G&A median at $20M–$50M ARR held at 15% of revenue from CY-22 to CY-25, per Beta.[5][3]"
    assert [f["phrase"] for f in al.held_claim_problems(bad, [])] == ["line held flat with no computed line"]
    assert al.held_claim_problems("G&A was 15% in CY-25 [3].", []) == []
    assert al.held_claim_problems(bad, None) == []
    assert "line held flat with no computed line" in ar.TRIGGER_PHRASES


# --- A2: the shift chart draws every ranked line -----------------------------------------------------------------------

def test_a2_a_ranking_turn_charts_every_line_with_its_basis_in_the_label():
    from linklib import chart_render as cr
    sm, rd = _ranked()
    main = {"kind": "range", "bands": ["$20M-$50M"]}
    plain = cr.shift_spec([rd, sm], main=main, band="$20M-$50M")
    assert plain is not None and len(plain["rows"]) == 2      # both are in band here, so the filter alone does not hide S&M ...
    sm2 = dict(sm, band="$20M-$100M")
    assert len(cr.shift_spec([rd, sm2], main=main, band="$20M-$50M")["rows"]) == 1   # ... a band the main chart does not draw does
    spec = cr.shift_spec([sm2, rd], main=main, band="$20M-$50M", ranking=True)
    assert [r["label"].split(" · ")[0] for r in spec["rows"]] == ["Alpha", "Beta"] and len(spec["rows"]) == 2
    assert "% of ARR" in spec["rows"][0]["label"] and "% of revenue" in spec["rows"][1]["label"]


def test_a2_a_shift_carried_from_the_earlier_answer_still_draws_without_its_unit():
    """Turn 205: the S&M line was carried from turn 204 stored with no unit and bare values, and the chart skipped it."""
    from linklib import chart_render as cr
    sm, _ = _ranked()
    carried = {k: v for k, v in sm.items() if k not in ("unit", "basis", "line_item", "delta")}
    carried["carried"] = True
    spec = cr.shift_spec([carried], main={"kind": "range", "bands": ["$20-50M"]}, band="$20M-$50M")
    assert spec is not None and len(spec["rows"]) == 1


def test_a2_the_stored_shift_keeps_the_fields_a_later_turn_needs():
    sm, _ = _ranked()
    entry = bp.shift_log_entry(dict(sm, threshold=3.0, directional=False))
    for k in ("unit", "basis", "line_item", "delta"):
        assert entry[k] == sm[k]


# --- A6: one sources list ----------------------------------------------------------------------------------------------

import json  # noqa: E402
import pathlib  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402

from webapp.answer_render import render_answer_markdown, sources_disclosure_html  # noqa: E402
from linklib import answer_shape as ash  # noqa: E402

DIGEST = {"n": 4, "title": "High Alpha SaaS Benchmarks 2025 (digest: headcount by function)", "type": "library", "article_id": 77,
          "url": "https://highalpha.example.test/saas?digest=headcount-by-function",
          "label": {"org": "High Alpha (digest)", "work": "High Alpha SaaS Benchmarks 2025 (digest: headcount by function)", "year": "2025", "kind": "report"}}
REPORT_CITE = {"n": 1, "title": "High Alpha SaaS Benchmarks 2026", "type": "library", "figures": True, "url": "https://highalpha.example.test/saas",
               "label": {"org": "", "work": "High Alpha SaaS Benchmarks 2026", "year": "", "kind": "report"}}
UNSHOWN = {"n": 8, "title": "Mostly Metrics Benchmarking Club, May 2026", "type": "library", "figures": True, "url": "https://mm.example.test/x",
           "label": {"org": "", "work": "Mostly Metrics Benchmarking Club, May 2026", "year": "", "kind": "report"}}
FIG_TEXT = "Lead sentence [1] and [4].\n\n::: See the numbers\n| a | b |\n|---|---|\n| 1 | 2 [1] |\n:::"


def test_a6_the_sources_toggle_reads_go_deeper_and_there_is_no_sources_line_or_go_deeper_line():
    html = sources_disclosure_html([REPORT_CITE], "s1")
    assert "<summary>Go deeper: sources (1)</summary>" in html
    out = render_answer_markdown("Lead [1].\n\n:::srcline\n[1] High Alpha\n:::", [REPORT_CITE], "s1")
    assert "srcline" not in out and "High Alpha</p>" not in out          # a stored sources line is dropped quietly
    import webapp.answer_render as arm
    assert not hasattr(arm, "go_deeper_html") and not hasattr(arm, "go_deeper_items")


def test_a6_a_digest_entry_is_its_reports_name_and_the_topic():
    ash_c = dict(DIGEST)
    ash.assemble_chart_answer  # imported for the shape; the entry fields come from digest_entry
    assert ash.digest_entry(ash_c, {}, {77: "High Alpha SaaS Benchmarks 2025"}) == ("High Alpha SaaS Benchmarks 2025", "headcount by function")
    assert ash.digest_entry(REPORT_CITE, {}, {}) is None
    c = dict(DIGEST, display_name="High Alpha SaaS Benchmarks 2025", display_topic="headcount by function")
    html = sources_disclosure_html([c], "s1")
    assert "<i>High Alpha SaaS Benchmarks 2025</i>: headcount by function" in html and "(digest" not in html


def test_a6_two_citations_that_name_the_same_source_are_one_row_listing_both_numbers():
    a = dict(REPORT_CITE)
    b = dict(REPORT_CITE, n=5)
    html = sources_disclosure_html([a, b], "s1")
    assert html.count('class="ask-src-row"') == 1 and "[1] [5]" in html and 'id="src-s1-5"' in html and "sources (1)" in html


def test_a6_a_figures_answer_lists_only_the_sources_it_shows_a_marker_for():
    html = sources_disclosure_html([REPORT_CITE, DIGEST, UNSHOWN], "s1", FIG_TEXT)
    assert "sources (2)" in html and "Mostly Metrics" not in html
    assert "sources (3)" in sources_disclosure_html([REPORT_CITE, DIGEST, UNSHOWN], "s1", "Plain answer [1].")   # not a figures answer


NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node not available")
def test_a6_the_live_twin_renders_the_same_list(tmp_path):
    import webapp.app as appmod
    src = pathlib.Path(appmod.__file__).read_text()
    i = src.index("function escapeHtml(s) {{")
    j = src.index("// Below-answer list")
    k = src.index("function citeDomain(u) {{")
    l = src.index("// What this question cost")
    m = src.index("function srcEntryHtml(c) {{")
    n = src.index("// Per-answer feedback: one tap records")
    js = (src[i:j] + src[k:l] + src[m:n]).replace("{{", "{").replace("}}", "}").replace("\\\\", "\\").replace(
        "{_ASK_CHART_JS}", __import__("linklib.chart_render", fromlist=["CHART_JS"]).CHART_JS)
    cites = [REPORT_CITE, dict(DIGEST, display_name="High Alpha SaaS Benchmarks 2025", display_topic="headcount by function"),
             dict(REPORT_CITE, n=5), UNSHOWN]
    text = FIG_TEXT + " [5]"
    script = tmp_path / "src.js"
    script.write_text("var CITES=[];var CITE_SCOPE='t';\n" + js + "\nprocess.stdout.write(srcListHtml({citations: " + json.dumps(cites)
                      + ", answer: " + json.dumps(text) + "}));")
    live = subprocess.run([NODE, str(script)], capture_output=True, text=True, check=True).stdout
    norm = lambda s: s.replace("&#x27;", "&#39;").replace("&quot;", '"').replace("&#39;", "'")
    server = sources_disclosure_html([{k_: v for k_, v in c.items() if k_ != "article_id"} for c in cites], "t", text)
    assert norm(live).startswith(norm(server)) and "sources (2)" in server


# --- A7: the vocabulary page splits at the badge's own line -------------------------------------------------------------

@pytest.fixture
def vocab_client(tmp_path, monkeypatch):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "w.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib
    from fastapi.testclient import TestClient
    import webapp.app as a
    importlib.reload(a)
    c = TestClient(a.app)
    assert c.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False).status_code in (200, 303)
    return c, a


def test_a7_the_page_shows_the_phrases_the_badge_counts_apart_from_the_ones_seen_once(vocab_client):
    c, a = vocab_client
    lib = a._lib()
    for q, ph in (("q1", ["robotics founders", "seed stage"]), ("q2", ["robotics founders"]), ("q3", ["pay as you go"])):
        lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json) VALUES (1,?,?,?,?)",
                         (q, "a", "2026-12-12T00:00:00", json.dumps({"signals": {"leftover": ph}})))
    lib.conn.commit()
    badge = lib.count_undecided_phrases() if hasattr(lib, "count_undecided_phrases") else None
    lib.close()
    page = c.get("/admin/fpa-buddy/vocabulary").text
    often, once = page.index("Seen in 2 or more questions (1)"), page.index("Seen once (2)")
    assert often < page.index("robotics founders") < once < page.index("pay as you go") < page.index("seed stage")
    assert "These are the phrases the admin badge counts." in page
    if badge is not None:
        assert badge == 1


def test_a7_approve_and_reject_share_one_width_class_and_the_token_is_defined(vocab_client):
    c, a = vocab_client
    lib = a._lib()
    lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json) VALUES (1,'q','a','2026-12-12T00:00:00',?)",
                     (json.dumps({"signals": {"leftover": ["pay as you go"]}}),))
    lib.conn.commit(); lib.close()
    page = c.get("/admin/fpa-buddy/vocabulary").text
    # PR 2 of the Admin Buddy regroup: the pair shares one equal-width grid (`.apr-btns`), replacing the 96px min-width class.
    assert page.count('class="btn" disabled>Approve') == 1 and page.count('class="btn btn-ghost">Reject') == 1
    assert ".apr-btns{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr)" in page and ".apr-btns .btn{width:100%;}" in page


# --- B2: an older edition's digest is dropped when a newer edition has one on the same topic -------------------------------

from tests.figures_fixtures import add_digest  # noqa: E402


def _two_editions(lib, topic_old="ai headcount", topic_new="ai headcount"):
    load_report(lib, "al-2025", [_pct("Alpha Benchmarks 2025", "2025", "Q2 2025", "$20-50M", "S&M spend", "percent of ending ARR", "29", "Alpha")])
    load_report(lib, "al-2026", [_pct("Alpha Benchmarks 2026", "2026", "Q2 2026", "$20-50M", "S&M spend", "percent of ending ARR", "35", "Alpha")])
    a = add_digest(lib, "al-2025", "old", f"Alpha Benchmarks 2025 (digest: {topic_old})", "https://a.example.test/b?digest=al-2025")
    b = add_digest(lib, "al-2026", "new", f"Alpha Benchmarks 2026 (digest: {topic_new})", "https://a.example.test/b?digest=al-2026")
    return a, b


def test_b2_the_older_editions_digest_goes_when_a_newer_edition_has_one_on_the_same_topic(lib):
    old, new = _two_editions(lib)
    kept, drops = fg.apply_digest_editions(lib, [{"id": old}, {"id": new}, {"id": 999999}])
    assert [h["id"] for h in kept] == [new, 999999]
    assert drops == [{"digest": "Alpha Benchmarks 2025 (digest: ai headcount)", "year": 2025, "newer_year": 2026}]


def test_b2_a_different_topic_or_no_newer_edition_keeps_the_digest(lib):
    old, new = _two_editions(lib, topic_old="arr growth")
    kept, drops = fg.apply_digest_editions(lib, [{"id": old}, {"id": new}])
    assert [h["id"] for h in kept] == [old, new] and drops == []
    kept, drops = fg.apply_digest_editions(lib, [{"id": old}])
    assert drops == []


def test_b2_a_question_about_change_over_time_keeps_both_and_a_drop_is_recorded_in_the_log(lib):
    old, new = _two_editions(lib)
    ps = bp.Prestep(active=True)
    hits = [{"id": old}, {"id": new}]
    out, _ = bp.apply_digest_editions(lib, ps, "how has S&M spend changed over the years?", hits, [hits])
    assert [h["id"] for h in out] == [old, new] and ps.digest_edition_drops == []
    out, sub = bp.apply_digest_editions(lib, ps, "what is S&M spend at 20-50M?", hits, [hits])
    assert [h["id"] for h in out] == [new] and [h["id"] for h in sub[0]] == [new]
    assert ps.log()["digest_edition_drops"][0]["newer_year"] == 2026
