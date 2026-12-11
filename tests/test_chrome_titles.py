"""Addendum 2 (2026-12-10): Medium's page chrome was saved as the title of five different articles ("Sitemap" x3, "Sign up"
x2). The retrieval collapse merged them; the audit reported them as duplicates. Invented rows in that shape."""
import os
import subprocess
import sys

import pytest

from linklib import agent, article_dupes, chrome_titles
from linklib.db import Article, Library

MEDIUM = [  # (id, title, url, content)
    (4777, "Sitemap", "https://medium.com/mosaic/a-guide-to-saas-pricing-strategy-aa11", "A Guide to SaaS Pricing Strategy | by Mosaic | Mosaic | Medium\nPricing is..."),
    (4775, "Sitemap", "https://medium.com/mosaic/how-much-should-you-spend-on-ads-bb22", "How Much Should You Spend on Ads? | by Mosaic | Mosaic | Medium\nAds are..."),
    (4773, "Sitemap", "https://medium.com/mosaic/how-to-perform-a-cash-flow-analysis-cc33", "How to Perform a Cash Flow Analysis in Minutes | by Mosaic | Mosaic | Medium\nCash is..."),
    (4746, "Sign up", "https://medium.com/@henryward/eshares-series-a-dd44", "eShares Series A | by Henry Ward | Medium\nWe raised..."),
    (4741, "Sign up", "https://medium.com/@msuster/how-to-be-a-good-board-member-ee55", "How to Be a Good Board Member | by Mark Suster | Medium\nA board..."),
]


def _hits(rows):
    return [{"id": i, "title": t, "url": u, "content": c, "saved_at": f"2026-12-0{n}"} for n, (i, t, u, c) in enumerate(rows, start=1)]


# 1. the collapse
def test_five_different_medium_articles_under_chrome_titles_are_not_collapsed():
    assert [h["id"] for h in agent.collapse_duplicate_articles(_hits(MEDIUM))] == [4777, 4775, 4773, 4746, 4741]


def test_a_real_duplicate_with_the_same_slug_under_a_different_date_path_still_collapses():
    a = {"id": 1, "title": "Pipeline Crisis", "url": "https://kellblog.com/2026/03/10/how-to-navigate-the-pipeline-crisis/", "content": "x", "saved_at": "2026-03-01"}
    b = {"id": 2, "title": "Pipeline Crisis", "url": "https://www.kellblog.com/how-to-navigate-the-pipeline-crisis", "content": "y", "saved_at": "2026-04-01"}
    assert [h["id"] for h in agent.collapse_duplicate_articles([a, b])] == [2]


def test_the_same_first_500_characters_collapse_even_with_a_different_slug():
    body = "Same opening text. " * 40
    a = {"id": 1, "title": "T", "url": "https://x.com/p/1", "content": body + "tail one", "saved_at": "a"}
    b = {"id": 2, "title": "T", "url": "https://x.com/q/2", "content": body + "tail two", "saved_at": "b"}
    assert len(agent.collapse_duplicate_articles([a, b])) == 1


# 4. the audit
def test_the_audit_no_longer_reports_the_five_medium_rows():
    from scripts.audit_duplicate_articles import find_duplicates
    rows = [(i, t, u, f"2026-12-0{n}", c) for n, (i, t, u, c) in enumerate(MEDIUM, start=1)]
    assert find_duplicates(rows) == []
    rows.append((9, "Pipeline Crisis", "https://kellblog.com/2026/03/how-to-navigate-the-pipeline-crisis/", "2026-03-01", "x"))
    rows.append((10, "Pipeline Crisis", "https://kellblog.com/how-to-navigate-the-pipeline-crisis", "2026-04-01", "y"))
    assert [g[2] for g in find_duplicates(rows)] == [[10, 9]]


# 2. the save-time guard
@pytest.mark.parametrize("t", ["Sitemap", "Sign up", "sign in", "Get app", "Medium", "Just a moment...", "Access denied", " SITEMAP "])
def test_known_chrome_strings_are_chrome(t):
    assert chrome_titles.is_chrome_title(t)


def test_a_real_title_that_merely_contains_a_chrome_word_is_not_chrome():
    assert not chrome_titles.is_chrome_title("Sitemap Design for SEO")
    assert not chrome_titles.is_chrome_title("How to Sign Up Customers")


