"""The "Steal these" band on /tools and its three live demos (2027-01-01).

The demos are copies of the pages in the public finance-toolkit repo. The band
promises that a visitor's file never leaves the browser, so the tests here hold
the policy that enforces it, in the response and in a real browser."""
import base64
import hashlib
import importlib
import pathlib
import re
import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient

DEMOS = ("financial-model-explorer", "sales-pipeline-dashboard", "commission-calculator")
REPO = "https://github.com/bmweis/finance-toolkit/tree/main/"
WORKBOOK = pathlib.Path(__file__).parent / "fixtures" / "toolkit-sales-pipeline.xlsx"


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "l.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "test-secret")
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "s.opml"))
    import webapp.app as a
    importlib.reload(a)
    return a


def _client(a):
    return TestClient(a.app, base_url="https://testserver")


def _band(a):
    html = _client(a).get("/tools").text
    start = html.index('<section class="toolkit-band on-light"')
    return html, html[start:html.index("</section>", start)]


# --- the band ----------------------------------------------------------------

def test_the_band_sits_under_the_tiles_with_six_cards(env):
    html, band = _band(env)
    assert html.index('class="toolbox-grid"') < html.index('class="toolkit-band on-light"')
    assert ">Steal these.</h2>" in band
    assert band.count('<div class="toolkit-card">') == 6
    assert band.count(">Get it</a>") == 6
    assert band.count(">Try it</a>") == 3


def test_every_get_it_goes_to_the_tool_s_own_folder_in_a_new_tab(env):
    _, band = _band(env)
    links = re.findall(r'<a href="(https://[^"]+)" target="_blank" rel="noopener"', band)
    assert links == [REPO + f for f in (
        "pages/financial-model-explorer", "pages/sales-pipeline-dashboard", "pages/commission-calculator",
        "plugins/finance-review", "plugins/financial-model-builder", "plugins/deal-desk")]


def test_repeated_buttons_say_which_tool_they_belong_to(env):
    _, band = _band(env)
    labels = re.findall(r'aria-label="([^"]+)"', band)
    assert len(labels) == 9 and len(set(labels)) == 9


def test_the_band_adds_one_sticker_and_no_coral(env):
    html, band = _band(env)
    assert band.count("var(--font-sticker)") == 1
    assert "coral" not in band
    assert env._coral_moments_on_page(html) == 1


# --- the demos ---------------------------------------------------------------

@pytest.mark.parametrize("slug", DEMOS)
def test_a_demo_opens_without_a_sign_in_and_leads_back(env, slug):
    _, band = _band(env)
    assert f'href="/tools/toolkit/{slug}"' in band
    r = _client(env).get(f"/tools/toolkit/{slug}", follow_redirects=False)
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert r.text.count('href="/tools#steal-these"') == 1
    assert r.text.count(REPO) == 1


@pytest.mark.parametrize("slug", DEMOS)
def test_a_demo_can_send_nothing_anywhere(env, slug):
    r = _client(env).get(f"/tools/toolkit/{slug}")
    rules = dict(d.strip().split(" ", 1) for d in r.headers["content-security-policy"].split(";"))
    assert rules["default-src"] == rules["connect-src"] == rules["form-action"] == "'none'"
    assert rules["frame-ancestors"] == rules["base-uri"] == "'none'"
    assert "unsafe" not in rules["script-src"] and "http" not in " ".join(rules.values())
    # Every script in the page is allowed by its own hash, and nothing else is.
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", r.text, re.S)
    wanted = {"'sha256-" + base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() + "'" for s in scripts}
    assert scripts and set(rules["script-src"].split()) == wanted


@pytest.mark.parametrize("slug", DEMOS)
def test_a_demo_file_needs_nothing_from_outside(env, slug):
    page = (pathlib.Path(env._TOOLKIT_DIR) / f"{slug}.html").read_text(encoding="utf-8")
    assert not re.findall(r'(?:src|href)=["\']https?:', page)
    assert not re.findall(r"\bfetch\(|XMLHttpRequest|sendBeacon|WebSocket", page)
    # An inline handler would be blocked by the policy, so there must be none.
    assert not re.findall(r"<[a-z][^<>]*\son[a-z]+=", page)
    assert page.count("<body>") == 1


