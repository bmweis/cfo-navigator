"""FP&A Buddy answer accuracy (2026-12-12): sentence repair before any full retry, a citation check by code, the prose lints
(C1 to C6), heuristics in their own table (D), the plan-label fix (E) and one numbering in the sources line (B).

Every fixture is INVENTED and shaped like the sentences quoted from production turns 182 to 186 (see the PR); none is a
production row."""
import json
import os
import pathlib
import sys
import tempfile
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import org_spend_fixtures as F  # noqa: E402

from linklib import agent, answer_lint as al, benchmark_prestep as bp, figures as fg, table_render as tr  # noqa: E402
from tests.test_answer_redesign import ARR, _ps, cite_of, row  # noqa: E402


# --- scripted end-to-end turn ------------------------------------------------------------------------------------

def run(monkeypatch, tmp_path, first, repair=None, retry=None, setting=None, budget=None, raise_on=None):
    """One real answer_question turn with a scripted model. `first` is the answer text; `repair` the JSON the repair call
    returns (or a callable of the prompt); `retry` the text the full-retry call returns. Returns (answer, calls)."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    lib = F.make_lib(tmp_path / "t.db")
    if setting is not None:
        lib.set_setting("buddy_retry_enabled", setting)
    calls = []

    def create(**kw):
        calls.append(kw)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        if kw.get("max_tokens") == bp.SPLIT_MAX_TOKENS:
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(F.SPLIT_35))],
                                   usage=SimpleNamespace(input_tokens=300, output_tokens=200))
        if str(kw.get("system", "")).startswith("You repair"):
            if raise_on == "repair":
                raise RuntimeError("boom")
            body = repair(kw["messages"][0]["content"]) if callable(repair) else repair
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=body or '{"repairs":[]}')], usage=usage)
        if len(kw.get("messages", [])) > 1 and "broke these rules" in str(kw["messages"][-1]["content"]):
            if raise_on == "retry":
                raise RuntimeError("boom2")
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=retry or first, citations=None)], usage=usage,
                                   stop_reason="end_turn")
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=first, citations=None)], usage=usage, stop_reason="end_turn")

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    monkeypatch.setattr(agent, "_get_client", lambda: client)
    orig = bp.run_split
    monkeypatch.setattr(bp, "run_split", lambda qq, c, m, client_factory=None: orig(qq, c, m, client_factory=lambda: client))
    ans = agent.answer_question(lib, F.QUESTION_35, effort="standard", use_library=True, use_feed=False, use_web=False,
                                budget_usd=budget)
    assert not ans.failed, ans.error
    return ans, calls


GOOD = "Sales and marketing runs 30% to 38% of revenue at this size.\n\n{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}"
VAGUE = "Sales and marketing runs 30% to 38% of revenue at this size. Margins run in the high 70s.\n\n{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}"


def repair_calls(calls):
    return [c for c in calls if str(c.get("system", "")).startswith("You repair")]


def _ids_for(prompt, needle):
    out = []
    for blk in prompt.split("\n["):
        if needle in blk:
            out.append(int(blk.split("]")[0].lstrip("[")))
    return out


# --- step 1: code fixes, no model call ---------------------------------------------------------------------------

def _cac_rows():
    mk = lambda st, v: row("ha", "High Alpha", stat=st, value=str(v), metric="CAC payback", unit="months", denom="months")
    return [mk("p25", 8), mk("median", 11), mk("p75", 21)]


def test_a_quarter_written_for_a_quartile_is_replaced_in_code_with_no_model_call():
    from linklib import answer_repair as ar
    text = "High Alpha shows the best quarter recovering in 8 months and the slowest quarter at 21 months [1]."
    flags = al.lint_answer(text, shifts=[], rows=_cac_rows(), question="CAC payback?")
    assert any(f["phrase"] == "quarter used for a quartile" for f in flags)
    out, fixes = ar.code_fixes(text, flags, _cac_rows(), [])
    assert "quarter" not in out.lower().replace("quartile", "") and "quartile" in out
    assert [f["kind"] for f in fixes] == ["quarter", "quarter"]
    assert not [f for f in al.lint_answer(out, shifts=[], rows=_cac_rows(), question="CAC payback?") if f["phrase"] == "quarter used for a quartile"]


def test_a_change_sentence_is_replaced_by_the_computed_lines_own_wording():
    from linklib import answer_repair as ar
    shift = {"metric": "CAC payback", "line": "High Alpha median CAC payback, $20-50M, 20 mo to 11 mo, 9 mo shorter, better, a 1-year span (derived from stored reports).",
             "size": 9.0, "kind": "points", "from": {"value": "20", "report_slug": "ha"}, "to": {"value": "11", "report_slug": "ha"}}
    text = "CAC payback is 11 months.\n\nThat is a 45 percent drop in one year for CAC payback.\n\nSomething else."
    flags = al.lint_answer(text, shifts=[shift], rows=_cac_rows(), question="CAC payback?")
    assert any(f["phrase"] == "percent change written by the model" for f in flags)
    out, fixes = ar.code_fixes(text, flags, _cac_rows(), [shift])
    assert "45 percent" not in out and "9 mo shorter" in out and "Something else." in out
    assert fixes and fixes[0]["kind"] == "change"


# --- step 2: sentence repair --------------------------------------------------------------------------------------

def test_a_flagged_sentence_is_repaired_and_spliced_in_place(monkeypatch, tmp_path):
    def repair(prompt):
        (i,) = _ids_for(prompt, "high 70s")
        return json.dumps({"repairs": [{"id": i, "text": "Gross margin runs at 74%."}]})
    ans, calls = run(monkeypatch, tmp_path, VAGUE, repair=repair)
    assert len(repair_calls(calls)) == 1
    assert "high 70s" not in ans.text and "Gross margin runs at 74%." in ans.text
    assert ans.text.index("30% to 38%") < ans.text.index("Gross margin runs at 74%.")      # in place, after the lead
    assert not [f for f in ans.lint_flags if f["phrase"] == "vague range instead of figures"]
    rec = ans.prestep["retry"]
    assert rec["repairs"][0]["before"] == "Margins run in the high 70s." and rec["repairs"][0]["after"] == "Gross margin runs at 74%."
    assert rec["repairs"][0]["rule"] and rec["cost_usd"] > 0 and not rec["full_retry"]
    # the repair's cost is in the turn's cost
    plain, _ = run(monkeypatch, pathlib.Path(tempfile.mkdtemp()), GOOD)
    assert ans.cost_usd > plain.cost_usd


def test_the_repair_request_holds_the_flagged_sentence_the_rows_and_the_voice_guide_not_the_documents(monkeypatch, tmp_path):
    ans, calls = run(monkeypatch, tmp_path, VAGUE, repair=lambda p: json.dumps({"repairs": []}))
    (rc,) = repair_calls(calls)
    body = rc["messages"][0]["content"]
    assert "Margins run in the high 70s." in body and "STORED ROWS" in body and "VOICE GUIDE" in rc["system"]
    assert isinstance(body, str)                                        # no document blocks
    first = [c for c in calls if c.get("max_tokens") == 2500][0]
    assert len(json.dumps(rc)) < len(json.dumps(first["messages"])) / 2


def test_with_the_switch_off_neither_repair_nor_retry_runs_and_the_flags_are_kept(monkeypatch, tmp_path):
    ans, calls = run(monkeypatch, tmp_path, VAGUE, setting="0")
    assert not repair_calls(calls)
    assert any(f["phrase"] == "vague range instead of figures" for f in ans.lint_flags)
    assert ans.prestep["retry"]["skipped"] == "retry off"


def test_a_slow_first_call_skips_repair_and_records_why(monkeypatch, tmp_path):
    from linklib import answer_repair as ar
    monkeypatch.setattr(ar, "TIME_LIMIT_S", -1.0)
    ans, calls = run(monkeypatch, tmp_path, VAGUE)
    assert not repair_calls(calls) and ans.prestep["retry"]["skipped"] == "skipped: time"


def test_a_cap_that_cannot_cover_the_repair_skips_it_and_records_why(monkeypatch, tmp_path):
    ans, calls = run(monkeypatch, tmp_path, VAGUE, budget=0.0001)
    assert not repair_calls(calls) and ans.prestep["retry"]["skipped"] == "skipped: cap"
    assert any(f["phrase"] == "vague range instead of figures" for f in ans.lint_flags)


def test_a_repair_error_keeps_the_first_draft(monkeypatch, tmp_path):
    ans, calls = run(monkeypatch, tmp_path, VAGUE, raise_on="repair")
    assert "Margins run in the high 70s." in ans.text and ans.prestep["retry"]["skipped"].startswith("repair error")


# --- step 3: a full retry only for a structural failure ----------------------------------------------------------

NOFIG = "Spend looks healthy for a company this size.\n\n{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}"


def test_a_failed_repair_of_a_lead_with_no_figure_falls_back_to_one_full_retry(monkeypatch, tmp_path):
    ans, calls = run(monkeypatch, tmp_path, NOFIG, repair=json.dumps({"repairs": []}), retry=GOOD)
    assert len(repair_calls(calls)) == 1
    retries = [c for c in calls if len(c.get("messages", [])) > 1 and "broke these rules" in str(c["messages"][-1]["content"])]
    assert len(retries) == 1                                            # never a loop
    assert "Spend looks healthy" not in ans.text and "30% to 38%" in ans.text
    fr = ans.prestep["retry"]["full_retry"]
    assert fr["first_draft"].startswith("Spend looks healthy") and fr["cost_usd"] > 0


def test_a_full_retry_error_keeps_the_first_draft(monkeypatch, tmp_path):
    ans, calls = run(monkeypatch, tmp_path, NOFIG, repair=json.dumps({"repairs": []}), raise_on="retry")
    assert "Spend looks healthy" in ans.text and "error" in ans.prestep["retry"]["full_retry"]


def test_with_the_switch_off_the_full_retry_does_not_run_either(monkeypatch, tmp_path):
    ans, calls = run(monkeypatch, tmp_path, NOFIG, setting="off")
    assert len(calls) == 2 and "Spend looks healthy" in ans.text        # the split and the answer only


# --- B: the citation check by code -----------------------------------------------------------------------------------

def test_a_sentence_citing_the_wrong_report_is_renumbered_to_the_one_source_that_carries_its_figure():
    from linklib import citation_check as cc
    text = "Emergence puts AI-native NRR at 132%. KeyBanc reports a median of 100% for AI-native companies and 102% for AI-interested companies.[1]"
    carriers = {1: {(132.0, "%")}, 11: {(100.0, "%"), (102.0, "%")}}
    out, changes, amb = cc.check_citations(text, carriers)
    assert out.endswith("companies.[11]") or "[11]" in out.split("Emergence")[1]
    assert "[1]" in out.split("KeyBanc")[0]                              # the uncited Emergence sentence got its citation
    assert {c["to"][0] for c in changes} == {1, 11} and not amb


def test_two_sources_carrying_one_figure_is_left_alone_and_flagged_ambiguous():
    from linklib import citation_check as cc
    text = "NRR runs at 105% for this band."
    out, changes, amb = cc.check_citations(text, {1: {(105.0, "%")}, 2: {(105.0, "%")}})
    assert out == text and not changes and amb and amb[0]["phrase"] == "citation ambiguous"


def test_an_article_figure_is_not_counted_as_unsent():
    """Production turns 180, 181 and 186 cite figures from an article, not a figures row: the lint accepts a number the cited
    article's own text carries (the guard behind the 'figure in the prose' fix)."""
    rows = [row("ha", "High Alpha", stat="median", value="40", metric="Pipeline coverage", unit="x")]
    text = "A cited article puts planning coverage near 2.86x and 2.5x [2]."
    art = al.numbers_in("Article text: coverage of 2.86x and 2.5x is typical.")
    assert not [f for f in al.lint_answer(text, shifts=[], rows=rows, source_numbers=art) if "no sent row" in f["phrase"]]


