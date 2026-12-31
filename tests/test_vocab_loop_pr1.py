"""Vocabulary loop, PR 1 (2026-12-28): gaps 1 to 7. Invented reports, questions and figures only.

Written to run against the pre-change checkout too: it imports nothing that PR adds, so each test fails there on behaviour."""
import importlib
import json
import os
import re
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_sv42_profiles_motion_period import load_slices  # noqa: E402

PAGE = "/admin/fpa-buddy/vocabulary"
REG = ("canonical_metric\tcard_url\tcontains\n"
       "CAC Payback\thttps://cards.example.test/cac\tContains: cac payback, payback period\n"
       "Gross Margin\thttps://cards.example.test/gm\tContains: gm percentage\n")


def _seed_registry(lib):
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    lib.seed_metric_registry(rows)


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    _seed_registry(db)
    yield db
    db.close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "w.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    from fastapi.testclient import TestClient
    import webapp.app as a
    importlib.reload(a)
    c = TestClient(a.app)
    assert c.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False).status_code in (200, 303)
    lib = a._lib()
    lib.seed_voice_prompts()
    _seed_registry(lib)
    lib.close()
    return c, a


def _turn(lib, question, *, leftover=(), outcome="ran", rating="", comment="", conversation_id="", turn_index=0):
    cur = lib.conn.execute(
        "INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json, conversation_id, turn_index) "
        "VALUES (1,?,?,?,?,?,?)",
        (question, "a", "2026-12-28T00:00:00", json.dumps({"outcome": outcome, "signals": {"leftover": list(leftover)}}),
         conversation_id, turn_index))
    lib.conn.commit()
    if rating:
        lib.record_ask_feedback(cur.lastrowid, 1, rating, comment)
    return cur.lastrowid


def _decide(c, **data):
    return c.post(PAGE + "/decide", data=data, follow_redirects=False)


def _aliases(lib, alias):
    return [(r["canonical_metric"], r["edited"]) for r in
            lib.conn.execute("SELECT canonical_metric, edited FROM metric_aliases WHERE alias=?", (alias,))]


# --- 1. alias takeover ------------------------------------------------------------------------------------------------
def test_1_approving_another_metrics_builtin_alias_is_refused_and_reject_keeps_it(lib):
    assert _aliases(lib, "payback period") == [("CAC Payback", 0)]
    with pytest.raises(ValueError, match="already means CAC Payback"):
        lib.decide_question_phrase("payback period", "metric", "Gross Margin", by="b")
    assert _aliases(lib, "payback period") == [("CAC Payback", 0)]
    lib.decide_question_phrase("payback period", status="rejected", by="b")
    assert _aliases(lib, "payback period") == [("CAC Payback", 0)]


def test_1_approving_a_metrics_own_builtin_alias_then_rejecting_keeps_the_builtin(lib):
    lib.decide_question_phrase("payback period", "metric", "CAC Payback", by="b")
    lib.decide_question_phrase("payback period", status="rejected", by="b")
    assert _aliases(lib, "payback period") == [("CAC Payback", 0)]


def test_1_an_approved_metric_phrase_can_still_be_changed(lib):
    lib.decide_question_phrase("sales speed", "metric", "CAC Payback", by="b")
    lib.decide_question_phrase("sales speed", "metric", "Gross Margin", by="b")
    assert _aliases(lib, "sales speed") == [("Gross Margin", 1)]


# --- 2. undo a rejection ------------------------------------------------------------------------------------------------
def test_2_undo_removes_a_rejection_and_the_phrase_comes_back(client):
    c, a = client
    lib = a._lib()
    _turn(lib, "what do scrappy robotics founders pay at $20M", leftover=["scrappy robotics founders"])
    lib.close()
    assert _decide(c, phrase="scrappy robotics founders", action="reject").status_code == 303
    page = c.get(PAGE).text
    assert "Rejected phrases (1)" in page and 'value="undo"' in page
    group = page.split("Rejected phrases (1)")[0].rsplit("<details", 1)[1]
    assert "open" not in group.split(">")[0]                      # loads collapsed
    assert _decide(c, phrase="scrappy robotics founders", action="undo").status_code == 303
    lib = a._lib()
    assert lib.get_question_phrase("scrappy robotics founders") is None
    assert [e["phrase"] for e in lib.leftover_phrase_report()] == ["scrappy robotics founders"]
    lib.close()


