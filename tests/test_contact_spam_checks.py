"""/contact spam checks: the honeypot, a SIGNED minimum-fill-time stamp, and a
count of what was dropped. A dropped submission gets the normal thank-you page,
writes no contacts row and sends no email."""
import importlib
import re
import time

import pytest
from fastapi.testclient import TestClient

THANKS = "/contact?submitted=1"


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "l.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "test-secret")
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "s.opml"))
    import webapp.app as a
    importlib.reload(a)
    sent = []
    import linklib.email_utils as eu
    monkeypatch.setattr(eu, "send_notification_email", lambda *args, **kw: sent.append("note") or True)
    monkeypatch.setattr(eu, "send_contact_confirmation_email", lambda *args, **kw: sent.append("confirm") or True)
    monkeypatch.setattr(eu, "default_notify_email", lambda: "me@example.com")
    a._CONTACT_SUBMIT_TIMES.clear()
    a.sent = sent
    return a


def _stamp(c):
    return re.search(r'name="ts" value="([^"]*)"', c.get("/contact").text).group(1)


def _post(c, **over):
    data = {"name": "Jane", "email": "jane@example.com", "message": "Hello there", "website": ""}
    data.update(over)
    return c.post("/contact", data=data, follow_redirects=False)


def _later(monkeypatch, seconds):
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + seconds)


def _contacts(a):
    lib = a._lib()
    try:
        return lib.list_contacts()
    finally:
        lib.close()


def _assert_dropped(a, r):
    assert r.status_code == 303 and r.headers["location"] == THANKS
    assert _contacts(a) == []
    assert a.sent == []


def _blocked_line(c):
    c.post("/login", data={"username": "admin", "password": "pw"})
    return c.get("/admin/inbox/contact-submissions").text


def test_human_speed_submission_saves_and_emails(env, monkeypatch):
    c = TestClient(env.app)
    stamp = _stamp(c)
    _later(monkeypatch, 10)
    r = _post(c, ts=stamp)
    assert r.headers["location"] == THANKS
    assert [x["email"] for x in _contacts(env)] == ["jane@example.com"]
    assert env.sent == ["note", "confirm"]


def test_stamp_in_the_form_is_signed(env):
    stamp = _stamp(TestClient(env.app))
    with pytest.raises(ValueError):
        float(stamp)


def test_unsigned_old_timestamp_is_dropped(env):
    """The hole: any old number used to pass the timer."""
    c = TestClient(env.app)
    _assert_dropped(env, _post(c, ts="1"))


def test_tampered_stamp_is_dropped(env, monkeypatch):
    c = TestClient(env.app)
    stamp = _stamp(c)
    _later(monkeypatch, 10)
    _assert_dropped(env, _post(c, ts=stamp[:-1] + ("0" if stamp[-1] != "0" else "1")))


def test_missing_stamp_is_dropped(env):
    _assert_dropped(env, _post(TestClient(env.app)))


def test_fast_submission_is_dropped(env):
    c = TestClient(env.app)
    _assert_dropped(env, _post(c, ts=_stamp(c)))


def test_honeypot_is_dropped(env, monkeypatch):
    c = TestClient(env.app)
    stamp = _stamp(c)
    _later(monkeypatch, 10)
    _assert_dropped(env, _post(c, ts=stamp, website="http://spam.example"))


def test_contact_stamp_is_not_a_session_cookie(env):
    stamp = _stamp(TestClient(env.app))
    assert env._session_claims(stamp) is None


def test_blocked_count_by_reason_is_shown_and_stores_no_body(env, monkeypatch):
    c = TestClient(env.app)
    stamp = _stamp(c)
    _post(c, ts=stamp, message="too fast message body")
    _later(monkeypatch, 10)
    _post(c, ts=stamp, website="x", message="honeypot message body")
    _post(c, ts="1", message="bad stamp message body")
    _post(c, ts=stamp, message="we sell backlink packages")
    page = _blocked_line(c)
    assert "4 spam submissions blocked in the last 30 days" in page
    for part in ("hidden field 1", "too fast 1", "bad timestamp 1", "spam wording 1"):
        assert part in page
    lib = env._lib()
    try:
        dump = "\n".join(lib.conn.iterdump())
    finally:
        lib.close()
    assert "message body" not in dump
    from webapp import tasks
    lib = env._lib()
    try:
        assert "/admin/inbox/contact-submissions" not in tasks.open_task_counts(lib)
    finally:
        lib.close()


def test_blocked_count_ignores_older_than_30_days(env):
    lib = env._lib()
    try:
        lib.record_spam_block("honeypot", day="2020-01-01")
        lib.record_spam_block("honeypot")
        assert lib.spam_blocks_since(30) == {"honeypot": 1}
    finally:
        lib.close()
