"""The admin home (2027-01): what needs Brian, then every page as a plain link.

Three promises are worth protecting. The red number and the "Needs you" list
are the same things, every one named. Housekeeping never reaches the red
number. And every admin page is one link away, once."""
import inspect
import re

import pytest

from tests.test_admin_reader_box import _admin_client, env  # noqa: F401  (the same fixture the save-articles tests use)
from tests.test_task_badges import _mark_all_freshness_reviewed


@pytest.fixture
def quiet(env, monkeypatch):  # noqa: F811
    """A home with nothing due: the reminders are reviewed and no check fails."""
    import os
    from webapp import tasks
    monkeypatch.setattr(tasks, "_failing_checks_count", lambda: 0)
    _mark_all_freshness_reviewed(os.environ["LINKLIB_DB"])
    return env


def _home(appmod) -> str:
    html = _admin_client(appmod).get("/admin").text
    return html[html.index("<h1>Admin</h1>"):]


def _section(html: str, heading_id: str) -> str:
    i = html.index(f'id="{heading_id}"')
    return html[i:html.index("</section>", i)]


def _all_links(appmod):
    return ([i for _g, items in appmod._ADMIN_HOME_GROUPS for i in items]
            + appmod._ADMIN_HOME_BEHIND + appmod._ADMIN_HOME_QUEUES)


# --- Needs you ---------------------------------------------------------------

def test_every_source_of_the_red_number_has_a_sentence(env):  # noqa: F811
    """A source added to open_task_counts() without a line in _NEEDS_YOU would
    raise the number and never say why, which is what this page replaced."""
    from webapp import tasks
    src = inspect.getsource(tasks.open_task_counts)
    sources = set(re.findall(r'^\s+"(/admin/[^"]+)":', src, re.M))
    assert len(sources) > 10
    hrefs = [href for href, *_ in env._NEEDS_YOU]
    assert set(hrefs) == sources and len(hrefs) == len(set(hrefs))
    for _href, one, many, button in env._NEEDS_YOU:
        assert one and many and button
        assert "{" not in one


def test_nothing_waiting_says_so_and_shows_no_number(quiet):
    html = _admin_client(quiet).get("/admin").text
    assert "Nothing needs you right now." in html
    assert 'class="task-badge"' not in html
    assert "When you have time" not in html


def test_needs_you_names_what_is_waiting_and_matches_the_nav_number(quiet):
    lib = quiet._lib()
    try:
        lib.save_contact("Jane <b>Doe</b>", "jane@x.com", "hi")
        lib.save_contact("Sam Lee", "sam@x.com", "hi")
        tool_id = lib.add_tool("Abacum", "d", "https://a.example", [], approved=1, needs_review=0)
        lib.save_tool_lead(tool_id, "Abacum", "Pat", "pat@x.com", "Acme", "50-200")
        lib.add_tool("LiveFlow", "d", "https://l.example", [], approved=0)
    finally:
        lib.close()
    html = _admin_client(quiet).get("/admin").text
    needs = _section(html, "home-needs")
    assert "You have 2 new messages." in needs
    assert "From Sam Lee and Jane &lt;b&gt;Doe&lt;/b&gt;" in needs
    assert "1 reader asked for a vendor intro." in needs and "To Abacum" in needs
    assert "1 vendor needs a review." in needs and "LiveFlow" in needs
    for href in ("/admin/inbox/contact-submissions", "/admin/inbox/toolbox-intros", "/admin/tools/software"):
        assert f'<a href="{href}" class="btn btn-ghost">' in needs
    assert html.count('<span class="task-badge">4</span>') == 2        # the nav link and the heading, nowhere else
    assert html.count('class="task-badge"') == 2


def test_things_that_broke_come_before_reviews(quiet):
    lib = quiet._lib()
    try:
        lib.add_tool("LiveFlow", "d", "https://l.example", [], approved=0)
        lib.log_email_failure("contact", "401")
    finally:
        lib.close()
    needs = _section(_home(quiet), "home-needs")
    assert needs.index("1 email didn&rsquo;t send.") < needs.index("1 vendor needs a review.")