def test_every_marker_shown_anywhere_has_an_entry_in_the_sources_line():
    """Turn 184: the line listed [1] [2] [3] [8] while the tables cited [11] [5] [7] [4]."""
    from linklib import answer_shape as sh
    rows = ARR
    cite = cite_of(rows)
    ps = _ps(rows, None, [])                 # no chart: the prose cites [1]; the tables inside the collapse cite [2] and [3]
    cites: list = [{"n": 1, "url": "https://example.test/f", "title": "Figures: High Alpha"}]
    out, _ = sh.assemble_chart_answer("High Alpha puts the median at 40% [1].", ps, [], cite, citations=cites)
    import re
    assert ":::srcline" not in out            # round 4, A6: the one "Go deeper: sources" list replaced the sources line
    shown = {int(n) for n in re.findall(r"\[(\d{1,3})\]", out)}
    listed = {int(c["n"]) for c in cites}
    assert shown and shown <= listed, (shown, listed)


# --- C1 to C6: the prose lints -------------------------------------------------------------------------------------

def phrases(text, **kw):
    return {f["phrase"] for f in al.lint_answer(text, **kw)}


def test_c1_quarter_for_a_quartile():
    assert "quarter used for a quartile" in phrases("High Alpha shows the best quarter recovering in 8 months [1].", shifts=[], rows=_cac_rows())
    assert "quarter used for a quartile" not in phrases("Spend fell in the best quarter of 2025.", shifts=[], rows=_cac_rows())


