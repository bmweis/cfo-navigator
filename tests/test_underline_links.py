"""Links are underlined sitewide (2027-01-01, the build queue's "underline all links" item), so a link never depends on
color alone. Controls that are <a> elements (buttons, the nav, the logo, the footer, chips, cards) keep no underline."""
import importlib
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    return appmod


def _get(app, path):
    from fastapi.testclient import TestClient
    r = TestClient(app.app).get(path)
    assert r.status_code == 200
    return r.text


def test_base_css_underlines_links(app):
    html = _get(app, "/about")
    assert "a{color:var(--navy);text-decoration:underline;" in html
    assert "a{color:var(--navy);text-decoration:none;}" not in html


def test_controls_opt_out_of_the_underline(app):
    html = _get(app, "/about")
    rule = re.search(r"a\.btn,[^{]*\{text-decoration:none;\}", html)
    assert rule, "no opt-out rule for controls"
    for sel in ("a.btn", ".site-nav a", ".site-header .logo", ".site-footer a", "a.tp-chip"):
        assert sel in rule.group(0), sel


def test_homepage_text_links_are_not_forced_plain(app):
    html = _get(app, "/")
    for label in ("See the full toolbox", "See how AI powers this site"):
        i = html.find(label)
        if i < 0:
            continue
        tag = html[html.rfind("<a ", 0, i):i]
        assert "text-decoration:none" not in tag, label


_CONTROL = re.compile(r"padding|border-radius|background|display:\s*(block|flex|inline-flex|grid)|border:")


def _plain_links_forced_plain(path):
    src = path.read_text()
    found = []
    for m in re.finditer(r"<a\s[^>]{0,500}?>", src):
        tag = m.group(0)
        if re.search(r"class=\S*(btn|admin-only)", tag):
            continue
        st = re.search(r"style=\\?[\"']([^\"']*)", tag)
        if not st or "text-decoration:none" not in st.group(1).replace(" ", ""):
            continue
        if _CONTROL.search(st.group(1)):
            continue
        found.append((src.count("\n", 0, m.start()) + 1, tag[:120]))
    return found


def test_no_plain_text_link_turns_its_underline_off():
    """A link styled only as text (no padding, fill, border or block display) must not set text-decoration:none
    inline. Cards, pills and buttons are exempt by their own styling."""
    bad = []
    for f in sorted((ROOT / "webapp").glob("*.py")) + sorted((ROOT / "linklib").glob("*.py")):
        bad += [(f.name, *x) for x in _plain_links_forced_plain(f)]
    assert not bad, bad


def test_reader_back_links_and_compare_links_underline():
    src = (ROOT / "webapp" / "app.py").read_text()
    assert ".reader-bar .back{color:var(--accent);text-decoration:none;" not in src
    assert ".rr-rail-back{font-size:13px;color:var(--muted);text-decoration:none;" not in src
    assert ".cmp-full-link{{display:block;margin-top:4px;font-size:12.5px;font-weight:600;color:var(--navy);text-decoration:none;}}" not in src