def test_the_title_comes_from_the_first_content_line():
    assert chrome_titles.fix_chrome_title("Sitemap", MEDIUM[0][3]) == ("A Guide to SaaS Pricing Strategy", True)
    assert chrome_titles.fix_chrome_title("Real Title", MEDIUM[0][3]) == ("Real Title", False)
    assert chrome_titles.fix_chrome_title("Sitemap", "Sign up\nmore") == ("Sitemap", False)       # the first line is chrome too: no guess
    assert chrome_titles.fix_chrome_title("Sitemap", "") == ("Sitemap", False)


def test_ingest_url_substitutes_and_records_the_substitution(tmp_path, monkeypatch):
    from linklib import extract, pipeline
    lib = Library(str(tmp_path / "t.db"))

    class P:
        title, content, raw_html, blocked, fetch_error = "Sitemap", "A Guide to SaaS Pricing Strategy | by Mosaic | Medium\n" + "word " * 200, "<html></html>", False, ""
    monkeypatch.setattr(extract, "fetch_page", lambda url, *a, **k: P)
    monkeypatch.setattr(extract, "assess_extraction_quality", lambda *a, **k: (True, ""))
    art = pipeline.ingest_url(lib, "https://medium.com/mosaic/a-guide-aa11", fetch_fulltext=True)
    aid = art["id"]
    assert art["title"] == "A Guide to SaaS Pricing Strategy"
    log = lib.conn.execute("SELECT action, detail FROM archive_audit_log WHERE item_id = ?", (aid,)).fetchall()
    assert log and "page chrome 'Sitemap'" in log[0]["detail"]
    lib.close()


# 3. the one-off script
def _db(tmp_path):
    p = str(tmp_path / "c.db")
    lib = Library(p)
    for i, t, u, c in MEDIUM:
        aid = lib.upsert(Article(url=u, title=t, content=c, tags=[], saved_at="2026-12-01T00:00:00+00:00"))
    lib.upsert(Article(url="https://x.com/real", title="A Real Title", content="body", tags=[], saved_at="2026-12-01T00:00:00+00:00"))
    lib.upsert(Article(url="https://x.com/blank", title="Sitemap", content="Sign up\nnothing", tags=[], saved_at="2026-12-01T00:00:00+00:00"))
    lib.close()
    return p


def _run(p, *args):
    env = dict(os.environ, OPENAI_API_KEY="")
    return subprocess.run([sys.executable, "-m", "scripts.fix_chrome_titles", "--db", p, *args], capture_output=True, text=True,
                          cwd=os.path.dirname(os.path.dirname(__file__)), env=env)


def test_preview_lists_every_chrome_title_and_writes_nothing(tmp_path):
    p = _db(tmp_path)
    out = _run(p)
    assert out.returncode == 0, out.stderr
    assert "articles with a page-chrome title: 6; fixable from the first content line or the URL: 5" in out.stdout
    assert "A Guide to SaaS Pricing Strategy" in out.stdout and "Preview only" in out.stdout
    lib = Library(p)
    assert lib.conn.execute("SELECT count(*) FROM articles WHERE title IN ('Sitemap', 'Sign up')").fetchone()[0] == 6
    assert lib.conn.execute("SELECT count(*) FROM archive_audit_log").fetchone()[0] == 0
    lib.close()


def test_apply_writes_only_the_title_reads_back_and_logs(tmp_path):
    p = _db(tmp_path)
    out = _run(p, "--apply")
    assert out.returncode == 0, out.stderr + out.stdout
    lib = Library(p)
    titles = sorted(r[0] for r in lib.conn.execute("SELECT title FROM articles"))
    assert "How to Be a Good Board Member" in titles and "eShares Series A" in titles and titles.count("Sitemap") == 1   # the blank one is skipped
    assert lib.conn.execute("SELECT count(*) FROM archive_audit_log WHERE action = 'edit'").fetchone()[0] == 5
    hit = lib.conn.execute("SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?", ('"eShares Series A"',)).fetchall()
    assert hit                                                                                  # the search index follows the title
    assert "search index ok" in out.stdout and "left for embed_backfill" in out.stdout
    assert lib.get_article(4741 if False else lib.conn.execute("SELECT id FROM articles WHERE title='eShares Series A'").fetchone()[0])["content"].startswith("eShares Series A |")
    lib.close()


# 4. Follow-up to #842 (2026-12-11): the preview proposed glued and teaser titles
GLUED = "MediumHow to Be a Good Board Member. Startups have exploded meaning a ton of…"
SLUG_URL = "https://medium.com/@someone/what-a-seed-investor-looks-for-8f3a1c2d9e4b"


