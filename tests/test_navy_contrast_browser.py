"""Every word on a navy page can be read (2027-01-01). A real browser walks each
visible piece of text and compares its color with whatever is painted behind it,
so a navy word left on navy, or a white one left on a white box, fails here. The
floor is 3:1: this catches the flip going wrong, not fine points of type size.

Live-browser tests skip where no Chromium exists; CI runs them."""
import importlib

import pytest

from linklib.db import Library

MEMBER_PAGES = ["/tools/fpa-buddy", "/tools/fpa-buddy/questions", "/ask/history", "/tools/fpa-buddy/reports",
                "/tools/fpa-buddy/reports/compare", "/library/submit", "/tools/software/acme", "/tools/software/find",
                "/tools/communities/find", "/tools/submit", "/tools/communities/submit"]
ADMIN_VIEWS = ["/", "/tools", "/tools/software", "/tools/software/acme", "/tools/software/compare?ids={tools}", "/tools/communities",
               "/tools/communities/peers", "/tools/communities/compare?ids={communities}", "/play"]
PUBLIC_PAGES = ["/", "/about", "/thought-leadership", "/contact", "/privacy", "/how-this-is-built", "/current-feed",
                "/tools/fpa-buddy/how-it-works", "/thought-leadership/growth-engine-calculator",
                "/login?error=1", "/forgot-password",
                "/tools", "/tools/software", "/tools/software/acme", "/tools/software/compare?ids={tools}", "/tools/software/find",
                "/tools/communities", "/tools/communities/peers", "/tools/communities/compare?ids={communities}",
                "/tools/communities/find", "/tools/communities/gap", "/tools/communities/correct?community_id={one}",
                "/tools/resources", "/play", "/play/leaderboard",
                "/tools/toolkit/commission-calculator/about", "/tools/toolkit/finance-review/about"]

CHECK = r"""() => {
  document.querySelectorAll('details').forEach(d => { d.open = true; });
  document.querySelectorAll('.ask-dd-panel').forEach(p => { p.hidden = false; });
  const rgba = s => { const m = s.match(/[\d.]+/g).map(Number); return [m[0], m[1], m[2], m.length > 3 ? m[3] : 1]; };
  const over = (t, b) => [0, 1, 2].map(i => t[i] * t[3] + b[i] * (1 - t[3]));
  const lum = c => { const f = c.map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]; };
  const behind = el => { const layers = [];
    for (let e = el; e; e = e.parentElement) { const s = getComputedStyle(e);
      if (s.backgroundImage !== 'none') return null;
      const c = rgba(s.backgroundColor); if (c[3] > 0) { layers.push(c); if (c[3] === 1) break; } }
    return layers.reverse().reduce((b, t) => over(t, b), [255, 255, 255]); };
  const bad = [];
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) { const text = walk.currentNode.textContent.trim(), el = walk.currentNode.parentElement;
    if (!text || /^[\p{Extended_Pictographic}\uFE0F\s]+$/u.test(text) || /^(SCRIPT|STYLE|OPTION|NOSCRIPT)$/.test(el.tagName) || el.closest('svg')) continue;
    if (!el.checkVisibility({opacityProperty: true, visibilityProperty: true})) continue;
    const box = el.getBoundingClientRect(); if (box.width < 2 || box.height < 2) continue;
    const ground = behind(el); if (!ground) continue;
    const a = lum(over(rgba(getComputedStyle(el).color), ground)), b = lum(ground);
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < 3) bad.push(ratio.toFixed(1) + ' ' + el.tagName + '.' + el.className + ': ' + text.slice(0, 50)); }
  return bad; }"""

# A script that changes one inline style makes the browser rewrite the whole attribute, with spaces and rgb() colors.
TOUCH = "() => document.querySelectorAll('[style]').forEach(e => e.style.setProperty('--touched', '1'))"

STUB = """window.fetch = url => Promise.resolve({ok: true, json: () => Promise.resolve(
  String(url) === '/ask/similar' ? {suggestions: []} : String(url).startsWith('/ask/conversations') ? {conversations: []} :
  {answer: '## Short answer\\n\\nAbout **one analyst** per 100 staff [1].\\n\\n- First point\\n- Second point',
   citations: [{n: 1, title: 'Sizing', url: 'https://example.com/s', type: 'library'}], turn_id: 1,
   conversation_id: 'c1', followups_left: 5, usage: null})});"""