def test_2_undo_on_an_approved_phrase_does_nothing(client):
    c, a = client
    assert _decide(c, phrase="on the rise", action="approve", choice="Cue: over time", teach="1").status_code == 303
    _decide(c, phrase="on the rise", action="undo")
    lib = a._lib()
    assert lib.get_question_phrase("on the rise")["status"] == "approved"
    lib.close()


# --- 3. turn links ------------------------------------------------------------------------------------------------------
def test_3_a_questions_link_lands_on_its_turns_row(client):
    c, a = client
    lib = a._lib()
    first = _turn(lib, "CAC payback for scrappy robotics founders", leftover=["scrappy robotics founders"])
    lib.conn.execute("UPDATE ask_questions SET conversation_id=? WHERE id=?", (str(first), first))
    second = _turn(lib, "and for scrappy robotics founders in Europe", leftover=["scrappy robotics founders"],
                   conversation_id=str(first), turn_index=1)
    lib.close()
    page = c.get(PAGE).text
    for tid in (first, second):
        assert f'href="/admin/fpa-buddy/report?turn={tid}#turn-{tid}"' in page
        report = c.get(f"/admin/fpa-buddy/report?turn={tid}").text
        assert f'id="turn-{tid}"' in report and "showLinkedTurn" in report


def test_3_a_turn_older_than_the_newest_500_is_still_on_the_page(client):
    c, a = client
    lib = a._lib()
    old = _turn(lib, "old question")
    lib.conn.execute("UPDATE ask_questions SET created_at='2020-01-01T00:00:00' WHERE id=?", (old,))
    lib.conn.executemany("INSERT INTO ask_questions (user_id, question, answer, created_at) VALUES (1,'n','a',?)",
                         [("2026-12-28T00:00:00",)] * 500)
    lib.conn.commit(); lib.close()
    assert f'id="turn-{old}"' not in c.get("/admin/fpa-buddy/report").text
    assert f'id="turn-{old}"' in c.get(f"/admin/fpa-buddy/report?turn={old}").text


# --- 4. teach a phrase --------------------------------------------------------------------------------------------------
def test_4_a_taught_phrase_writes_the_same_row_and_is_refused_the_same_way(client):
    c, a = client
    page = c.get(PAGE).text
    assert "Teach a phrase" in page and 'name="teach"' in page
    assert _decide(c, teach="1", phrase="bottom-up sellers", action="approve",
                   choice="Population (motion): plg").status_code == 303
    lib = a._lib()
    row = lib.get_question_phrase("bottom-up sellers")
    assert (row["kind"], row["value"], row["status"], row["source"]) == ("dimension", "motion:plg", "approved", "admin")
    lib.close()
    bad = _decide(c, teach="1", phrase="payback period", action="approve", choice="Metric: Gross Margin")
    assert bad.status_code == 400 and "already means CAC Payback" in bad.text
    again = _decide(c, teach="1", phrase="bottom-up sellers", action="approve", choice="Cue: typical")
    assert again.status_code == 400 and "already approved" in again.text
    lib = a._lib()
    assert lib.get_question_phrase("bottom-up sellers")["value"] == "motion:plg"
    lib.close()


# --- 5. ratings ----------------------------------------------------------------------------------------------------------
def test_5_a_badly_rated_phrase_row_has_its_chip_and_comment_and_sorts_first(client):
    c, a = client
    lib = a._lib()
    for _ in range(3):
        _turn(lib, "how is logo stickiness at $10M", leftover=["logo stickiness"])
    _turn(lib, "good magic ratio at $20M?", leftover=["magic ratio"], rating="not_helpful", comment="wrong size band")
    lib.close()
    page = c.get(PAGE).text
    review = page.split("To review (")[1].split("Seen once")[0]
    assert review.index("magic ratio") < review.index("logo stickiness")
    row = next(r for r in review.split("<tr>") if "<strong>magic ratio</strong>" in r)
    assert "Rated Not helpful" in row and "No detector used it" in row and "wrong size band" in row


