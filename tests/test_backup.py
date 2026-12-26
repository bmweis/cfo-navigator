"""Phase O — off-site Drive backup automation repair.

Covers the three things that changed: (1) linklib.backup logs every attempt
(success or failure) to the new backup_log table instead of only print()ing,
(2) /admin/backup-now returns a real non-2xx status on failure so the daily
Railway Cron Service (originally a GitHub Action, migrated 2026-08) can tell
success from failure, and (3) /admin/library-backup's
status banner correctly distinguishes "not configured", "configured but the
last attempt failed", "configured but the folder ID is missing", and "on".

Doesn't hit the real Google Drive API — requests.post and linklib.backup's
own helpers are monkeypatched, same convention as test_email_notifications.py
stubbing out linklib.email_utils's send functions.
"""
import os
import pathlib
import sqlite3
import sys
import tempfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib import backup
from linklib.db import Article, Library


@pytest.fixture
def lib():
    db = tempfile.mktemp(suffix=".db")
    library = Library(db)
    yield library
    library.close()
    if os.path.exists(db):
        os.remove(db)


@pytest.fixture
def configured_env(monkeypatch):
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_OAUTH_REFRESH_TOKEN", "rtoken")


# --- Library.record_backup_attempt / list_backup_log ------------------------

def test_record_and_list_backup_log_round_trip(lib):
    lib.record_backup_attempt(status="success", filename="library-20260810-090000.db",
                               drive_file_id="abc123", size_bytes=4096, row_count=1500)
    lib.record_backup_attempt(status="failure", error="401 Unauthorized")

    rows = lib.list_backup_log()
    assert len(rows) == 2
    # most recent first
    assert rows[0]["status"] == "failure"
    assert rows[0]["error"] == "401 Unauthorized"
    assert rows[0]["drive_file_id"] == ""
    assert rows[1]["status"] == "success"
    assert rows[1]["filename"] == "library-20260810-090000.db"
    assert rows[1]["drive_file_id"] == "abc123"
    assert rows[1]["bytes"] == 4096
    assert rows[1]["row_count"] == 1500


def test_backup_log_table_exists_on_a_fresh_db(lib):
    # Library.__init__ runs _SCHEMA — this is the "did I remember to add the
    # CREATE TABLE" smoke test.
    lib.conn.execute("SELECT COUNT(*) FROM backup_log").fetchone()


# --- linklib.backup: configuration helpers -----------------------------------

def test_is_configured_requires_all_three_oauth_vars(monkeypatch):
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_REFRESH_TOKEN", raising=False)
    assert not backup.is_configured()


def test_is_configured_true_when_all_three_set(configured_env):
    assert backup.is_configured()


def test_resolve_folder_id_env_override_wins(lib, monkeypatch, configured_env):
    monkeypatch.setenv("GOOGLE_DRIVE_FOLDER_ID", "explicit-folder")
    # Token/db_path unused on this path — env var short-circuits before any
    # Drive call or DB lookup.
    assert backup._resolve_folder_id(lib.path, "faketoken") == "explicit-folder"


def test_resolve_folder_id_creates_and_persists_when_unset(lib, monkeypatch, configured_env):
    monkeypatch.delenv("GOOGLE_DRIVE_FOLDER_ID", raising=False)
    monkeypatch.setattr(backup, "_create_backup_folder", lambda token: "created-folder-id")

    folder_id = backup._resolve_folder_id(lib.path, "faketoken")
    assert folder_id == "created-folder-id"
    assert lib.get_setting(backup._FOLDER_SETTING_KEY) == "created-folder-id"


def test_resolve_folder_id_reuses_persisted_folder(lib, monkeypatch, configured_env):
    monkeypatch.delenv("GOOGLE_DRIVE_FOLDER_ID", raising=False)
    lib.set_setting(backup._FOLDER_SETTING_KEY, "already-created")

    def _fail_if_called(token):
        raise AssertionError("should reuse the persisted folder, not create a new one")

    monkeypatch.setattr(backup, "_create_backup_folder", _fail_if_called)
    assert backup._resolve_folder_id(lib.path, "faketoken") == "already-created"


def test_known_folder_id_never_creates(lib, monkeypatch, configured_env):
    """known_folder_id is the read-only display lookup — must never call
    the Drive API, even indirectly, since it's called on every page view
    of /admin/library-backup."""
    monkeypatch.delenv("GOOGLE_DRIVE_FOLDER_ID", raising=False)
    assert backup.known_folder_id(lib.path) == ""
    lib.set_setting(backup._FOLDER_SETTING_KEY, "persisted-id")
    assert backup.known_folder_id(lib.path) == "persisted-id"