@pytest.fixture
def site(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "l.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "s.opml"))
    lib = Library(str(tmp_path / "l.db"))
    lib.seed_voice_prompts()
    asker = lib.create_user("asker", "supersecret", role="user")
    for question, private in (("How do peers size FP&A?", False), ("A private one", True)):
        qid = lib.record_ask_question(asker, question, "About one analyst per 100 staff [1].", "m", "standard", True, False, True,
                                      cost_usd=0.03, is_private=private,
                                      citations=[{"n": 1, "title": "Sizing", "url": "https://example.com/s", "type": "library"}])
        lib.record_ask_feedback(qid, asker, "helpful", "")
    lib.add_tool_category("Ledgers")
    tools = [lib.add_tool(n, f"{n} closes the books.", f"https://{n.lower()}.example.com", ["Ledgers"], approved=1, advisor=int(n == "Acme"),
                          warm_intro_enabled=int(n == "Acme")) for n in ("Acme", "Rival")]
    lib.add_tool_competitor(*tools)
    communities = [lib.add_community(n, f"https://{n.lower()}.example.com", "CFOs", "$", ["FP&A"], approved=1) for n in ("Peers", "Circle")]
    lib.add_community_competitor(*communities)
    ids = {"{tools}": ",".join(map(str, tools)), "{communities}": ",".join(map(str, communities)), "{one}": str(communities[0])}
    lib.close()
    import webapp.app as a
    importlib.reload(a)
    from fastapi.testclient import TestClient

    def get(path, who=None):
        client = TestClient(a.app, base_url="https://testserver")
        if who:
            r = client.post("/login", data={"username": who, "password": "supersecret" if who == "asker" else "adminpass"},
                            follow_redirects=False)
            assert r.status_code == 303
        for mark, value in ids.items():
            path = path.replace(mark, value)
        html = client.get(path).text
        assert '<body class="on-navy">' in html, path
        return html
    return get


@pytest.fixture
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except Exception:
            pytest.skip("no Chromium available")
        yield b
        b.close()


def _open(browser, tmp_path, html, width):
    f = tmp_path / "page.html"
    f.write_text(html, encoding="utf-8")
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.add_init_script(STUB)
    page.goto(f.as_uri(), wait_until="domcontentloaded")
    return page


def test_every_word_on_a_navy_page_is_readable(site, browser, tmp_path):
    bad = {}
    for path, who in [(p, None) for p in PUBLIC_PAGES] + [(p, "asker") for p in MEMBER_PAGES] + [(p, "admin") for p in ADMIN_VIEWS]:
        for width in (1280, 390):
            page = _open(browser, tmp_path, site(path, who), width)
            found = page.evaluate(CHECK)
            page.evaluate(TOUCH)
            found += [f"after a script touched it: {line}" for line in page.evaluate(CHECK) if line not in found]
            if found:
                bad[f"{path} as {who} at {width}"] = found
            page.close()
    assert not bad, "\n" + "\n".join(f"{where}: {line}" for where, lines in bad.items() for line in lines)


def test_an_open_buddy_conversation_is_readable_on_navy(site, browser, tmp_path):
    for width in (1280, 390):
        page = _open(browser, tmp_path, site("/tools/fpa-buddy", "asker"), width)
        page.fill("#ask-q", "How many analysts do I need?")
        page.click("#ask-btn")
        page.wait_for_selector("#ask-thread .ask-answer strong")
        page.wait_for_selector("#ask-thread .ask-loading", state="detached")
        assert page.evaluate(CHECK) == []
        page.close()


@pytest.mark.parametrize("path,kind", [("/tools/software", "tool"), ("/tools/communities", "comm")])
def test_the_compare_bar_is_readable_once_two_are_picked(site, browser, tmp_path, path, kind):
    for width in (1280, 390):
        page = _open(browser, tmp_path, site(path), width)
        for i in range(2):
            page.locator(f".{kind}-compare-label input").nth(i).check()
        page.wait_for_selector(f"#{kind}-compare-link", state="visible")
        assert page.evaluate(CHECK) == []
        page.close()