def test_c2_a_percent_change_the_model_computed_is_flagged():
    assert "percent change written by the model" in phrases("That is a 45 percent drop in one year.", shifts=[])
    shift = {"size": 45.0, "kind": "relative"}
    assert "percent change written by the model" not in phrases("That is a 45 percent drop in one year.", shifts=[shift])


def test_c3_vague_ranges_are_flagged():
    for s in ("Gross margin runs in the high 60s to high 70s.", "Growth sits in the mid-teens.", "NRR is in the low 70s."):
        assert "vague range instead of figures" in phrases(s, shifts=[])
    assert "vague range instead of figures" not in phrases("Gross margin runs from 68% to 77% [1].", shifts=[])


def test_c4_a_lead_that_opens_on_a_report_name_is_flagged():
    rows = [row("ha", "Emergence", report="Emergence Beyond Benchmarks 2025", metric="NRR", unit="percent")]
    assert "lead opens on a report name" in phrases("Emergence Beyond Benchmarks puts AI-native NRR at 132% [1].", shifts=[], rows=rows)
    assert "lead opens on a report name" not in phrases("AI-native NRR runs 132% against 102% [1].", shifts=[], rows=rows)


def test_c5_an_article_claim_on_public_companies_the_question_did_not_ask_about():
    text = "Median NRR for public B2B is now approximately 108 to 110% [3]."
    assert "article claim about public companies, not asked" in phrases(text, shifts=[], question="What is NRR for AI-native companies?", report_numbers={1, 2})
    assert "article claim about public companies, not asked" not in phrases(text, shifts=[], question="What is NRR for public companies?", report_numbers={1, 2})
    grow = "Growth and gross margins are strong across the cohort [3]."
    assert "article claim on a metric the question did not ask about" in phrases(grow, shifts=[], question="What is NRR for AI-native companies?", report_numbers={1, 2})


