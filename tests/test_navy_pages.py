"""Navy pages (2027-01-01): navy ground, white words, white boxes. The color
tokens are re-pointed under .on-navy and put back inside a light box."""
import importlib
import re

import pytest
from fastapi.testclient import TestClient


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


def _signed_in(a):
    client = _client(a)
    r = client.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False)
    assert r.status_code == 303 and "error" not in r.headers["location"]
    return client


def _tokens(block):
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return {k: v.strip() for k, v in re.findall(r"(--[\w-]+):([^;]+);", block)}


def _blocks(css):
    root = re.search(r":root\{(.*?)\n\}", css, re.S).group(1)
    navy = re.search(r"\n\.on-navy\{(.*?)\}", css, re.S).group(1)
    light = re.search(r"\n\.on-navy :is\(\.on-light,[^{]*select\)\{(.*?)\}", css, re.S).group(1)
    return _tokens(root), _tokens(navy), _tokens(light)


def _luminance(value):
    parts = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("path", ["/", "/about", "/thought-leadership", "/contact", "/contact?submitted=1",
                                  "/login", "/forgot-password", "/reset-password?token=nope", "/privacy",
                                  "/how-this-is-built", "/thought-leadership/growth-engine-calculator"])
def test_the_main_public_pages_are_navy(env, path):
    assert '<body class="on-navy">' in _client(env).get(path).text


@pytest.mark.parametrize("path", ["/tools/fpa-buddy", "/tools/fpa-buddy/questions", "/ask/history", "/tools/fpa-buddy/reports",
                                  "/tools/fpa-buddy/reports/compare", "/tools/fpa-buddy/how-it-works",
                                  "/current-feed", "/library/submit"])
def test_buddy_and_the_reading_list_are_navy(env, path):
    client = _signed_in(env)
    assert '<body class="on-navy">' in client.get(path).text


@pytest.mark.parametrize("path", ["/tools/fpa-buddy/questions", "/ask/history", "/tools/fpa-buddy/reports/compare",
                                  "/tools/fpa-buddy/how-it-works"])
def test_buddy_lists_and_tables_sit_in_a_cream_box(env, path):
    client = _signed_in(env)
    html = client.get(path).text
    assert html.index("<h1") < html.index('class="on-light article-sheet"')


def test_every_white_box_on_the_buddy_page_is_a_light_box(env):
    """The question card, the example, past questions and the open conversation keep their ordinary colors."""
    light = re.search(r"\n\.on-navy :is\((\.on-light,[^{]*)\)\{", env._CSS).group(1).split(",")
    client = _signed_in(env)
    html = client.get("/tools/fpa-buddy").text
    for selector, markup in ((".ask-card", 'class="ask-card"'), (".ask-example", 'class="ask-example"'),
                             (".ask-sim", 'class="ask-sim '), (".ask-pq", 'class="ask-section ask-pq"'),
                             ("[id=ask-thread]", 'id="ask-thread"')):
        assert selector in light and markup in html


def test_a_missing_page_is_navy(env):
    html = _client(env).get("/no-such-page", headers={"accept": "text/html"}).text
    assert '<body class="on-navy">' in html and 'class="missing-art"' in html


@pytest.mark.parametrize("path", ["/how-this-is-built", "/privacy"])
def test_long_reads_sit_in_a_cream_box(env, path):
    assert 'class="on-light article-sheet"' in _client(env).get(path).text


def test_an_article_is_navy_with_its_body_in_a_cream_box(env):
    body = env._original_content_article_body({"title": "T", "body_md": "Words.", "tag_label": "", "date_label": ""})
    box = body.index('class="on-light article-sheet"')
    assert body.index("<h1") < box < body.index("Words.")


@pytest.mark.parametrize("path,sets,buttons", [
    ("/about", 1, 4), ("/thought-leadership/growth-engine-calculator", 2, 4)])
def test_buttons_on_one_page_share_a_width(env, path, sets, buttons):
    """BRAND.md section 5, one button width per page: every button sits in a .btn-set and none sets its own size."""
    html = _client(env).get(path).text
    page = html[html.index("<main"):html.index("</main>")]
    groups = re.findall(r'<div class="btn-set"[^>]*>(.*?)</div>', page, re.S)
    assert len(groups) == sets
    tags = re.findall(r'<(?:a|button)\b[^>]*class="btn[ "][^>]*>', "".join(groups))
    assert len(tags) == buttons == len(re.findall(r'class="btn[ "]', page))
    assert not [t for t in tags if "style=" in t]


