#!/usr/bin/env python3
"""Load competitor links between vendors from a reviewed TSV file.

  --pairs  tool_id, tool, competitor_id, competitor

One row links both vendors: each then shows on the other's page. An id may be
blank for a vendor just added, if only one vendor has that name. Only adds.
A link that's already there is left alone, and nothing is ever removed. Every
row is checked first: an id whose name doesn't match, a vendor linked to
itself, a pair listed twice. Any problem prints the full list and nothing is
written. Preview by default; --apply writes. Safe to re-run.

Usage:
    python -m scripts.load_tool_competitors --db /data/library.db --pairs FILE [--apply]
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from linklib.db import Library, resolve_db_path
from scripts.load_feature_map import _read, find_tool


def plan(lib: Library, rows: list[dict]) -> tuple[list[tuple[dict, dict]], int, list[str]]:
    """(new pairs, how many are already there, problems). Writes nothing."""
    problems: list[str] = []
    tools = {t["id"]: t for t in lib.list_tools(approved_only=False)}
    have = {(r["tool_id"], r["competitor_id"])
            for r in lib.conn.execute("SELECT tool_id, competitor_id FROM tool_competitors")}
    new: list[tuple[dict, dict]] = []
    seen: set[tuple[int, int]] = set()
    existing = 0
    for n, r in enumerate(rows, 2):
        pair = []
        for id_col, name_col in (("tool_id", "tool"), ("competitor_id", "competitor")):
            tool = find_tool(tools, r.get(id_col, ""), r.get(name_col, ""))
            if not tool:
                problems.append(f"line {n}: vendor {r.get(id_col)} is not {r.get(name_col)!r} in this database")
            else:
                pair.append(tool)
        if len(pair) < 2:
            continue
        a, b = sorted(pair, key=lambda t: t["id"])
        key = (a["id"], b["id"])
        if key[0] == key[1]:
            problems.append(f"line {n}: {a['name']} is linked to itself")
        elif key in seen:
            problems.append(f"line {n}: {a['name']} / {b['name']} is listed twice")
        elif key in have:
            existing += 1
        else:
            new.append((pair[0], pair[1]))
        seen.add(key)
    return new, existing, problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=None, help="Path to library.db (or set LINKLIB_DB)")
    ap.add_argument("--pairs", required=True)
    ap.add_argument("--apply", action="store_true", help="Write. Without it, print the plan only.")
    args = ap.parse_args(argv)
    lib = Library(resolve_db_path(args.db))
    try:
        rows = _read(args.pairs)
        new, existing, problems = plan(lib, rows)
        if problems:
            print(f"{len(problems)} problem(s). Nothing was written.", file=sys.stderr)
            for line in problems:
                print(f"  - {line}", file=sys.stderr)
            return 1
        print(f"Competitor links to add: {len(new)}")
        for a, b in new:
            print(f"  + {a['name']} / {b['name']}")
        print(f"Links already there, left alone: {existing}")
        if not args.apply:
            print("\nPREVIEW ONLY. Nothing was written. Re-run with --apply to write.")
            return 0
        for a, b in new:
            lib.add_tool_competitor(a["id"], b["id"])
        # Write, then read back: a second plan must have nothing left to do.
        left, _, problems = plan(lib, rows)
        if left or problems:
            print("WRITTEN, but the check afterwards found rows that didn't land.", file=sys.stderr)
            return 1
        print("\nDone. Read back and checked: every row in the file is in the database.")
        return 0
    finally:
        lib.close()


if __name__ == "__main__":
    sys.exit(main())
