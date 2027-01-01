"""Admin Buddy regroup, PR 1 (2026-12): FP&A Buddy is a top-level hub group, and the benchmark routes moved from
/admin/reader/{figures,digests}* to /admin/fpa-buddy/{figures,digests}* with no redirect. Mechanical only."""
import os
import pathlib
import re
import subprocess

import pytest

from tests.test_admin_reader_box import _admin_client, env  # noqa: F401  (the same fixture the Reader-box tests use)

ROOT = pathlib.Path(__file__).resolve().parents[1]
OLD = ("/admin/reader/figures", "/admin/reader/digests")


def _open_group(html: str, name: str) -> str:
    """The body of the <details> whose summary label is `name`, balanced on nested <details>."""
    m = re.search(r'<details class="admin-group[^"]*"[^>]*><summary(?:(?!</summary>).)*?>' + re.escape(name) + r'</span>', html, re.S)
    assert m, name
    i, depth = m.start(), 0
    for t in re.finditer(r"<details\b|</details>", html[i:]):
        depth += 1 if t.group(0) == "<details" else -1
        if depth == 0:
            return html[i:i + t.end()]
    raise AssertionError("unbalanced")


def _group_badge(group_html: str) -> int:
    """The collapsed badge of a group: the number in its own summary."""
    summary = re.search(r"<summary.*?</summary>", group_html, re.S).group(0)
    m = re.search(r'class="task-badge[^"]*"[^>]*>(\d+)<', summary)
    return int(m.group(1)) if m else 0


# --- routes ------------------------------------------------------------------------------------

def test_old_routes_are_gone_and_new_ones_exist(env):
    from fastapi.routing import APIRoute
    paths = {r.path for r in env.app.routes if isinstance(r, APIRoute)}
    assert not [p for p in paths if p.startswith(OLD)], "an old /admin/reader/figures or digests route is still registered"
    moved = [(m, r.path) for r in env.app.routes if isinstance(r, APIRoute)
             for m in sorted(r.methods - {"HEAD"}) if r.path.startswith(("/admin/fpa-buddy/figures", "/admin/fpa-buddy/digests"))]
    assert len(moved) == 40     # 34 figures route handlers + 6 digests ones (3 load, plus list-and-delete confirm, delete and quarters file, 2027-01-01)
    client = _admin_client(env)
    for old in ("/admin/reader/figures", "/admin/reader/digests", "/admin/reader/figures/recheck", "/admin/reader/figures/definitions"):
        assert client.get(old, follow_redirects=False).status_code == 404, old     # no redirect
    for new in ("/admin/fpa-buddy/figures", "/admin/fpa-buddy/digests", "/admin/fpa-buddy/figures/recheck",
                "/admin/fpa-buddy/figures/definitions"):
        assert client.get(new).status_code == 200, new


def test_no_old_path_is_left_anywhere_in_the_repo():
    out = subprocess.run(["git", "grep", "-nE", "/admin/reader/(figures|digests)", "--", ".", ":!tests/test_admin_buddy_regroup.py"],
                         cwd=ROOT, capture_output=True, text=True)
    assert out.stdout == "", out.stdout


# --- hub ---------------------------------------------------------------------------------------

def test_fpa_buddy_is_top_level_with_four_children(env):
    html = _admin_client(env).get("/admin").text
    top = _open_group(html, "FP&amp;A Buddy")
    for child in ("Answers", "Benchmark figures", "Benchmark tools"):
        assert _open_group(top, child)
    assert 'href="/admin/system/ai#buddy-settings"' in top          # the one Settings card
    # not a child of CFO Toolbox any more
    toolbox = _open_group(html, "CFO Toolbox")
    assert 'href="/admin/fpa-buddy/report"' not in toolbox and 'href="/admin/fpa-buddy/vocabulary"' not in toolbox
    assert html.index(top) > html.index(toolbox)          # a sibling placed after it, not a child


