"""Vocabulary loop, PR 2: "asked again" corrections. Invented questions except the real follow-ups, quoted from the brief.

Written to run against the pre-change checkout: the new module and script are imported inside the tests that need them."""
import importlib

import pytest

from linklib.db import Library
from tests.test_vocab_loop_pr1 import PAGE, _seed_registry

CORRECTIONS = ["no, I meant the self-serve crowd", "I meant usage based, not seats", "Sorry, subscription only",
               "No, I meant product-led", "Actually, for companies selling bottom-up"]

# Real production follow-ups with the real question each one followed (read 2026-12-28): none is a correction. The
# "This makes sense" one is quoted as stored, cut at 160 characters.
_CAC = "What's a typical CAC payback for a $20M-$50M company?"
_ORG = ("What does the typical organization structure and spend profile look like for a high performing mid-market/enterprise "
        "SaaS business with a sales-led motion and $20-$30m in annual revenue look like? How has that changed over the past "
        "few years?")
_RULE = "What is the difference between Rule of 40 and Rule of X?"
_QBR = ("What is the best format for a Sales / Customer Success / Account Management QBR (quarterly business review) slide "
        "template and meeting structure for a B2B SaaS company? Include recommended slide order, metrics (NRR, GRR, "
        "adoption, health score, pipeline/expansion), agenda timing, and who attends.")
REAL_PAIRS = [
    (_CAC, "How does that change for product-led companies?"),
    (_ORG, "Which of those lines is growing fastest?"),
    (_ORG, "Which of those lines is growing the fastest?"),
    (_RULE, "So would it be reasonable to assume or encourage a later stage or PE backed business to use Rule of X instead "
            "of Rule of 40?"),
    (_RULE, "This makes sense. However, I heard that the public markets are still valuing growth to profitability 3 to 1 in "
            "terms of EV. How would that change things or does"),
    (_QBR, "Continue: for the internal GTM QBR, what do the remaining slides look like after pipeline coverage—forecast "
           "commit/best case, rep productivity and quota attainment, top deal reviews, CS/AM capacity (ARR per CSM), headcount "
           "plan, and the closing actions/decisions slide? Give metrics and benchmarks, concise."),
]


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


def _ask(lib, question, cid="", idx=0, **extra):
    return lib.record_ask_question(1, question, "a", "m", "standard", True, False, False,
                                   conversation_id=cid, turn_index=idx, **extra)


def _pair(lib, first, follow, **extra):
    a = _ask(lib, first)
    return a, _ask(lib, follow, cid=str(a), idx=1, **extra)


def _row(lib, tid):
    return dict(lib.conn.execute("SELECT * FROM ask_questions WHERE id=?", (tid,)).fetchone())


def test_1_each_invented_correction_is_marked(lib):
    for q in CORRECTIONS:
        _, b = _pair(lib, "What is a good CAC payback for a $20M ARR company?", q)
        assert _row(lib, b).get("asked_again"), q


def test_2_control_no_real_follow_up_is_marked(lib):
    """A control: on main there is no column, so nothing can be marked."""
    for first, follow in REAL_PAIRS:
        a, b = _pair(lib, first, follow)
        assert not _row(lib, b).get("asked_again"), follow
        assert not _row(lib, a).get("asked_again")


def test_swapping_the_population_in_a_follow_up_is_not_a_repeat(lib):
    _, b = _pair(lib, "How does that change for product-led companies?", "How does that change for sales-led companies?")
    assert not _row(lib, b).get("asked_again")


def test_3_a_close_repeat_is_marked_only_in_the_same_conversation(lib):
    q = "What is a good CAC payback for a $20M ARR company?"
    _, b = _pair(lib, q, "what is a good CAC payback for a $20M ARR company")
    assert _row(lib, b).get("asked_again") == "repeat"
    other = _ask(lib, q)
    assert not _row(lib, other).get("asked_again")


def test_failed_turns_are_not_marked_and_a_retry_pairs_with_the_last_good_turn(lib):
    a = _ask(lib, "What is a good CAC payback?")
    f = _ask(lib, "sorry, subscription only", cid=str(a), idx=1, failed=True)
    assert not _row(lib, f).get("asked_again")
    g = _ask(lib, "sorry, subscription only", cid=str(a), idx=1)
    assert lib.asked_again_turns()[g]["previous_id"] == a


def test_4_and_5_the_page_pairs_the_turns_and_prefills_the_phrase(client):
    c, a = client
    lib = a._lib()
    one, two = _pair(lib, "What is a good CAC payback?", "Sorry, subscription only")
    three, four = _pair(lib, "What is a good gross margin?", "no, I meant robotics founders",
                        prestep={"outcome": "ran", "signals": {"leftover": ["robotics founders"]}})
    lib.close()
    page = c.get(PAGE).text
    assert "Follow-up to #%d" % three in page and "Open turn #%d" % four in page
    assert page.count("Asked again</span>") >= 2
    assert 'value="subscription only"' in page
    assert "Follow-up to #%d" % one in page
    assert f"turn={one}#turn-{one}" in page and f"turn={two}#turn-{two}" in page
    # the once-seen phrase of a corrected turn is waiting and listed first
    assert page.index("<strong>robotics founders</strong>") < page.index("Seen once (")