def test_5_a_badly_rated_turn_with_no_phrase_is_listed_and_dismiss_reviews_it(client):
    c, a = client
    lib = a._lib()
    tid = _turn(lib, "what should R&D run at for us", rating="inaccurate", comment="not our size")
    lib.close()
    page = c.get(PAGE).text
    weak = page.split("Weak answers with no unused phrase (1)")[1].split("</table>")[0]
    assert "what should R&amp;D run at for us" in weak and "Rated Inaccurate" in weak and "not our size" in weak
    assert _decide(c, turn_id=str(tid), action="dismiss").status_code == 303
    page = c.get(PAGE).text
    assert "Weak answers with no unused phrase (0)" in page and "what should R&amp;D run at for us" not in page
    lib = a._lib()
    assert lib.count_unreviewed_ask_feedback() == 0 and lib.leftover_phrase_report() == []
    lib.close()


def test_5_approving_from_the_weak_table_teaches_and_reviews(client):
    c, a = client
    lib = a._lib()
    tid = _turn(lib, "what should the self-funded run R&D at", rating="not_helpful")
    lib.close()
    empty = _decide(c, turn_id=str(tid), phrase="", action="approve", choice="Population (ownership): bootstrapped")
    assert empty.status_code == 400
    assert _decide(c, turn_id=str(tid), phrase="self-funded", action="approve",
                   choice="Population (ownership): bootstrapped").status_code == 303
    lib = a._lib()
    assert lib.get_question_phrase("self-funded")["value"] == "ownership:bootstrapped"
    assert lib.count_unreviewed_ask_feedback() == 0
    lib.close()


def test_5_every_why_chip_is_one_class_and_one_width(client):
    c, a = client
    lib = a._lib()
    _turn(lib, "good magic ratio", leftover=["magic ratio"], rating="inaccurate")
    _turn(lib, "other", rating="not_helpful")
    lib.close()
    page = c.get(PAGE).text
    chips = re.findall(r'<span class="vq-why[^"]*">', page)
    assert len(chips) == 3
    assert f"width:{a._COL_WIDTH_WHY_CHIP}px" in page.split(".vq-why{")[1].split("}")[0]


# --- 6. follow-up words ---------------------------------------------------------------------------------------------------
def test_6_a_follow_ups_own_words_are_captured(lib, monkeypatch):
    from linklib import agent
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(agent, "_rewrite_followup", lambda h, q, prior=None: agent.RewriteResult(
        text="What is CAC payback for companies at $20M-$50M ARR?", input_tokens=1, output_tokens=1, cost_usd=0.0))
    monkeypatch.setattr(agent, "retrieve", lambda lib, q, max_sources=8, **_kw: ([], 0, 0.0))
    history = [{"role": "user", "content": "CAC payback at $20M-$50M?"}, {"role": "assistant", "content": "12 months."}]
    ans = agent.answer_question(lib, "and for companies selling bottom-up?", use_web=False, history=history)
    sig = (ans.prestep or {}).get("signals") or {}
    assert any("selling bottom-up" in p for p in sig.get("leftover_user") or []), sig
    lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json, rewrite_text) VALUES (1,?,?,?,?,?)",
                     ("and for companies selling bottom-up?", "a", "2026-12-28T00:00:00", json.dumps(ans.prestep), ans.rewrite_text))
    lib.conn.commit()
    entry = next(e for e in lib.leftover_phrase_report() if "selling bottom-up" in e["phrase"])
    assert entry["turns"][0]["source"] == "user"


