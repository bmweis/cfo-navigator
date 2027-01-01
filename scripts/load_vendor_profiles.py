#!/usr/bin/env python3
"""Load reviewed vendor changes from a JSON file: text, category tags, name, URL,
and new vendors.

The file is a list. One entry per vendor:

  {"id": 8, "name": "Ramp",                     the vendor as it is now
   "read": {"description": "3f2a...", ...},     fingerprint() of each field being
                                                changed, as it was when drafted
   "set": {"description": "...", ...},          the new values
   "sources": {"description": ["https://..."]}} [1] in the text is the first one

  {"new": true, "set": {"name", "url", "primary_category", "categories", "summary",
   "description", ...}, "sources": {...}}       added unapproved, for review

  {"id": 8, "name": "Ramp", "delete": true}    deleted for good, with its links and sources

Fields in "set": name, url, summary, description, competitive_differentiation,
agent_taxonomy_note, primary_category, categories (the full list).

A vendor whose live value no longer matches its fingerprint was edited since the
draft, so that vendor is skipped and listed. Anything else that doesn't match the
database stops the whole run. Text that already matches, but whose sources were lost
(a hand edit clears them), gets its sources back and nothing else.

Loaded text is marked as not yet verified, the same as a fresh draft on the edit
page; --reviewed loads it as verified, for a file you have read. Preview by default;
--apply writes. Safe to re-run.

Usage:
    python -m scripts.load_vendor_profiles --db /data/library.db --file FILE [--reviewed] [--apply]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from linklib.db import Library, normalize_url, resolve_db_path
from linklib.voice_mechanics import norm_for_compare

TEXT = {"summary": Library.TOOL_SUMMARY_MAX, "description": Library.TOOL_DESCRIPTION_MAX,
        "competitive_differentiation": Library.TOOL_DIFFERENTIATION_MAX,
        "agent_taxonomy_note": Library.TOOL_AGENT_TAXONOMY_MAX}
# The name entity_citations stores each field's sources under.
CITED = {"description": "description", "agent_taxonomy_note": "agent_taxonomy"}
FIELDS = {"name", "url", "primary_category", "categories", *TEXT}


def fingerprint(value) -> str:
    """Short hash of a stored value, so a draft can prove what it was based on."""
    if isinstance(value, list):
        value = json.dumps(sorted(value))
    return hashlib.sha256(norm_for_compare(value).encode("utf-8")).hexdigest()[:16]


def _check_values(lib: Library, where: str, new: dict, sources: dict, cats: set[str]) -> list[str]:
    bad = []
    for k in set(new) - FIELDS:
        bad.append(f"{where}: unknown field {k!r}")
    for k, limit in TEXT.items():
        n = Library.text_budget_length(new.get(k) or "")
        if n > limit:
            bad.append(f"{where}: {k} is {n:,} characters; the limit is {limit:,}")
    for k in ("name", "url", "summary", "description"):
        if k in new and not (new[k] or "").strip():
            bad.append(f"{where}: {k} can't be blank")
    for c in [*(new.get("categories") or []), *([new["primary_category"]] if new.get("primary_category") else [])]:
        if c not in cats:
            bad.append(f"{where}: unknown category {c!r}")
    if ("categories" in new) != ("primary_category" in new):
        bad.append(f"{where}: give categories and primary_category together")
    elif "categories" in new and new["primary_category"] not in new["categories"]:
        bad.append(f"{where}: primary_category must be one of categories")
    for k in TEXT:
        urls = sources.get(k) or []
        if urls and k not in CITED:
            bad.append(f"{where}: {k} doesn't take sources")
        if any(not u.startswith("https://") for u in urls):
            bad.append(f"{where}: every source must be an https:// address")
        marks = {int(m) for m in re.findall(r"\[(\d+)\]", new.get(k) or "")}
        if k in new and marks != set(range(1, len(urls) + 1)):
            bad.append(f"{where}: {k} cites {sorted(marks)} but lists {len(urls)} source(s)")
    return bad


def plan(lib: Library, entries: list[dict]) -> tuple[dict, list[str]]:
    """What the file would do, and every problem found. Writes nothing."""
    problems: list[str] = []
    cats = {c["name"] for c in lib.list_tool_categories()}
    tools = {t["id"]: t for t in lib.list_tools(approved_only=False)}
    by_url = {normalize_url(t["url"]): t for t in tools.values()}
    p = {"update": [], "add": [], "delete": [], "edited": [], "unchanged": 0}
    seen: set = set()
    for n, e in enumerate(entries, 1):
        new, sources = dict(e.get("set") or {}), e.get("sources") or {}
        who = new.get("name") if e.get("new") else e.get("name")
        where = f"entry {n} ({who})"
        bad = _check_values(lib, where, new, sources, cats)
        key = normalize_url(new.get("url", "")) if e.get("new") else e.get("id")
        if key in seen:
            bad.append(f"{where}: listed twice")
        seen.add(key)
        if e.get("new"):
            missing = {"name", "url", "summary", "description", "categories", "primary_category"} - set(new)
            if missing:
                bad.append(f"{where}: a new vendor needs {', '.join(sorted(missing))}")
            problems += bad
            if not bad:
                if key in by_url:
                    p["unchanged"] += 1
                else:
                    p["add"].append({"set": new, "sources": sources})
            continue
        tool = tools.get(e.get("id"))
        if e.get("delete"):
            if new or (tool and tool["name"] != who):
                bad.append(f"{where}: " + ("delete a vendor or change it, not both" if new
                                           else f"vendor {e.get('id')} is {tool['name']!r} in this database"))
            elif tool:
                p["delete"].append(tool)
            else:
                p["unchanged"] += 1                # already deleted on an earlier run
            problems += bad
            continue
        # On a re-run after a rename the vendor already has its new name.
        if not tool or tool["name"] not in (who, new.get("name")):
            problems.append(f"{where}: vendor {e.get('id')} is not {who!r} in this database")
            continue
        if "url" in new:
            other = by_url.get(normalize_url(new["url"]))
            if other and other["id"] != tool["id"]:
                bad.append(f"{where}: {new['url']} already belongs to {other['name']}")
        problems += bad
        if bad:
            continue
        changes = {k: v for k, v in new.items() if fingerprint(v) != fingerprint(tool.get(k))}
        # A hand edit on the site clears a field's sources but leaves its [n] marks.
        recite = [k for k, stored_as in CITED.items() if k in new and k not in changes and sources.get(k)
                  and not lib.get_entity_citations("tool", tool["id"], stored_as)]
        if not changes and not recite:
            p["unchanged"] += 1
            continue
        read = e.get("read") or {}
        moved = sorted(k for k in changes if read.get(k) != fingerprint(tool.get(k)))
        if moved:
            p["edited"].append((tool["name"], moved))
            continue
        p["update"].append({"tool": tool, "set": changes, "recite": recite, "sources": sources})
    return p, problems


def _cite(lib: Library, tool_id: int, new: dict | list, sources: dict) -> None:
    for field, stored_as in CITED.items():
        if field in new:
            cites = [{"n": i, "title": "", "url": u} for i, u in enumerate(sources.get(field) or [], 1)]
            # New text with no sources must not keep the old text's list.
            if not lib.set_generated_entity_citations("tool", tool_id, stored_as, cites):
                lib.clear_entity_citations("tool", tool_id, stored_as)


def apply(lib: Library, p: dict, reviewed: bool) -> None:
    flag = 0 if reviewed else 1
    for a in p["add"]:
        s = a["set"]
        tool_id = lib.add_tool(s["name"], s["description"], s["url"], s["categories"], approved=0,
                               summary=s["summary"], primary_category=s["primary_category"],
                               description_needs_verification=flag, source="script")
        _extras(lib, tool_id, s, flag)
        _cite(lib, tool_id, s, a["sources"])
    for t in p["delete"]:
        lib.delete_tool(t["id"])
    for u in p["update"]:
        t, s = u["tool"], u["set"]
        _cite(lib, t["id"], u["recite"], u["sources"])
        if not s:
            continue
        described = bool({"summary", "description"} & set(s))
        lib.update_tool(
            t["id"], s.get("name", t["name"]), s.get("description", t["description"]), s.get("url", t["url"]),
            s.get("categories", t["categories"]), advisor=t["advisor"], promoted=t["promoted"],
            vendor_email=t["vendor_email"], warm_intro_enabled=t["warm_intro_enabled"],
            vendor_name=t["vendor_name"], summary=s.get("summary", t["summary"]),
            description_needs_verification=flag if described else None,
            clear_description_verification_stamp=described, source="script",
            primary_category=s.get("primary_category"))
        _extras(lib, t["id"], s, flag)
        _cite(lib, t["id"], s, u["sources"])
        if flag and set(TEXT) & set(s):
            lib.set_tool_needs_review(t["id"], 1)


def _extras(lib: Library, tool_id: int, s: dict, flag: int) -> None:
    if s.get("competitive_differentiation"):
        lib.update_tool_differentiation(tool_id, s["competitive_differentiation"], needs_verification=flag,
                                        clear_verification_stamp=True, source="script")
    if s.get("agent_taxonomy_note"):
        lib.set_tool_agent_taxonomy_draft(tool_id, s["agent_taxonomy_note"], needs_verification=flag,
                                          source="script")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=None, help="Path to library.db (or set LINKLIB_DB)")
    ap.add_argument("--file", required=True)
    ap.add_argument("--reviewed", action="store_true", help="You have read the file: load the text as verified.")
    ap.add_argument("--apply", action="store_true", help="Write. Without it, print the plan only.")
    args = ap.parse_args(argv)
    with open(args.file, encoding="utf-8") as f:
        entries = json.load(f)
    lib = Library(resolve_db_path(args.db))
    try:
        p, problems = plan(lib, entries)
        if problems:
            print(f"{len(problems)} problem(s). Nothing was written.", file=sys.stderr)
            for line in problems:
                print(f"  - {line}", file=sys.stderr)
            return 1
        print(f"Vendors to add, unapproved: {len(p['add'])}")
        for a in p["add"]:
            print(f"  + {a['set']['name']} [{', '.join(a['set']['categories'])}]")
        print(f"Vendors to update: {len(p['update'])}")
        for u in p["update"]:
            what = sorted(u["set"]) + [f"sources for {k}" for k in u["recite"]]
            print(f"  ~ {u['tool']['name']}: {', '.join(what)}")
        print(f"Vendors to DELETE for good: {len(p['delete'])}")
        for t in p["delete"]:
            print(f"  - {t['name']}")
        print(f"Already as listed: {p['unchanged']}")
        print(f"Skipped, edited on the site since the draft: {len(p['edited'])}")
        for name, moved in p["edited"]:
            print(f"  ! {name}: {', '.join(moved)}")
        if not args.apply:
            print("\nPREVIEW ONLY. Nothing was written. Re-run with --apply to write.")
            return 0
        apply(lib, p, args.reviewed)
        # Write, then read back: a second plan must have nothing left to do.
        left, problems = plan(lib, entries)
        skipped = len(p["edited"])
        if problems or left["add"] or left["update"] or left["delete"] or len(left["edited"]) != skipped:
            print("WRITTEN, but the check afterwards found vendors that didn't land.", file=sys.stderr)
            return 1
        print("\nDone. Read back and checked: every vendor in the file is in the database"
              + (f", except the {skipped} skipped above." if skipped else "."))
        return 0
    finally:
        lib.close()


if __name__ == "__main__":
    sys.exit(main())