def test_6_dismiss_is_remembered(client, tmp_path):
    c, a = client
    lib = a._lib()
    _, two = _pair(lib, "What is a good CAC payback?", "Sorry, subscription only")
    lib.close()
    assert "Follow-up to #" in c.get(PAGE).text
    r = c.post(PAGE + "/decide", data={"action": "dismiss", "turn_id": two}, follow_redirects=False)
    assert r.status_code == 303
    lib = a._lib()     # a fresh Library is a restart: migrations run again and the decision stays
    assert _row(lib, two)["vocab_reviewed"] == 1
    lib.close()
    assert "Follow-up to #" not in c.get(PAGE).text


def test_dismiss_marks_a_rating_too(client):
    c, a = client
    lib = a._lib()
    _, two = _pair(lib, "What is a good CAC payback?", "Sorry, subscription only")
    lib.conn.execute("INSERT INTO ask_feedback (question_id, user_id, rating, comment, created_at) VALUES (?,1,'inaccurate','',?)",
                     (two, "2026-12-28T00:00:00"))
    lib.conn.commit()
    lib.close()
    c.post(PAGE + "/decide", data={"action": "dismiss", "turn_id": two}, follow_redirects=False)
    lib = a._lib()
    assert lib.conn.execute("SELECT reviewed FROM ask_feedback WHERE question_id=?", (two,)).fetchone()[0] == 1
    lib.close()
    assert "Follow-up to #" not in c.get(PAGE).text


def test_7_the_badge_counts_a_once_seen_phrase_from_a_corrected_turn(lib):
    prestep = {"outcome": "ran", "signals": {"leftover": ["robotics founders"]}}
    _ask(lib, "What about robotics founders?", prestep=prestep)
    assert lib.count_pending_question_phrases() == 0
    lib.conn.execute("DELETE FROM ask_questions")
    _pair(lib, "What is a good gross margin?", "no, I meant robotics founders", prestep=prestep)
    assert lib.count_pending_question_phrases() == 1


def test_8_the_migration_adds_both_columns_and_keeps_every_row(tmp_path):
    path = str(tmp_path / "old.db")
    lib = Library(path)
    a = lib.record_ask_question(1, "first", "x", "m", "standard", True, False, False)
    lib.record_ask_question(1, "no, the second", "y", "m", "standard", True, False, False, conversation_id=str(a), turn_index=1)
    for col in ("asked_again", "vocab_reviewed"):
        lib.conn.execute(f"ALTER TABLE ask_questions DROP COLUMN {col}")
    lib.conn.commit()
    lib.close()
    lib = Library(path)
    rows = [dict(r) for r in lib.conn.execute("SELECT * FROM ask_questions ORDER BY id")]
    assert [r["question"] for r in rows] == ["first", "no, the second"]
    assert [(r["asked_again"], r["vocab_reviewed"]) for r in rows] == [("", 0), ("", 0)]
    lib.close()


def test_9_the_backfill_preview_flips_no_real_follow_up_and_apply_marks_corrections(tmp_path, capsys):
    from scripts import backfill_asked_again as bf
    path = str(tmp_path / "old.db")
    lib = Library(path)
    real_ids, fake_ids = [], []
    for first, follow in REAL_PAIRS:
        real_ids.append(_pair(lib, first, follow)[1])
    for q in CORRECTIONS:
        fake_ids.append(_pair(lib, "What is a good CAC payback?", q)[1])
    lib.conn.execute("UPDATE ask_questions SET asked_again=''")     # turns written before this change
    lib.conn.commit()
    lib.close()
    assert bf.main(["--db", path]) == 0
    out = capsys.readouterr().out
    assert f"Would be marked asked again: {len(CORRECTIONS)}." in out and "Nothing was written" in out
    assert not any(f"  #{i} " in out for i in real_ids)
    lib = Library(path)
    assert lib.conn.execute("SELECT COUNT(*) FROM ask_questions WHERE asked_again<>''").fetchone()[0] == 0
    lib.close()
    assert bf.main(["--db", path, "--apply"]) == 0
    lib = Library(path)
    marked = [r[0] for r in lib.conn.execute("SELECT id FROM ask_questions WHERE asked_again<>'' ORDER BY id")]
    lib.close()
    assert marked == fake_ids


def test_correction_words():
    from linklib.asked_again import correction_words
    assert [correction_words(q) for q in CORRECTIONS] == [
        "the self-serve crowd", "usage based, not seats", "subscription only", "product-led",
        "for companies selling bottom-up"]
    assert correction_words("Which of those lines is growing fastest?") == ""
