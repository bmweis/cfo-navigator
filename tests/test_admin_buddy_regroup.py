"""Admin Buddy regroup, PR 1 (2026-12): the benchmark routes moved from
/admin/reader/{figures,digests}* to /admin/fpa-buddy/{figures,digests}* with no redirect. Mechanical only."""
import pathlib
import re
import subprocess

import pytest

from tests.test_admin_reader_box import _admin_client, env  # noqa: F401  (the same fixture the Reader-box tests use)

ROOT = pathlib.Path(__file__).resolve().parents[1]
OLD = ("/admin/reader/figures", "/admin/reader/digests")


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


# --- the figures page ---

def _page_section_ids(html: str) -> list[str]:
    """Section ids in the order they appear in the figures page's markup: every <h2 id=...>."""
    return re.findall(r'<h2 id="([a-z-]+)"', html)


def test_the_jump_targets_used_elsewhere_exist_once(env):
    """The admin home links the page once (and "Load a report" to its load
    section); the page's own jump list covers the rest (2027-01)."""
    page = _admin_client(env).get("/admin/fpa-buddy/figures").text
    ids = _page_section_ids(page)
    assert "load-figures" in ids and len(set(ids)) == len(ids)
    for sec in ids:
        assert page.count(f'id="{sec}"') == 1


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
