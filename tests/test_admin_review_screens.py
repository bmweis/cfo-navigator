"""Feature suggestions and Wording and conflicts (2027-01): one question per
card, in words, with its answers under it. Plus the three faults fixed with
them: a suggestion that names a deleted vendor, and "Mark reviewed" leaving a
vendor's field flags on. (Your own edits winning is in
test_seed_toolbox_startup.py.)"""
import importlib
import re

import pytest
from fastapi.testclient import TestClient

from linklib.db import Library

FEATURES = "/admin/tools/software/feature-review-queue"
WORDING = "/admin/voice/review-queue"
FLAGS = ("needs_review", "description_needs_verification", "agent_taxonomy_needs_verification",
         "competitive_differentiation_needs_verification")


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "l.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "test-secret")
    import webapp.app as a
    from webapp import tasks
    importlib.reload(a)
    monkeypatch.setattr(tasks, "_failing_checks_count", lambda: 0)
    client = TestClient(a.app, base_url="https://testserver")
    client.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False)
    lib = Library(str(tmp_path / "l.db"))
    yield a, client, lib
    lib.close()


def _tool(lib, name, **kw):
    return lib.add_tool(name, "d", f"https://{name.lower().replace(' ', '')}.example", [], approved=1, **kw)


def _link(tool_id, availability="native", ai=0):
    return {"tool_id": tool_id, "availability": availability, "ai_enabled": ai, "verified_as_of": "2026-08"}


def _job_architecture(lib):
    """The suggestion Brian was stuck on: one vendor deleted, one paid, one not."""
    orgvue, teamohana, gone = _tool(lib, "Orgvue"), _tool(lib, "Teamohana"), _tool(lib, "Gone")
    cat = lib.add_tool_category("Headcount Planning")
    item = lib.add_feature_review_queue_item(
        "scan", "new_feature+2 links",
        {"category_id": cat, "feature": {"name": "Job architecture", "definition": "Job levels and pay bands."},
         "links": [_link(gone, "add_on"), _link(orgvue, "add_on", 1), _link(teamohana)]},
        category_id=cat, articulation="Teamohana has a job catalog.")
    lib.conn.execute("DELETE FROM tools WHERE id=?", (gone,))
    lib.conn.commit()
    return item, cat, orgvue, teamohana, gone


def _form(html, action):
    """The fields a browser would post from the form with this action."""
    block = re.search(r'<form[^>]*action="' + re.escape(action) + r'".*?</form>', html, re.S).group(0)
    data = {m[0]: m[1] for m in re.findall(r'<input type="(?:hidden|text)" name="([^"]+)" value="([^"]*)"', block)}
    data.update({m: "1" for m in re.findall(r'type="checkbox" name="([^"]+)" value="1" checked', block)})
    for name, body in re.findall(r'<select name="([^"]+)".*?>(.*?)</select>', block, re.S):
        data[name] = re.search(r'value="([^"]+)" selected', body).group(1)
    data.update({m[0]: m[1] for m in re.findall(r'<textarea name="([^"]+)"[^>]*>(.*?)</textarea>', block, re.S)})
    return data


