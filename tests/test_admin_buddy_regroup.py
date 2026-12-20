"""Admin Buddy regroup, PR 1 (2026-12): FP&A Buddy is a top-level hub group, and the benchmark routes moved from
/admin/reader/{figures,digests}* to /admin/fpa-buddy/{figures,digests}* with no redirect. Mechanical only."""
import os
import pathlib
import re
import subprocess

import pytest

from tests.test_admin_reader_box import _admin_client, env  # noqa: F401  (the same fixture the Reader-box tests use)

ROOT = pathlib.Path(__file__).resolve().parents[1]
OLD = ("/admin/reader/figures", "/admin/reader/digests")


def _open_group(html: str, name: str) -> str:
    """The body of the <details> whose summary label is `name`, balanced on nested <details>."""
    m = re.search(r'<details class="admin-group[^"]*"[^>]*><summary(?:(?!</summary>).)*?>' + re.escape(name) + r'</span>', html, re.S)
    assert m, name
    i, depth = m.start(), 0
    for t in re.finditer(r"<details\b|</details>", html[i:]):
        depth += 1 if t.group(0) == "<details" else -1
        if depth == 0:
            return html[i:i + t.end()]
    raise AssertionError("unbalanced")


def _group_badge(group_html: str) -> int:
    """The collapsed badge of a group: the number in its own summary."""
    summary = re.search(r"<summary.*?</summary>", group_html, re.S).group(0)
    m = re.search(r'class="task-badge[^"]*"[^>]*>(\d+)<', summary)
    return int(m.group(1)) if m else 0


# --- routes ------------------------------------------------------------------------------------

def test_old_routes_are_gone_and_new_ones_exist(env):
    from fastapi.routing import APIRoute
    paths = {r.path for r in env.app.routes if isinstance(r, APIRoute)}
    assert not [p for p in paths if p.startswith(OLD)], "an old /admin/reader/figures or digests route is still registered"
    moved = [(m, r.path) for r in env.app.routes if isinstance(r, APIRoute)
             for m in sorted(r.methods - {"HEAD"}) if r.path.startswith(("/admin/fpa-buddy/figures", "/admin/fpa-buddy/digests"))]
    assert len(moved) == 37     # 34 figures route handlers + 3 digests ones, unchanged in number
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


# --- hub ---------------------------------------------------------------------------------------

def test_fpa_buddy_is_top_level_with_four_children(env):
    html = _admin_client(env).get("/admin").text
    top = _open_group(html, "FP&amp;A Buddy")
    for child in ("Answers", "Benchmark reports", "Metrics and mapping"):
        assert _open_group(top, child)
    assert 'href="/admin/system/ai#buddy-settings"' in top          # the one Settings card
    # not a child of CFO Toolbox any more
    toolbox = _open_group(html, "CFO Toolbox")
    assert 'href="/admin/fpa-buddy/report"' not in toolbox and 'href="/admin/fpa-buddy/vocabulary"' not in toolbox
    assert html.index(top) > html.index(toolbox)          # a sibling placed after it, not a child


def test_reader_no_longer_carries_the_benchmark_cards(env):
    reader = _open_group(_admin_client(env).get("/admin").text, "Reader")
    for gone in ("/admin/fpa-buddy/figures", "/admin/fpa-buddy/digests", "/admin/fpa-buddy/figures/recheck",
                 "/admin/fpa-buddy/figures/definitions"):
        assert f'href="{gone}' not in reader
    for kept in ("/admin/reader/backfill-content", "/admin/reader/dedupe", "/admin/reader/bulk-delete",
                 "/admin/reader/feeds", "/admin/reader/tag-management"):
        assert f'href="{kept}"' in reader


def test_every_listed_card_is_one_of_the_named_ones(env):
    answers = [h for h, _, _ in env._FPA_BUDDY_TOOLS]
    assert answers == ["/tools/fpa-buddy/how-it-works", "/admin/fpa-buddy/report", "/admin/fpa-buddy/feedback",
                       "/admin/fpa-buddy/vocabulary"]
    reports = [t for _, t, _ in env._FPA_BUDDY_REPORT_TOOLS]
    assert reports == ["Benchmark figures", "Report names", "Benchmark digests", "Figures to recheck"]
    metrics = [t for _, t, _ in env._FPA_BUDDY_METRIC_TOOLS]
    assert metrics == ["Metric registry", "Related measures", "Shift thresholds", "Metric definitions", "Metric name map",
                       "Slice map", "Metric folds", "Metric drivers", "Gap check", "Landing URLs"]


def test_every_anchor_card_points_at_an_id_that_exists_on_its_page(env):
    client = _admin_client(env)
    pages = {"/admin/fpa-buddy/figures": client.get("/admin/fpa-buddy/figures").text,
             "/admin/system/ai": client.get("/admin/system/ai").text}
    seen = 0
    for lst in (env._FPA_BUDDY_REPORT_TOOLS, env._FPA_BUDDY_METRIC_TOOLS, env._FPA_BUDDY_SETTINGS_TOOLS):
        for href, _t, _d in lst:
            if "#" not in href:
                continue
            path, frag = href.split("#", 1)
            seen += 1
            assert f'id="{frag}"' in pages[path], href
    assert seen == 11
    # the anchors are unique on the figures page
    for frag in re.findall(r'<h2 id="([a-z-]+)"', pages["/admin/fpa-buddy/figures"]):
        assert pages["/admin/fpa-buddy/figures"].count(f'id="{frag}"') == 1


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


def test_recheck_badge_shows_on_its_card_and_the_collapsed_groups_aggregate_it(env):
    lib = env._lib()
    try:
        _seed_recheck(lib, 2)
        lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, model, effort, created_at, conversation_id, turn_index) "
                         "VALUES (1,'q','a','m','standard','2026-12-01T00:00:00+00:00','1',0)")
        qid = lib.conn.execute("SELECT max(id) FROM ask_questions").fetchone()[0]
        lib.conn.execute("INSERT INTO ask_feedback (question_id, user_id, rating, created_at) VALUES (?,1,'helpful','2026-12-01T00:00:00+00:00')", (qid,))
        lib.conn.commit()
    finally:
        lib.close()
    html = _admin_client(env).get("/admin").text
    top = _open_group(html, "FP&amp;A Buddy")
    reports = _open_group(top, "Benchmark reports")
    answers = _open_group(top, "Answers")
    assert _group_badge(reports) == 2
    assert _group_badge(answers) == 1                                    # the unreviewed feedback row
    assert _group_badge(top) == 3                                        # the collapsed top group sums its children
    assert 'href="/admin/fpa-buddy/figures/recheck"' in reports


def test_the_cfo_toolbox_and_reader_badges_no_longer_include_buddy_counts(env):
    lib = env._lib()
    try:
        _seed_recheck(lib, 2)
    finally:
        lib.close()
    html = _admin_client(env).get("/admin").text
    assert _group_badge(_open_group(html, "Reader")) == 0
    assert _group_badge(_open_group(html, "CFO Toolbox")) == 0
