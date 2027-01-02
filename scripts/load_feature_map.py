#!/usr/bin/env python3
"""Load reviewed features, families and vendor links from TSV files.

  --features  feature_id, category, feature_name, family[, definition, sort_order,
              new_name, retire, replace_definition]
              With an id: sets that feature's family (and its definition, only if
              the stored one is blank or replace_definition = 1). new_name renames it and keeps its vendor
              links; retire = 1 retires it. Without an id: adds the feature, or
              uses the live one that already has that name in that category.
  --links     tool_id, tool, category, feature_name, availability, ai_enabled,
              verified_as_of[, source_url, note]
              Adds the link. A link that already exists is left exactly as it is.
              tool_id may be blank for a vendor just added, if only one vendor
              has that name. Names match with or without "(acquired by X)".
              Use the new name for a feature the same run renames.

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
from linklib.db import Library, normalize_tool_name, resolve_db_path


def _read(path: str | None) -> list[dict]:
    if not path:
        return []
    with open(path, newline="", encoding="utf-8") as f:
        rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f, delimiter="\t")]
    return [r for r in rows if any(r.values())]


def find_tool(tools: dict[int, dict], tool_id: str, name: str) -> dict | None:
    """The vendor a row means: by id, as long as the name is that vendor's, or by
    name alone when the id is blank and only one vendor has it. Names compare the
    way the directory's duplicate check does, so an added "(acquired by X)" is
    still the same vendor."""
    want = normalize_tool_name(name)
    if not want:
        return None
    if tool_id:
        found = [tools[int(tool_id)]] if tool_id.isdigit() and int(tool_id) in tools else []
    else:
        found = list(tools.values())
    found = [t for t in found if normalize_tool_name(t["name"]) == want]
    return found[0] if len(found) == 1 else None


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
    retire: list[dict] = []
    seen: set[tuple[str, str]] = set()
    unchanged = 0
    # Names as they will be after this run, so an added feature or a link can
    # use a name that a rename or a retirement in the same file frees up.
    before = dict(live)
    retiring_ids: set[int] = set()
    for r in feature_rows:
        found = by_id.get(int(r["feature_id"])) if r.get("feature_id", "").isdigit() else None
        old = (r.get("category", ""), r.get("feature_name", "").lower())
        if not found or found[0] != old[0] or found[1]["name"].lower() != old[1]:
            continue
        if r.get("retire") == "1" or r.get("new_name"):
            if old in live and live[old]["id"] == found[1]["id"]:
                live.pop(old)
        if r.get("retire") == "1":
            retiring_ids.add(found[1]["id"])
    for n, r in enumerate(feature_rows, 2):
        where = f"features line {n}"
        cat, name = r.get("category", ""), r.get("feature_name", "")
        new_name = r.get("new_name", "")
        final = new_name or name
        key = (cat, final.lower())
        if cat not in cats or not name:
            problems.append(f"{where}: unknown category or blank name ({cat!r}, {name!r})")
            continue
        if key in seen and r.get("retire") != "1":
            problems.append(f"{where}: {cat} / {final} is listed twice")
            continue
        if r.get("retire", "") not in ("", "0", "1"):
            problems.append(f"{where}: retire must be 1 or blank")
            continue
        if r.get("replace_definition", "") not in ("", "0", "1"):
            problems.append(f"{where}: replace_definition must be 1 or blank")
            continue
        retiring = r.get("retire") == "1"
        if (retiring or new_name) and not r.get("feature_id"):
            problems.append(f"{where}: new_name and retire need a feature_id")
            continue
        if retiring and new_name:
            problems.append(f"{where}: {name} can't be renamed and retired in one row")
            continue
        if not retiring:
            seen.add(key)
        if len(r.get("family", "")) > Library.FEATURE_FAMILY_MAX:
            problems.append(f"{where}: family is over {Library.FEATURE_FAMILY_MAX} characters")
        if r.get("sort_order") and not r["sort_order"].isdigit():
            problems.append(f"{where}: sort_order must be a whole number")
        if r.get("feature_id"):
            found = by_id.get(int(r["feature_id"])) if r["feature_id"].isdigit() else None
            if not found or found[0] != cat or found[1]["name"].lower() not in (name.lower(), final.lower()):
                problems.append(f"{where}: feature {r['feature_id']} is not {cat} / {name} in this database")
                continue
            if retiring:
                if found[1]["retired_at"]:
                    unchanged += 1
                else:
                    retire.append(found[1])
                continue
            if found[1]["retired_at"]:
                problems.append(f"{where}: feature {r['feature_id']} ({name}) is retired")
                continue
            current = found[1]
            other = live.get(key) or (before.get(key) if new_name else None)
            if other and other["id"] in retiring_ids:
                other = None
            if other and other["id"] != current["id"]:
                problems.append(f"{where}: {cat} / {final} is already feature {other['id']}")
                continue
            live[key] = current
        elif key in retired:
            problems.append(f"{where}: {cat} / {name} was retired; restore or rename it first")
            continue
        else:
            current = live.get(key)
        if current is None:
            new.append(r)
            continue
        changes = {}
        if final != current["name"] and new_name:
            changes["name"] = new_name
        if r.get("family") and r["family"] != current["family"]:
            changes["family"] = r["family"]
        stored = current["definition"].strip()
        if r.get("definition") and r["definition"] != stored and (not stored or r.get("replace_definition") == "1"):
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
        tool = find_tool(tools, r.get("tool_id", ""), r.get("tool", ""))
        if tool and not r.get("tool_id"):
            r["tool_id"] = str(tool["id"])
        cat, name = r.get("category", ""), r.get("feature_name", "")
        key = (cat, name.lower())
        bad = len(problems)
        if not tool:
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
    return {"cats": cats, "new": new, "updates": updates, "retire": retire, "unchanged": unchanged,
            "links": links, "existing_links": existing}, problems


def apply(lib: Library, p: dict) -> None:
    for f in p["retire"]:
        lib.retire_category_feature(f["id"])
    for u in p["updates"]:
        f = u["feature"]
        if "name" in u or "definition" in u:
            lib.update_category_feature(f["id"], u.get("name", f["name"]), u.get("definition", f["definition"]),
                                        f["pointer_note"], f["sort_order"],
                                        source="script" if "definition" in u else None)
        if "family" in u:
            lib.set_category_feature_family(f["id"], u["family"])
    for r in p["new"]:
        lib.add_category_feature(p["cats"][r["category"]], r["feature_name"], r.get("definition", ""),
                                 sort_order=int(r["sort_order"]) if r.get("sort_order") else None,
                                 source="script", family=r.get("family", ""))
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
        for u in p["updates"]:
            if "name" in u:
                print(f"  ~ rename {u['feature']['id']}: {u['feature']['name']} -> {u['name']}")
        for f in p["retire"]:
            print(f"  - retire {f['id']}: {f['name']}")
        fams = sum("family" in u for u in p["updates"])
        defs = sum("definition" in u and not u["feature"]["definition"].strip() for u in p["updates"])
        swaps = [u for u in p["updates"] if "definition" in u and u["feature"]["definition"].strip()]
        print(f"Families to set on existing features: {fams}")
        print(f"Blank definitions to fill: {defs}")
        print(f"Definitions to replace: {len(swaps)}")
        for u in swaps:
            print(f"  ~ {u['feature']['id']} {u['feature']['name']}: {u['definition']}")
        print(f"Features already as listed: {p['unchanged']}")
        print(f"Vendor links to add: {len(p['links'])}")
        print(f"Vendor links already there, left alone: {p['existing_links']}")
        if not args.apply:
            print("\nPREVIEW ONLY. Nothing was written. Re-run with --apply to write.")
            return 0
        apply(lib, p)
        # Write, then read back: a second plan must have nothing left to do.
        left, problems = plan(lib, _read(args.features), _read(args.links))
        if problems or left["new"] or left["updates"] or left["links"] or left["retire"]:
            print("WRITTEN, but the check afterwards found rows that didn't land.", file=sys.stderr)
            return 1
        print("\nDone. Read back and checked: every row in the files is in the database.")
        return 0
    finally:
        lib.close()


if __name__ == "__main__":
    sys.exit(main())