def test_reader_no_longer_carries_the_benchmark_cards(env):
    reader = _open_group(_admin_client(env).get("/admin").text, "Reader")
    for gone in ("/admin/fpa-buddy/figures", "/admin/fpa-buddy/digests", "/admin/fpa-buddy/figures/recheck",
                 "/admin/fpa-buddy/figures/definitions"):
        assert f'href="{gone}' not in reader
    for kept in ("/admin/reader/backfill-content", "/admin/reader/dedupe", "/admin/reader/bulk-delete",
                 "/admin/reader/feeds", "/admin/reader/tag-management"):
        assert f'href="{kept}"' in reader


def test_every_listed_card_is_one_of_the_named_ones(env):
    answers = [h for h, _, _ in env._FPA_BUDDY_TOOLS]
    assert answers == ["/tools/fpa-buddy/how-it-works", "/admin/fpa-buddy/report", "/admin/fpa-buddy/feedback",
                       "/admin/fpa-buddy/vocabulary"]
    assert env._FPA_BUDDY_FIGURES_TOOLS[0][0] == "/admin/fpa-buddy/figures"       # the page itself comes first
    tools = [h for h, _, _ in env._FPA_BUDDY_TOOL_PAGES]
    assert tools == ["/admin/fpa-buddy/digests", "/admin/fpa-buddy/figures/recheck", "/admin/fpa-buddy/figures/definitions"]


def _page_section_ids(html: str) -> list[str]:
    """Section ids in the order they appear in the figures page's markup: every <h2 id=...>."""
    return re.findall(r'<h2 id="([a-z-]+)"', html)


def test_section_cards_follow_the_order_of_the_sections_on_the_page(env):
    page = _admin_client(env).get("/admin/fpa-buddy/figures").text
    on_page = _page_section_ids(page)
    cards = [h.split("#", 1)[1] for h, _t, _d in env._FPA_BUDDY_FIGURES_TOOLS if "#" in h]
    assert cards == on_page, (cards, on_page)
    assert len(set(on_page)) == len(on_page)


def test_page_has_four_collapsed_groups_in_order_and_a_jump_list(env):
    page = _admin_client(env).get("/admin/fpa-buddy/figures").text
    groups = re.findall(r'<details class="admin-group"( open)? id="(grp-[a-z]+)"', page)
    assert [g for _o, g in groups] == ["grp-reports", "grp-load", "grp-mapping", "grp-settings"]
    assert all(o == "" for o, _g in groups)                       # every group loads collapsed
    for g in ("grp-reports", "grp-load", "grp-mapping", "grp-settings"):
        assert f'href="#{g}"' in page                             # the jump list
    # each section sits inside its own group
    def group_of(sec):
        i = page.index(f'<h2 id="{sec}"')
        return re.findall(r'id="(grp-[a-z]+)"', page[:i])[-1]
    assert group_of("reports-on-file") == "grp-reports"
    for s in ("load-figures", "report-names", "landing-urls", "zip-format"):
        assert group_of(s) == "grp-load"
    for s in ("metric-registry", "name-map", "slice-map", "metric-folds", "metric-drivers"):
        assert group_of(s) == "grp-mapping"
    for s in ("shift-thresholds", "related-measures", "gap-check"):
        assert group_of(s) == "grp-settings"


def test_every_anchor_card_points_at_an_id_that_exists_on_its_page(env):
    client = _admin_client(env)
    pages = {"/admin/fpa-buddy/figures": client.get("/admin/fpa-buddy/figures").text,
             "/admin/system/ai": client.get("/admin/system/ai").text}
    seen = 0
    for lst in (env._FPA_BUDDY_FIGURES_TOOLS, env._FPA_BUDDY_TOOL_PAGES, env._FPA_BUDDY_SETTINGS_TOOLS):
        for href, _t, _d in lst:
            if "#" not in href:
                continue
            path, frag = href.split("#", 1)
            seen += 1
            assert f'id="{frag}"' in pages[path], href
    assert seen == 14
    for frag in re.findall(r'<h2 id="([a-z-]+)"', pages["/admin/fpa-buddy/figures"]):
        assert pages["/admin/fpa-buddy/figures"].count(f'id="{frag}"') == 1


