"""The vocabulary page shows a long question once, in two lines, with "Show full question". Invented questions only."""
import importlib
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import brand_check  # noqa: E402
from tests.test_vocab_loop_pr1 import PAGE, _decide, _seed_registry, _turn, client  # noqa: E402,F401

LONG = ("We are building next year's budget planner file and I have budget questions about how the budget season should run "
        "for a mid-sized software company, including who owns each input, when the first draft is due, and how to handle "
        "late changes from sales and product leaders.")
SHORT = "What does budget season look like?"


def _page(client, *turns, **kw):
    c, a = client
    lib = a._lib()
    ids = [_turn(lib, q, leftover=p, **kw) for q, p in turns]
    lib.close()
    r = c.get(PAGE)
    assert r.status_code == 200
    return r.text, ids


def _boxes(html):
    """Each question box's own markup, from its opening tag to the next box or the end of its cell."""
    return [m.group(0) for m in re.finditer(r'<div class="vq-qbox.*?(?=<div class="vq-qbox|</td>)', html, re.S)]


def test_a_long_question_renders_collapsed_with_the_disclosure(client):
    html, _ = _page(client, (LONG, ["budget planner file"]))
    box = next(b for b in _boxes(html) if "budget planner file and I have" in b)
    assert box.startswith('<div class="vq-qbox vq-long"')
    assert "Show full question" in box and '<span class="disclosure-caret"></span>' in box
    assert not re.search(r'<details class="vq-full"[^>]*\bopen\b', box)
    assert "-webkit-line-clamp:2" in html
    assert LONG.split("'")[0] in box and "late changes from sales and product leaders." in box      # nothing is cut from the page


def test_a_short_question_renders_with_no_disclosure(client):
    html, _ = _page(client, (SHORT, ["budget season"]))
    box = next(b for b in _boxes(html) if SHORT in b)
    assert "Show full question" not in box and "vq-long" not in box


def test_the_turn_link_sits_outside_the_collapsed_part(client):
    html, ids = _page(client, (LONG, ["budget planner file"]))
    box = next(b for b in _boxes(html) if "budget planner file and I have" in b)
    collapsed = re.search(r'<div class="vq-q">.*?</div>', box, re.S).group(0)
    details = re.search(r"<details.*?</details>", box, re.S).group(0)
    link = f"Open turn #{ids[0]}"
    assert link in box and link not in collapsed and link not in details


def test_weak_and_approved_tables_collapse_long_questions_too(client):
    c, a = client
    lib = a._lib()
    _turn(lib, LONG, leftover=[], rating="inaccurate")
    _turn(lib, LONG.replace("budget planner", "forecast planner"), leftover=["forecast planner"])
    lib.close()
    assert _decide(c, phrase="forecast planner", action="approve", choice="Metric: CAC Payback").status_code == 303
    html = c.get(PAGE).text
    weak = html.split("Weak answers with no unused phrase", 1)[1].split(">Approved</h2>", 1)[0]
    approved = html.split(">Approved</h2>", 1)[1]
    assert "Show full question" in weak and "Show full question" in approved


def test_the_disclosure_indicator_check_still_passes_with_the_new_disclosure():
    src = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "webapp", "app.py"), encoding="utf-8").read()
    assert 'class="vq-full"><summary><span class="disclosure-caret">' in src
    assert brand_check.disclosure_indicator_problems(src) == []


def test_in_a_browser_the_question_is_two_lines_until_opened(client):
    sync_api = pytest.importorskip("playwright.sync_api")
    html, _ = _page(client, (LONG, ["budget planner file"]), ("About the budget planner file, which teams should review the draft before the finance committee meets in the spring?", ["budget season"]))
    pw = sync_api.sync_playwright().start()
    try:
        try:
            br = pw.chromium.launch()
        except Exception:
            pytest.skip("no Chromium in this environment")
        for width, toggles_for_medium in ((390, True), (1280, False)):
            page = br.new_page(viewport={"width": width, "height": 900})
            page.route(re.compile(r"https?://"), lambda r: r.abort())
            page.set_content(html)
            boxes = page.locator(".vq-qbox")
            long_q = boxes.filter(has_text="late changes from sales")
            q = long_q.locator(".vq-q").first
            line = q.evaluate("e => parseFloat(getComputedStyle(e).lineHeight) || parseFloat(getComputedStyle(e).fontSize) * 1.4")
            assert q.bounding_box()["height"] <= line * 2 + 2
            long_q.first.locator("summary").click()
            assert q.bounding_box()["height"] > line * 2 + 2
            medium = boxes.filter(has_text="finance committee meets").first
            assert medium.locator(".vq-full").is_visible() is toggles_for_medium, width
            page.close()
        br.close()
    finally:
        pw.stop()
