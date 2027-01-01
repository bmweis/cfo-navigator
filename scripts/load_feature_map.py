#!/usr/bin/env python3
"""Load reviewed features, families and vendor links from TSV files.

  --features  feature_id, category, feature_name, family[, definition, sort_order]
              With an id: sets that feature's family (and its definition, only if
              the stored one is blank). Without an id: adds the feature, or uses
              the live one that already has that name in that category.
  --links     tool_id, tool, category, feature_name, availability, ai_enabled,
              verified_as_of[, source_url, note]
              Adds the link. A link that already exists is left exactly as it is.

Extra columns are ignored. Every row is checked against the database first: an
id whose name doesn't match, an unknown or retired feature, an unknown vendor, a
vendor without that category, a duplicate row. Any problem prints the full list
and nothing is written. Preview by default; --apply writes. Safe to re-run.

Usage:
    python -m scripts.load_feature_map --db /data/library.db --features FILE [--links FILE] [--apply]
"""
from __future__ import annotations

import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from linklib.db import Library, resolve_db_path


def _read(path: str | None) -> list[dict]:
    if not path:
        return []
    with open(path, newline="", encoding="utf-8") as f:
        rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f, delimiter="\t")]
    return [r for r in rows if any(r.values())]


def plan(lib: Library, feature_rows: list[dict], link_rows: list[dict]) -> tuple[dict, list[str]]:
    """What the files would do, and every problem found. Writes nothing."""
    problems: list[str] = []
    cats = {c["name"]: c["id"] for c in lib.list_tool_categories()}
    live: dict[tuple[str, str], dict] = {}
    retired: set[tuple[str, str]] = set()
    by_id: dict[int, tuple[str, dict]] = {}
    for cat, cid in cats.items():
        for f in lib.list_category_features(cid, include_retired=True):
            key = (cat, f["name"].lower())
            by_id[f["id"]] = (cat, f)
            if f["retired_at"]:
                retired.add(key)
            else:
                live[key] = f
    retired -= set(live)

    new: list[dict] = []
    updates: list[dict] = []
    seen: set[tuple[str, str]] = set()
    unchanged = 0
    for n, r in enumerate(feature_rows, 2):
        where = f"features line {n}"
        cat, name = r.get("category", ""), r.get("feature_name", "")
        key = (cat, name.lower())
        if cat not in cats or not name:
            problems.append(f"{where}: unknown category or blank name ({cat!r}, {name!r})")
            continue
        if key in seen:
            problems.append(f"{where}: {cat} / {name} is listed twice")
            continue
        seen.add(key)
        if len(r.get("family", "")) > Library.FEATURE_FAMILY_MAX:
            problems.append(f"{where}: family is over {Library.FEATURE_FAMILY_MAX} characters")
        if r.get("sort_order") and not r["sort_order"].isdigit():
            problems.append(f"{where}: sort_order must be a whole number")
        if r.get("feature_id"):
            found = by_id.get(int(r["feature_id"])) if r["feature_id"].isdigit() else None
            if not found or found[0] != cat or found[1]["name"].lower() != name.lower():
                problems.append(f"{where}: feature {r['feature_id']} is not {cat} / {name} in this database")
                continue
            if found[1]["retired_at"]:
                problems.append(f"{where}: feature {r['feature_id']} ({name}) is retired")
                continue
            current = found[1]
        elif key in retired:
            problems.append(f"{where}: {cat} / {name} was retired; restore or rename it first")
            continue
        else:
            current = live.get(key)
        if current is None:
            new.append(r)
            continue
        changes = {}
        if r.get("family") and r["family"] != current["family"]:
            changes["family"] = r["family"]
        if r.get("definition") and not current["definition"].strip():
            changes["definition"] = r["definition"]
        if changes:
            updates.append({"feature": current, **changes})
        else:
            unchanged += 1

    tools = {t["id"]: t for t in lib.list_tools(approved_only=False)}
    linked = {(r["tool_id"], r["feature_id"]) for r in
              lib.conn.execute("SELECT tool_id, feature_id FROM tool_feature_links").fetchall()}
    new_keys = {(r["category"], r["feature_name"].lower()) for r in new}
    links: list[dict] = []
    seen_links: set[tuple] = set()
    existing = 0
    for n, r in enumerate(link_rows, 2):
        where = f"links line {n}"
        tool = tools.get(int(r["tool_id"])) if r.get("tool_id", "").isdigit() else None
        cat, name = r.get("category", ""), r.get("feature_name", "")
        key = (cat, name.lower())
        bad = len(problems)
        if not tool or tool["name"].lower() != r.get("tool", "").lower():
            problems.append(f"{where}: vendor {r.get('tool_id')} is not {r.get('tool')!r} in this database")
        elif cat not in (tool["categories"] or []):
            problems.append(f"{where}: {tool['name']} isn't tagged {cat!r}")
        if key not in live and key not in new_keys:
            problems.append(f"{where}: no live feature {cat} / {name}")
        if r.get("availability") not in ("native", "add_on"):
            problems.append(f"{where}: availability must be native or add_on")
        if r.get("ai_enabled") not in ("0", "1"):
            problems.append(f"{where}: ai_enabled must be 0 or 1")
        if not r.get("verified_as_of"):
            problems.append(f"{where}: verified_as_of is blank")
        if len(problems) > bad:
            continue
        if (tool["id"], key) in seen_links:
            problems.append(f"{where}: {tool['name']} / {name} is listed twice")
            continue
        seen_links.add((tool["id"], key))
        if key in live and (tool["id"], live[key]["id"]) in linked:
            existing += 1
            continue
        links.append(r)
    return {"cats": cats, "new": new, "updates": updates, "unchanged": unchanged,
            "links": links, "existing_links": existing}, problems