def test_name_list():
    import webapp.app as a
    assert a._name_list(["A"]) == "A"
    assert a._name_list(["A", "B", "A"]) == "A and B"
    assert a._name_list(["A", "B", "C"]) == "A, B, and C"
    assert a._name_list(["A", "B", "C", "D", "E", "F"]) == "A, B, C, D, and 2 more"
    assert a._name_list([]) == ""


# --- When you have time ------------------------------------------------------

def test_housekeeping_is_listed_but_never_counted(quiet):
    from linklib.db import Article
    lib = quiet._lib()
    try:
        aid = lib.upsert(Article(url="https://x.example/a", title="t", source="s"))
        lib.set_content_check_flag(aid, True, "too-thin")
        lib.set_setting("models_last_reviewed", "")
        lib.set_setting("exa_pricing_last_verified", "2024-02-03T00:00:00+00:00")
        lib.set_setting("homepage_status_revised_at", "2024-02-03T00:00:00+00:00")
    finally:
        lib.close()
    html = _admin_client(quiet).get("/admin").text
    later = _section(html, "home-time")
    assert "1 flag on saved articles" in later and 'href="/admin/reader/backfill-content"' in later
    assert "since Feb 3, 2024" in later and 'href="/admin/checks#exa-pricing-freshness"' in later
    assert "status note on Home" in later
    assert 'href="/admin/checks#new-model-awareness"' in later
    assert 'class="task-badge"' not in html
    assert "Nothing needs you right now." in html


def test_profile_text_over_its_limit_is_named(quiet):
    """A save is refused while any field is over its limit, so this says so
    before Brian meets it on the edit page."""
    from linklib.community_profile import CPE_NOTE_LIMITS
    lib = quiet._lib()
    try:
        for name in ("AFP", "FEI"):
            cid = lib.add_community(name=name, url=f"https://{name}.example", demographic="CFOs",
                                    cost_band="Free", categories=[], approved=1)
            lib.upsert_community_profile(cid, needs_review=0)
            lib.conn.execute("UPDATE community_profiles SET cpe_eligible=? WHERE community_id=?",
                             (f"Yes ({'x' * (CPE_NOTE_LIMITS[1] + 1)})", cid))
            lib.conn.commit()
            html = _home(quiet)
            later = _section(html, "home-time")
            if name == "AFP":                                      # one: straight to its edit page
                assert "1 community profile has text" in later
                assert re.search(r'href="/tools/communities/[^"]+/edit" class="btn btn-ghost">Trim it<', later)
    finally:
        lib.close()
    assert "2 community profiles have text" in later and "AFP and FEI" in later
    assert 'href="/admin/checks#profile-over-limit"' in later
    assert "task-badge" not in _section(html, "home-needs")


def test_the_reminder_links_land_on_a_real_section(quiet):
    client = _admin_client(quiet)
    checks, ai = client.get("/admin/checks").text, client.get("/admin/system/ai").text
    for frag in ("new-model-awareness", "exa-pricing-freshness", "profile-over-limit"):
        assert f'id="{frag}"' in checks, frag
    assert 'id="model-pricing"' in ai
    assert 'id="load-figures"' in client.get("/admin/fpa-buddy/figures").text


# --- the links ---------------------------------------------------------------

def test_every_page_is_linked_exactly_once(quiet):
    html = _home(quiet)
    hrefs = [href for href, _n, _w in _all_links(quiet)]
    assert len(hrefs) == len(set(hrefs))
    names = [name for _h, name, _w in _all_links(quiet)]
    assert len(names) == len(set(names))
    for href, name, _what in _all_links(quiet):
        assert re.search(rf'<a href="{re.escape(href)}" title="[^"]+">{re.escape(quiet._esc(name))}</a>', html), href


