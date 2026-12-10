#!/usr/bin/env python3
"""Read-only count of articles saved more than once: same title and same host (www ignored), more than one row.

FP&A Buddy now collapses such rows to the newest before sources are numbered; this shows how many there are and which, so
Brian can decide whether to delete the older copies. Nothing is changed. The database is opened with SQLite `mode=ro` plus
`PRAGMA query_only`, the `Library` class is never constructed, and `--db` must be an absolute path.

Usage (production, over `railway ssh`):
    python -m scripts.audit_duplicate_articles --db /data/library.db
"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
from urllib.parse import urlparse


def find_duplicates(rows) -> list[tuple]:
    """[(title, host, [ids...])] for each (title, host) held by two or more rows; ids newest first."""
    groups: dict = {}
    for aid, title, url, saved in rows:
        t = re.sub(r"\s+", " ", str(title or "")).strip().lower()
        if not t:
            continue
        host = (urlparse(url or "").netloc or "").lower().split(":")[0]
        host = host[4:] if host.startswith("www.") else host
        groups.setdefault((t, host), []).append((str(saved or ""), aid))
    out = []
    for (t, host), items in groups.items():
        if len(items) > 1:
            out.append((t, host, [i for _, i in sorted(items, reverse=True)]))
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
    rows = con.execute("SELECT id, title, url, saved_at FROM articles").fetchall()
    dups = find_duplicates(rows)
    extra = sum(len(g[2]) - 1 for g in dups)
    print(f"articles: {len(rows)}; titles saved more than once on one host: {len(dups)}; extra copies: {extra}")
    for t, host, ids in dups[:50]:
        print(f"  {len(ids)}x {host}: {t[:70]} (ids newest first: {ids})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
