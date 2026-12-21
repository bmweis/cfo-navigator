"""Question vocabulary (2026-12-12): detection fixes (A), leftover phrase capture (B) and the approval table and review page
(C). Fixtures are INVENTED (fictional reports and questions shaped like the real ones); no third-party report text is
committed."""
import json
import os
import pathlib
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import benchmark_prestep as bp, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import test_metric_variants as tv  # noqa: E402

KELLOGG_Q = ("From 2025 or 2026 sources only (Dave Kellogg, KeyBanc/Sapphire, Benchmarkit, others): what share of sales and "
             "marketing spend, or specifically marketing spend, goes to new-customer acquisition versus expansion/upsell at "
             "B2B SaaS companies around $20M ARR? Give exact figures and sources.")


@pytest.fixture
def lib(tmp_path):
    return tv._lib(tmp_path)


# --- A1 over-time cues -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("q", ["Which of those lines is growing fastest?", "Which expense line is fastest-growing?",
                               "How is NRR trending?", "What are the retention trends?", "Show me the trend line for CAC",
                               "NRR year on year", "how is churn yoy", "what changed in recent years", "NRR lately"])
def test_a1_over_time_cues(q):
    assert bp.asks_about_past(q) is True


@pytest.mark.parametrize("q", ["Is NRR getting better for my peers?", "Are we getting worse than peers at CAC?"])
def test_a1_getting_better_is_not_an_over_time_cue(q):
    assert bp.asks_about_past(q) is False


def test_a1_a_growing_fastest_follow_up_turns_the_recency_window_off(lib):
    q = "Which of the sales and marketing expense lines at $20M-$50M is growing fastest?"
    sig = bp.detect(lib, q)
    assert sig["over_time"] is True and sig["metrics"]


# --- A2 headcount as a metric, not a size ------------------------------------------------------------------------
def test_a2_headcount_asked_about_never_sets_the_employees_population():
    assert fg.asked_populations("What is the headcount mix at $20M ARR?") == set()
    assert fg.asked_populations("Show total headcount by function for B2B SaaS") == set()
    assert fg.asked_populations("How many FTEs does a $30M company have?") == set()


def test_a2_headcount_as_a_size_with_no_band_sets_it():
    assert ("employees", "*") in fg.asked_populations("What is NRR for companies with 200 employees?")
    assert ("employees", "*") in fg.asked_populations("benchmarks for a 150-person company")


def test_a2_a_named_arr_band_wins_over_a_headcount_size():
    assert fg.asked_populations("NRR at $20M ARR for companies with 200 employees") == set()


def test_a2_acv_and_price_tiers_still_name_their_basis():
    assert ("deal_size", "*") in fg.asked_populations("win rate by ACV")


# --- A3 leader ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("q", ["What does a first-time finance leader need to know about CAC?", "advice for a finance leader on NRR"])
def test_a3_finance_leader_is_a_job_title(q):
    assert fg.asks_for_tiers(q) is False and fg.asked_levels(q) == set()


@pytest.mark.parametrize("q", ["NRR for market leaders", "what do top leaders do on CAC", "category leaders NRR", "leaders in the market on growth"])
def test_a3_leader_next_to_a_performance_word_is_a_top_performer_cue(q):
    assert fg.asks_for_tiers(q) is True


# --- A4 public markets -------------------------------------------------------------------------------------------
def test_a4_public_markets_about_valuation_or_exits_do_not_set_the_public_cohort():
    assert ("cohort", "public") not in fg.asked_populations("How do public markets value a $30M ARR company at exit?")
    assert ("cohort", "public") not in fg.asked_populations("Do the public markets reward growth over margin?")


def test_a4_public_company_figures_still_set_it():
    assert ("cohort", "public") in fg.asked_populations("NRR for public SaaS companies")
    assert ("cohort", "public") in fg.asked_populations("public market companies' gross margin")
    assert ("cohort", "public") in fg.asked_populations("publicly traded software benchmarks")