def test_an_unknown_demo_is_a_404(env):
    assert _client(env).get("/tools/toolkit/nope").status_code == 404
    assert _client(env).get("/tools/toolkit/..%2F..%2Fapp").status_code == 404


# --- in a real browser -------------------------------------------------------

def _chromium():
    pw = pytest.importorskip("playwright.sync_api")
    for path in ("/opt/pw-browsers/chromium", None):
        p = pw.sync_playwright().start()
        try:
            return p, p.chromium.launch(executable_path=path) if path else p.chromium.launch()
        except Exception:
            p.stop()
    pytest.skip("no Chromium available")


@pytest.fixture
def server(env):
    import uvicorn
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = uvicorn.Server(uvicorn.Config(env.app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True


def _watched_page(browser, width, height=900):
    page = browser.new_page(viewport={"width": width, "height": height})
    problems = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
    return page, problems


def test_the_band_lays_out_at_each_width(server):
    p, b = _chromium()
    try:
        for width, across in ((1280, 3), (768, 2), (390, 1)):
            page, _ = _watched_page(b, width)
            page.goto(f"{server}/tools")
            tops = page.eval_on_selector_all(".toolkit-card", "els => els.map(e => Math.round(e.getBoundingClientRect().top))")
            assert len(tops) == 6 and tops.count(tops[0]) == across, (width, tops)
            # Brian's rule: buttons on one page share a width.
            widths = page.eval_on_selector_all(".toolkit-actions .btn", "els => els.map(e => Math.round(e.getBoundingClientRect().width))")
            assert len(widths) == 9 and len(set(widths)) == 1, (width, widths)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
            page.close()
    finally:
        b.close()
        p.stop()


def test_the_demos_run_under_their_policy(server):
    p, b = _chromium()
    try:
        for slug in DEMOS:
            for width in (1280, 390):
                page, problems = _watched_page(b, width)
                page.goto(f"{server}/tools/toolkit/{slug}")
                page.wait_for_selector("main table, main svg, main button")
                assert "ample data" in page.inner_text("body")
                assert problems == [], (slug, width, problems)
                # Navy ground like the site, and one width for the buttons that show.
                assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(0, 41, 117)", slug
                widths = page.eval_on_selector_all("button.btn", "els => els.filter(e => e.offsetWidth).map(e => e.offsetWidth)")
                assert widths and len(set(widths)) == 1, (slug, width, widths)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (slug, width)
                page.close()
    finally:
        b.close()
        p.stop()


def test_a_visitor_can_load_a_workbook_and_go_back_to_the_sample(server):
    p, b = _chromium()
    try:
        page, problems = _watched_page(b, 1280)
        sent = []
        page.goto(f"{server}/tools/toolkit/sales-pipeline-dashboard")
        page.on("request", lambda r: sent.append((r.method, r.url)))
        # Wait on locators, not wait_for_function: that one runs a string as code, which the policy blocks.
        page.set_input_files("#file", str(WORKBOOK))
        page.locator("#note", has_text="Showing your deals").wait_for()
        # Loading reloads the page. Nothing else goes over the network, and nothing is posted.
        assert all(m == "GET" and (u.startswith(server) or u.startswith("data:")) for m, u in sent), sent
        page.click("#back")
        page.locator("#note", has_text="Sample data").wait_for()
        # Markup that reached the page some other way still can't run as code.
        page.evaluate("document.getElementById('main').innerHTML = '<img src=x onerror=\"window.ran=1\">'")
        page.wait_for_timeout(200)
        assert page.evaluate("window.ran") is None
        assert not [x for x in problems if "Content Security Policy" not in x], problems
    finally:
        b.close()
        p.stop()
