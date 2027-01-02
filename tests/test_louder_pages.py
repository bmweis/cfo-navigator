"""The "Louder" voice pass (2027-01-01): main public pages sound like Brian,
missing pages are real pages, and FP&A Buddy's sign-in says what it is."""
import importlib
import re

import pytest
from fastapi.testclient import TestClient

BROWSER = {"accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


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


def _main(html):
    return html[html.index("<main"):html.index("</main>")]


# --- missing pages -----------------------------------------------------------

def test_a_browser_gets_a_real_page_and_still_a_404(env):
    r = _client(env).get("/no-such-page", headers=BROWSER)
    assert r.status_code == 404
    assert "text/html" in r.headers["content-type"]
    assert "That page isn&rsquo;t here." in r.text
    assert 'href="/" class="btn"' in r.text


def test_other_callers_keep_the_json_404(env):
    r = _client(env).get("/no-such-page", headers={"accept": "*/*"})
    assert r.status_code == 404
    assert r.json() == {"detail": "Not Found"}


def test_a_post_keeps_the_json_404(env):
    r = _client(env).post("/no-such-page", headers=BROWSER)
    assert r.status_code == 404
    assert r.json() == {"detail": "Not Found"}


def test_other_errors_are_untouched(env):
    """Only a 404 becomes a page: /contact with empty fields is still a 400."""
    env._CONTACT_SUBMIT_TIMES.clear()
    stamp = env._sign("contact-form:1000.000")
    r = _client(env).post("/contact", data={"name": "", "email": "", "message": "", "ts": stamp}, headers=BROWSER)
    assert r.status_code == 400 and "detail" in r.json()


def test_a_route_reason_is_shown_and_escaped(env):
    from starlette.exceptions import HTTPException

    @env.app.get("/_test-missing")
    def _missing():
        raise HTTPException(status_code=404, detail="<b>Tool</b> not found")

    r = _client(env).get("/_test-missing", headers=BROWSER)
    assert r.status_code == 404
    assert "&lt;b&gt;Tool&lt;/b&gt; not found" in r.text


def test_every_version_can_show_and_an_address_keeps_its_own(env):
    seen = {env._missing_page_art("/" + c)[0] for c in "abcd"}
    assert seen == {"Air ball.", "Caught an edge.", "Never mind.", "Things fall apart."}
    assert env._missing_page_art("/same") == env._missing_page_art("/same")


# --- FP&A Buddy's sign-in ----------------------------------------------------

def test_buddy_sign_in_says_what_it_is_and_how_to_get_in(env):
    c = _client(env)
    r = c.get("/tools/fpa-buddy")
    assert r.status_code == 200 and "/login" in str(r.url)
    body = _main(r.text)
    assert "guest list" in body and "Meet Henry, your FP&amp;A buddy" in body and "shows his sources" in body
    assert 'href="/contact?context=buddy-login"' in body
    assert 'name="next" value="/tools/fpa-buddy"' in body
    assert "Login for Henry (FP&amp;A buddy): " in c.get("/contact?context=buddy-login").text


def test_every_other_sign_in_stays_plain(env):
    c = _client(env)
    for url in ("/login", "/login?next=/admin", "/login?next=https://evil.example/tools/fpa-buddy"):
        body = _main(c.get(url).text)
        assert "Sign in with your username and password." in body, url
        assert "guest list" not in body, url


# --- voice on the main pages -------------------------------------------------

def test_about_leads_with_the_line_and_keeps_his_name(env):
    body = _main(_client(env).get("/about").text)
    assert "I build things. Finance teams," in body
    assert "Brian Weisberg &middot; CFO" in body
    assert "Off the clock" in body and "J Dilla" in body
    assert "inside Mux" not in body


@pytest.mark.parametrize("path", ["/", "/about", "/thought-leadership", "/contact", "/login?next=/tools/fpa-buddy"])
def test_one_underline_and_at_most_two_stickers(env, path):
    body = _main(_client(env).get(path).text)
    assert body.count('vector-effect="non-scaling-stroke"') == 1, path
    assert body.count("box-shadow:2px 2px 0 var(--ink-graffiti)") <= 2, path


def test_contact_asks_and_thanks_in_his_voice(env):
    c = _client(env)
    assert "what\u2019s up" in c.get("/contact").text
    assert "Nothing but net." in c.get("/contact?submitted=1").text


# --- the hand-drawn underline ------------------------------------------------

@pytest.mark.parametrize("stroke", [3.5, 4.0, 5.0])
def test_the_underline_fits_inside_its_own_box(env, stroke):
    """The wave used to run past its box, which cut its edges flat."""
    svg = env._marker_underline(stroke)
    height = float(re.search(r'viewBox="0 0 100 ([\d.]+)"', svg).group(1))
    n = [float(x) for x in re.findall(r"-?[\d.]+", re.search(r' d="([^"]+)"', svg).group(1))]
    start, control, end, rest = n[1], n[3], n[5], n[7::2]
    ys = []
    for following in [*rest, None]:
        ys += [(1 - t) ** 2 * start + 2 * t * (1 - t) * control + t * t * end
               for t in (i / 50 for i in range(51))]
        if following is not None:
            start, control, end = end, 2 * end - control, following
    assert min(ys) - stroke / 2 >= 0
    assert max(ys) + stroke / 2 <= height