def test_c6_the_prose_names_each_report_the_pair_chart_draws():
    groups = [["Emergence", "Emergence Beyond Benchmarks"], ["ChartMogul"]]
    assert "pair chart report not named in the prose" in phrases("Emergence puts it at 132%.", shifts=[], pair_groups=groups)
    assert "pair chart report not named in the prose" not in phrases("Emergence puts it at 132% and ChartMogul at 99%.", shifts=[], pair_groups=groups)


# --- E: a figure whose statistic is not printed is not a plan -----------------------------------------------------

def test_e_a_statistic_not_printed_figure_is_not_called_a_plan_or_estimate():
    nrr = [row("em", "Emergence", period="CY-24", stat="other", value="132", metric="NRR", unit="percent",
               note="statistic not printed; respondent expectations in the chart note")]
    assert fg.is_estimate(nrr[0]) and fg.statistic_not_printed(nrr[0])      # the note trips the estimate detector
    assert "lead quotes a plan or estimate figure" not in phrases("AI-native NRR runs 132% [1].", shifts=[], rows=nrr)


# --- D: heuristics in their own table ---------------------------------------------------------------------------------

def _heur():
    return [row("mm", "Mostly Metrics", period="rule of thumb, estimate", stat="other", value=v, metric="Pipeline coverage",
                unit="x", segment=seg, note="rule of thumb", denom="x of quota")
            for v, seg in (("2.0", "SMB"), ("2.5", "Mid-market"), ("3.0", "Enterprise"))]


