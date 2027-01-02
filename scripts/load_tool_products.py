#!/usr/bin/env python3
"""Load the separate products a vendor sells from a reviewed TSV file.

  --products  tool_id, tool, product, categories, sold_as, requires,
              source_url, verified_as_of[, note]
              tool_id may be blank for a vendor just added, if only one vendor
              has that name.
              categories: names separated by "; ", or blank.
              sold_as: standalone, add_on (requires = the vendor product it
              needs), bundle, or unknown (the vendor doesn't say).

Adds products that aren't there yet, after the ones that are. A product already
on the vendor, by name, is left exactly as it is. Every row is checked first: an
id whose name doesn't match, an unknown category, a claim with no vendor page or
date, a duplicate row. Any problem prints the full list and nothing is written.
Preview by default; --apply writes. Safe to re-run.

Usage:
    python -m scripts.load_tool_products --db /data/library.db --products FILE [--apply]
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from linklib.db import Library, resolve_db_path
from scripts.load_feature_map import _read, find_tool


def plan(lib: Library, rows: list[dict]) -> tuple[dict[int, list[dict]], int, list[str]]:
    """({tool_id: new products}, how many are already there, problems). Writes nothing."""
    problems: list[str] = []
    cats = {c["name"]: c["id"] for c in lib.list_tool_categories()}
    tools = {t["id"]: t for t in lib.list_tools(approved_only=False)}
    new: dict[int, list[dict]] = {}
    have: dict[int, set[str]] = {}
    seen: set[tuple[int, str]] = set()
    existing = 0
    for n, r in enumerate(rows, 2):
        where = f"line {n}"
        tool = find_tool(tools, r.get("tool_id", ""), r.get("tool", ""))
        if not tool:
            problems.append(f"{where}: vendor {r.get('tool_id')} is not {r.get('tool')!r} in this database")
            continue
        names = [c.strip() for c in r.get("categories", "").split(";") if c.strip()]
        unknown = [c for c in names if c not in cats]
        if unknown:
            problems.append(f"{where}: unknown category {', '.join(unknown)}")
            continue
        try:
            product = Library.clean_tool_product({**r, "name": r.get("product", ""),
                                                  "category_ids": [cats[c] for c in names]})
        except ValueError as e:
            problems.append(f"{where}: {e}")
            continue
        key = (tool["id"], product["name"].lower())
        if key in seen:
            problems.append(f"{where}: {tool['name']} / {product['name']} is listed twice")
            continue
        seen.add(key)
        if tool["id"] not in have:
            have[tool["id"]] = {p["name"].lower() for p in lib.list_tool_products(tool["id"])}
        if key[1] in have[tool["id"]]:
            existing += 1
        else:
            new.setdefault(tool["id"], []).append({**product, "tool": tool["name"]})
    return new, existing, problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=None, help="Path to library.db (or set LINKLIB_DB)")
    ap.add_argument("--products", required=True)
    ap.add_argument("--apply", action="store_true", help="Write. Without it, print the plan only.")
    args = ap.parse_args(argv)
    lib = Library(resolve_db_path(args.db))
    try:
        rows = _read(args.products)
        new, existing, problems = plan(lib, rows)
        if problems:
            print(f"{len(problems)} problem(s). Nothing was written.", file=sys.stderr)
            for line in problems:
                print(f"  - {line}", file=sys.stderr)
            return 1
        print(f"Products to add: {sum(len(v) for v in new.values())}, on {len(new)} vendor(s)")
        for products in new.values():
            for p in products:
                needs = f" {p['requires']}" if p["requires"] else ""
                print(f"  + {p['tool']} / {p['name']} [{p['sold_as']}{needs}]")
        print(f"Products already there, left alone: {existing}")
        if not args.apply:
            print("\nPREVIEW ONLY. Nothing was written. Re-run with --apply to write.")
            return 0
        for tool_id, products in new.items():
            lib.set_tool_products(tool_id, lib.list_tool_products(tool_id) + products)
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
