"""Silent failures made visible: Gmail error bodies are kept, a test-email
button, one warning rule shared by /admin and /admin/checks, and a backup
banner that turns amber when the last success is old."""
import importlib
from datetime import datetime, timedelta, timezone

import pytest
import requests
from fastapi.testclient import TestClient


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "l.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SAVE_TOKEN", "tok")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "test-secret")
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "s.opml"))
    for k in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "GOOGLE_OAUTH_REFRESH_TOKEN"):
        monkeypatch.setenv(k, "cfg-" + k.lower())
    import webapp.app as a
    importlib.reload(a)
    return a


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.ok = status < 400
        self.reason = "Forbidden" if status == 403 else "Bad Request"

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(f"{self.status_code} Client Error: {self.reason}", response=self)


SCOPE_403 = {"error": {"code": 403, "status": "PERMISSION_DENIED",
                       "message": "Request had insufficient authentication scopes.",
                       "errors": [{"reason": "insufficientPermissions"}]}}


def _fake_post(monkeypatch, token_resp, send_resp):
    import linklib.email_utils as eu
    monkeypatch.setattr(eu.requests, "post",
                        lambda url, **kw: token_resp if "oauth2" in url else send_resp)
    return eu


def _send_and_read_detail(a, eu):
    lib = a._lib()
    try:
        a._send_email_safely(lib, "contact", eu.send_notification_email, "x@example.com", "s", "b")
        return lib.list_email_failures()[0]["detail"]
    finally:
        lib.close()


def test_send_failure_keeps_googles_reason_and_message(env, monkeypatch):
    eu = _fake_post(monkeypatch, _Resp(200, {"access_token": "AT-secret"}), _Resp(403, SCOPE_403))
    detail = _send_and_read_detail(env, eu)
    assert "403" in detail and "insufficientPermissions" in detail
    assert "insufficient authentication scopes" in detail


def test_token_refresh_failure_keeps_reason_and_no_secrets(env, monkeypatch):
    body = {"error": "invalid_grant",
            "error_description": "Token cfg-google_oauth_refresh_token has been expired or revoked."}
    eu = _fake_post(monkeypatch, _Resp(400, body), _Resp(200, {}))
    detail = _send_and_read_detail(env, eu)
    assert "invalid_grant" in detail and "expired or revoked" in detail
    assert "cfg-google_oauth" not in detail


def test_non_json_error_body_still_reports_status(env, monkeypatch):
    eu = _fake_post(monkeypatch, _Resp(200, {"access_token": "t"}), _Resp(403, ValueError("no json")))
    assert "403" in _send_and_read_detail(env, eu)


# -- test-email button -------------------------------------------------------

def _admin(a, email="me@example.com"):
    c = TestClient(a.app)
    c.post("/login", data={"username": "admin", "password": "pw"})
    lib = a._lib()
    try:
        lib.conn.execute("UPDATE users SET email=? WHERE username='admin'", (email,))
        lib.conn.commit()
    finally:
        lib.close()
    return c


def test_button_sends_to_the_admins_own_address(env, monkeypatch):
    c = _admin(env)
    sent = []
    import linklib.email_utils as eu
    monkeypatch.setattr(eu, "send_notification_email", lambda to, *a, **k: sent.append(to) or True)
    assert 'action="/admin/inbox/email-failures/test"' in c.get("/admin/inbox/email-failures").text
    r = c.post("/admin/inbox/email-failures/test", follow_redirects=True)
    assert sent == ["me@example.com"]
    assert "Test email sent to me@example.com" in r.text


def test_button_failure_is_recorded_like_any_send(env, monkeypatch):
    c = _admin(env)
    _fake_post(monkeypatch, _Resp(200, {"access_token": "t"}), _Resp(403, SCOPE_403))
    r = c.post("/admin/inbox/email-failures/test", follow_redirects=True)
    assert "Test email failed" in r.text and "insufficientPermissions" in r.text
    lib = env._lib()
    try:
        assert lib.list_email_failures()[0]["context"] == "test_email"
    finally:
        lib.close()