# --- A5 new versus expansion spend -------------------------------------------------------------------------------
def test_a5_new_customer_versus_expansion_spend_also_looks_up_the_cac_ratio_pair(lib):
    sig = bp.detect(lib, KELLOGG_Q)
    assert "CAC Ratio" in sig["metrics"]
    ps = bp.plan_turn(lib, KELLOGG_Q, tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    assert ps.variant_pair and ps.chart and ps.chart["kind"] == "pair"
    row = ps.chart["rows"][0]
    assert (row["a"]["v"], row["b"]["v"]) == (1.63, 0.8)
    assert "all companies only" in ps.chart["key"]


def test_a5_spend_without_both_variants_adds_no_cac_term(lib):
    sig = bp.detect(lib, "What share of sales and marketing spend goes to new-customer acquisition at $20M ARR?")
    assert "CAC Ratio" not in sig["metrics"]


# --- A6 upsell means expansion -----------------------------------------------------------------------------------
def test_a6_upsell_and_cross_sell_are_the_expansion_variant_everywhere():
    assert fg.detect_variants("upsell spend") == ["expansion"] and fg.detect_variants("cross-sell CAC") == ["expansion"]
    assert fg.detect_variants("new biz vs upsell") == ["new_customer", "expansion"]


# --- A7 price increases are expansion revenue, never a pricing model ---------------------------------------------
@pytest.mark.parametrize("phrase", ["price increase", "price increases", "price uplift", "price hike", "price realization", "pricing increase"])
def test_a7_a_price_action_never_sets_the_pricing_dimension(phrase):
    pops = fg.asked_populations(f"How much of expansion revenue comes from a {phrase} at $20M ARR?")
    assert not [d for d, _v in pops if d == "pricing"]


def test_a7_a_real_pricing_model_still_does_and_a_price_action_beside_it_does_not_hide_it():
    assert ("pricing", "usage") in fg.asked_populations("NRR for usage-based companies")
    assert ("pricing", "usage") in fg.asked_populations("a price increase for usage-based companies")


def test_a7_the_phrase_is_a_leftover_for_review(lib):
    sig = bp.detect(lib, "What share of expansion revenue at a $20M ARR company comes from a price increase?")
    assert any("price increase" in p for p in sig["leftover"])


# --- A8 which statistic cue won ----------------------------------------------------------------------------------
def test_a8_the_winning_statistic_cue_is_recorded(lib):
    assert fg.statistic_cue("typical NRR for high performing companies") == "typical over best"
    assert fg.statistic_cue("what is typical NRR") == "typical" and fg.statistic_cue("best in class NRR") == "best"
    assert fg.statistic_cue("NRR") == ""
    assert fg.statistic_wants("typical NRR for high performing companies")["typical"] is True    # behavior unchanged
    assert bp.detect(lib, "typical CAC ratio for high performing companies at $20M ARR")["stat_cue"] == "typical over best"


# --- B leftover phrases ------------------------------------------------------------------------------------------
def test_b_leftover_phrases_skip_matched_words_stopwords_and_bands(lib):
    sig = bp.detect(lib, "What is the CAC ratio at $20M-$50M for scrappy robotics founders?")
    left = sig["leftover"]
    assert "scrappy robotics founders" in left
    assert not any("cac" in p or "$20" in p or p.startswith("what ") for p in left)
    assert all(2 <= len(p.split()) <= 3 for p in left)


def test_b_leftover_is_recorded_on_a_turn_that_matched_no_metric(lib):
    ps = bp.plan_turn(lib, "What is typical for founder burnout rituals at $20M ARR", tier="standard", settings={}, model="m", remaining_usd=None)
    log = ps.log()
    assert log["outcome"].startswith("skipped")
    assert "founder burnout rituals" in log["signals"]["leftover"]


def test_b_no_model_call_and_a_near_miss_is_named(lib):
    sig = bp.detect(lib, "How is spend per head trending?")
    assert "spend" in sig["near_miss"]


# --- C the approval table ----------------------------------------------------------------------------------------
def test_c_values_outside_the_closed_lists_are_refused_and_nothing_is_written(lib):
    for kind, value in (("variant", "renewal"), ("dimension", "pricing:free"), ("dimension", "color:red"), ("cue", "whenever"), ("metric", "Not A Metric")):
        with pytest.raises(ValueError):
            lib.decide_question_phrase("some phrase", kind, value, by="brian")
    assert lib.list_question_phrases() == []


def test_c_approving_a_variant_dimension_or_cue_changes_detection_on_the_next_turn(lib):
    lib.decide_question_phrase("renewal motion", "variant", "expansion", by="brian")
    lib.decide_question_phrase("pay as you go", "dimension", "pricing:usage", by="brian")
    lib.decide_question_phrase("on the rise", "cue", "over_time", by="brian")
    lib.decide_question_phrase("the very best", "cue", "best", by="brian")
    idx = fg._load_metric_index(lib)
    tok = fg.set_approved_phrases(idx["phrases"])
    try:
        assert fg.detect_variants("renewal motion CAC") == ["expansion"]
        assert ("pricing", "usage") in fg.asked_populations("NRR for pay as you go companies")
        assert bp.asks_about_past("is NRR on the rise")
        assert fg.statistic_wants("the very best NRR")["best"] is True
    finally:
        fg.reset_approved_phrases(tok)
    assert fg.detect_variants("renewal motion CAC") == []       # reset when the turn ends: nothing leaks


def test_c_approved_phrases_load_in_the_metric_index_not_a_second_query(lib):
    lib.decide_question_phrase("on the rise", "cue", "over_time", by="brian")
    calls = []
    lib.conn.set_trace_callback(lambda sql: calls.append(sql) if "question_phrase_map" in sql else None)
    bp.detect(lib, "NRR on the rise")
    lib.conn.set_trace_callback(None)
    assert len(calls) == 1, calls


def test_c_a_metric_phrase_writes_an_edited_alias_and_resolves(lib):
    lib.decide_question_phrase("sales efficiency ratio", "metric", "CAC Ratio", by="brian")
    row = lib.conn.execute("SELECT canonical_metric, edited FROM metric_aliases WHERE alias = 'sales efficiency ratio'").fetchone()
    assert (row["canonical_metric"], row["edited"]) == ("CAC Ratio", 1)
    assert [m["canonical"] for m in fg.detect_metrics(lib, "what is the sales efficiency ratio")] == ["CAC Ratio"]
    lib.decide_question_phrase("sales efficiency ratio", status="rejected", by="brian")
    assert lib.conn.execute("SELECT 1 FROM metric_aliases WHERE alias = 'sales efficiency ratio'").fetchone() is None


def test_c_a_rejected_phrase_stays_rejected_and_leaves_the_leftover_list(lib):
    lib.decide_question_phrase("founder burnout", status="rejected", by="brian")
    with pytest.raises(ValueError, match="stays rejected"):
        lib.decide_question_phrase("founder burnout", "cue", "over_time", by="brian")
    assert lib.get_question_phrase("founder burnout")["status"] == "rejected"
    assert lib.get_question_phrase("FOUNDER  burnout")["decided_by"] == "brian"


def test_c_every_decision_records_who_and_when(lib):
    r = lib.decide_question_phrase("on the rise", "cue", "over_time", by="brian")
    assert r["decided_by"] == "brian" and r["decided_at"]
    r = lib.decide_question_phrase("on the rise", "cue", "best", by="sam")          # an edit
    assert (r["value"], r["decided_by"]) == ("best", "sam")


def test_c_seeds_add_missing_rows_and_never_overwrite_an_existing_one(lib):
    rows = [("on the rise", "cue", "over_time"), ("lately", "cue", "over_time"), ("zzz", "cue", "bogus")]
    lib.decide_question_phrase("on the rise", "cue", "best", by="brian")           # Brian changed it first
    lib.decide_question_phrase("lately", status="rejected", by="brian")
    assert lib.seed_question_phrases(rows) == 0
    assert lib.get_question_phrase("on the rise")["value"] == "best"
    assert lib.get_question_phrase("lately")["status"] == "rejected"
    assert lib.get_question_phrase("zzz") is None                                    # a seed outside the lists is skipped
    assert lib.seed_question_phrases([("year over year gains", "cue", "over_time")]) == 1
    assert lib.seed_question_phrases([("year over year gains", "cue", "over_time")]) == 0


def test_c_an_edited_seed_row_is_marked_edited(lib):
    lib.seed_question_phrases([("in recent years", "cue", "over_time")])
    r = lib.decide_question_phrase("in recent years", "cue", "best", by="brian")
    assert r["source"] == "seed" and r["edited"] == 1


def test_c_the_shipped_seed_is_the_over_time_cues_and_agrees_with_the_built_in_rule():
    from webapp import app as appmod
    rows = appmod._question_phrase_seed()
    cues = [r for r in rows if r[1] == "cue"]
    dims = [r for r in rows if r[1] == "dimension"]
    # the shipped seed is the over-time cues plus (2026-12-13) the ownership and late-stage vocabulary, nothing else
    assert cues and dims and len(cues) + len(dims) == len(rows)
    assert all(v == "over_time" for _p, _k, v in cues)
    assert all(v.startswith(("ownership:", "ownership_detail:", "stage:")) for _p, _k, v in dims)
    assert all(not fg.phrase_value_error(k, v) for _p, k, v in rows)
    assert all(bp.asks_about_past(p) for p, _k, _v in cues)       # the built-in rule and the seed say the same thing


def test_c_upsell_is_expansion_for_the_review_page_too(lib):
    lib.decide_question_phrase("upsell", "variant", "expansion", by="brian")      # allowed, and the same meaning as built in
    assert fg.detect_variants("upsell") == ["expansion"]


def test_c_leftover_report_groups_turns_with_counts_and_ratings(tmp_path):
    lib = Library(str(tmp_path / "t.db"))
    uid = lib.create_user("u1", "supersecret", role="user")
    for q, ph in (("q one: typical for robotics founders", ["robotics founders"]), ("q two: typical for robotics founders", ["robotics founders", "seed stage"])):
        lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json) VALUES (?,?,?,?,?)",
                         (uid, q, "a", "2026-12-12T00:00:00", json.dumps({"outcome": "skipped", "signals": {"leftover": ph}})))
    lib.conn.commit()
    qid = lib.conn.execute("SELECT id FROM ask_questions WHERE question LIKE 'q two%'").fetchone()[0]
    lib.conn.execute("INSERT INTO ask_feedback (question_id, user_id, rating, created_at) VALUES (?,?,?,?)", (qid, uid, "helpful", "2026-12-12"))
    lib.conn.commit()
    lib.decide_question_phrase("seed stage", status="rejected", by="brian")
    rep = lib.leftover_phrase_report()
    assert [e["phrase"] for e in rep] == ["robotics founders"]
    e = rep[0]
    assert e["count"] == 2 and {t["rating"] for t in e["turns"]} == {"", "helpful"}


