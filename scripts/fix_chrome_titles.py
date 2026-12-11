#!/usr/bin/env python3
"""One-off fix for articles saved under a page-chrome title ("Sitemap", "Sign up", "Just a moment...").

Medium's page chrome was saved as the title of different articles (ids 4777, 4775, 4773, 4746, 4741 on 2026-12-10). The
save path now fixes new saves (`linklib.chrome_titles`, called from `pipeline.ingest_url`); this fixes the rows already stored.

Preview by default: lists every article whose title is a known chrome string, with the title it would set from the first
line of its content ("Title | by Author | Publication | Medium" gives "Title"), and writes NOTHING. `--apply` writes.

The only column written is `articles.title`. The side effects of changing a title, and what this script does about each:
  1. Full-text search (articles_fts): the `articles_au` trigger reindexes the row on UPDATE, so nothing to replicate; the script
     reads the index back and checks the row is found under the new title.
  2. Embeddings: the embedded text starts with the title, so the vector is stale. The script calls
     `pipeline.embed_article` (the same call a save makes; it re-embeds only when the content hash changed). That needs
     OPENAI_API_KEY; without it, or with --no-embed, the article is left for `scripts/embed_backfill.py` and the script says so.
  3. Audit trail: one `archive_audit_log` row (action 'edit', no admin id) naming the old and new title.
Tags, summary, content, URL and saved date are never touched; a row whose first line names no usable title is listed and skipped.

Each `--apply` write is read back (SELECT the row, assert the title changed) before the next one.

Usage (production, over `railway ssh`):
    python -m scripts.fix_chrome_titles --db /data/library.db            # preview
    python -m scripts.fix_chrome_titles --db /data/library.db --apply    # write
    python -m scripts.fix_chrome_titles --db /data/library.db --titles /data/chrome-title-fixes-v1.tsv          # preview a hand-made list
    python -m scripts.fix_chrome_titles --db /data/library.db --titles /data/chrome-title-fixes-v1.tsv --apply  # write it

`--titles FILE` is a TSV of `id<TAB>title`: each title is applied as given (nothing is cleaned or guessed), with the same
read-back, search-index check, re-embedding and audit row. It writes only with --apply. A missing id or a title already in
place is listed and skipped. The default mode derives the title: the content's first line (a leading "Medium" glued to the
title is removed; a line ending in an ellipsis keeps the part before its first ". "), else the URL slug (Medium's trailing hex
id removed, title-cased).
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from linklib.chrome_titles import is_chrome_title, title_from_content, title_from_url  # noqa: E402
from linklib.db import Library, resolve_db_path  # noqa: E402


def plan(lib: Library) -> list[dict]:
    """[{id, url, old, new}] for every article whose title is a chrome string; `new` is "" when the content names none."""
    out = []
    for r in lib.conn.execute("SELECT id, title, url, content FROM articles ORDER BY id"):
        if is_chrome_title(r["title"]):
            out.append({"id": r["id"], "url": r["url"], "old": r["title"], "new": title_from_content(r["content"]) or title_from_url(r["url"])})
    return out


def read_titles_file(path: str) -> list[tuple[int, str]]:
    """[(id, title)] from a TSV of `id<TAB>title`. Blank lines, a header row (first cell not a number) and lines starting
    with # are skipped; a row with a non-numeric id or an empty title is an error (ValueError naming the line)."""
    out = []
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.rstrip("\r\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            cells = line.split("\t")
            if n == 1 and not cells[0].strip().isdigit():
                continue
            if len(cells) < 2 or not cells[0].strip().isdigit() or not cells[1].strip():
                raise ValueError(f"{path} line {n}: expected id<TAB>title, got {line!r}")
            out.append((int(cells[0]), cells[1].strip()))
    return out


def plan_titles(lib: Library, pairs: list[tuple[int, str]]) -> list[dict]:
    """The same row shape as `plan`, for titles given by hand. A missing article, or one already holding the title, has
    `new` empty and a `skip` reason; the title is applied as given (no cleaning)."""
    out = []
    for aid, title in pairs:
        r = lib.conn.execute("SELECT id, title, url FROM articles WHERE id = ?", (aid,)).fetchone()
        if not r:
            out.append({"id": aid, "url": "", "old": "", "new": "", "skip": "no such article"})
        elif r["title"] == title:
            out.append({"id": aid, "url": r["url"], "old": r["title"], "new": "", "skip": "already has this title"})
        else:
            out.append({"id": aid, "url": r["url"], "old": r["title"], "new": title, "skip": ""})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=None)
    ap.add_argument("--apply", action="store_true", help="write the new titles (default: preview only)")
    ap.add_argument("--titles", default=None, metavar="FILE", help="TSV of id<TAB>title applied as given (needs --apply to write)")
    ap.add_argument("--no-embed", action="store_true", help="skip re-embedding (leave it for embed_backfill)")
    args = ap.parse_args(argv)
    db_path = resolve_db_path(args.db)
    lib = Library(db_path)
    if args.titles:
        try:
            rows = plan_titles(lib, read_titles_file(args.titles))
        except (OSError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        fixable = [r for r in rows if r["new"]]
        print(f"titles in {args.titles}: {len(rows)}; to write: {len(fixable)}")
    else:
        rows = plan(lib)
        fixable = [r for r in rows if r["new"]]
        print(f"articles with a page-chrome title: {len(rows)}; fixable from the first content line or the URL: {len(fixable)}")
    for r in rows:
        new = repr(r["new"]) if r["new"] else f"({r.get('skip') or 'no usable first line or URL slug'}; skipped)"
        print(f"  id {r['id']}: {r['old']!r} -> {new}  {r['url']}")
    if not args.apply:
        print("Preview only. Nothing was written. Run with --apply to write.")
        return 0
    from linklib import pipeline
    done = embedded = 0
    for r in fixable:
        cur = lib.conn.execute("UPDATE articles SET title = ? WHERE id = ? AND title = ?", (r["new"], r["id"], r["old"]))
        lib.conn.commit()
        assert cur.rowcount == 1, f"id {r['id']}: the UPDATE changed {cur.rowcount} rows"
        back = lib.conn.execute("SELECT title FROM articles WHERE id = ?", (r["id"],)).fetchone()
        assert back and back["title"] == r["new"], f"id {r['id']}: read-back shows {back and back['title']!r}"
        fts = lib.conn.execute("SELECT 1 FROM articles_fts WHERE rowid = ? AND title = ?", (r["id"], r["new"])).fetchone()
        lib.record_archive_audit(None, "edit", r["id"], (f"title set by hand from a file: {r['old']!r} -> {r['new']!r}" if args.titles else f"title was page chrome {r['old']!r}; set from the content's first line or the URL: {r['new']!r}"))
        did = False
        if not args.no_embed and os.environ.get("OPENAI_API_KEY"):
            did = bool(pipeline.embed_article(lib, r["id"]))
        embedded += did
        done += 1
        print(f"  wrote id {r['id']}: read back ok; search index {'ok' if fts else 'NOT UPDATED'}; embedding {'refreshed' if did else 'left for embed_backfill'}")
    print(f"Done: {done} titles written, {embedded} re-embedded. Run scripts/embed_backfill.py for any left.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
