"""A past-question row's answer, byline and chart sit the same distance from the card's left and right edges
(the body and summary used to keep 52px on the right for the toggle, 14px on the left)."""
import re
import pytest
from tests.test_buddy_phone_fixes import _launch, ORIGIN, Site, buddy_html  # noqa: F401  (fixture)

SRC = open("webapp/app.py").read()


def test_the_row_and_its_body_have_equal_side_padding():
    assert ".ask-pq-sum{display:flex;flex-wrap:wrap;align-items:flex-start;gap:4px 10px;padding:11px 14px;" in SRC
    assert ".ask-pq-body{padding:2px 14px 14px;}" in SRC
    assert "52px" not in re.search(r"\.ask-pq-sum\{[^}]*\}", SRC).group(0)


@pytest.mark.parametrize("width", [320, 360, 390, 402, 430, 480])
def test_browser_answer_and_byline_inset_is_equal_on_both_sides(buddy_html, width):
    html, _ = buddy_html
    launched = _launch()
    if launched is None:
        pytest.skip("no Chromium available")
    pw, browser = launched
    try:
        pg = browser.new_context(viewport={"width": width, "height": 900}, is_mobile=True).new_page()
        site = Site(html)
        pg.route(re.compile(r"^http://buddy\.test/.*"), site.handle)
        pg.route(re.compile(r"^https?://(?!buddy\.test).*"), lambda r: r.abort())
        pg.goto(ORIGIN + "/tools/fpa-buddy")
        pg.evaluate("var d=document.getElementById('pq-all'); if(d) d.open=true")
        pg.wait_for_selector(".ask-pq-toggle", state="visible")
        pg.click(".ask-pq-toggle")
        got = pg.evaluate("""()=>{const row=document.querySelector('.ask-pq-row').getBoundingClientRect();
          const f=s=>{const r=document.querySelector(s).getBoundingClientRect();return [r.left-row.left, row.right-r.right];};
          return {body:f('.ask-pq-row .ask-hist-answer'), question:f('.ask-pq-row .ask-pq-q')};}""")
        for k, (left, right) in got.items():
            assert abs(left - right) <= 1.5, (k, got)
    finally:
        browser.close()
        pw.stop()