def test_a_glued_medium_prefix_and_a_teaser_after_the_title_are_removed():
    assert chrome_titles.title_from_content(GLUED) == "How to Be a Good Board Member"
    assert chrome_titles.title_from_content("MediumA Guide to SaaS Pricing Strategy: …") == "A Guide to SaaS Pricing Strategy"
    assert chrome_titles.title_from_content("eShares Series A. I'm sorry this blog is 6 months late…") == "eShares Series A"


def test_a_real_title_is_not_touched_by_the_cleanup():
    assert chrome_titles.clean_title("Medium Rare Margins") == "Medium Rare Margins"          # a space after Medium: a real word
    assert chrome_titles.clean_title("Mediumship in SaaS") == "Mediumship in SaaS"              # lowercase after: not glued
    assert chrome_titles.clean_title("Series A. Then what?") == "Series A. Then what?"           # no ellipsis: the whole line stays


def test_no_usable_line_falls_back_to_the_url_slug():
    assert chrome_titles.title_from_url(SLUG_URL) == "What A Seed Investor Looks For"
    assert chrome_titles.fix_chrome_title("Sitemap", "Sign up\nnothing", SLUG_URL) == ("What A Seed Investor Looks For", True)
    assert chrome_titles.fix_chrome_title("Sitemap", "", "https://x.com/blank") == ("Sitemap", False)   # one word: no guess


def test_the_script_preview_and_apply_use_the_url_slug_for_a_row_with_no_usable_line(tmp_path):
    p = str(tmp_path / "s.db")
    lib = Library(p)
    lib.upsert(Article(url=SLUG_URL, title="Sitemap", content="Sign up\nnothing", tags=[], saved_at="2026-12-01T00:00:00+00:00"))
    lib.upsert(Article(url="https://medium.com/@a/b-aa11bb22cc33", title="Sign up", content=GLUED, tags=[], saved_at="2026-12-01T00:00:00+00:00"))
    lib.close()
    out = _run(p)
    assert "'What A Seed Investor Looks For'" in out.stdout and "'How to Be a Good Board Member'" in out.stdout
    assert "MediumHow" not in out.stdout.split("->", 1)[1]
    assert _run(p, "--apply").returncode == 0
    lib = Library(p)
    assert sorted(r[0] for r in lib.conn.execute("SELECT title FROM articles")) == ["How to Be a Good Board Member", "What A Seed Investor Looks For"]
    lib.close()


# 5. --titles FILE
def test_titles_file_previews_then_applies_exactly_what_it_says(tmp_path):
    p = _db(tmp_path)
    lib = Library(p)
    ids = {r["title"] + str(r["id"]): r["id"] for r in lib.conn.execute("SELECT id, title FROM articles")}
    a = lib.conn.execute("SELECT id FROM articles WHERE url LIKE '%eshares%'").fetchone()[0]
    b = lib.conn.execute("SELECT id FROM articles WHERE url = 'https://x.com/blank'").fetchone()[0]
    lib.close()
    f = tmp_path / "fixes.tsv"
    f.write_text(f"id\ttitle\n{a}\teShares Series A: What I Learned\n{b}\tBlank, Named By Hand\n99999\tNo Such Row\n", encoding="utf-8")
    pre = _run(p, "--titles", str(f))
    assert pre.returncode == 0, pre.stderr
    assert "to write: 2" in pre.stdout and "no such article" in pre.stdout and "Preview only" in pre.stdout
    lib = Library(p)
    assert lib.conn.execute("SELECT title FROM articles WHERE id = ?", (a,)).fetchone()[0] == "Sign up"      # nothing written
    lib.close()
    out = _run(p, "--titles", str(f), "--apply")
    assert out.returncode == 0, out.stderr + out.stdout
    lib = Library(p)
    assert lib.conn.execute("SELECT title FROM articles WHERE id = ?", (a,)).fetchone()[0] == "eShares Series A: What I Learned"
    assert lib.conn.execute("SELECT title FROM articles WHERE id = ?", (b,)).fetchone()[0] == "Blank, Named By Hand"   # as given, no cleaning
    assert lib.conn.execute("SELECT count(*) FROM archive_audit_log WHERE action = 'edit'").fetchone()[0] == 2
    assert lib.conn.execute("SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?", ('"Named By Hand"',)).fetchall()
    assert "search index ok" in out.stdout and "left for embed_backfill" in out.stdout
    lib.close()


def test_titles_file_with_a_bad_row_writes_nothing_and_says_which_line(tmp_path):
    p = _db(tmp_path)
    f = tmp_path / "bad.tsv"
    f.write_text("4741\tFine\nnot-a-number\tBroken\n", encoding="utf-8")
    out = _run(p, "--titles", str(f), "--apply")
    assert out.returncode == 2 and "line 2" in out.stderr
