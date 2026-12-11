"""Item 0 (2026-12-11): every chart rendered twice on a desktop browser. The real /tools/fpa-buddy page template carries its
own chart CSS; it lacked the rules that hide the inactive layout, so the narrow and the wide drawing both showed, the wide one
squeezed to 330px (text about 6px). Serves the real page through route handlers, answers /ask with a stored v3 answer, and
measures what Chromium renders. Skips where no Chromium exists."""
import json
import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from test_buddy_phone_fixes import ORIGIN, Site, _launch, buddy_html  # noqa: E402,F401
from linklib import chart_render as cr  # noqa: E402
from tests.test_drivers import _gm  # noqa: E402


def _answer():
    total = _gm("mm", "Mostly Metrics", (66, 77, 88), std_denom="pct_revenue") + _gm("bk", "Benchmarkit", (71, 79, 85), std_denom="pct_revenue")
    sub = _gm("ha", "High Alpha", (71, 78, 84), denom="percent of subscription revenue", std_denom="pct_subscription_revenue") \
        + _gm("bk2", "Benchmarkit 2", (None, 86, None), denom="percent of subscription revenue", std_denom="pct_subscription_revenue")
    rng = cr.range_spec(total + sub, "$20M-$50M")
    shift = cr.shift_spec([{"from": {"value": "60", "period": "Q1 2025", "report_slug": "a"}, "to": {"value": "40", "period": "Q1 2026", "report_slug": "a"},
                            "unit": "%", "short": "High Alpha", "metric": "Gross margin", "canonical": "Gross margin", "statistic": "median",
                            "band": "$20-50M", "segment": ""}], main=rng, band="$20M-$50M")
    parts = ["Gross margin is 77% to 79% [1].", cr.block(rng)] + ([cr.block(shift)] if shift else [])
    return "\n\n".join(parts)


WIDTHS = (1280, 1440, 1680)


@pytest.fixture
def desk(buddy_html):
    html, _ = buddy_html
    launched = _launch()
    if launched is None:
        pytest.skip("no Chromium available")
    pw, browser = launched
    yield browser, html
    browser.close()
    pw.stop()


def _open(browser, html, width, dsf=1):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, device_scale_factor=dsf)
    pg = ctx.new_page()
    site = Site(html)
    body = {"answer": _answer(), "citations": [{"n": 1, "title": "Figures: Example (2099)", "url": "https://example.test/f", "type": "library"}],
            "sources": [], "feed_sources": [], "web_sources": [], "followups_left": 4, "conversation_id": "c1", "turn_id": 1, "usage": None}
    pg.route(re.compile(r"^http://buddy\.test/ask$"),
             lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(body)))
    pg.route(re.compile(r"^http://buddy\.test/.*"), lambda r: site.handle(r) if not r.request.url.endswith("/ask") else r.fallback())
    pg.route(re.compile(r"^https?://(?!buddy\.test).*"), lambda r: r.abort())
    pg.goto(ORIGIN + "/tools/fpa-buddy")
    pg.fill("#ask-q", "gross margin?")
    pg.click("#ask-btn")
    pg.wait_for_selector("#ask-thread .ask-chart svg", state="attached", timeout=8000)
    pg.wait_for_timeout(300)
    return pg


MEASURE = """() => [...document.querySelectorAll('#ask-thread .ask-chart')].map(c => {
  const vis = [...c.querySelectorAll('svg')].filter(s => s.getBoundingClientRect().width > 0 && getComputedStyle(s).visibility !== 'hidden'
      && !s.closest('[style*="display:none"]') && [...(function*(){let e=s;while(e&&e!==c){yield e;e=e.parentElement}})()].every(e => getComputedStyle(e).display !== 'none'));
  const rect = c.getBoundingClientRect();
  const col = c.closest('.ask-answer, .ask-sh');
  return {n_svg: c.querySelectorAll('svg').length, visible: vis.length, svg_w: vis.map(s => Math.round(s.getBoundingClientRect().width)),
          min_font: Math.min(...vis.flatMap(s => [...s.querySelectorAll('text')].map(t => {
              const k = s.getBoundingClientRect().width / s.viewBox.baseVal.width; return parseFloat(getComputedStyle(t).fontSize) * k; }))),
          chart_w: Math.round(rect.width), col_w: Math.round(col.getBoundingClientRect().width),
          disp: [...c.querySelectorAll('.ask-chart-n,.ask-chart-w')].map(e => [e.className, getComputedStyle(e).display])};
})"""


@pytest.mark.parametrize("width", WIDTHS)
def test_one_visible_svg_per_chart_with_readable_text(desk, width):
    browser, html = desk
    pg = _open(browser, html, width)
    out = pg.evaluate(MEASURE)
    assert out, "no chart drawn"
    for m in out:
        assert m["visible"] == 1, (width, m)
        assert m["min_font"] >= 11, (width, m)


@pytest.mark.parametrize("width", WIDTHS)
def test_the_wide_layout_draws_at_one_to_one_in_the_reading_column(desk, width):
    browser, html = desk
    out = _open(browser, html, width, dsf=2).evaluate(MEASURE)
    for m in out:
        assert m["svg_w"] == [660], (width, m)                    # the 660px viewBox at 1:1, not squeezed into 330
        assert m["chart_w"] >= 660 and m["chart_w"] <= m["col_w"], (width, m)
        assert [d for c, d in m["disp"] if d != "none"] == ["block"] and ("ask-chart-n", "none") in [tuple(x) for x in m["disp"]]


def test_a_phone_still_draws_the_narrow_layout_only(desk):
    browser, html = desk
    out = _open(browser, html, 390).evaluate(MEASURE)
    for m in out:
        # One layout, the narrow one. (The phone's answer column is 251px, narrower than the 330px drawing, so it scales to about
        # 8px text there: reported in the PR, not changed here.)
        assert m["visible"] == 1 and m["svg_w"] == [m["col_w"]] and ("ask-chart-w", "none") in [tuple(x) for x in m["disp"]], m


def test_the_page_carries_exactly_one_copy_of_the_chart_css():
    import webapp.app as appmod
    assert appmod._CSS.count(".ask-chart-title{") == 1 and ".ask-chart-w{display:none;}" in appmod._CSS
    assert "max-width:420px" not in appmod._CSS.split(".ask-chart{")[1].split("}")[0]
