"""FP&A Buddy is Henry (Brian, 2027-01-01): Henry is his name, FP&A buddy is his job, and there is no picture of him.
Addresses, the connector's tool name and the setting keys keep their old names."""
import html
import importlib
import re

import pytest
from fastapi.testclient import TestClient

PUBLIC = ["/", "/tools", "/login?next=%2Ftools%2Ffpa-buddy", "/current-feed", "/privacy", "/tools/fpa-buddy/how-it-works"]
MEMBER = ["/tools/fpa-buddy", "/tools/fpa-buddy/questions", "/ask/history", "/tools/fpa-buddy/reports"]


@pytest.fixture
def clients(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "l.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "test-secret")
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "s.opml"))
    import webapp.app as a
    importlib.reload(a)
    visitor, member = (TestClient(a.app, base_url="https://testserver") for _ in range(2))
    assert member.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False).status_code == 303
    return visitor, member


def _words(page):
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page[page.index("<title>"):], flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


@pytest.mark.parametrize("path", PUBLIC + MEMBER)
def test_every_page_calls_him_henry(clients, path):
    words = _words(clients[path in MEMBER].get(path).text)
    assert "Henry" in words
    assert "Buddy" not in words


def test_his_page_introduces_him_in_brians_words(clients):
    words = _words(clients[1].get("/tools/fpa-buddy").text)
    assert ("Meet Henry, your FP&A buddy He's here to answer the burning questions you have as a finance leader, whether "
            "that's benchmarks, frameworks or the tough calls in between.") in words
    assert ("Henry has read everything in Brian's digital archive and every benchmarking study he can get his hands on, and "
            "he does his best to keep an eye on Brian's content feed.") in words
