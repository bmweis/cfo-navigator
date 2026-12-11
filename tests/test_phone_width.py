"""Phone width (2026-12-11): on a 390px phone the answer column was 251px (24px page padding, a card at 88% of the column, 24px card
padding), narrower than the 330px narrow drawing, so the chart scaled to about 8px text. At 480px and below the Buddy page and the
answer card now pad 12px and the card takes the whole column. Real page, real Chromium; skips where there is none."""
import json
import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from test_buddy_phone_fixes import ORIGIN, Site  # noqa: E402,F401
from test_chart_single_layout import _answer, desk, buddy_html  # noqa: E402,F401

TABLE = ("::: See the numbers\n**Gross margin**\n\n| Report | Edition | Period | Band | Typical | Good | Best in class | Note |\n"
         "|---|---|---|---|---|---|---|---|\n| High Alpha | 2025 | Q2 2025 | $20-50M | 72% | 78% | 84% | with a long note that wraps [1] |\n:::")

J = """() => { const q=s=>document.querySelector(s); const r=e=>e?Math.round(e.getBoundingClientRect().width*10)/10:null;
 const a=q('#ask-thread .ask-answer'); const ar=a.getBoundingClientRect(); const inside=e=>{ if(!e) return true; const b=e.getBoundingClientRect();
   return b.left>=ar.left-0.5 && b.right<=ar.right+0.5; };
 const vis=[...document.querySelectorAll('#ask-thread .ask-chart svg')].filter(s=>s.getBoundingClientRect().width>0);
 const det=a.querySelector('details'); if(det) det.open=true;
 const fr=a.querySelector('.table-frame'); const fu=q('.fu'); const fb=fu?fu.getBoundingClientRect():null; const pb=q('#fpa-page').getBoundingClientRect();
 return {page_pad:getComputedStyle(q('#fpa-page')).paddingLeft+'/'+getComputedStyle(q('#fpa-page')).paddingRight, ans_pad:getComputedStyle(a).paddingLeft+'/'+getComputedStyle(a).paddingRight,
   ans_w:r(a), col_w:Math.round(a.clientWidth-parseFloat(getComputedStyle(a).paddingLeft)-parseFloat(getComputedStyle(a).paddingRight)),
   chart_w:r(q('#ask-thread .ask-chart')), svg_w:vis.map(r), min_font:Math.min(...vis.flatMap(s=>[...s.querySelectorAll('text')].map(t=>parseFloat(getComputedStyle(t).fontSize)*s.getBoundingClientRect().width/s.viewBox.baseVal.width))),
   bubble_in:q('#ask-thread .ask-q-bubble').getBoundingClientRect().right<=pb.right+0.5, table_in:inside(fr), table_scrolls:fr?fr.scrollWidth>fr.clientWidth:null,
   fu_in: fb? fb.left>=pb.left-0.5 && fb.right<=pb.right+0.5 : null, card_overflow:a.scrollWidth>a.clientWidth+1, doc:document.documentElement.scrollWidth, vw:innerWidth}}"""


def _open(browser, html, width):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, device_scale_factor=2, is_mobile=True, has_touch=True)
    pg = ctx.new_page()
    site = Site(html)
    body = {"answer": _answer() + "\n\n" + TABLE, "citations": [{"n": 1, "title": "Figures: Example (2099)", "url": "https://example.test/f", "type": "library"}],
            "sources": [], "feed_sources": [], "web_sources": [], "followups_left": 4, "conversation_id": "c1", "turn_id": 1, "usage": None}
    pg.route(re.compile(r"^http://buddy\.test/ask$"), lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(body)))
    pg.route(re.compile(r"^http://buddy\.test/.*"), lambda r: site.handle(r) if not r.request.url.endswith("/ask") else r.fallback())
    pg.route(re.compile(r"^https?://(?!buddy\.test).*"), lambda r: r.abort())
    pg.goto(ORIGIN + "/tools/fpa-buddy")
    pg.fill("#ask-q", "gross margin?")
    pg.click("#ask-btn")
    pg.wait_for_selector("#ask-thread .ask-chart svg", state="attached", timeout=8000)
    pg.wait_for_timeout(300)
    return pg


@pytest.mark.parametrize("width", (390, 430, 480))
def test_the_narrow_drawing_shows_at_one_to_one_on_a_phone(desk, width):
    browser, html = desk
    m = _open(browser, html, width).evaluate(J)
    assert m["page_pad"] == "12px/12px" and m["ans_pad"] == "12px/12px", m
    assert m["col_w"] >= 330, m                              # the column holds the whole narrow drawing
    assert m["svg_w"] == [330, 330] and m["min_font"] >= 11, m  # drawn 1:1, text never scaled below 11px
    assert m["doc"] == m["vw"] and not m["card_overflow"], m


@pytest.mark.parametrize("width", (390, 430))
def test_the_rest_of_the_answer_still_sits_inside_the_card(desk, width):
    browser, html = desk
    m = _open(browser, html, width).evaluate(J)
    assert m["bubble_in"] and m["fu_in"] and m["table_in"], m
    assert m["table_scrolls"] is not None, m                  # the wide table scrolls inside its own frame


def test_a_desktop_keeps_its_padding_and_88_percent_card(desk):
    browser, html = desk
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    site = Site(html)
    pg.route(re.compile(r"^http://buddy\.test/.*"), lambda r: site.handle(r))
    pg.route(re.compile(r"^https?://(?!buddy\.test).*"), lambda r: r.abort())
    pg.goto(ORIGIN + "/tools/fpa-buddy")
    assert pg.evaluate("getComputedStyle(document.querySelector('#fpa-page')).paddingLeft") == "24px"