# --- 7. approved populations carry through, end to end ------------------------------------------------------------------------
def _ask_bottom_up(c, a, monkeypatch, rows):
    """Approve the phrase on the page, then ask with the model stubbed and the real pipeline around it."""
    lib = a._lib()
    load_slices(lib, "motion\tProduct-led\tplg\tsafe\nmotion\tSales-led\tslg\tsafe\n")
    base = dict(metric="CAC Payback", source="Example Capital", report="Example Capital SaaS Survey 2099", year="2099",
                data_period="FY2098", band="$20M-$50M", unit="months", statistic="median")
    fx.load_report(lib, "ex99", [fx.frow(segment=seg, value=v, **base) for seg, v in rows])
    lib.close()
    assert _decide(c, teach="1", phrase="bottom-up sellers", action="approve", choice="Population (motion): plg").status_code == 303

    from linklib import agent
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def create(**kw):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="Payback varies by how a company sells.", citations=None)],
                               usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    lib = a._lib()
    ans = agent.answer_question(lib, "What's a typical CAC payback for bottom-up sellers at $20M-$50M?", effort="standard",
                                use_library=True, use_feed=False, use_web=False, figure_tokens=True, code_lead=True)
    lib.close()
    assert not ans.failed, ans.error
    assert "dimension:motion:plg" in ans.prestep["signals"]["approved_hits"]
    flags = [f["phrase"] for f in (ans.lint_flags or [])]
    assert not [f for f in flags if "population" in f or "subgroup" in f], flags
    return ans.text.split("\n\n")[0]


def test_7_an_approved_population_reads_as_product_led_end_to_end(client, monkeypatch):
    c, a = client
    lead = _ask_bottom_up(c, a, monkeypatch, [("All", "17"), ("Product-led", "9"), ("Sales-led", "23")])
    assert "9 mo for product-led" in lead, lead


def test_7_with_no_split_the_lead_says_so_end_to_end(client, monkeypatch):
    c, a = client
    lead = _ask_bottom_up(c, a, monkeypatch, [("All", "17")])
    assert "No report on file splits CAC payback by sales motion." in lead, lead


def test_7_the_no_split_line_uses_an_approved_population(lib, monkeypatch):
    from linklib import code_lead as cl
    tok = fg.set_approved_phrases([("bottom-up sellers", "dimension", "motion:plg")])
    try:
        assert cl.asked_dimension("CAC payback for bottom-up sellers") == ("motion", "sales motion")
    finally:
        fg.reset_approved_phrases(tok)


def test_7_approved_phrases_are_set_for_the_whole_turn(lib, monkeypatch):
    from linklib import agent, answer_lint
    lib.decide_question_phrase("bottom-up sellers", "dimension", "motion:plg", by="b")
    seen = {}

    def fake(text, *a, **kw):
        seen["asked"] = fg.asked_populations(kw.get("question") or "")
        return []
    monkeypatch.setattr(answer_lint, "lint_answer", fake)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    usage = SimpleNamespace(input_tokens=1, output_tokens=1, cache_creation_input_tokens=0, cache_read_input_tokens=0)
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: SimpleNamespace(
        content=[SimpleNamespace(type="text", text="An answer about payback.", citations=None)], usage=usage, stop_reason="end_turn"))))
    monkeypatch.setattr(agent, "retrieve", lambda lib, q, max_sources=8, **_kw: ([], 0, 0.0))
    agent.answer_question(lib, "CAC payback for bottom-up sellers", use_web=False, use_feed=False)
    assert ("motion", "plg") in seen["asked"]
    assert fg.approved_hits("bottom-up sellers") == set()          # reset when the turn ends


# --- 8. the badge ------------------------------------------------------------------------------------------------------------
def test_8_badge_counts_seen_twice_or_once_and_badly_rated(lib):
    _turn(lib, "logo stickiness at $10M", leftover=["logo stickiness"])
    _turn(lib, "magic ratio at $10M", leftover=["magic ratio"], rating="not_helpful")
    _turn(lib, "scrappy founders at $10M", leftover=["scrappy founders"])
    _turn(lib, "scrappy founders again at $10M", leftover=["scrappy founders"])
    _turn(lib, "a weak answer with no phrase", rating="inaccurate")
    assert lib.count_pending_question_phrases() == 2          # magic ratio (bad, once) and scrappy founders (twice)
