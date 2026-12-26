"""FP&A Buddy: the top box is always a new question; follow-ups live in a bubble.

The page used to turn its one Ask button into "Ask follow-up" after the first
answer, so a new question and a follow-up shared a box and it was never clear
which one a click would do. Now the top box starts a fresh conversation every
time, and a sticky follow-up bubble appears under the latest reply (and only
once a conversation exists). Depth and sources stay one shared state: the
bubble's chips are clones of the top controls.

The live-browser tests stub window.fetch (no server, no model) and skip where
no Chromium exists.
"""
import glob
import importlib
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib.db import Library
from tests.test_buddy_phone_fixes import _open_past, _wait_recent


@pytest.fixture
def page_html(monkeypatch):
    db = tempfile.mktemp(suffix=".db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    seed = Library(db)
    seed.seed_voice_prompts()
    seed.close()
    import webapp.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    assert c.post("/login", data={"username": "admin", "password": "adminpass"},
                  follow_redirects=False).status_code in (302, 303)
    yield c.get("/tools/fpa-buddy").text
    for ext in ("", "-shm", "-wal"):
        if os.path.exists(db + ext):
            os.remove(db + ext)


def test_top_box_is_labelled_as_a_new_question_and_nothing_is_docked(page_html):
    assert "Start a new conversation" in page_html and "starts a new conversation" not in page_html
    assert 'onclick="doAsk()"' in page_html          # top button never says follow-up
    assert 'id="fu"' not in page_html                # the bubble is built by JS, on demand
    assert "ask-capped" not in page_html             # the limit message lives in the bubble


def test_rendered_script_is_valid_javascript(page_html, tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    start = page_html.index("var COST =")
    end = page_html.index("</script>", start)
    f = tmp_path / "buddy.js"
    f.write_text(page_html[start:end], encoding="utf-8")
    r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# --- live browser -----------------------------------------------------------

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


STUB = """
window.__calls = [];
window.__next = {followups_left: 5, answer: 'First answer [1].'};
window.fetch = function(url, opts) {
  if (String(url).indexOf('/ask/conversations') === 0)
    return Promise.resolve({ok: true, json: function() { return Promise.resolve({conversations: []}); }});
  if (String(url) === '/ask/similar')   // no suggestions: the check passes straight through
    return Promise.resolve({ok: true, json: function() { return Promise.resolve({suggestions: []}); }});
  var body = JSON.parse(opts.body);
  window.__calls.push(body);
  var n = window.__calls.length;
  var d = Object.assign({
    answer: 'Answer ' + n + '.', citations: [{n: 1, title: 'T', url: 'https://example.com/a', type: 'library'}],
    turn_id: n, conversation_id: 'c1', followups_left: 5, usage: null
  }, window.__next);
  window.__next = {};
  return Promise.resolve({ok: true, json: function() { return Promise.resolve(d); }});
};
"""


@pytest.fixture
def live(page_html, tmp_path):
    launched = _launch()
    if launched is None:
        pytest.skip("no Chromium available")
    pw, browser = launched
    f = tmp_path / "buddy.html"
    f.write_text(page_html, encoding="utf-8")
    pg = browser.new_page(viewport={"width": 1280, "height": 900})
    pg.add_init_script(STUB)
    pg.goto(f.as_uri())
    yield pg
    browser.close()
    pw.stop()


def _settle(pg):
    """Wait out the smooth scroll the page starts after each answer."""
    pg.evaluate("""() => new Promise(res => { var last = -1, n = 0;
      (function tick() { var y = window.scrollY; n = (y === last) ? n + 1 : 0; last = y;
        if (n >= 5) res(); else requestAnimationFrame(tick); })(); })""")


def _ask(pg, text):
    pg.fill("#ask-q", text)
    pg.click("#ask-btn")


def test_first_answer_brings_the_bubble_and_top_button_stays_ask(live):
    pg = live
    assert pg.locator("#fu").count() == 0
    _ask(pg, "First question")
    pg.wait_for_selector("#fu-q")
    assert pg.get_attribute("#ask-btn", "aria-label") == "Ask"
    # The bubble is the last child of the thread: under the latest reply.
    assert pg.evaluate("document.getElementById('ask-thread').lastElementChild.id") == "fu"
    assert pg.evaluate("getComputedStyle(document.getElementById('fu')).position") == "sticky"
    # A live conversation hides the top card entirely: there is no second Ask.
    assert not pg.is_visible("#ask-btn")
    first = pg.evaluate("window.__calls[0]")
    assert first["conversation_id"] is None
    assert first["sources"] == ["library", "feed"]
    pg.click("#ask-new")
    pg.fill("#ask-q", "Another")
    assert pg.locator("#ask-btn").is_enabled()



def test_follow_up_continues_the_conversation_and_top_box_starts_a_new_one(live):
    pg = live
    _ask(pg, "First question")
    pg.wait_for_selector("#fu-q")
    pg.fill("#fu-q", "A follow-up")
    pg.click("#fu-btn")
    pg.wait_for_function("document.querySelectorAll('#ask-thread .ask-answer').length === 2")
    pg.wait_for_selector("#fu-q")
    assert pg.evaluate("window.__calls[1].conversation_id") == "c1"
    assert pg.evaluate("window.__calls[1].question") == "A follow-up"
    # New conversation: clears the thread, then the top box starts a fresh one.
    pg.click("#ask-new")
    _ask(pg, "Something else entirely")
    pg.wait_for_function("window.__calls.length === 3")
    pg.wait_for_selector("#fu-q")
    assert pg.evaluate("window.__calls[2].conversation_id") is None
    assert pg.locator("#ask-thread .ask-answer").count() == 1


def test_bubble_chips_and_top_chips_share_one_state(live):
    pg = live
    _ask(pg, "First question")
    pg.wait_for_selector("#fu-q")
    _settle(pg)
    pg.click("#fu .ask-dd-btn[data-dd='depth']")
    pg.click("#fu .ask-tag[data-tier='deep']")
    assert pg.evaluate("selectedTier") == "deep"
    assert "active" in pg.get_attribute(".fpa-intro-area-controls .ask-tag[data-tier='deep']", "class")
    assert "active" not in pg.get_attribute(".fpa-intro-area-controls .ask-tag[data-tier='standard']", "class")
    pg.click("#fu .ask-dd-btn[data-dd='sources']")
    pg.click("#fu .ask-tag[data-source='open_web']")
    assert "active" in pg.get_attribute(".fpa-intro-area-controls .ask-tag[data-source='open_web']", "class")
    pg.fill("#fu-q", "Again")
    pg.click("#fu-btn")
    pg.wait_for_function("window.__calls.length === 2")
    second = pg.evaluate("window.__calls[1]")
    assert second["effort"] == "deep"
    assert sorted(second["sources"]) == ["feed", "library", "open_web"]
    # Re-rendered bubble reflects the state.
    pg.wait_for_selector("#fu-q")
    assert "active" in pg.get_attribute("#fu .ask-tag[data-tier='deep']", "class")


def _bubble_h(pg):
    return pg.evaluate("document.getElementById('fu').getBoundingClientRect().height")


def test_typing_in_the_bubble_keeps_controls_visible_and_the_height_unchanged(live):
    """The controls used to collapse to a one-line summary on focus, which changed
    the bubble's height and moved the text box under the cursor."""
    pg = live
    _ask(pg, "First question")
    pg.wait_for_selector("#fu-q")
    assert pg.is_visible("#fu .fu-meta") and pg.locator("#fu .fu-sum").count() == 0
    # Offset within the bubble, not the viewport: focusing may scroll the page.
    inner = "document.getElementById('fu-q').getBoundingClientRect().top - document.getElementById('fu').getBoundingClientRect().top"
    before, top = _bubble_h(pg), pg.evaluate(inner)
    pg.focus("#fu-q")
    assert pg.is_visible("#fu .ask-dd-btn[data-dd='depth']") and pg.is_visible("#fu .ask-dd-btn[data-dd='sources']")
    assert _bubble_h(pg) == before
    assert pg.evaluate(inner) == top
    # Capped at the new-question form's width (about 280px) and left-aligned, not half the bubble each.
    w = pg.evaluate("""() => { const q = s => document.querySelector(s).getBoundingClientRect();
        const d = q('#fu .ask-dd-btn[data-dd=depth]'), s = q('#fu .ask-dd-btn[data-dd=sources]'), f = q('#fu');
        return [d.width, s.width, d.left - f.left, s.right - f.left]; }""")
    assert w[0] <= 290 and w[1] <= 290 and w[2] < 40 and w[3] < 640


def test_limit_state_replaces_the_bubble_input_and_offers_a_new_question(live):
    pg = live
    pg.evaluate("window.__next = {followups_left: 0}")
    _ask(pg, "Last one")
    pg.wait_for_selector("#fu .fu-limit")
    assert pg.is_disabled("#fu-q") and pg.is_disabled("#fu-btn")
    assert pg.evaluate("getComputedStyle(document.getElementById('fu')).position") == "static"
    assert pg.get_attribute("#fu-btn", "aria-label") == "Ask follow-up"
    pg.click("#ask-new")
    pg.fill("#ask-q", "A new question")
    assert pg.locator("#ask-btn").is_enabled()          # a new question is always possible
    assert pg.locator("#fu").count() == 0
    assert pg.locator("#ask-thread .ask-answer").count() == 0


def test_model_text_links_stay_inert_on_the_live_page(live):
    pg = live
    pg.evaluate("window.__next = {answer: 'See [the memo](https://evil.example/x) now [1].'}")
    _ask(pg, "Q")
    pg.wait_for_selector("#fu-q")
    assert pg.locator("a[href^='https://evil.example']").count() == 0
    assert "[the memo](https://evil.example/x)" in pg.inner_text("#ask-thread .ask-answer")
    # A resolved [n] marker jumps to its row in Sources, which links to the citation's own URL.
    pg.click("#ask-thread sup.cite a[data-cite]")
    link = pg.locator("#ask-thread li.ask-src-row a[href='https://example.com/a']")
    assert link.is_visible() and link.get_attribute("target") == "_blank"


# --- visibility rules: own conversations only --------------------------------

RESUME_STUB = """() => {
  var base = window.fetch;
  var turns = [
    {turn_id: 11, question: 'Earlier question', answer: 'Earlier answer.', citations: [], feedback: null},
    {turn_id: 12, question: 'Second question', answer: 'Latest answer.', citations: [], feedback: null}
  ];
  window.__capped = false;
  window.fetch = function(u, o) {
    var s = String(u);
    if (s === '/ask/conversations')
      return Promise.resolve({ok: true, json: function() { return Promise.resolve({conversations: [
        {conversation_id: 'c9', first_question: 'Earlier question', turns: 2, last_at: new Date().toISOString(), capped: window.__capped}]}); }});
    if (s.indexOf('/ask/conversations/') === 0)
      return Promise.resolve({ok: true, json: function() { return Promise.resolve({
        conversation_id: 'c9', capped: window.__capped, turns: turns}); }});
    return base(u, o);
  };
}"""


def _open_recent(pg):
    pg.evaluate(RESUME_STUB)
    pg.evaluate("loadRecent()")
    _wait_recent(pg)
    pg.click(".ask-recent-item")
    pg.wait_for_selector("#ask-thread #fu")


def test_fresh_page_has_no_bubble_anywhere(live):
    pg = live
    assert pg.locator("#fu, #fu-q, #fu-btn, .fu").count() == 0
    assert pg.evaluate("document.getElementById('ask-thread').children.length") == 0


def test_opening_an_own_conversation_shows_the_bubble_and_continues_it(live):
    pg = live
    _open_recent(pg)
    pg.wait_for_selector("#fu-q")
    assert pg.evaluate("document.getElementById('ask-thread').lastElementChild.id") == "fu"
    assert pg.evaluate("convoId") == "c9"
    assert pg.get_attribute("#ask-btn", "aria-label") == "Ask"
    pg.fill("#fu-q", "Continue it")
    pg.click("#fu-btn")
    pg.wait_for_function("window.__calls.length === 1")
    assert pg.evaluate("window.__calls[0].conversation_id") == "c9"


def test_opening_a_conversation_at_its_limit_shows_the_limit_state(live):
    pg = live
    pg.evaluate(RESUME_STUB)
    pg.evaluate("window.__capped = true")
    pg.evaluate("loadRecent()")
    _wait_recent(pg)
    pg.click(".ask-recent-item")
    pg.wait_for_selector("#fu .fu-limit")
    assert pg.is_disabled("#fu-q") and pg.is_disabled("#fu-btn")
    assert pg.get_attribute("#fu-btn", "aria-label") == "Ask follow-up"
    assert pg.locator("#fu .fu-meta").count() == 0


@pytest.fixture
def past_question_page(monkeypatch, tmp_path):
    """Another member's helpful-rated answer, viewed by a different member."""
    db = tempfile.mktemp(suffix=".db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    lib = Library(db)
    lib.seed_voice_prompts()
    author = lib.create_user("author", "supersecret", role="user")
    lib.create_user("reader", "supersecret", role="user")
    qid = lib.record_ask_question(author, "How do peers size FP&A?", "Roughly one analyst per 100 staff [1].",
                                  "claude-sonnet-4-6", "standard", True, False, True, cost_usd=0.03,
                                  citations=[{"n": 1, "title": "Sizing", "url": "https://example.com/s", "type": "library"}])
    lib.record_ask_feedback(qid, author, "helpful", "")
    lib.close()
    import webapp.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    assert c.post("/login", data={"username": "reader", "password": "supersecret"},
                  follow_redirects=False).status_code in (302, 303)
    html = c.get("/tools/fpa-buddy").text
    f = tmp_path / "pq.html"
    f.write_text(html, encoding="utf-8")
    yield html, f
    for ext in ("", "-shm", "-wal"):
        if os.path.exists(db + ext):
            os.remove(db + ext)


def test_other_members_past_answers_never_bring_the_bubble(past_question_page):
    """Search past questions shows other members' answers read-only. They have
    no resume path (no row handler, no conversation id sent to the client), so
    the bubble, which continues a conversation, must not appear on them."""
    html, f = past_question_page
    assert "How do peers size FP&amp;A?" in html          # the row renders
    start = html.index('id="past-questions"')
    section = html[start:html.index("</section>", start)]
    assert 'class="ask-pq-row"' in section                 # the slice really holds the row
    assert "data-cid" not in section and "resumeConvo" not in section and ">Resume<" not in section
    launched = _launch()
    if launched is None:
        pytest.skip("no Chromium available")
    pw, browser = launched
    try:
        pg = browser.new_page(viewport={"width": 1280, "height": 900})
        pg.add_init_script(STUB)
        pg.goto(f.as_uri())
        _open_past(pg)
        pg.click("#past-questions .ask-pq-toggle")
        pg.click("#past-questions .ask-hist-answer")
        assert pg.locator("#fu, .fu").count() == 0
        assert pg.evaluate("window.__calls.length") == 0
    finally:
        browser.close()
        pw.stop()


SIM_STUB = STUB + """
window.__sim = [{id: 5, question: 'Earlier similar question', date: '2026-10-03', chips_html: '',
                 private: false, hidden: false, answer_html: '<p>Earlier answer.</p>', resume_id: ''}];
var __stubFetch = window.fetch;
window.fetch = function(url, opts) {
  if (String(url) === '/ask/similar') {
    window.__simCalls = (window.__simCalls || 0) + 1;
    return Promise.resolve({ok: true, json: function() { return Promise.resolve({suggestions: window.__sim}); }});
  }
  return __stubFetch(url, opts);
};
"""


def test_suggestions_hold_the_question_until_ask_anyway(page_html, tmp_path):
    launched = _launch()
    if launched is None:
        pytest.skip("no Chromium available")
    pw, browser = launched
    f = tmp_path / "buddy.html"
    f.write_text(page_html, encoding="utf-8")
    pg = browser.new_page(viewport={"width": 390, "height": 844})
    pg.add_init_script(SIM_STUB)
    pg.goto(f.as_uri())
    try:
        _ask(pg, "A question with a match")
        pg.wait_for_selector("#ask-sim:not([hidden])")
        assert pg.evaluate("window.__calls.length") == 0            # nothing ran yet
        assert pg.locator("#ask-anyway").is_visible()
        assert pg.locator("#ask-q").input_value() == "A question with a match"
        pg.fill("#ask-q", "Edited text")                              # editing hides the panel
        assert pg.evaluate("document.getElementById('ask-sim').hidden")
        _ask(pg, "A question with a match")
        pg.wait_for_selector("#ask-sim:not([hidden])")
        pg.click("#ask-anyway")                                       # asks with the same text
        pg.wait_for_function("window.__calls.length === 1")
        assert pg.evaluate("window.__calls[0].question") == "A question with a match"
        assert pg.evaluate("document.getElementById('ask-sim').hidden")
    finally:
        browser.close()
        pw.stop()