def test_admin_stays_light_under_a_navy_header(env):
    client = _signed_in(env)
    for path in ("/admin", "/admin/copy/homepage"):
        text = client.get(path).text
        assert '<body class="on-navy">' not in text
        assert '<header class="site-header on-navy">' in text


def test_every_admin_page_has_the_navy_header(env):
    """Walks the routes, so a new admin page that forgets active="Admin" fails here."""
    client = _signed_in(env)
    seen, missing = 0, []
    for route in env.app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/admin") or "{" in path or "GET" not in getattr(route, "methods", ()):
            continue
        r = client.get(path, follow_redirects=False)
        if r.status_code != 200 or '<header class="site-header' not in r.text:
            continue
        seen += 1
        if '<header class="site-header on-navy">' not in r.text:
            missing.append(path)
    assert seen > 30 and missing == []


def test_public_pages_leave_the_header_alone(env):
    for path in ("/", "/tools"):
        assert '<header class="site-header">' in _client(env).get(path).text


def test_the_count_in_the_menu_reads_on_navy(env):
    root, _, _ = _blocks(env._CSS)
    assert ".on-navy .site-nav .task-badge{background:#FFFFFF;color:var(--alert);}" in env._CSS
    assert _contrast(root["--alert"], "#FFFFFF") >= 4.5
    assert _contrast(root["--alert"], "#002975") < 3


def test_a_light_box_puts_back_every_color_navy_changes(env):
    root, navy, light = _blocks(env._CSS)
    assert set(light) == set(navy)
    wrong = {k: (v, root[k]) for k, v in light.items() if v.lower() != root[k].lower()}
    assert not wrong


def test_words_on_navy_are_readable(env):
    _, navy, _ = _blocks(env._CSS)
    for token in ("--ink", "--ink-soft", "--muted", "--navy", "--seafoam-deep"):
        assert _contrast(navy[token], navy["--bg"]) >= 4.5, token
    assert _contrast(navy["--on-navy"], navy["--navy"]) >= 4.5
    assert _contrast(navy["--on-navy"], navy["--navy-deep"]) >= 4.5


def test_the_question_bubble_is_gray_with_dark_words(env):
    """Navy read as a hole in the cream box, and a lighter blue as busy (Brian, 2027-01-01)."""
    root, _navy, light = _blocks(env._CSS)
    assert ".on-navy .ask-q-bubble{background:var(--line-strong);color:var(--ink);}" in env._CSS
    assert light["--line-strong"] == root["--line-strong"] and _contrast(light["--ink"], light["--line-strong"]) >= 4.5


@pytest.mark.parametrize("path", ["/tools", "/tools/software", "/tools/software/compare", "/tools/software/find", "/tools/resources",
                                  "/tools/communities", "/tools/communities/compare", "/tools/communities/find",
                                  "/tools/communities/gap", "/tools/communities/gap?submitted=1", "/play", "/play/leaderboard"])
def test_the_toolbox_pages_are_navy(env, path):
    assert '<body class="on-navy">' in _client(env).get(path).text


def test_both_light_box_lists_match(env):
    """The colors list and the chevron list name the same boxes."""
    colors = re.search(r"\n\.on-navy :is\((\.on-light,[^{]*),\[id=pw-nudge-banner\]", env._CSS).group(1)
    chevron = re.search(r"\n\.on-navy :is\((\.on-light,[^{]*)\) \.disclosure-caret\{filter:none;\}", env._CSS).group(1)
    assert colors == chevron


def test_an_inline_light_box_stays_light_after_a_script_touches_it(env):
    """A browser rewrites an inline style with spaces, and hex as rgb, once a script changes it (the Compare button did)."""
    boxes = re.search(r"\n\.on-navy :is\((\.on-light,[^{]*)\) \.disclosure-caret\{filter:none;\}", env._CSS).group(1)
    written = re.findall(r'\[style\*="background:(\S[^"]*)"\]', boxes)
    assert len(written) >= 4
    for value in written:
        rewritten = "rgb(" if value == "#" else value
        assert f'[style*="background: {rewritten}"]' in boxes, value