def test_every_link_and_button_opens(quiet):
    client = _admin_client(quiet)
    for href in [h for h, *_ in _all_links(quiet)] + [h for h, _n in quiet._ADMIN_HOME_QUICK]:
        path = href.split("#", 1)[0]
        if path:
            assert client.get(path).status_code == 200, href


def test_review_pages_stay_reachable_when_empty(quiet):
    needs = _section(_home(quiet), "home-needs")
    for href, _name, _what in quiet._ADMIN_HOME_QUEUES:
        assert f'href="{href}"' in needs


def test_only_two_boxes_and_both_load_closed(quiet):
    """One level deep: the link lists are open text, and the two boxes that do
    fold are never inside another."""
    html = _home(quiet)
    boxes = re.findall(r'<details class="admin-group"[^>]*>', html)
    assert len(boxes) == 2
    assert not [b for b in re.findall(r"<details[^>]*>", html) if " open" in b]
    first = html.index(boxes[0])
    assert html.index("</details>", first) < html.index(boxes[1])
    behind = html[first:html.index("</details>", first)]
    for href, _n, _w in quiet._ADMIN_HOME_BEHIND:
        assert f'href="{href}"' in behind


def test_every_button_on_the_home_is_covered_by_the_one_width_rule(quiet):
    """Brian's rule: buttons on one page share one width. A button added outside
    these two containers would miss it."""
    lib = quiet._lib()
    try:
        lib.save_contact("Jane", "jane@x.com", "hi")
        lib.set_setting("models_last_reviewed", "")
    finally:
        lib.close()
    html = _home(quiet)
    quick = html[html.index('<div class="home-quick">'):html.index("</div>", html.index('<div class="home-quick">'))]
    todos = "".join(re.findall(r'<ul class="home-todo on-light">.*?</ul>', html, re.S))
    assert html.count('class="btn') == quick.count('class="btn') + todos.count('class="btn')
    assert ".home-quick .btn,.home-todo .btn" in quiet._ADMIN_HOME_CSS


def test_home_in_chromium_at_phone_and_desktop_widths(quiet):
    """No sideways scroll, lists side by side on a desktop and stacked on a
    phone, and the Reader link opens the save-articles box."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("no playwright")
    lib = quiet._lib()
    try:
        for i in range(6):
            lib.add_tool(f"A vendor with quite a long name {i}", "d", f"https://v{i}.example", [], approved=0)
        lib.set_setting("models_last_reviewed", "")
    finally:
        lib.close()
    page_html = _admin_client(quiet).get("/admin").text
    pw = sync_playwright().start()
    try:
        browser = None
        for kw in ({}, {"executable_path": "/opt/pw-browsers/chromium"}):
            try:
                browser = pw.chromium.launch(**kw)
                break
            except Exception:
                continue
        if browser is None:
            pytest.skip("no chromium")
        tops = "[...document.querySelectorAll('.home-groups > section')].map(s => Math.round(s.getBoundingClientRect().top))"
        for width, columns in ((375, 1), (768, 2), (1280, 5)):
            pg = browser.new_page(viewport={"width": width, "height": 900})
            pg.set_content(page_html)
            assert pg.evaluate("document.documentElement.scrollWidth") <= width, width
            widths = pg.evaluate("[...document.querySelectorAll('.home-quick .btn, .home-todo .btn')]"
                                 ".map(b => [b.getBoundingClientRect().width, b.scrollWidth <= b.clientWidth])")
            assert len(widths) > 7 and {tuple(w) for w in widths} == {(160, True)}, widths     # one width, no cut label
            first_row = pg.evaluate(tops)
            assert first_row.count(first_row[0]) >= columns, (width, first_row)
            if columns == 1:
                assert len(set(first_row)) == len(first_row)
            pg.close()
        pg = browser.new_page(viewport={"width": 375, "height": 800}, has_touch=True, is_mobile=True)
        pg.set_content(page_html)
        box = "document.getElementById('save-articles').open"
        assert pg.evaluate(box) is False
        pg.evaluate("location.hash='#save-articles'")
        pg.wait_for_function(box)
        browser.close()
    finally:
        pw.stop()
