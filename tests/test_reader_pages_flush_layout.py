"""Benchmark digests and Benchmark figures sit flush left on .page-standard,
like /admin/library-backup and /admin/reader/backfill-content, and the hub
puts both loaders under FP&A Buddy > Benchmark figures and Benchmark tools (they were under Reader > Manage archive until the Admin Buddy regroup, PR 1).

The two pages used to wrap everything under the h1 in
`max-width:900px;margin:0 auto`, so the intro, forms and tables were centered
(about 166px in at 1280px) while the back link and h1 stayed at the left edge.
"""
import importlib
import os
import pathlib
import re
import shutil
import sys
import tempfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
REPO_OPML = str(pathlib.Path(__file__).resolve().parents[1] / "preferred_sites.opml")
PAGES = ["/admin/fpa-buddy/figures", "/admin/fpa-buddy/digests", "/admin/reader/bulk-delete"]
CENTERED = re.compile(r"max-width:\s*\d+px;\s*margin:\s*0 auto")


@pytest.fixture
def env(monkeypatch, tmp_path):
    opml = tmp_path / "sites.opml"
    shutil.copy(REPO_OPML, opml)
    db = tempfile.mktemp(suffix=".db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(opml))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    yield appmod
    if os.path.exists(db):
        os.remove(db)


def _client(appmod):
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    return c


@pytest.mark.parametrize("path", PAGES)
def test_page_has_no_centering_wrapper(env, path):
    with _client(env) as c:
        html = c.get(path).text
    page = html[html.index('class="page page-standard"'):]
    assert not CENTERED.search(page), f"{path} still centers its content"


def test_hub_nav_orphans_stay_clean(env):
    assert env.hub_nav_orphans() == []
