"""scripts/check_google_oauth.py: read-only, never prints a token or secret."""
import importlib

import pytest

ENV = {"GOOGLE_OAUTH_CLIENT_ID": "CID-secret", "GOOGLE_OAUTH_CLIENT_SECRET": "CS-secret",
       "GOOGLE_OAUTH_REFRESH_TOKEN": "RT-secret", "LINKLIB_FROM_EMAIL": "hello@example.com"}


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.ok, self.reason = status, body, status < 400, "x"

    def json(self):
        return self._body


def _run(monkeypatch, capsys, scope, token_status=200):
    mod = importlib.import_module("scripts.check_google_oauth")
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    calls = []

    def post(url, **kw):
        calls.append((url, kw))
        if url.endswith("/token"):
            return _Resp(token_status, {"access_token": "AT-secret"} if token_status == 200
                         else {"error": "invalid_grant", "error_description": "revoked"})
        return _Resp(200, {"scope": scope})

    monkeypatch.setattr(mod.requests, "post", post)
    code = mod.main([])
    out = capsys.readouterr()
    text = out.out + out.err
    assert not any(s in text for s in ("AT-secret", "RT-secret", "CS-secret", "CID-secret"))
    assert all("AT-secret" not in url for url, _ in calls)
    return code, text


def test_reports_missing_gmail_send(monkeypatch, capsys):
    code, out = _run(monkeypatch, capsys, "https://www.googleapis.com/auth/drive.file")
    assert code == 1 and "drive.file" in out
    assert "gmail.send granted: NO" in out and "hello@example.com" in out


def test_reports_granted_gmail_send(monkeypatch, capsys):
    code, out = _run(monkeypatch, capsys,
                     "https://www.googleapis.com/auth/drive.file https://www.googleapis.com/auth/gmail.send")
    assert code == 0 and "gmail.send granted: yes" in out


def test_refresh_failure_is_reported(monkeypatch, capsys):
    code, out = _run(monkeypatch, capsys, "", token_status=400)
    assert code == 2 and "invalid_grant" in out


def test_registered_on_the_scripts_page():
    import webapp.app as a
    assert any(e[0] == "check_google_oauth.py" for e in a._SCRIPT_REGISTRY)