# --- linklib.backup.backup_now: logs to backup_log on both outcomes ---------

class _FakeResponse:
    def __init__(self, json_body, status=200):
        self._json = json_body
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._json


def test_backup_now_logs_success_with_drive_file_id_and_row_count(lib, monkeypatch, configured_env):
    lib.close()  # not used directly — backup_now opens its own Library(db_path)

    # Build a tiny real DB with a known article count, since backup_now's
    # row_count comes from a real SELECT COUNT(*) against the snapshot.
    db = tempfile.mktemp(suffix=".db")
    real_lib = Library(db)
    real_lib.upsert(Article(url="https://example.com/a", title="A"))
    real_lib.upsert(Article(url="https://example.com/b", title="B"))
    real_lib.close()

    monkeypatch.setattr(backup, "_access_token", lambda: "faketoken")
    monkeypatch.setattr(backup.requests, "post",
                         lambda *a, **k: _FakeResponse({"id": "drivefile123", "name": "x"}))
    # backup_now() now prunes after a successful upload (see the retention
    # tests below) — an empty file listing keeps this test focused on its
    # original purpose (logging), not pruning behavior.
    monkeypatch.setattr(backup.requests, "get", lambda *a, **k: _FakeResponse({"files": []}))

    result = backup.backup_now(db)
    assert result["drive_file_id"] == "drivefile123"
    assert result["row_count"] == 2
    assert result["bytes"] > 0

    logged = Library(db)
    try:
        rows = logged.list_backup_log()
    finally:
        logged.close()
    assert len(rows) == 1
    assert rows[0]["status"] == "success"
    assert rows[0]["drive_file_id"] == "drivefile123"
    assert rows[0]["row_count"] == 2
    os.remove(db)


def test_backup_now_logs_failure_and_reraises(monkeypatch, configured_env):
    db = tempfile.mktemp(suffix=".db")
    Library(db).close()  # create the schema

    monkeypatch.setattr(backup, "_access_token", lambda: (_ for _ in ()).throw(RuntimeError("refresh token revoked")))

    with pytest.raises(RuntimeError, match="refresh token revoked"):
        backup.backup_now(db)

    logged = Library(db)
    try:
        rows = logged.list_backup_log()
    finally:
        logged.close()
    assert len(rows) == 1
    assert rows[0]["status"] == "failure"
    assert "refresh token revoked" in rows[0]["error"]
    os.remove(db)


def test_backup_now_logs_before_raising_when_not_configured(monkeypatch):
    """Post-migration failure-logging audit (2026-08) reversed this: an
    earlier version of this test asserted the OPPOSITE ("not being
    configured isn't a real attempt — nothing should be logged"), on the
    reasoning that the admin banner already shows "Backups are off" via a
    live is_configured() check, independent of backup_log. That's still
    true for the top banner, but it left the backup_log history table
    completely silent for the entire span of any misconfiguration — if the
    daily Railway Cron Service pings a misconfigured production instance
    for days, none of those attempts show up anywhere but Railway's own run
    log. Flagged and reversed rather than left as-is: every failure path in
    backup_now(), not-configured included, now logs before raising, per its
    own docstring's contract ("Every attempt — success or failure — is
    logged to backup_log... before returning or re-raising")."""
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_REFRESH_TOKEN", raising=False)
    db = tempfile.mktemp(suffix=".db")
    Library(db).close()

    with pytest.raises(RuntimeError, match="not configured"):
        backup.backup_now(db)

    logged = Library(db)
    try:
        rows = logged.list_backup_log()
    finally:
        logged.close()
    assert len(rows) == 1
    assert rows[0]["status"] == "failure"
    assert "not configured" in rows[0]["error"].lower()
    os.remove(db)


# --- /admin/backup-now: real status codes ------------------------------------

@pytest.fixture
def admin_client(monkeypatch):
    db = tempfile.mktemp(suffix=".db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_REFRESH_TOKEN", raising=False)
    import importlib, webapp.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    client = TestClient(appmod.app, raise_server_exceptions=True)
    client.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    yield client, appmod, db
    if os.path.exists(db):
        os.remove(db)
    for sidecar in ("-wal", "-shm"):
        if os.path.exists(db + sidecar):
            os.remove(db + sidecar)


def test_backup_now_route_returns_503_when_not_configured(admin_client):
    client, appmod, db = admin_client
    r = client.post("/admin/backup-now")
    assert r.status_code == 503
    assert "not configured" in r.text.lower()


