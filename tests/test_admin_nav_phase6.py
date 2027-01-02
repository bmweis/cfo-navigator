"""The four pages Phase 6 of the Exa integration regrouped on the admin hub still
answer at their own URLs. The groups it arranged are gone: the 2027-01 admin
home replaced them (tests/test_admin_home.py)."""
import pathlib
import sys
import tempfile
import os

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


@pytest.fixture
def env(monkeypatch):
    db = tempfile.mktemp(suffix=".db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib, webapp.app as appmod
    importlib.reload(appmod)
    yield appmod
    if os.path.exists(db):
        os.remove(db)


def _admin_client(appmod):
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app, raise_server_exceptions=True)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    return c


def test_admin_hub_renders_new_section_and_drops_features(env):
    c = _admin_client(env)
    resp = c.get("/admin")
    assert resp.status_code == 200
    body = resp.text
    assert "FP&amp;A Buddy" in body
    assert ">Features<" not in body


def test_all_four_moved_routes_still_resolve_at_the_same_urls(env):
    """The reorg only changes section placement — none of the four pages'
    own routes or content should have moved."""
    c = _admin_client(env)
    for path in ("/tools/fpa-buddy/how-it-works", "/admin/fpa-buddy/report",
                 "/admin/fpa-buddy/feedback", "/admin/thought-leadership/game-settings"):
        resp = c.get(path)
        assert resp.status_code == 200, path