# --- badges ------------------------------------------------------------------------------------

def _seed_recheck(lib, n=2):
    for i in range(n):
        lib.conn.execute("INSERT INTO benchmark_figures (report_slug,row_no,metric,value) VALUES (?,?,?,?)", (f"r{i}", i, "m", "1"))
        lib.conn.execute("INSERT INTO figure_rechecks (report_slug,row_no,value,first_seen,last_seen) VALUES (?,?,?,?,?)",
                         (f"r{i}", i, "1", "2026-12-01", "2026-12-01"))
    lib.conn.commit()


def test_recheck_badge_key_moved_and_still_counts(env):
    from webapp import tasks
    lib = env._lib()
    try:
        _seed_recheck(lib, 2)
        counts = tasks.open_task_counts(lib)
    finally:
        lib.close()
    assert counts.get("/admin/fpa-buddy/figures/recheck") == 2
    assert not [k for k in counts if k.startswith(OLD)]


def test_recheck_badge_shows_on_its_card_and_the_collapsed_groups_aggregate_it(env):
    lib = env._lib()
    try:
        _seed_recheck(lib, 2)
        lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, model, effort, created_at, conversation_id, turn_index) "
                         "VALUES (1,'q','a','m','standard','2026-12-01T00:00:00+00:00','1',0)")
        qid = lib.conn.execute("SELECT max(id) FROM ask_questions").fetchone()[0]
        lib.conn.execute("INSERT INTO ask_feedback (question_id, user_id, rating, created_at) VALUES (?,1,'helpful','2026-12-01T00:00:00+00:00')", (qid,))
        lib.conn.commit()
    finally:
        lib.close()
    html = _admin_client(env).get("/admin").text
    top = _open_group(html, "FP&amp;A Buddy")
    reports = _open_group(top, "Benchmark tools")
    answers = _open_group(top, "Answers")
    assert _group_badge(reports) == 2
    assert _group_badge(answers) == 1                                    # the unreviewed feedback row
    assert _group_badge(top) == 3                                        # the collapsed top group sums its children
    assert 'href="/admin/fpa-buddy/figures/recheck"' in reports


def test_the_cfo_toolbox_and_reader_badges_no_longer_include_buddy_counts(env):
    lib = env._lib()
    try:
        _seed_recheck(lib, 2)
    finally:
        lib.close()
    html = _admin_client(env).get("/admin").text
    assert _group_badge(_open_group(html, "Reader")) == 0
    assert _group_badge(_open_group(html, "CFO Toolbox")) == 0


def test_jump_list_and_deep_links_open_their_group_in_chromium(env):
    """The groups load collapsed, so a hub card with a #fragment (or a jump link) must open the group it points into."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("no playwright")
    page_html = _admin_client(env).get("/admin/fpa-buddy/figures").text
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
        pg = browser.new_page(viewport={"width": 1280, "height": 900})
        pg.set_content(page_html)
        assert pg.evaluate("[...document.querySelectorAll('details.admin-group')].filter(d=>d.open).length") == 0
        pg.evaluate("location.hash='#grp-mapping'")
        pg.wait_for_function("document.getElementById('grp-mapping').open")
        assert pg.evaluate("document.getElementById('grp-load').open") is False
        pg.evaluate("location.hash='#gap-check'")
        pg.wait_for_function("document.getElementById('grp-settings').open")
        pg.evaluate("location.hash='#report-names'")
        pg.wait_for_function("document.getElementById('grp-load').open")
        browser.close()
    finally:
        pw.stop()
