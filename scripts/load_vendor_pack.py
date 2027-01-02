#!/usr/bin/env python3
"""Load a whole batch of vendors in one command: profiles and names, features,
products, competitors, then icons and homepage screenshots.

A pack is a folder (scripts/seed_data/vendor_packs/...) with any of these files,
each in the format of the script that loads it:

  vendors.json      scripts.load_vendor_profiles
  links.tsv         scripts.load_feature_map --links
  products.tsv      scripts.load_tool_products
  competitors.tsv   scripts.load_tool_competitors

Every run starts with a rehearsal: the whole pack is loaded into a temporary copy
of the database, which is then deleted. Without --apply it stops there, so a preview
has tested every row and written nothing. With --apply the real load starts only if
the rehearsal was clean.

New vendors land unapproved, with their text marked as not yet reviewed. --publish
puts them live and marks the text as reviewed: use it when you have read the pack.

Icons (Logo.dev, needs LOGODEV_API_KEY) and screenshots are fetched last, for the
pack's new vendors and for any vendor that has neither yet. A site that refuses
leaves that one picture blank and stops nothing. Safe to re-run: what's already
loaded is left alone, and only the missing pictures are tried again.

Usage:
    python -m scripts.load_vendor_pack --db /data/library.db --pack DIR [--publish] [--apply]
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from linklib.db import Library, normalize_url, resolve_db_path
from scripts import (backfill_logos, capture_tool_screenshots, load_feature_map, load_tool_competitors,
                     load_tool_products, load_vendor_profiles)

# (file in the pack, its script, its flag), in the order they depend on each other.
STEPS = [
    ("vendors.json", load_vendor_profiles, "--file"),
    ("links.tsv", load_feature_map, "--links"),
    ("products.tsv", load_tool_products, "--products"),
    ("competitors.tsv", load_tool_competitors, "--pairs"),
]


def _new_vendors(lib: Library, pack: str) -> list[dict]:
    """The pack's new vendors, as they are in the database now."""
    path = os.path.join(pack, "vendors.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        urls = {normalize_url(e["set"]["url"]) for e in json.load(f) if e.get("new")}
    return [t for t in lib.list_tools(approved_only=False) if normalize_url(t["url"]) in urls]


def _load(db: str, pack: str, publish: bool) -> bool:
    """Run every step for real against `db`. False as soon as one has a problem."""
    for name, script, flag in STEPS:
        path = os.path.join(pack, name)
        if not os.path.exists(path):
            continue
        args = ["--db", db, flag, path, "--apply"]
        if publish and script is load_vendor_profiles:
            args.append("--reviewed")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = script.main(args)
        if code:
            print(f"\n{name} has a problem, listed above. Stopped there.", file=sys.stderr)
            return False
        # Vendor names are worth reading one by one. The long lists are counts here.
        for line in out.getvalue().splitlines():
            noise = not line or line.startswith(("Done.", "Using database")) or line.endswith(": 0")
            if not noise and (script is load_vendor_profiles or not line.startswith(" ")):
                print(f"  {line}")
    lib = Library(db)
    try:
        if publish:
            waiting = [t for t in _new_vendors(lib, pack) if not t["approved"]]
            for t in waiting:
                lib.approve_tool(t["id"])
                lib.set_tool_needs_review(t["id"], 0)
            print(f"  New vendors put live: {len(waiting)}")
        _close_settled_names(lib)
    finally:
        lib.close()
    return True


def _close_settled_names(lib: Library) -> None:
    """Close a "starter list has another name" review item once the names agree."""
    for item in lib.list_voice_review_queue(status="open"):
        if item["rule"] == "seed-disagreement" and item["table_name"] == "tools" and item["column_name"] == "name":
            tool = lib.get_tool(int(item["row_id"]))
            if tool and tool["name"] == item["after_text"]:
                lib.resolve_voice_review_item(item["id"], "use_seed")


def _rehearse(db: str, pack: str, publish: bool) -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        copy = os.path.join(tmp, "rehearsal.db")
        src, dst = sqlite3.connect(db), sqlite3.connect(copy)
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        return _load(copy, pack, publish)


def _pictures(db: str, pack: str) -> None:
    lib = Library(db)
    try:
        new = {t["id"] for t in _new_vendors(lib, pack)}
        want = [t for t in lib.list_tools(approved_only=False) if not t["screenshot_url"]
                and (t["id"] in new or not t["logo_path"])]
        print("\nIcons:")
        if os.environ.get("LOGODEV_API_KEY"):
            backfill_logos.main(["--db", db, "--apply"])
        else:
            print("  Skipped: LOGODEV_API_KEY is not set here.")
        print(f"\nHomepage screenshots: {len(want)} to take")
        ok, failed, _ = capture_tool_screenshots.capture(lib, want, db)
        print(f"  Taken: {ok}. Not taken: {failed}.")
    finally:
        lib.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=None, help="Path to library.db (or set LINKLIB_DB)")
    ap.add_argument("--pack", required=True, help="The pack's folder")
    ap.add_argument("--publish", action="store_true",
                    help="You have read the pack: put its new vendors live, text marked as reviewed.")
    ap.add_argument("--no-pictures", action="store_true", help="Skip icons and screenshots")
    ap.add_argument("--apply", action="store_true", help="Write. Without it, rehearse on a copy only.")
    args = ap.parse_args(argv)
    db = resolve_db_path(args.db, allow_missing=False)
    if not any(os.path.exists(os.path.join(args.pack, name)) for name, _, _ in STEPS):
        print(f"No pack files in {args.pack}", file=sys.stderr)
        return 1
    print("Rehearsal on a temporary copy:")
    if not _rehearse(db, args.pack, args.publish):
        print("Your database wasn't touched.", file=sys.stderr)
        return 1
    if not args.apply:
        print("\nPREVIEW ONLY. Every row loaded cleanly into a copy, and your database wasn't touched."
              "\nRe-run with --apply to write.")
        return 0
    print("\nThe real load:")
    if not _load(db, args.pack, args.publish):
        return 1
    if not args.no_pictures:
        _pictures(db, args.pack)
    print("\nDone. Every row in the pack is in the database.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