def test_backup_now_route_logs_a_failed_row_when_not_configured(admin_client):
    """Failure-logging audit (2026-08): before the fix, hitting this route
    while Drive wasn't configured returned a 503 with nothing written to
    backup_log at all — the route short-circuited before ever calling
    backup.backup_now() (the only place that used to log anything), so an
    admin scanning the history table on /admin/library-backup would see no
    trace of the attempt, even though the top banner separately showed
    "Backups are off" via its own live is_configured() check. The route now
    always calls backup.backup_now() (which logs before it raises, per its
    own docstring), so this exact failure is visible in both places."""
    client, appmod, db = admin_client
    r = client.post("/admin/backup-now")
    assert r.status_code == 503

    lib = Library(db)
    try:
        rows = lib.list_backup_log()
    finally:
        lib.close()
    assert len(rows) == 1
    assert rows[0]["status"] == "failure"
    assert "not configured" in rows[0]["error"].lower()


def test_backup_now_route_returns_502_on_failure(admin_client, monkeypatch):
    client, appmod, db = admin_client
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_OAUTH_REFRESH_TOKEN", "rtoken")
    monkeypatch.setattr(appmod.backup, "backup_now",
                         lambda db_path: (_ for _ in ()).throw(RuntimeError("upload failed")))
    r = client.post("/admin/backup-now")
    assert r.status_code == 502
    assert "backup failed" in r.text.lower()


def test_backup_now_route_returns_200_on_success(admin_client, monkeypatch):
    client, appmod, db = admin_client
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_OAUTH_REFRESH_TOKEN", "rtoken")
    monkeypatch.setattr(appmod.backup, "backup_now",
                         lambda db_path: {"name": "library-x.db", "bytes": 123, "row_count": 5,
                                           "drive_file_id": "abc"})
    r = client.post("/admin/backup-now")
    assert r.status_code == 200
    assert "uploaded" in r.text.lower()


# --- /admin/library-backup: status banner states -----------------------------

def test_admin_backup_page_shows_red_banner_when_not_configured(admin_client):
    client, appmod, db = admin_client
    r = client.get("/admin/library-backup")
    assert r.status_code == 200
    assert "backups are <strong>off</strong>" in r.text.lower()


def test_admin_backup_page_shows_amber_banner_on_last_failure(admin_client, monkeypatch):
    client, appmod, db = admin_client
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_OAUTH_REFRESH_TOKEN", "rtoken")
    monkeypatch.setenv("GOOGLE_DRIVE_FOLDER_ID", "folder123")
    lib = appmod._lib()
    lib.record_backup_attempt(status="failure", error="token expired")
    lib.close()
    r = client.get("/admin/library-backup")
    assert "failed" in r.text.lower()
    # The page shows a plain-language reading; the raw text stays in backup_log.
    assert "The backup did not finish" in r.text
    assert "token expired" not in r.text


def test_admin_backup_page_folder_line_before_any_run(admin_client, monkeypatch):
    """No folder created/known yet — shows the "created on first run"
    fallback, not a broken link, and doesn't call the Drive API to find out."""
    client, appmod, db = admin_client
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_OAUTH_REFRESH_TOKEN", "rtoken")
    monkeypatch.delenv("GOOGLE_DRIVE_FOLDER_ID", raising=False)
    r = client.get("/admin/library-backup")
    assert "created on the first successful run" in r.text.lower()
    assert "drive.google.com/drive/folders" not in r.text


def test_admin_backup_page_folder_line_shows_persisted_folder(admin_client, monkeypatch):
    client, appmod, db = admin_client
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_OAUTH_REFRESH_TOKEN", "rtoken")
    monkeypatch.delenv("GOOGLE_DRIVE_FOLDER_ID", raising=False)
    lib = appmod._lib()
    lib.set_setting(appmod.backup._FOLDER_SETTING_KEY, "created-folder-xyz")
    lib.close()
    r = client.get("/admin/library-backup")
    assert 'href="https://drive.google.com/drive/folders/created-folder-xyz"' in r.text
    assert "cfo navigator" in r.text.lower() and "library backups" in r.text.lower()


def test_admin_backup_page_shows_green_banner_when_healthy(admin_client, monkeypatch):
    client, appmod, db = admin_client
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_OAUTH_REFRESH_TOKEN", "rtoken")
    monkeypatch.setenv("GOOGLE_DRIVE_FOLDER_ID", "folder123")
    lib = appmod._lib()
    lib.record_backup_attempt(status="success", filename="library-20260810-090000.db",
                               drive_file_id="abc123", size_bytes=4096, row_count=1500)
    lib.close()
    r = client.get("/admin/library-backup")
    assert "backups are <strong>on</strong>" in r.text.lower()
    # The one table is built in the browser from the Drive list; its JSON joins the article count from backup_log.
    assert "Backups in Drive" in r.text and "Backup and restore history" not in r.text
    monkeypatch.setattr(appmod.backup, "list_for_display", lambda p, timeout=10.0: {"ok": True, "message": "", "files": [
        {"id": "abc123", "name": "library-20260810-090000.db", "size": 4096, "created": "2026-08-10T09:00:00Z"}]})
    rows = client.get("/admin/library-backup/drive-list").json()["rows"]
    assert rows[0]["name"] == "library-20260810-090000.db" and rows[0]["articles"] == 1500