def _visible(html):
    main = html[html.index("<main"):html.index("</main>")]
    main = re.sub(r"<(style|script).*?</\1>", "", main, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", main))


def test_a_suggestion_reads_as_a_question(env):
    _, client, lib = env
    _job_architecture(lib)
    html = client.get(FEATURES).text
    text = _visible(html)
    assert "Add &ldquo;Job architecture&rdquo; to Headcount Planning?" in html
    assert "An AI scan suggested this on" in text
    assert "Orgvue: paid add-on, uses AI" in text
    assert "Teamohana: included" in text
    assert "It was also meant for a vendor you&rsquo;ve since deleted, so that one is left out." in html
    assert "The notes don&rsquo;t mention Orgvue, so check it first." in html
    for code in ("tool id=", "feature id=", "new_feature", "add_on", "Articulation"):
        assert code not in text, code


def test_add_it_untouched_is_a_plain_approval_without_the_deleted_vendor(env):
    _, client, lib = env
    item, cat, orgvue, teamohana, gone = _job_architecture(lib)
    url = f"{FEATURES}/{item}/approve"
    r = client.post(url, data=_form(client.get(FEATURES).text, url), follow_redirects=False)
    assert r.headers["location"] == f"{FEATURES}?msg=Done."
    assert lib.get_feature_review_queue_item(item)["status"] == "approved"
    feature = lib.find_category_feature_by_name(cat, "Job architecture")
    assert lib.get_tool_feature_link(orgvue, feature["id"])["availability"] == "add_on"
    assert lib.get_tool_feature_link(teamohana, feature["id"])
    assert not lib.conn.execute("SELECT 1 FROM tool_feature_links WHERE tool_id=?", (gone,)).fetchone()


def test_edit_first_then_add_saves_the_edit(env):
    _, client, lib = env
    item, cat, *_ = _job_architecture(lib)
    url = f"{FEATURES}/{item}/approve"
    data = {**_form(client.get(FEATURES).text, url), "feature_name": "Job levels"}
    client.post(url, data=data, follow_redirects=False)
    assert lib.get_feature_review_queue_item(item)["status"] == "edited"
    assert lib.find_category_feature_by_name(cat, "Job levels")


def test_a_change_shows_what_the_site_says_now(env):
    _, client, lib = env
    vendor = _tool(lib, "Orgvue")
    cat = lib.add_tool_category("Headcount Planning")
    feature = lib.add_category_feature(cat, "Scenarios")
    lib.upsert_tool_feature_link(vendor, feature, "native", 0, "2026-08")
    lib.add_feature_review_queue_item("public", "designation_change",
                                      {"category_id": cat, "feature_id": feature, "links": [_link(vendor, "add_on")]},
                                      category_id=cat, tool_id=vendor, articulation="It moved tiers.")
    html = client.get(FEATURES).text
    assert "Update &ldquo;Scenarios&rdquo; for Orgvue?" in html
    assert "Orgvue: paid add-on (now: included)" in _visible(html)
    assert ">Update it</button>" in html


def test_an_update_whose_vendor_is_gone_cannot_be_applied(env):
    _, client, lib = env
    vendor = _tool(lib, "Orgvue")
    cat = lib.add_tool_category("Headcount Planning")
    feature = lib.add_category_feature(cat, "Scenarios")
    item = lib.add_feature_review_queue_item(
        "scan", "link", {"category_id": cat, "feature_id": feature, "links": [_link(vendor)]}, category_id=cat)
    lib.conn.execute("DELETE FROM tools WHERE id=?", (vendor,))
    lib.conn.commit()
    html = client.get(FEATURES).text
    assert "there is nothing to update" in html and ">Update it</button>" not in html
    with pytest.raises(ValueError, match="deleted"):
        lib.approve_feature_review_queue_item(item)
    client.post(f"{FEATURES}/{item}/deny", data={}, follow_redirects=False)
    assert "Nothing to decide right now." in client.get(FEATURES).text


def test_the_advisor_question_in_words(env):
    _, client, lib = env
    vendor = _tool(lib, "Abacum", advisor=1)
    item = lib.add_seed_disagreement_item("tools", vendor, "advisor", "True", "False")
    html = client.get(WORDING).text
    text = _visible(html)
    assert "Abacum: are you an advisor?" in html
    assert "The site says Yes . The starter list in the site&rsquo;s code says No ." in text
    assert ">Yes, keep it</button>" in html and ">No, remove it</button>" in html
    for code in ("tools.advisor", "True", "False", "startup-sync", "Seed"):
        assert code not in text, code
    client.post(f"{WORDING}/{item}/resolve", data={"action": "keep_mine"}, follow_redirects=False)
    assert lib.get_tool(vendor)["advisor"] == 1
    assert "Nothing to settle right now." in client.get(WORDING).text


def test_no_remove_it_takes_the_advisor_tag_off(env):
    _, client, lib = env
    vendor = _tool(lib, "Abacum", advisor=1)
    item = lib.add_seed_disagreement_item("tools", vendor, "advisor", "True", "False")
    client.post(f"{WORDING}/{item}/resolve", data={"action": "use_seed"}, follow_redirects=False)
    assert lib.get_tool(vendor)["advisor"] == 0


def test_a_conflict_that_settled_itself_or_lost_its_record_only_clears(env):
    _, client, lib = env
    same, gone = _tool(lib, "Same"), _tool(lib, "Gone")
    lib.add_seed_disagreement_item("tools", same, "name", "Old", "Same")
    lib.add_seed_disagreement_item("tools", gone, "name", "Gone", "Other")
    lib.conn.execute("DELETE FROM tools WHERE id=?", (gone,))
    lib.conn.commit()
    html = client.get(WORDING).text
    assert html.count(">Clear this</button>") == 2
    assert ">Use the starter list</button>" not in html


def test_keep_mine_on_all_settles_every_conflict_and_changes_nothing(env):
    _, client, lib = env
    ids = [_tool(lib, n) for n in ("One", "Two")]
    for i in ids:
        lib.add_seed_disagreement_item("tools", i, "name", "x", "Starter")
    html = client.get(WORDING).text
    assert "Keep mine on all 2</button>" in html
    items = re.findall(r'name="item_ids" value="(\d+)"', html)
    client.post(f"{WORDING}/bulk-resolve", data={"action": "keep_mine", "item_ids": items}, follow_redirects=False)
    assert [lib.get_tool(i)["name"] for i in ids] == ["One", "Two"]
    assert "Nothing to settle right now." in client.get(WORDING).text


def test_what_needs_an_answer_comes_before_fixes_already_made(env):
    _, client, lib = env
    vendor = _tool(lib, "Orgvue")
    lib.log_voice_correction("tools", vendor, "description", before="a — b", after="a—b",
                             source="admin-edit", rule="spaced-em-dash")
    lib.conn.execute("UPDATE tools SET description='It is seamless.' WHERE id=?", (vendor,))
    lib.conn.commit()
    lib.add_voice_review_item("tools", vendor, "description", "buzzword", "seamless", source="scan")
    html = client.get(WORDING).text
    assert html.index(">Needs your call</h2>") < html.index(">Banned words ") < html.index(">Fixed for you</h2>")
    assert ">Description, from the wording check</div>" in html


@pytest.mark.parametrize("path", [FEATURES, WORDING])
def test_every_answer_button_is_one_width(env, path):
    _, client, lib = env
    _job_architecture(lib)
    lib.add_seed_disagreement_item("tools", _tool(lib, "Abacum", advisor=1), "advisor", "True", "False")
    html = client.get(path).text
    acts = re.findall(r'<div class="dq-acts"[^>]*>(.*?)</div>', html, re.S)
    buttons = [b for a in acts for b in re.findall(r"<(?:button|a)[^>]*class=\"btn[^>]*>", a)]
    assert len(buttons) >= 2 and not [b for b in buttons if "style=" in b]
    assert ".dq-acts .btn{width:var(--dq-w,150px);" in html


def test_mark_reviewed_clears_every_review_mark_on_a_vendor(env):
    """It cleared one of four, so the vendor stayed in the red number."""
    _, client, lib = env
    vendor = _tool(lib, "Orgvue", needs_review=1)
    lib.conn.execute(f"UPDATE tools SET {', '.join(f + '=1' for f in FLAGS)} WHERE id=?", (vendor,))
    lib.conn.commit()
    client.post(f"/admin/tools/software/{vendor}/mark-reviewed", data={}, follow_redirects=False)
    assert [lib.get_tool(vendor)[f] for f in FLAGS] == [0, 0, 0, 0]


def test_both_screens_in_chromium_at_phone_and_desktop_widths(env):
    """No sideways scroll, no cut button label, one button width, and the
    panels open and close."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("no playwright")
    _, client, lib = env
    item, *_ = _job_architecture(lib)
    abacum = _tool(lib, "Abacum", advisor=1)
    lib.add_seed_disagreement_item("tools", abacum, "advisor", "True", "False")
    lib.add_seed_disagreement_item("tools", abacum, "name", "Abacum", "Abacum (acquired by Example)")
    pages = {FEATURES: (150, client.get(FEATURES).text), WORDING: (200, client.get(WORDING).text)}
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
        shown = "[...document.querySelectorAll('.dq-acts .btn')].filter(b => b.offsetParent)"
        for path, (button, html) in pages.items():
            for width in (375, 1280):
                pg = browser.new_page(viewport={"width": width, "height": 900})
                pg.set_content(html)
                assert pg.evaluate("document.documentElement.scrollWidth") <= width, (path, width)
                sizes = pg.evaluate(shown + ".map(b => [b.getBoundingClientRect().width, b.scrollWidth <= b.clientWidth])")
                assert len(sizes) >= 3 and len({s[0] for s in sizes}) == 1 and all(s[1] for s in sizes), (path, width, sizes)
                if width == 1280:
                    assert sizes[0][0] == button, (path, sizes)
                pg.close()
        pg = browser.new_page(viewport={"width": 1280, "height": 900})
        pg.set_content(pages[FEATURES][1])
        panel = f"document.getElementById('dq-{item}-%s').offsetParent !== null"
        assert not pg.evaluate(panel % "edit") and not pg.evaluate(panel % "no")
        pg.click("text=Edit first")
        assert pg.evaluate(panel % "edit")
        pg.click("text=Don’t add it")
        assert pg.evaluate(panel % "no")
        pg.click("text=Cancel")
        assert not pg.evaluate(panel % "no")
        browser.close()
    finally:
        pw.stop()
