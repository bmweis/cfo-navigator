#!/usr/bin/env python3
"""Read-only count of articles saved more than once: same host and title (www ignored) AND the same last URL segment or the
same first 500 characters of content, so different articles under one page-chrome title are not counted.

FP&A Buddy now collapses such rows to the newest before sources are numbered; this shows how many there are and which, so
Brian can decide whether to delete the older copies. Nothing is changed. The database is opened with SQLite `mode=ro` plus
`PRAGMA query_only`, the `Library` class is never constructed, and `--db` must be an absolute path.

Usage (production, over `railway ssh`):
    python -m scripts.audit_duplicate_articles --db /data/library.db
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def find_duplicates(rows) -> list[tuple]:
    """[(title, host, [ids...])] for each group of two or more rows that are the same article (linklib.article_dupes.same_article:
    same host and title, and the same last URL segment or the same first 500 characters of content); ids newest first. Rows are
    (id, title, url, saved_at[, content]). Different articles that share a page-chrome title ("Sitemap") are not reported."""
    from linklib.article_dupes import clusters, host_of, title_key
    rows = [r for r in rows if title_key(r[1])]
    items = [{"title": r[1], "url": r[2], "content": (r[4] if len(r) > 4 else "")} for r in rows]
    out = []
    for grp in clusters(items):
        if len(grp) > 1:
            first = rows[grp[0]]
            out.append((title_key(first[1]), host_of(first[2]), [i for _, i in sorted(((str(rows[g][3] or ""), rows[g][0]) for g in grp), reverse=True)]))
    return sorted(out, key=lambda g: (-len(g[2]), g[0]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True)
    args = ap.parse_args(argv)
    if not os.path.isabs(args.db):
        print("--db must be an absolute path (for example /data/library.db)", file=sys.stderr)
        return 2
    if not os.path.exists(args.db):
        print(f"Database file not found: {args.db}", file=sys.stderr)
        return 2
    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=ON")
    rows = con.execute("SELECT id, title, url, saved_at, substr(content, 1, 500) FROM articles").fetchall()
    dups = find_duplicates(rows)
    extra = sum(len(g[2]) - 1 for g in dups)
    print(f"articles: {len(rows)}; titles saved more than once on one host: {len(dups)}; extra copies: {extra}")
    for t, host, ids in dups[:50]:
        print(f"  {len(ids)}x {host}: {t[:70]} (ids newest first: {ids})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
