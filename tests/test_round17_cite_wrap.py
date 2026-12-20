"""Round 17: a citation marker never wraps onto a line by itself (turn 305's lead at 595px). Both renderers put a word joiner before the
marker and drop the space before it; a browser test sweeps widths so a break between the text and its marker would show."""
import os
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from webapp import answer_render as ar  # noqa: E402

# Turn 305's lead as composed (the second sentence carries ChartMogul's own marker)
LEAD305 = ("KeyBanc AI x Software Benchmark's net dollar retention (NRR) in 2025A was 107% for AI-native companies and 102% for AI-enabled "
           "companies.[10] ChartMogul's net dollar retention (NRR) in 2025 at $1-5M ARR was 53.7% for AI-native companies and 84% for Non-AI "
           "companies.[7]")
CITES = [{"title": f"Source {i}", "url": f"https://x.test/{i}"} for i in range(1, 11)]


def test_python_renderer_joins_every_marker_to_the_text_before_it():
    html = ar.render_answer_markdown(LEAD305, CITES)
    assert html.count("&#8288;<sup class=\"cite\">") == 2
    assert not re.search(r"\s<sup class=\"cite\"", html) and not re.search(r"\s&#8288;<sup", html)
    spaced = ar.render_answer_markdown("The answer is 5 months. [2]", CITES)
    assert "months.&#8288;<sup" in spaced                       # the space a writer left before a marker is dropped


def test_markers_in_a_table_cell_are_joined_too():
    html = ar.render_answer_markdown("| Report | Value |\n|---|---|\n| High Alpha | 11 months [2] |", CITES)
    assert "months&#8288;<sup" in html


def test_the_live_page_script_joins_markers_too():
    from webapp import app as appmod
    src = open(appmod.__file__).read()
    seg = src[src.index("function mdInline"):src.index("// Markdown tables (twin of")]
    assert seg.count("&#8288;<sup") == 3 and "[ \\\\t]*\\\\[(\\\\d{{1,2}})" in seg


def _chromium():
    try:
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        for kw in ({}, {"executable_path": "/opt/pw-browsers/chromium"}):
            try:
                return pw, pw.chromium.launch(**kw)
            except Exception:
                continue
        pw.stop()
        return None
    except Exception:
        return None


CSS = ("body{font:15px/1.6 'DM Sans',Arial,sans-serif;margin:0}.ask-answer sup.cite{line-height:0;}"
       ".ask-answer sup.cite a{color:#002975;font-size:11px;font-weight:600;text-decoration:none;padding:0 1px;}")

JS = """() => {
  const out = [];
  document.querySelectorAll('sup.cite').forEach(s => {
    let n = s.previousSibling; while (n && n.nodeType === 3 && !n.textContent.replace(/\\u2060/g, '')) n = n.previousSibling;
    if (!n || n.nodeType !== 3) return;
    const t = n.textContent.replace(/\\u2060/g, ''); if (!t) return;
    const r = document.createRange(); r.setStart(n, n.textContent.length - 1); r.setEnd(n, n.textContent.length);
    const a = r.getClientRects(), b = s.getClientRects();
    if (a.length && b.length && b[0].top > a[a.length-1].bottom - 2) out.push(b[0].top);
  });
  return out;
}"""


@pytest.mark.parametrize("scrub", [False])
def test_305_lead_never_strands_a_marker_at_any_width(tmp_path, scrub):
    got = _chromium()
    if got is None:
        pytest.skip("no Chromium in this environment")
    pw, br = got
    try:
        page = br.new_page(viewport={"width": 700, "height": 900})
        body = ar.render_answer_markdown(LEAD305, CITES)
        bad = []
        for w in range(380, 700):
            page.set_content(f"<style>{CSS}</style><div class='ask-answer' style='width:{w}px'>{body}</div>")
            if page.evaluate(JS):
                bad.append(w)
        print("widths with a stranded marker:", bad)
        assert not bad
        page.set_viewport_size({"width": 595, "height": 400})
        page.set_content(f"<style>{CSS}</style><div class='ask-answer' style='width:595px;padding:12px'>{body}</div>")
        shot = os.path.join(os.environ.get("ROUND17_SHOT_DIR", str(tmp_path)), "turn305-lead-595.png")
        page.screenshot(path=shot)
        print("SCREENSHOT:", shot)
    finally:
        br.close()
        pw.stop()