def test_button_is_admin_session_only(env, monkeypatch):
    _admin(env)
    import linklib.email_utils as eu
    sent = []
    monkeypatch.setattr(eu, "send_notification_email", lambda *a, **k: sent.append(1) or True)
    r = TestClient(env.app).post("/admin/inbox/email-failures/test",
                                 headers={"X-Save-Token": "tok"}, follow_redirects=False)
    assert r.status_code in (303, 401) and not sent
    assert r.headers.get("location", "/login").startswith("/login")


# -- one warning rule ---------------------------------------------------------

def _seed_backup(a, age_hours):
    lib = a._lib()
    try:
        lib.record_backup_attempt(status="success", filename="x.db", size_bytes=1, row_count=1)
        stamp = (datetime.now(timezone.utc) - timedelta(hours=age_hours)).isoformat()
        lib.conn.execute("UPDATE backup_log SET created_at=?", (stamp,))
        lib.conn.commit()
    finally:
        lib.close()


def _seed_email_failure(a, age_days, resolved=False):
    lib = a._lib()
    try:
        fid = lib.log_email_failure("contact", "403")
        stamp = (datetime.now(timezone.utc) - timedelta(days=age_days)).isoformat()
        lib.conn.execute("UPDATE email_failures SET created_at=? WHERE id=?", (stamp, fid))
        lib.conn.commit()
        if resolved:
            lib.dismiss_email_failure(fid)
    finally:
        lib.close()


def _warning_and_rows(a, c):
    from webapp import checks
    page = c.get("/admin").text
    rows = {r["name"]: r for r in checks.run_all()
            if r["name"] in ("Backup is recent", "No recent email failures")}
    return page, rows


def test_stale_backup_warns_on_admin_and_checks(env):
    c = _admin(env)
    _seed_backup(env, 40)
    page, rows = _warning_and_rows(env, c)
    assert "been backed up in over a day" in page and "No successful backup in over 26 hours" in page
    assert rows["Backup is recent"]["ok"] is False
    assert rows["No recent email failures"]["ok"] is True


def test_recent_email_failure_warns_and_old_or_dismissed_do_not(env):
    c = _admin(env)
    _seed_backup(env, 1)
    _seed_email_failure(env, 10)
    _seed_email_failure(env, 1, resolved=True)
    page, rows = _warning_and_rows(env, c)
    assert rows["No recent email failures"]["ok"] is True
    assert "been backed up" not in page
    assert "1 email didn&rsquo;t send." in page          # undismissed, so still listed on the home, however old
    _seed_email_failure(env, 2)
    page, rows = _warning_and_rows(env, c)
    assert "2 emails didn&rsquo;t send." in page
    assert rows["No recent email failures"]["ok"] is False


def test_warnings_are_not_counted_twice(env):
    _admin(env)
    _seed_backup(env, 40)
    _seed_email_failure(env, 1)
    from webapp import tasks, checks
    failing = [r for r in checks.run_all() if r["ok"] is False]
    assert {r["name"] for r in failing} >= {"Backup is recent", "No recent email failures"}
    others = [r for r in failing if r["name"] not in ("Backup is recent", "No recent email failures")]
    assert tasks._compute_failing_checks_count() == len([r for r in others if r["where"] == "Live + CI"])


def test_both_rows_have_a_theme_on_the_checks_page(env):
    assert env._live_check_theme("Backup is recent") != "Other"
    assert env._live_check_theme("No recent email failures") != "Other"


def test_backup_banner_is_amber_when_the_last_success_is_old(env):
    old = (datetime.now(timezone.utc) - timedelta(hours=40)).isoformat()
    html = env._backup_status_banner([{"status": "success", "created_at": old, "filename": "x.db",
                                       "bytes": 1, "row_count": 1, "error": ""}])
    assert "#fef3c7" in html and "over 26 hours" in html
    fresh = datetime.now(timezone.utc).isoformat()
    html = env._backup_status_banner([{"status": "success", "created_at": fresh, "filename": "x.db",
                                       "bytes": 1, "row_count": 1, "error": ""}])
    assert "#fef3c7" not in html and "are <strong>on</strong>" in html
