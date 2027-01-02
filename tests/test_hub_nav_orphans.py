"""Hub-nav orphan detector — a sibling to the page-index route-walk
(tests/test_page_index.py), catching the opposite failure: a real /admin
route with no corresponding hub-nav card anywhere on /admin, reachable only
by guessing the URL or via some other page's inline link. See
webapp/app.py's `hub_nav_orphans()`/`_hub_nav_all_hrefs()` block comment for
the full exclusion rules.

Found 2026-09: Communities' category CRUD (/admin/tools/communities/categories)
had no hub-nav card, while its Software parallel
(/admin/tools/software/categories) did. This suite proves the detector
actually catches that class of gap (not just passes trivially against
whatever the hand-maintained tuples currently say) and that it stays clean
once the gap is fixed.
"""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import webapp.app as appmod
from webapp import checks


def _without(appmod, href):
    """The home's groups with one link taken out."""
    groups = [(name, [i for i in items if i[0] != href]) for name, items in appmod._ADMIN_HOME_GROUPS]
    assert sum(len(i) for _n, i in groups) == sum(len(i) for _n, i in appmod._ADMIN_HOME_GROUPS) - 1
    return groups


def test_no_orphans_today():
    """The real, current state: every admin route has a link on the admin
    home, read from the live lists rather than a rigged fixture."""
    assert appmod.hub_nav_orphans() == []


def test_detector_actually_catches_a_real_gap(monkeypatch):
    """Proves the detector isn't trivially passing: reproduce the 2026-09
    incident by taking Community categories off the home and confirming its
    route is flagged."""
    href = "/admin/tools/communities/categories"
    monkeypatch.setattr(appmod, "_ADMIN_HOME_GROUPS", _without(appmod, href))
    assert appmod.hub_nav_orphans() == [href]


def test_checks_run_all_reports_hub_nav_orphans_pass():
    results = checks.run_all()
    row = next(r for r in results if r["name"] == "Hub-nav orphans")
    assert row["ok"] is True
    assert row["where"] == "Live + CI"
    assert "linked from the admin home" in row["detail"]


def test_checks_run_all_reports_hub_nav_orphans_fail_when_gap_reintroduced(monkeypatch):
    monkeypatch.setattr(appmod, "_ADMIN_HOME_GROUPS", _without(appmod, "/admin/tools/communities/categories"))

    results = checks.run_all()
    row = next(r for r in results if r["name"] == "Hub-nav orphans")
    assert row["ok"] is False
    assert "/admin/tools/communities/categories" in row["detail"]


@pytest.mark.parametrize("excluded_path", [
    "/admin",                                        # the hub page itself
    "/admin/tools/software/new",                      # .../new under an already-carded parent
    "/admin/tools/communities/new",                    # same
    "/admin/reader/feeds/new",                        # same
    "/admin/thought-leadership/original/new",                     # same
    "/admin/thought-leadership/third-party/new",                   # same
    "/admin/tools/resources/new",                      # same
    "/admin/overhead-spend/details",                   # named, documented exception
])
def test_known_non_carded_routes_are_never_flagged(excluded_path):
    """These are real routes with no hub-nav card, on purpose — the detector
    must not flag any of them, or it would be permanently red for reasons
    that aren't real gaps."""
    orphans = appmod.hub_nav_orphans()
    assert excluded_path not in orphans


def test_path_param_routes_are_never_flagged():
    """A per-record detail/edit page (reached from its own list page's rows)
    is never expected to carry its own static hub-nav card."""
    orphans = appmod.hub_nav_orphans()
    assert not any("{" in p for p in orphans)
    # sanity: these routes really do exist and really do have no card, so
    # the exclusion is doing real work, not vacuously true
    real_detail_routes = {
        "/admin/reader/feeds/{feed_id}/edit",
        "/admin/thought-leadership/original/{item_id}/edit",
        "/admin/thought-leadership/third-party/{item_id}/edit",
        "/admin/tools/resources/{benchmark_id}/edit",
    }
    from fastapi.routing import APIRoute
    live_paths = {r.path for r in appmod.app.routes if isinstance(r, APIRoute)}
    assert real_detail_routes <= live_paths


def test_hub_nav_all_hrefs_includes_the_new_communities_categories_card():
    assert "/admin/tools/communities/categories" in appmod._hub_nav_all_hrefs()


def test_admin_page_renders_the_new_card(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib
    importlib.reload(appmod)
    try:
        from fastapi.testclient import TestClient
        c = TestClient(appmod.app, raise_server_exceptions=True)
        c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
        r = c.get("/admin")
        assert r.status_code == 200
        assert "/admin/tools/communities/categories" in r.text
        assert "Community categories" in r.text
    finally:
        importlib.reload(appmod)  # restore module state for later tests in the same run