def apply(lib: Library, p: dict) -> None:
    for r in p["new"]:
        lib.add_category_feature(p["cats"][r["category"]], r["feature_name"], r.get("definition", ""),
                                 sort_order=int(r["sort_order"]) if r.get("sort_order") else None,
                                 source="script", family=r.get("family", ""))
    for u in p["updates"]:
        f = u["feature"]
        if "family" in u:
            lib.set_category_feature_family(f["id"], u["family"])
        if "definition" in u:
            lib.update_category_feature(f["id"], f["name"], u["definition"], f["pointer_note"], f["sort_order"],
                                        source="script")
    ids: dict[tuple[str, str], int] = {}
    for cat, cid in p["cats"].items():
        for f in lib.list_category_features(cid):
            ids[(cat, f["name"].lower())] = f["id"]
    for r in p["links"]:
        lib.upsert_tool_feature_link(int(r["tool_id"]), ids[(r["category"], r["feature_name"].lower())],
                                     r["availability"], int(r["ai_enabled"]), r["verified_as_of"],
                                     note=r.get("note", ""), source_url=r.get("source_url", ""))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=None, help="Path to library.db (or set LINKLIB_DB)")
    ap.add_argument("--features", default=None)
    ap.add_argument("--links", default=None)
    ap.add_argument("--apply", action="store_true", help="Write. Without it, print the plan only.")
    args = ap.parse_args(argv)
    if not args.features and not args.links:
        ap.error("give --features, --links or both")
    lib = Library(resolve_db_path(args.db))
    try:
        p, problems = plan(lib, _read(args.features), _read(args.links))
        if problems:
            print(f"{len(problems)} problem(s). Nothing was written.", file=sys.stderr)
            for line in problems:
                print(f"  - {line}", file=sys.stderr)
            return 1
        print(f"Features to add: {len(p['new'])}")
        for r in p["new"]:
            print(f"  + {r['category']} / {r['feature_name']} [{r.get('family') or 'no family'}]")
        fams = sum("family" in u for u in p["updates"])
        defs = sum("definition" in u for u in p["updates"])
        print(f"Families to set on existing features: {fams}")
        print(f"Blank definitions to fill: {defs}")
        print(f"Features already as listed: {p['unchanged']}")
        print(f"Vendor links to add: {len(p['links'])}")
        print(f"Vendor links already there, left alone: {p['existing_links']}")
        if not args.apply:
            print("\nPREVIEW ONLY. Nothing was written. Re-run with --apply to write.")
            return 0
        apply(lib, p)
        # Write, then read back: a second plan must have nothing left to do.
        left, problems = plan(lib, _read(args.features), _read(args.links))
        if problems or left["new"] or left["updates"] or left["links"]:
            print("WRITTEN, but the check afterwards found rows that didn't land.", file=sys.stderr)
            return 1
        print("\nDone. Read back and checked: every row in the files is in the database.")
        return 0
    finally:
        lib.close()


if __name__ == "__main__":
    sys.exit(main())
