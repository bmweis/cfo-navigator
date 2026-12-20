"""Round 9 (2026-12-16), D1 to D11, built from the rows and answer text the brief quotes for ask_questions 226 to 229. Values the
brief does not quote are NOT invented: where a fixture needs one to exist (a band, a period) the test says so."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
import round8_fixtures as r8  # noqa: E402
from round8_fixtures import g  # noqa: E402
from linklib import answer_lint as al, answer_strip as st, citation_check as cc, corroborate as co, figures as fg  # noqa: E402
from linklib import standard_slices as ss  # noqa: E402


# --- D1, D2: statistics match by level across reports, and the line names the level ---------------------------------------------------

def _cac_rows():
    """229's shape: High Alpha $20M-$50M CAC payback median 20 -> 11 and p25 11 -> 8 months (Q2 2025 to Q2 2026); Mostly Metrics prints
    "bottom quartile" 53 months (the BAD end of a lower-is-better metric, quoted) and, at the good end, a top quartile whose value the
    brief does not quote (9 here, invented to give the good-end comparison something to find)."""
    mk = lambda src, rep, yr, per, v, stat, band="$20M-$50M", seg="All", den="months of gross margin": g(
        src, rep, yr, per, seg, v, "90", den, metric="CAC payback", band=band, basis="ARR", unit="months", stat=stat)
    return {"ha-2025": [mk("High Alpha", "High Alpha SaaS Benchmarks 2025", "2025", "Q2 2025", "11", "p25")],
            "ha-2026": [mk("High Alpha", "High Alpha SaaS Benchmarks 2026", "2026", "Q2 2026", "8", "p25"),
                        mk("High Alpha", "High Alpha SaaS Benchmarks 2026", "2026", "Q2 2026", "11", "median")],
            "mm-2026": [mk("Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", "2026", "LTM 2026-05", "53", "bottom quartile", band="$25M-$50M"),
                        mk("Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", "2026", "LTM 2026-05", "9", "top quartile", band="$25M-$50M")]}


def _p25_move(lib):
    res = fg.find_figures(lib, "CAC Payback", band="$20M-$50M", all_editions=True, limit=100)
    ha = sorted([r for r in res["rows"] if r["source"] == "High Alpha" and fg.stat_of(r) in ("bottom_quartile", "p25")],
                key=lambda r: fg.period_year(r["data_period"]))
    assert len(ha) == 2, [(r["source"], fg.stat_of(r)) for r in res["rows"]]
    a, b = ha
    mk = lambda r: {"report_slug": r["report_slug"], "source": r["source"], "report": r["report"], "year": r["report_year"],
                    "period": r["data_period"], "value": r["value"], "figure_key": r["figure_key"], "page": r.get("page", "")}
    return {"metric": "CAC payback", "canonical": "CAC Payback", "band": "$20M-$50M", "segment": "", "statistic": b["statistic"],
            "stat_std": fg.stat_of(b), "level": fg.shift_level(b), "unit": "months", "pop_std": {}, "series": "High Alpha",
            "delta": -3.0, "large_move": True, "from": mk(a), "to": mk(b)}, a, b


def test_d1_a_good_end_quartile_is_compared_only_with_good_end_figures(tmp_path):
    lib = r8.lib_with(tmp_path, _cac_rows())
    sh, a, b = _p25_move(lib)
    assert fg.shift_level(b) == "strong"                         # p25 on a lower-is-better metric: the good end
    others = co.comparable_rows(lib, sh, "")
    vals = {r["value"] for r in others}
    assert "9" in vals and "53" not in vals                     # the bad-end "bottom quartile" 53 months never stands in


def test_d1_the_median_still_matches_only_the_median(tmp_path):
    lib = r8.lib_with(tmp_path, _cac_rows())
    sh, a, b = _p25_move(lib)
    sh = dict(sh, statistic="median", stat_std="median", level="typical")
    assert all(fg.stat_of(r) == "median" for r in co.comparable_rows(lib, sh, ""))


def test_d2_move_lines_use_level_words_never_a_token(tmp_path):
    lib = r8.lib_with(tmp_path, _cac_rows())
    sh, a, b = _p25_move(lib)
    mv = co.check_moves(lib, [sh], "")
    line = mv["line"]
    assert "best quartile" in line and "p25" not in line and "bottom_quartile" not in line and "bottom quartile" not in line
    assert "from 11 months to 8 months (Q2 2025 to Q2 2026)" in line


def test_d2_a_printed_bottom_quartile_on_a_lower_is_better_metric_reads_worst():
    assert fg.level_words("bottom_quartile", "strong", "lower") == "best quartile"      # positional p25 read by default
    assert fg.level_words("bottom_quartile", "weak", "lower") == "worst quartile"       # the report's own "bottom quartile"
    assert fg.level_words("p75", "strong", "higher") == "top quartile" and fg.level_words("p10", "lagging", "higher") == "bottom decile"
    assert fg.level_words("median", "typical", "lower") == "median"


def test_d3_a_move_is_one_short_sentence_with_its_own_markers_and_at_most_three(tmp_path):
    lib = r8.lib_with(tmp_path, _cac_rows())
    sh, a, b = _p25_move(lib)
    mv = co.check_moves(lib, [sh] * 5, "")
    assert len(mv["moves"]) == co.MAX_MOVES
    out = co.render_line(mv, lambda r: {"ha-2025": 1, "ha-2026": 2}.get(r.get("report_slug") or r.get("slug")), [])
    assert len(out.split("\n\n")) == 3 and all(len(re.split(r"(?<=[.!?])\s+(?=[A-Z])", x)) == 1 for x in out.split("\n\n"))
    assert "[1]" in out and "[2]" in out


# --- D4: a strip never removes the front of a sentence ----------------------------------------------------------------------------------

S229 = "High Alpha's median fell from 20 months[2] (Q2 2025) to 11 months[1] (Q2 2026)—a move not corroborated by the other reports."


def test_d4_the_strips_split_only_at_a_real_sentence_end():
    assert st._SENT.split(S229) == [S229]
    assert cc._SPLIT.split(S229) == [S229]
    assert st._SENT.split("It rose.[1] Then it fell.") == ["It rose.[1]", "Then it fell."]


def test_d4_a_fragment_is_flagged_and_a_whole_sentence_is_not():
    frag = "(Q2 2025) to 11 months[1] (Q2 2026)—a move not corroborated by the other reports."
    assert [f["phrase"] for f in al.fragment_problems(frag)] == ["sentence fragment"]
    assert not al.fragment_problems(S229) and not al.fragment_problems("Median CAC payback is 11 months[1].")
    assert "sentence fragment" in __import__("linklib.answer_repair", fromlist=["x"]).TRIGGER_PHRASES


# --- D5: a range in the lead ----------------------------------------------------------------------------------------------------------

def test_d5_an_older_editions_figure_cannot_end_a_lead_range_even_when_a_sent_row_prints_it():
    lead = "The median CAC payback across the most recent surveys runs from 11 to 20 months [5]."
    older = {"report_slug": "emergence-2024", "value_num": 20.0, "value": "20", "older_edition": True}
    cur = {"report_slug": "ha-2026", "value_num": 11.0, "value": "11"}
    shift = {"from": {"value": "20"}, "to": {"value": "11"}}
    fl = al.range_end_problems(lead, [older, cur], [shift])
    assert any(f["phrase"] == al.PHRASE_RANGE_END for f in fl)
    assert any(f["phrase"] == al.PHRASE_RANGE_END for f in al.range_end_problems(lead, [older, cur], []))     # no computed shift needed


def test_d5_a_cross_report_range_in_the_lead_needs_both_ends_cited():
    a = {"report_slug": "ha-2026", "value_num": 11.0, "value": "11"}
    b = {"report_slug": "mm-2026", "value_num": 20.0, "value": "20"}
    bad = al.range_end_problems("The median runs from 11 to 20 months [5].", [a, b], [])
    assert [f["phrase"] for f in bad] == [al.PHRASE_LEAD_RANGE]
    good = al.range_end_problems("The median runs from 11 months [1] to 20 months [2].", [a, b], [])
    assert not good
    assert "range in the lead needs both ends named and current" in __import__("linklib.answer_repair", fromlist=["x"]).STRUCTURAL


# --- D6: the companion sentence keeps its citation ---------------------------------------------------------------------------------------

def test_d6_a_companion_sentence_with_a_figure_two_reports_print_is_cited_to_the_pinned_report():
    text = ("KeyBanc's 2026 AI x Software Benchmark reports a bootstrapped median ARR growth of 24% for 2025A. "
            "ARR growth tracks the recurring run rate, revenue growth tracks recognised revenue.")
    carriers = {4: {(24.0, "%")}, 2: {(24.0, "%")}}                      # KeyBanc [4] and Mostly Metrics [2] both print 24%
    import re
    pinned = [(re.compile(r"\bARR growth\b", re.I), {4})]
    out, changes, amb = cc.check_citations(text, carriers, {}, pinned=pinned)
    first = out.split(" ARR growth tracks")[0]
    assert first.rstrip().endswith("[4]"), out
    assert not amb
    # without the pin the sentence stays bare and ambiguous (the production behaviour)
    out0, _c0, amb0 = cc.check_citations(text, carriers, {})
    assert "[4]" not in out0 and amb0


# --- D7: the companion block carries its own same-size line ----------------------------------------------------------------------------

def test_d7_the_companion_line_survives_a_different_wording_of_the_base():
    import test_round7_corroborate as t7
    reports = dict(r8.real_rows(True))
    reports["sc-2026"] = [g("SaaS Capital", "SaaS Capital 2026 Benchmarks", "2026", "2025", seg, v, "~1000", "percent change in revenue",
                            metric="Revenue growth", basis="ARR") for seg, v in (("Equity-backed", "25"), ("Bootstrapped", "20"))]
    reports["sc-2025"] = t7.saas_capital()                                # SaaS Capital 2025 Figure 4 by ARR band, "percent of prior-year revenue"
    import tempfile, pathlib
    lib = r8.lib_with(pathlib.Path(tempfile.mkdtemp()), reports, batch29=True)
    r, _e = ss.parse_slice_tsv("dimension\traw_name\tstd_value\tstatus\nownership\tEquity-backed\tequity_backed\tsafe\n")
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    ps = r8.plan(lib, r8.Q221)
    (cp,) = [c for c in ps.companion_patterns if c["metric"] == "Revenue Growth"]
    assert "At the same size, SaaS Capital 2025 (2024 data)" in cp["line"] and "5 of 6 ARR bands" in cp["line"]


# --- D9: a split between reports reads as a disagreement -------------------------------------------------------------------------------

def test_d9_two_reports_pointing_opposite_ways_read_reports_disagree_and_the_basis_note_follows_its_report():
    cells = [{"slug": "emerg", "name": "Emergence Beyond Benchmarks 2025", "period": "CY-24", "band": "", "band_basis": "ARR", "year": 2025,
              "vals": {0: 107.0, 1: 100.0}, "rows": {}, "row": {}, "cited_source": "", "den_note": "definition not stated"},
             {"slug": "ha", "name": "High Alpha 2026", "period": "Q2 2026", "band": "", "band_basis": "ARR", "year": 2026,
              "vals": {0: 98.0, 1: 104.0}, "rows": {}, "row": {}, "cited_source": "", "den_note": ""}]
    pat = co.build_pattern(cells, ["AI-native", "Other SaaS"], "", None, "percent", 2026)
    line = pat["line"]
    assert ("Reports disagree: Emergence Beyond Benchmarks 2025 (definition not stated) puts AI-native higher, "
            "High Alpha 2026 puts Other SaaS higher") in line
    assert "split 1 to 1" not in line and "Not seen" not in line
    assert line.count("definition not stated") == 1                        # the note is not repeated at the end


# --- D11: the page prefix -----------------------------------------------------------------------------------------------------------------

def test_d11_a_stored_page_prints_one_prefix():
    assert fg.page_text("p. 11") == "p. 11" and fg.page_text("8") == "p. 8" and fg.page_text("P. 16") == "P. 16" and fg.page_text("") == ""


# --- D10: the cleanup runs once more, under its own flag and log ----------------------------------------------------------------------

def _turn(lib, question):
    return lib.record_ask_question(1, question, "a", "m", "standard", True, False, False)


def test_d10_the_second_cleanup_removes_a_row_the_new_rule_finds_in_line_and_keeps_a_checked_row(tmp_path):
    import json
    lib = r8.lib_with(tmp_path, _cac_rows())
    t = _turn(lib, "What's a good CAC payback for a $20M-$50M company?")
    res = fg.find_figures(lib, "CAC Payback", band="$20M-$50M", all_editions=True, limit=100)
    p25 = next(r for r in res["rows"] if r["report_slug"] == "ha-2026" and fg.stat_of(r) in ("bottom_quartile", "p25"))
    med = next(r for r in res["rows"] if r["report_slug"] == "ha-2026" and fg.stat_of(r) == "median")
    # round 7's wording compared the 8-month good-end figure with the 53-month bad-end one and called it "not seen elsewhere"
    old_line = "High Alpha p25 fell from 11 mo to 8 mo; not seen elsewhere: Mostly Metrics 2026 puts $5-25M at 53 mo"
    lib.record_figure_rechecks([{"figure_key": p25["figure_key"], "trigger": "move", "metric": "CAC payback", "band": "$20M-$50M", "check_line": old_line},
                                {"figure_key": med["figure_key"], "trigger": "move", "metric": "CAC payback", "band": "$20M-$50M", "check_line": "z"}], t)
    lib.set_setting(co.CLEANUP_FLAG, "2026-12-15")                       # the first cleanup already ran
    out = co.cleanup_rechecks(lib, replan=lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("no plan")), flag=co.CLEANUP9_FLAG, log=co.CLEANUP9_LOG)
    assert out["ran"] and out["removed"]
    by_val = {x["value"]: x["reason"] for x in out["removed"]}
    assert "in line with another report" in by_val.get("8", "")          # 8 months (good end) is in line with the good-end 9, not the bad-end 53
    assert json.loads(lib.get_setting(co.CLEANUP9_LOG)) == out["removed"] and lib.get_setting(co.CLEANUP9_FLAG)
    assert co.cleanup_rechecks(lib, flag=co.CLEANUP9_FLAG, log=co.CLEANUP9_LOG)["ran"] is False      # once, behind its own flag
    assert lib.get_setting(co.CLEANUP_FLAG) == "2026-12-15"                                           # the first flag is untouched


# --- D11 on the page, and D3's placement -------------------------------------------------------------------------------------------------

def test_d11_the_recheck_page_prints_p_dot_once(monkeypatch, tmp_path):
    import importlib
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SAVE_TOKEN", "savetok")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    lib = appmod._lib()
    try:
        reps = r8.rows_223()
        for slug, rows in reps.items():
            r8.fx.load_report(lib, slug, rows)
        ids = [r["id"] for r in lib.conn.execute("SELECT id FROM benchmark_figures ORDER BY id")]
        lib.conn.execute("UPDATE benchmark_figures SET page = ? WHERE id = ?", ("p. 11", ids[0]))
        lib.conn.execute("UPDATE benchmark_figures SET page = ? WHERE id = ?", ("8", ids[1]))
        lib.conn.commit()
        for i in ids[:2]:
            lib.record_figure_rechecks([{"figure_key": i, "trigger": "move", "metric": "NDR", "band": "$50M+", "check_line": "x"}], 1)
    finally:
        lib.close()
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    page = c.get("/admin/fpa-buddy/figures/recheck").text
    assert "p. 11</td>" in page and "p. 8</td>" in page and "p. p." not in page


def test_d3_move_lines_sit_under_the_shift_chart_or_in_see_the_numbers(tmp_path):
    from types import SimpleNamespace
    from linklib import answer_shape as sh_
    lib = r8.lib_with(tmp_path, _cac_rows())
    mv_sh, a, b = _p25_move(lib)
    mv = co.check_moves(lib, [mv_sh], "")
    ps = SimpleNamespace(table_rows=[a, b], chart=None, subs=[], see_clauses=[], ranking={}, asked_groups=[], drivers={}, extra_charts=[],
                         pop_notes=[], companions=[], companion_patterns=[], corroboration=mv, definition_block="", period_note={}, shifts=[])
    out, tinfo = sh_.assemble_chart_answer("Median CAC payback is 11 months [1].", ps, [], lambda r: 1)
    assert "best quartile fell from 11 months to 8 months" in out
    # no shift chart here, so the move sits inside the "See the numbers" block, after the opening line and not before it
    assert out.index("Median CAC payback") < out.index(":::") < out.index("best quartile fell")
