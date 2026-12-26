"""PR 4 (2026-12): #854 equal Approve/Reject widths, full-width admin intro text, and one button class for the
Download and Back up buttons on /admin/library-backup."""
import re

import pytest

from tests.test_admin_reader_box import _admin_client, env  # noqa: F401

SKIP = ("download", "backup-now", "export", "template", ".csv", "/status", "drive-list", "restore-status")


def _static_admin_paths(env):
    from fastapi.routing import APIRoute
    out = []
    for r in env.app.routes:
        if isinstance(r, APIRoute) and r.path.startswith("/admin") and "GET" in r.methods and "{" not in r.path \
                and not any(s in r.path for s in SKIP):
            out.append(r.path)
    return sorted(set(out))


def _intro_window(html: str) -> str:
    """What sits between the page's <h1> and its first table, form, section heading or disclosure."""
    m = re.search(r"</h1>", html)
    if not m:
        return ""
    rest = html[m.end():]
    n = re.search(r"<table|<form|<h2|<details|<pre", rest)
    return rest[:n.start()] if n else rest[:3000]


def test_no_admin_intro_carries_a_max_width(env):
    """An intro line runs the page's full width, same as the tables below it. A banner box (it has a background) and a
    centered edit-form wrapper (margin:0 auto) are not intro text and are left alone."""
    client = _admin_client(env)
    bad = []
    for path in _static_admin_paths(env):
        r = client.get(path)
        if r.status_code != 200:
            continue
        for tag in re.findall(r"<(?:p|div)\b[^>]*style=\"[^\"]*max-width:[^\"]*\"[^>]*>", _intro_window(r.text)):
            if "background" in tag or "margin:0auto" in tag.replace(" ", ""):
                continue
            bad.append((path, tag[:110]))
    assert not bad, bad


def test_figures_page_section_help_has_no_max_width(env):
    html = _admin_client(env).get("/admin/fpa-buddy/figures").text
    paras = re.findall(r"<p style=\"[^\"]*max-width:[^\"]*\"[^>]*>", html)
    assert not [p for p in paras if "background" not in p], paras


def test_pending_approve_and_reject_share_one_width_class(env):
    client = _admin_client(env)
    from webapp import app as A
    db = A.Library(__import__("os").environ["LINKLIB_DB"])
    cats = db.list_tool_categories()
    db.add_tool("Pending Tool", "d", "https://pending.example.test", [cats[0]["name"]] if cats else [], approved=0)
    db.add_community("Pending Comm", "https://pc.example.test", "Finance", "Free", [], approved=0)
    db.add_feature_review_queue_item("public", "new_feature", {"category_id": None, "feature": {"name": "Flux", "definition": "d", "pointer_note": ""}, "links": []}, articulation="x")
    db.close()
    for path, pair in (("/admin/tools/software", ("Approve", "Reject")), ("/admin/tools/communities", ("Approve", "Reject")),
                       ("/admin/tools/software/feature-review-queue", ("Approve", "Deny"))):
        html = client.get(path).text
        for label in pair:
            tags = re.findall(r"<button[^>]*>" + label + "</button>", html)
            assert tags, (path, label)
            assert all("btn-pair" in t for t in tags), (path, label, tags)


def test_backup_download_and_run_buttons_use_one_class(env):
    html = _admin_client(env).get("/admin/library-backup").text
    dl = re.search(r'<a href="/admin/library-backup/download-db"[^>]*>', html).group(0)
    run = re.search(r'<button type="submit" class="btn bk-act"', html)
    assert "bk-act" in dl and run
    assert "style=" not in dl                      # no per-element size: the class carries it
    css = re.search(r"\.bk-act\{[^}]*\}", html).group(0)
    assert "display:inline-flex" in css and "align-items:center" in css and "width:202px" in css