def test_admin_backup_page_with_no_backups_yet_says_so_in_the_list(admin_client, monkeypatch):
    client, appmod, db = admin_client
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_OAUTH_REFRESH_TOKEN", "rtoken")
    monkeypatch.setenv("GOOGLE_DRIVE_FOLDER_ID", "folder123")
    r = client.get("/admin/library-backup")
    assert "No backups in Drive yet" in r.text


# --- prune_old_backups / _select_backups_to_delete — daily-cadence retention -

def _mk_file(idx, days_ago, base):
    from datetime import timedelta
    dt = base - timedelta(days=days_ago)
    return {"id": f"f{idx}", "name": f"library-{dt.strftime('%Y%m%d')}.db",
            "createdTime": dt.isoformat().replace("+00:00", "Z")}


def test_select_backups_to_delete_keeps_daily_window_and_weekly_tail():
    from datetime import datetime, timezone
    base = datetime(2026, 8, 18, 9, 0, tzinfo=timezone.utc)
    files = [_mk_file(i, i, base) for i in range(60)]  # newest first, i=0 is today

    to_delete = backup._select_backups_to_delete(files, keep_daily=14, keep_weekly=8)
    kept_ids = {f["id"] for f in files} - {f["id"] for f in to_delete}

    # The 14 most recent must always survive, unconditionally.
    assert all(f"f{i}" in kept_ids for i in range(14))
    # At most 14 + 8 = 22 survive total.
    assert len(kept_ids) <= 22
    assert len(to_delete) == len(files) - len(kept_ids)


def test_select_backups_to_delete_keeps_everything_under_the_daily_window():
    from datetime import datetime, timezone
    base = datetime(2026, 8, 18, 9, 0, tzinfo=timezone.utc)
    files = [_mk_file(i, i, base) for i in range(10)]
    to_delete = backup._select_backups_to_delete(files, keep_daily=14, keep_weekly=8)
    assert to_delete == []


def test_prune_old_backups_deletes_and_reports_counts(monkeypatch, configured_env):
    from datetime import datetime, timezone
    base = datetime(2026, 8, 18, 9, 0, tzinfo=timezone.utc)
    files = [_mk_file(i, i, base) for i in range(30)]

    monkeypatch.setattr(backup, "_access_token", lambda: "faketoken")
    monkeypatch.setattr(backup, "_resolve_folder_id", lambda db_path, token: "folder123")
    monkeypatch.setattr(backup.requests, "get", lambda *a, **k: _FakeResponse({"files": files}))

    deleted_ids = []

    def _fake_delete(*a, **k):
        # url is the first positional arg to requests.delete(url, ...)
        deleted_ids.append(a[0].rsplit("/", 1)[-1])
        return _FakeResponse({})

    monkeypatch.setattr(backup.requests, "delete", _fake_delete)

    result = backup.prune_old_backups("unused.db", keep_daily=14, keep_weekly=8)
    assert result["error"] == ""
    assert result["deleted"] == len(deleted_ids)
    assert result["kept"] == len(files) - result["deleted"]
    assert result["deleted"] > 0
    # Nothing from the unconditional daily window was ever sent for deletion.
    assert all(f"f{i}" not in deleted_ids for i in range(14))


def test_prune_old_backups_noop_when_not_configured(monkeypatch):
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_REFRESH_TOKEN", raising=False)
    result = backup.prune_old_backups("unused.db")
    assert result == {"deleted": 0, "kept": 0, "error": ""}


def test_prune_old_backups_never_raises_on_failure(monkeypatch, configured_env):
    monkeypatch.setattr(backup, "_access_token",
                        lambda: (_ for _ in ()).throw(RuntimeError("token refresh failed")))
    result = backup.prune_old_backups("unused.db")
    assert result["deleted"] == 0
    assert "token refresh failed" in result["error"]


# --- maybe_backup's debounce reads backup_log, not a .last_backup marker
# file (2026-09 fix — the marker went stale relative to the real daily
# trigger and read like a health signal that wasn't one). --------------------

