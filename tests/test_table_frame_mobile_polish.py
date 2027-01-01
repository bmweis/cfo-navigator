"""Framed admin tables on a phone and in landscape (Refs 655, B1).

Four things measured in real Chromium, from the numbers recorded before the fix:
- the three bare tables Brian saw (pending submissions on Software and
  Communities, the contact deletion history) drew their own border, so the
  right border scrolled out of view at 390px; they now sit in a .table-frame;
- in the stacked-card layout the checkbox was a row of its own, every cell kept
  a 1px top border (the media rule meant to remove it lost on specificity) and
  cards were separated by a 2px rule;
- the sticky Name pair was 37% (Software) and 44.5% (Communities) of an 874px
  viewport; the checkbox now lives inside the Name cell and the pinned column
  is a named 230px;
- bulk select still works with the merged cell.

Measured engine: Chromium only (skips where none exists, as in CI)."""
import importlib
import os
import tempfile

import pytest


@pytest.fixture
def env(monkeypatch):
    db = tempfile.mktemp(suffix=".db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    client = TestClient(appmod.app)
    client.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    lib = appmod.Library(db)
    for n, u in (("Abacum", "https://abacum.example"), ("Accruals.ai", "https://accruals.example"),
                 ("Beyond the Books", "https://btb.example")):
        lib.add_tool(n, f"{n} helps finance teams.", u, ["FP&A"], approved=1)
    lib.add_tool("Pending Tool", "Waiting.", "https://pending-tool.example", ["FP&A"], approved=0)
    for n, u in (("AFP", "https://afp.example"), ("Beyond the Books", "https://btbc.example"),
                 ("CFO Alliance", "https://alliance.example")):
        lib.add_community(n, u, "Finance leaders", "Free", ["Peer"], approved=1)
    lib.add_community("Pending Community", "https://pending-comm.example", "Controllers", "Paid", ["Peer"], approved=0)
    lib.record_contact_audit(None, "delete", 1, "test")
    lib.close()
    yield client, appmod, db
    if os.path.exists(db):
        os.remove(db)


def _browser():
    try:
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
    except Exception:
        return None
    try:
        return pw, pw.chromium.launch()
    except Exception:
        pw.stop()
        return None


def _page(env, tmp_path, route, width, height=900):
    launched = _browser()
    if launched is None:
        pytest.skip("Chromium not installed in this environment")
    pw, browser = launched
    client, appmod, db = env
    f = tmp_path / "t.html"
    f.write_text(client.get(route).text, encoding="utf-8")
    page = browser.new_page(viewport={"width": width, "height": height})
    page.goto(f.as_uri())
    page.wait_for_timeout(150)
    return pw, browser, page


@pytest.mark.parametrize("route,heading", [
    ("/admin/tools/communities", "Pending submissions"),
    ("/admin/tools/software", "Pending submissions"),
    ("/admin/inbox/contact-submissions", "Deletion history"),
])
def test_bare_tables_keep_their_right_border_inside_the_frame_at_390(env, tmp_path, route, heading):
    pw, browser, page = _page(env, tmp_path, route, 390)
    try:
        got = page.evaluate("""(heading) => {
            const h = [...document.querySelectorAll('h2')].find(e => e.textContent.trim() === heading);
            let wrap = h.nextElementSibling; if (wrap.tagName === 'DETAILS') wrap = wrap.nextElementSibling;  // the Columns picker
            const t = wrap.querySelector('table');
            const vw = document.documentElement.clientWidth;
            return {isFrame: wrap.classList.contains('table-frame'),
                    frameRight: Math.round(wrap.getBoundingClientRect().right), vw,
                    frameBorder: getComputedStyle(wrap).borderRightWidth,
                    tableBorder: getComputedStyle(t).borderRightWidth,
                    tableWider: t.offsetWidth > wrap.clientWidth}; }""", heading)
        assert got["isFrame"], got
        assert got["frameRight"] <= got["vw"], got
        assert got["frameBorder"] == "1px" and got["tableBorder"] == "0px", got
    finally:
        browser.close()
        pw.stop()


@pytest.mark.parametrize("route", ["/admin/tools/software", "/admin/tools/communities"])
def test_stacked_card_has_no_checkbox_only_row_and_no_hairlines(env, tmp_path, route):
    pw, browser, page = _page(env, tmp_path, route, 390)
    try:
        got = page.evaluate("""() => {
            const t = document.querySelector('#cmp-scroll-wrap table');
            const rows = [...t.tBodies[0].rows];
            const cells = [...rows[0].cells].filter(c => getComputedStyle(c).display !== 'none');
            return {
              checkboxOnly: cells.filter(c => c.querySelector('input[type=checkbox]') && !c.innerText.trim()).length,
              topBorders: cells.filter(c => getComputedStyle(c).borderTopWidth !== '0px').length,
              rowBorder: getComputedStyle(rows[0]).borderBottomWidth,
              lastRowBorder: getComputedStyle(rows[rows.length - 1]).borderBottomWidth}; }""")
        assert got["checkboxOnly"] == 0, got
        assert got["topBorders"] == 0, got
        assert got["rowBorder"] == "1px", got
        assert got["lastRowBorder"] == "0px", got
    finally:
        browser.close()
        pw.stop()


@pytest.mark.parametrize("route", ["/admin/tools/software", "/admin/tools/communities"])
def test_sticky_name_is_a_narrow_share_of_a_landscape_phone(env, tmp_path, route):
    pw, browser, page = _page(env, tmp_path, route, 874, 700)
    try:
        page.evaluate("""() => document.querySelectorAll('input[type=checkbox][onchange*=toggleColumn]')
            .forEach(c => { if (!c.checked) c.click(); })""")
        got = page.evaluate("""() => {
            const w = document.getElementById('cmp-scroll-wrap');
            const sticky = [...w.querySelector('table').tHead.rows[0].cells].filter(c => getComputedStyle(c).position === 'sticky');
            const width = sticky.reduce((a, c) => a + c.getBoundingClientRect().width, 0);
            return {count: sticky.length, share: width / innerWidth, scrolls: w.scrollWidth > w.clientWidth}; }""")
        assert got["scrolls"], got
        assert got["count"] == 1, got
        assert got["share"] <= 0.30, got
    finally:
        browser.close()
        pw.stop()


@pytest.mark.parametrize("route,key", [("/admin/tools/software", "software"), ("/admin/tools/communities", "communities")])
def test_bulk_select_still_works_with_the_checkbox_inside_the_name_cell(env, tmp_path, route, key):
    pw, browser, page = _page(env, tmp_path, route, 1280)
    try:
        total = page.evaluate(f"document.querySelectorAll('.{key}-row-cb').length")
        assert total >= 3
        page.locator(f"#cmp-scroll-wrap thead input[type=checkbox]").first.click()
        assert page.evaluate(f"document.querySelectorAll('.{key}-row-cb:checked').length") == total
        assert f"({total})" in page.locator(f"#{key}-bulk-btn").inner_text()
        page.locator(f".{key}-row-cb").first.click()
        assert page.evaluate(f"document.querySelectorAll('.{key}-row-cb:checked').length") == total - 1
        assert f"({total - 1})" in page.locator(f"#{key}-bulk-btn").inner_text()
        # the name link sits in the same cell as the checkbox
        same = page.evaluate(f"""() => {{ const cb = document.querySelector('.{key}-row-cb');
            return !!cb.closest('td').querySelector('a'); }}""")
        assert same
    finally:
        browser.close()
        pw.stop()


def test_named_sticky_width_constant_and_single_sticky_class(env):
    client, appmod, db = env
    assert appmod._COL_WIDTH_NAME_STICKY == 230
    for route in ("/admin/tools/software", "/admin/tools/communities"):
        html = client.get(route).text
        assert "admin-sticky-col-1" not in html and "admin-sticky-col-2" not in html


# --- Follow-up: the contact submissions table frame overlapped "Delete selected" ---
# The button row carried margin-bottom:-8px, and the table inside the frame carried
# margin-top:12px. With the frame drawing the border, the frame started 8px above the
# button's bottom edge and the 12px sat as a white strip inside it. The scroll hint
# (shown only while the table overflows and not yet dismissed) used to sit between the two.

@pytest.mark.parametrize("width,hint_dismissed", [(874, False), (390, True)])
def test_contact_submissions_frame_clears_the_delete_selected_button(env, tmp_path, width, hint_dismissed):
    launched = _browser()
    if launched is None:
        pytest.skip("Chromium not installed in this environment")
    pw, browser = launched
    client, appmod, db = env
    f = tmp_path / "t.html"
    f.write_text(client.get("/admin/inbox/contact-submissions").text, encoding="utf-8")
    try:
        page = browser.new_page(viewport={"width": width, "height": 900})
        if hint_dismissed:
            page.add_init_script("try{localStorage.setItem('admin_scroll_hint_seen','1')}catch(e){}")
        page.goto(f.as_uri())
        page.wait_for_timeout(150)
        got = page.evaluate("""() => {
            const btn = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Delete selected');
            const fr = document.querySelector('#cmp-scroll-wrap'); const t = fr.querySelector('table');
            return {gap: fr.getBoundingClientRect().top - btn.getBoundingClientRect().bottom,
                    stripInsideFrame: parseFloat(getComputedStyle(t).marginTop)}; }""")
        assert got["gap"] >= 8, got
        assert got["stripInsideFrame"] == 0, got
    finally:
        browser.close()
        pw.stop()


# --- B2: every scroller around a table is a frame -----------------------------

def _app_source():
    import pathlib
    return pathlib.Path("webapp/app.py").read_text()


def test_every_table_scroller_is_a_table_frame():
    """A scroller div that wraps a table must carry .table-frame, otherwise
    the table's own border scrolls away on a phone (B1 found this on the
    pending submissions tables, B2 swept the rest)."""
    import re
    bare = re.compile(
        r"""<div(?![^>]*table-frame)[^>]*overflow-x:auto[^>]*>\s*(?:'|")?\s*<table""")
    hits = [m.group(0)[:90] for m in bare.finditer(_app_source())]
    assert hits == [], hits


def test_table_inside_a_frame_has_no_margin():
    """A margin on the table inside a frame shows as a white strip (668)."""
    import re
    framed = re.compile(
        r"""class="[^"]*table-frame[^"]*"[^>]*>\s*(?:'|")?\s*<table[^>]*style="([^"]*)\"""")
    bad = [m.group(1)[:80] for m in framed.finditer(_app_source())
           if re.search(r"margin(?:-top|-bottom)?\s*:\s*(?!0)", m.group(1))]
    assert bad == [], bad


def test_markdown_tables_are_framed_without_inner_margin():
    from webapp import app as appmod
    out = appmod._render_original_content_markdown("| a | b |\n|---|---|\n| 1 | 2 |\n")
    assert 'class="table-frame"' in out
    assert ".oc-body .table-frame>table{margin:0;}" in appmod._OC_ARTICLE_CSS
