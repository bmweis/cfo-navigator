"""A9 screenshots/measurements: the real /tools/fpa-buddy page, a stored answer holding the population chart, at 1280px and
390px. Skips where no Chromium exists. SHOTS=<dir> writes PNGs."""
import json
import os
import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from test_buddy_phone_fixes import ORIGIN, Site, _launch, buddy_html  # noqa: E402,F401
from test_a8_a9_populations import build, plan, Q3, QM  # noqa: E402
from linklib import chart_render as cr  # noqa: E402


LEADS = {"ownership": "KeyBanc puts bootstrapped at 24%, VC at 25% and PE at 19% [1].",
         "motion": "Benchmarkit puts sales-led at 30%, hybrid at 33% and product-led at 38% [1]."}


@pytest.mark.parametrize("q,name", [(Q3, "ownership"), (QM, "motion")])
@pytest.mark.parametrize("width", (1280, 390))
def test_population_chart_on_the_real_page(buddy_html, tmp_path, q, name, width):
    html, _ = buddy_html
    spec = plan(build(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path), q).chart
    answer = LEADS[name] + "\n\n" + cr.block(spec)
    launched = _launch()
    if launched is None:
        pytest.skip("no Chromium available")
    pw, browser = launched
    try:
        ctx = browser.new_context(viewport={"width": width, "height": 900}, device_scale_factor=2, is_mobile=width < 500, has_touch=width < 500)
        pg = ctx.new_page()
        site = Site(html)
        body = {"answer": answer, "citations": [{"n": 1, "title": "Figures: Example (2099)", "url": "https://example.test/f", "type": "library"}],
                "sources": [], "feed_sources": [], "web_sources": [], "followups_left": 4, "conversation_id": "c1", "turn_id": 1, "usage": None}
        pg.route(re.compile(r"^http://buddy\.test/ask$"), lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(body)))
        pg.route(re.compile(r"^http://buddy\.test/.*"), lambda r: site.handle(r) if not r.request.url.endswith("/ask") else r.fallback())
        pg.route(re.compile(r"^https?://(?!buddy\.test).*"), lambda r: r.abort())
        pg.goto(ORIGIN + "/tools/fpa-buddy")
        pg.fill("#ask-q", "growth?")
        pg.click("#ask-btn")
        pg.wait_for_selector("#ask-thread .ask-chart svg", state="attached", timeout=8000)
        pg.wait_for_timeout(300)
        m = pg.evaluate("""() => { const vis=[...document.querySelectorAll('#ask-thread .ask-chart svg')].filter(s=>s.getBoundingClientRect().width>0);
          const s=vis[0]; const ts=[...s.querySelectorAll('text')]; const sc=s.getBoundingClientRect().width/s.viewBox.baseVal.width;
          const boxes=ts.map(t=>t.getBoundingClientRect()); let overlap=0;
          for(let i=0;i<boxes.length;i++) for(let j=i+1;j<boxes.length;j++){const a=boxes[i],b=boxes[j];
            if(a.left<b.right-0.5&&b.left<a.right-0.5&&a.top<b.bottom-0.5&&b.top<a.bottom-0.5) overlap++;}
          return {n:vis.length, texts:ts.length, overlap, min_font:Math.min(...ts.map(t=>parseFloat(getComputedStyle(t).fontSize)*sc)), doc:document.documentElement.scrollWidth, vw:innerWidth}}""")
        assert m["n"] == 1 and m["overlap"] == 0 and m["doc"] == m["vw"], m
        out = os.environ.get("SHOTS")
        if out:
            pg.locator("#ask-thread .ask-answer").screenshot(path=os.path.join(out, f"{name}-{width}.png"))
    finally:
        browser.close()
        pw.stop()