def test_maybe_backup_writes_no_marker_file(lib, monkeypatch, configured_env):
    called = []
    monkeypatch.setattr(backup, "backup_now", lambda db_path: called.append(db_path) or
                        {"name": "x.db", "bytes": 1})
    backup.maybe_backup(lib.path)
    assert called == [lib.path]
    marker = os.path.join(os.path.dirname(os.path.abspath(lib.path)), ".last_backup")
    assert not os.path.exists(marker)


def test_maybe_backup_debounces_against_a_recent_backup_log_success(lib, monkeypatch, configured_env):
    lib.record_backup_attempt(status="success", filename="library-x.db")
    called = []
    monkeypatch.setattr(backup, "backup_now", lambda db_path: called.append(db_path))
    backup.maybe_backup(lib.path, min_interval_hours=168.0)
    assert called == []  # a just-now success is well inside the debounce window


def test_maybe_backup_ignores_failure_rows_when_debouncing(lib, monkeypatch, configured_env):
    # A failure row is the most recent thing in backup_log, but there's no
    # prior success at all — the debounce must not treat the failure as if
    # it were a satisfied backup.
    lib.record_backup_attempt(status="failure", error="401 Unauthorized")
    called = []
    monkeypatch.setattr(backup, "backup_now", lambda db_path: called.append(db_path) or
                        {"name": "x.db", "bytes": 1})
    backup.maybe_backup(lib.path, min_interval_hours=168.0)
    assert called == [lib.path]


def test_maybe_backup_fires_when_the_last_success_is_old(lib, monkeypatch, configured_env):
    import sqlite3 as _sqlite3
    lib.record_backup_attempt(status="success", filename="library-old.db")
    # Backdate the row's created_at well outside the 168h debounce window.
    old_ts = "2020-01-01T00:00:00+00:00"
    lib.conn.execute("UPDATE backup_log SET created_at=?", (old_ts,))
    lib.conn.commit()
    called = []
    monkeypatch.setattr(backup, "backup_now", lambda db_path: called.append(db_path) or
                        {"name": "x.db", "bytes": 1})
    backup.maybe_backup(lib.path, min_interval_hours=168.0)
    assert called == [lib.path]


def test_maybe_backup_noop_when_not_configured(lib, monkeypatch):
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_REFRESH_TOKEN", raising=False)
    called = []
    monkeypatch.setattr(backup, "backup_now", lambda db_path: called.append(db_path))
    backup.maybe_backup(lib.path)
    assert called == []


# --- /admin/backup-now: the token call gets plain text ------------------------

def _cron_call(client, appmod):
    """The cron's request: the save token, and no session cookie."""
    from fastapi.testclient import TestClient
    return TestClient(appmod.app).post("/admin/backup-now",
                                       headers={"X-Save-Token": "cron-tok"})


@pytest.fixture
def token_client(admin_client, monkeypatch):
    client, appmod, db = admin_client
    monkeypatch.setattr(appmod, "SAVE_TOKEN", "cron-tok")
    return client, appmod, db


def _ok_backup(db_path):
    return {"name": "library-x.db", "bytes": 1234, "row_count": 5, "drive_file_id": "abc"}


@pytest.mark.parametrize("outcome,status,words", [
    ("ok", 200, "Backup complete: library-x.db (1,234 bytes, 5 articles)"),
    ("busy", 200, "already running"),
    ("fail", 502, "Backup failed: upload <boom>"),
    ("unconfigured", 503, "Backup not configured"),
])
def test_backup_now_token_call_gets_short_plain_text(token_client, monkeypatch,
                                                     outcome, status, words):
    client, appmod, db = token_client
    if outcome != "unconfigured":
        for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"):
            monkeypatch.setenv("GOOGLE_OAUTH_" + k, "x")

    def run(db_path):
        if outcome == "ok":
            return _ok_backup(db_path)
        if outcome == "busy":
            raise appmod.backup.BackupBusy("busy")
        raise RuntimeError("upload <boom>")

    monkeypatch.setattr(appmod.backup, "backup_now", run)
    r = _cron_call(client, appmod)
    assert r.status_code == status
    assert r.headers["content-type"].startswith("text/plain")
    assert words in r.text
    assert "<style" not in r.text and "<html" not in r.text
    assert len(r.text) < 400


def test_backup_now_signed_in_admin_still_gets_the_page(token_client, monkeypatch):
    client, appmod, db = token_client
    monkeypatch.setattr(appmod.backup, "backup_now", _ok_backup)
    r = client.post("/admin/backup-now")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "<style" in r.text and "Uploaded <strong>library-x.db</strong>" in r.text
