"""The "Save articles from any page" box on the admin home, and the fixtures
several other admin test files borrow.

The how-to (a bookmarklet and a Share Sheet shortcut, for the archive and for
Read Later) began on the standalone /admin/library page, moved into the Reader
group on /admin (PR 9, 2026-09), and sits in a closed box at the foot of the
admin home since the 2027-01 redesign, which retired the Reader group."""
import os
import pathlib
import shutil
import sys
import tempfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

REPO_OPML = str(pathlib.Path(__file__).resolve().parents[1] / "preferred_sites.opml")


@pytest.fixture
def env(monkeypatch, tmp_path):
    opml = tmp_path / "sites.opml"
    shutil.copy(REPO_OPML, opml)
    db = tempfile.mktemp(suffix=".db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(opml))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib
    import webapp.app as appmod
    importlib.reload(appmod)
    yield appmod
    if os.path.exists(db):
        os.remove(db)


def _admin_client(appmod):
    from fastapi.testclient import TestClient
    client = TestClient(appmod.app, raise_server_exceptions=True)
    client.post("/login", data={"username": "admin", "password": "adminpass"},
                follow_redirects=False)
    return client


def _admin_html(appmod):
    with _admin_client(appmod) as client:
        return client.get("/admin").text


def _disclosure_body(html, label):
    """One <details> group's rendered HTML, found by its summary label and
    sliced by balancing <details>/</details> — not by running to the next
    label, which for the last group would swallow the rest of the page."""
    start = html.rindex("<details", 0, html.index(f">{label}</span>"))
    depth, i = 0, start
    while i < len(html):
        nxt_open = html.find("<details", i + 1)
        nxt_close = html.find("</details>", i + 1)
        if nxt_close == -1:
            break
        if nxt_open != -1 and nxt_open < nxt_close:
            depth += 1
            i = nxt_open
        else:
            if depth == 0:
                return html[start:nxt_close]
            depth -= 1
            i = nxt_close
    raise AssertionError(f"unbalanced <details> around {label!r}")


BOX = "Save articles from any page"


# --- the page is gone ------------------------------------------------------

def test_admin_library_page_is_gone_for_an_admin(env):
    """No redirect either — a hard 404, same cutover convention every other
    admin route move in this sprint used."""
    with _admin_client(env) as client:
        assert client.get("/admin/library", follow_redirects=False).status_code == 404


def test_admin_library_page_is_gone_signed_out(env):
    """Signed out it 404s too, rather than bouncing to /login and back to a
    page that no longer exists."""
    from fastapi.testclient import TestClient
    anon = TestClient(env.app)
    assert anon.get("/admin/library", follow_redirects=False).status_code == 404


def test_no_admin_page_still_links_to_the_retired_page(env):
    html = _admin_html(env)
    assert 'href="/admin/library"' not in html


# --- what stayed retired ---------------------------------------------------

def test_open_reader_is_a_stock_navy_ghost_button(env):
    """BRAND.md allows exactly two button styles: navy fill and navy ghost.
    `.btn.btn-ghost` with no colour override is already navy border + navy
    text + transparent fill + navy-wash hover + 10px radius."""
    html = _admin_html(env)
    start = html.index('href="/read" class="btn btn-ghost"')
    button = html[start:html.index("</a>", start)]
    assert "seafoam" not in button
    assert "color:" not in button and "border-color:" not in button
    assert "background" not in button


def test_flow_diagram_is_still_gone(env):
    """The Historical-sweep/Archive-Queue flow diagram (_content_flow_diagram)
    was retired with the queue mechanism itself in PR 3 — there was no diagram
    left for PR 9 to shrink into the box or relocate."""
    html = _admin_html(env)
    assert "_content_flow_diagram" not in html
    assert "How new content reaches the archive" not in html
    assert "lib-top-row" not in html


def test_retired_page_layout_css_is_gone(env):
    """The two-column flex layout and its mobile reflow went with the page."""
    html = _admin_html(env)
    for rule in (".lib-cols{", ".lib-col{", ".lib-quad{", "lib-q-new", "lib-q-tags",
                 "lib-q-existing"):
        assert rule not in html


# --- what the how-to holds --------------------------------------------------

def test_box_holds_both_capture_pairs(env):
    """Both capture pairs (Archive and Read Later) live here."""
    html = _admin_html(env)
    box = _disclosure_body(html, BOX)
    assert "Saving to the archive" in box
    assert "Saving to Read Later instead" in box
    # Matched with the closing tag so the intro prose naming both capture
    # methods doesn't count as an extra accordion.
    assert box.count("the bookmarklet</summary>") == 2
    assert box.count("Share-Sheet shortcut</summary>") == 2


def test_capture_accordions_stay_expandable_and_closed(env):
    html = _admin_html(env)
    box = _disclosure_body(html, BOX)
    for label in ("Desktop&mdash;the bookmarklet",
                  "iPhone / iPad&mdash;Share-Sheet shortcut"):
        at = box.index(label)
        opening = box[box.rindex("<details", 0, at):at]
        assert " open" not in opening


def test_nested_capture_accordions_keep_the_item_level_variant(env):
    """Only the box headers use the group-level component; the nested
    toggles keep their caret-before-label box. See BRAND.md UI components."""
    html = _admin_html(env)
    box = _disclosure_body(html, BOX)
    nested = box[box.index("Desktop&mdash;the bookmarklet") - 700:]
    assert "disclosure-caret" in nested
    assert nested.index("disclosure-caret") < nested.index("Desktop&mdash;the bookmarklet")


def test_saving_articles_is_a_muted_label_not_a_competing_heading(env):
    """A small muted eyebrow rather than a bold navy h3 competing with the
    card headings above it. Checked for both capture pairs' labels."""
    html = _admin_html(env)
    box = _disclosure_body(html, BOX)
    assert "<h3" not in box
    for label_text in ("Saving to the archive", "Saving to Read Later instead"):
        label_at = box.index(label_text)
        label = box[label_at - 200:label_at]
        assert "font-size:12px" in label
        assert "color:var(--muted)" in label
        assert "var(--navy)" not in label


def test_token_warning_is_a_footnote_below_the_accordions(env):
    """Label, intro, accordions, then the warning as caption-weight text —
    below all four accordions (Archive pair + Read Later pair)."""
    html = _admin_html(env)
    box = _disclosure_body(html, BOX)
    label = box.index("Saving to the archive")
    first_accordion = box.index("<details", box.index("<details") + 1)
    warning = box.index("If you ever rotate")
    last_accordion_end = box.rindex("</details>", 0, warning)
    assert label < first_accordion < last_accordion_end < warning

    footnote = box[warning - 200:warning]
    assert "font-size:12.5px" in footnote
    assert "color:var(--muted)" in footnote
    assert "<strong>If you ever rotate" not in box
    assert "LINKLIB_SAVE_TOKEN" in box and "LINKLIB_PUBLIC_BASE" in box


def test_the_box_is_admin_only(env):
    from fastapi.testclient import TestClient
    anon = TestClient(env.app)
    resp = anon.get("/admin", follow_redirects=False)
    assert resp.status_code in (302, 303, 307)