def test_d_heuristic_rows_get_their_own_planning_heuristics_table_and_never_say_rule_of_thumb():
    meas = [row("ic", "ICONIQ", period="CY-25", stat="mean", value="3.2", metric="Pipeline coverage", unit="x", denom="x of quota")]
    rows = meas + _heur()
    md, info = tr.render_tables("{{table:spend}}", rows, lambda r: {"ic": 1, "mm": 2}[r["report_slug"]])
    assert "Planning heuristics" in md and "rule of thumb" not in md.lower()
    head, _, tail = md.partition("**Planning heuristics**")
    assert "Mid-market" in tail and "2.5 x" in tail and "2.5 x" not in head and "SMB" not in head
    assert "3.2 x" in head


def test_d_a_stored_rule_of_thumb_period_reads_planning_heuristic_in_a_cell():
    assert tr._cell("rule of thumb, estimate") == "planning heuristic, estimate"


# --- the admin switch, model choice and report numbers --------------------------------------------------------------

@pytest.fixture
def admin_client(tmp_path, monkeypatch):
    import importlib
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "a.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    assert c.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False).status_code in (200, 302, 303)
    return c, appmod


def test_the_ai_page_has_the_retry_switch_and_the_repair_model_and_saves_them(admin_client):
    c, appmod = admin_client
    html = c.get("/admin/system/ai").text
    assert "Retry flagged answers" in html and "Answer repair model" in html and "Same as the answer model" in html
    r = c.post("/admin/system/ai/retry/save", json={"enabled": False, "model": ""})
    assert r.json()["ok"]
    lib = appmod._lib()
    try:
        from linklib import answer_repair as ar
        assert ar.enabled(lib) is False
    finally:
        lib.close()
    assert c.post("/admin/system/ai/retry/save", json={"enabled": True, "model": "not-a-model"}).status_code == 400
    assert appmod.ai_config_editable_outside_ai_page() == []
    # unauthenticated callers are refused
    from fastapi.testclient import TestClient
    assert TestClient(appmod.app).post("/admin/system/ai/retry/save", json={"enabled": True}).status_code == 401


def test_the_report_shows_a_marker_per_turn_and_the_period_numbers(admin_client):
    c, appmod = admin_client
    lib = appmod._lib()
    try:
        rec = {"code_fixes": [{"kind": "quarter", "before": "best quarter", "after": "top quartile"}],
               "repairs": [{"rule": "vague range instead of figures", "before": "Margins run in the high 70s.", "after": "Gross margin is 74%.", "cost_usd": 0.004}],
               "full_retry": None, "skipped": "", "cost_usd": 0.004}
        lib.record_ask_question(user_id=lib.get_user("admin")["id"], question="q?", answer="a", model="claude-sonnet-4-6", effort="standard",
                                use_library=True, use_feed=False, use_web=False, prestep={"retry": rec}, cost_usd=0.05)
    finally:
        lib.close()
    html = c.get("/admin/fpa-buddy/report").text
    assert "Repaired: 1" in html and "Repairs and retries" in html and "Margins run in the high 70s." in html
    assert "1 with a code fix, 1 repaired, 0 fully retried" in html and "Added cost: $0.0040" in html


def test_the_prose_accuracy_rules_are_in_the_prompt():
    from linklib import answer_rules as ar_
    for needle in ("A quartile is not a quarter", "COMPUTED SHIFTS line", "No vague ranges", "The first sentence is a bottom line",
                   "an article adds context only about the asked metric", "name each report in a sentence"):
        assert needle in ar_.ANSWER_RULES, needle