# --- C the review page -------------------------------------------------------------------------------------------
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "w.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib
    from fastapi.testclient import TestClient
    import webapp.app as a
    importlib.reload(a)
    c = TestClient(a.app)
    r = c.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False)
    assert r.status_code in (200, 303)
    return c, a


def test_c_page_needs_a_login_and_lists_leftovers(client):
    c, a = client
    anon = type(c)(a.app)
    assert anon.get("/admin/fpa-buddy/vocabulary", follow_redirects=False).status_code in (302, 303, 307)
    r = c.get("/admin/fpa-buddy/vocabulary")
    assert r.status_code == 200 and "Question vocabulary" in r.text and "No leftover phrases yet" in r.text


def test_c_page_approve_reject_and_a_refusal(client):
    c, a = client
    lib = a._lib()
    lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json) VALUES (1,'q','a','2026-12-12T00:00:00',?)",
                     (json.dumps({"signals": {"leftover": ["pay as you go"]}}),))
    lib.conn.commit(); lib.close()
    page = c.get("/admin/fpa-buddy/vocabulary").text
    assert "pay as you go" in page and ">Actions</th>" in page and "table-frame" in page
    r = c.post("/admin/fpa-buddy/vocabulary/decide", data={"phrase": "pay as you go", "action": "approve", "choice": "Population (pricing): usage"}, follow_redirects=False)
    assert r.status_code == 303
    lib = a._lib()
    row = lib.get_question_phrase("pay as you go")
    lib.close()
    assert (row["kind"], row["value"], row["status"]) == ("dimension", "pricing:usage", "approved") and row["decided_by"]
    bad = c.post("/admin/fpa-buddy/vocabulary/decide", data={"phrase": "x y", "action": "approve", "choice": "variant:renewal"})
    assert bad.status_code == 400 and "Nothing was saved" in bad.text
    c.post("/admin/fpa-buddy/vocabulary/decide", data={"phrase": "pay as you go", "action": "reject"})
    again = c.post("/admin/fpa-buddy/vocabulary/decide", data={"phrase": "pay as you go", "action": "approve", "choice": "Cue: best in class"})
    assert again.status_code == 400 and "stays rejected" in again.text


def test_c_the_hub_has_a_card_for_the_page():
    from webapp import app as a
    assert any(h == "/admin/fpa-buddy/vocabulary" for h, _t, _d in a._FPA_BUDDY_TOOLS)
    assert a.hub_nav_orphans() == []


def test_c_detect_time_before_and_after_is_reported(lib, capsys):
    q = "What is the CAC ratio at $20M-$50M for new customers vs expansion?"
    def run(n=30):
        t = time.perf_counter()
        for _ in range(n):
            bp.detect(lib, q)
        return (time.perf_counter() - t) / n * 1000
    base = run()
    for i in range(30):
        lib.decide_question_phrase(f"made up phrase number {i}", "cue", "over_time", by="t")
    after = run()
    print(f"detect() ms per call: {base:.2f} with no phrases, {after:.2f} with 30")
    assert after < base * 3 + 5
