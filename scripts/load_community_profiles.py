#!/usr/bin/env python3
"""Load reviewed community profile text and its sources from a JSON file.

The file is a list. One entry per community:

  {"id": 10, "url": "https://...",              the community as it is now
   "read": {"ideal_member": "3f2a...", ...},    fingerprint() of each field being
                                                changed, as it was when drafted
   "set": {"ideal_member": "...", ...},         the new text
   "sources": ["https://..."]}                  [1] in the text is the first one

  {"id": 10, "url": "https://...", "delete": true}   deleted for good, with its profile

A community has one source list, shared by every field, so "sources" is always the
full list for the whole profile. Leave it out for a profile with no [n] marks.

A community edited since the draft is skipped and listed. Anything else that doesn't
match the database, or that the edit page would refuse, stops the whole run. Loaded
profiles are marked for review; --reviewed loads them as reviewed, for a file you
have read. Preview by default; --apply writes. Safe to re-run.

Usage:
    python -m scripts.load_community_profiles --db /data/library.db --file FILE [--reviewed] [--apply]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from linklib.community_profile import PROFILE_LIMITS, coerce_cpe_eligible
from linklib.db import Library, normalize_url, resolve_db_path
from scripts.load_vendor_profiles import fingerprint

FIELDS = (*PROFILE_LIMITS, "cpe_eligible")


def _sources(lib: Library, community_id: int) -> list[str]:
    return [c["url"] for c in lib.get_entity_citations("community", community_id, "community_profile")]


def plan(lib: Library, entries: list[dict]) -> tuple[dict, list[str]]:
    """What the file would do, and every problem found. Writes nothing."""
    problems: list[str] = []
    p = {"update": [], "delete": [], "edited": [], "unchanged": 0}
    seen: set = set()
    for n, e in enumerate(entries, 1):
        cid, new, sources = e.get("id"), e.get("set") or {}, e.get("sources") or []
        com = lib.get_community(cid)
        old = lib.get_community_profile(cid)
        if e.get("delete"):
            if new:
                problems.append(f"entry {n}: delete a community or change it, not both")
            elif not com:
                p["unchanged"] += 1                # already deleted on an earlier run
            elif normalize_url(com["url"]) != normalize_url(e.get("url") or ""):
                problems.append(f"entry {n}: community {cid} is {com['name']!r} at {com['url']}, not {e.get('url')!r}")
            else:
                p["delete"].append(com)
            continue
        if not com or not old or normalize_url(com["url"]) != normalize_url(e.get("url") or ""):
            problems.append(f"entry {n}: community {cid} at {e.get('url')!r} has no profile in this database")
            continue
        where = f"entry {n} ({com['name']})"
        bad = [f"{where}: unknown field {k!r}" for k in sorted(set(new) - set(FIELDS))]
        if cid in seen:
            bad.append(f"{where}: listed twice")
        seen.add(cid)
        full = {k: (new.get(k, old[k]) or "").strip() for k in FIELDS}
        for k, (_target, limit) in PROFILE_LIMITS.items():
            size = Library.text_budget_length(full[k])
            if size > limit:
                bad.append(f"{where}: {k} is {size:,} characters; the limit is {limit:,}")
        if coerce_cpe_eligible(full["cpe_eligible"]) != full["cpe_eligible"]:
            bad.append(f"{where}: cpe_eligible must be Yes, No or Unclear, with a short note in brackets if needed")
        if any(not u.startswith("https://") for u in sources):
            bad.append(f"{where}: every source must be an https:// address")
        changes = {k: v for k, v in new.items() if k in FIELDS and fingerprint(v) != fingerprint(old[k])}
        recite = sources != _sources(lib, cid)
        if bad or not (changes or recite):
            problems += bad
            p["unchanged"] += not bad
            continue
        read = e.get("read") or {}
        moved = sorted(k for k in changes if read.get(k) != fingerprint(old[k]))
        if moved:
            p["edited"].append((com["name"], moved))
            continue
        marks = {int(m) for v in full.values() for m in re.findall(r"\[(\d+)\]", v)}
        if marks != set(range(1, len(sources) + 1)):
            problems.append(f"{where}: the profile cites {sorted(marks)} but lists {len(sources)} source(s)")
            continue
        p["update"].append({"community": com, "old": old, "full": full, "changes": sorted(changes),
                            "recite": recite, "sources": sources})
    return p, problems


def apply(lib: Library, p: dict, reviewed: bool) -> None:
    for c in p["delete"]:
        lib.clear_entity_citations("community", c["id"], "community_profile")
        lib.delete_community(c["id"])
    for u in p["update"]:
        cid, old = u["community"]["id"], u["old"]
        if u["changes"]:
            lib.upsert_community_profile(
                cid, **u["full"], low_confidence=old["low_confidence"], needs_review=0 if reviewed else 1,
                confidence={f: old[f"{f}_ai_confident"] for f in Library._COMMUNITY_CONFIDENCE_FIELDS},
                clear_verification_stamp=True, source="script")
        lib.set_entity_citations("community", cid, "community_profile",
                                 [{"url": s, "title": u["community"]["name"]} for s in u["sources"]])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=None, help="Path to library.db (or set LINKLIB_DB)")
    ap.add_argument("--file", required=True)
    ap.add_argument("--reviewed", action="store_true", help="You have read the file: load the text as reviewed.")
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
        print(f"Communities to update: {len(p['update'])}")
        for u in p["update"]:
            print(f"  ~ {u['community']['name']}: {', '.join(u['changes'] + ['sources'] * u['recite'])}")
        print(f"Communities to DELETE for good: {len(p['delete'])}")
        for c in p["delete"]:
            print(f"  - {c['name']}")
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
        if problems or left["update"] or left["delete"] or len(left["edited"]) != skipped:
            print("WRITTEN, but the check afterwards found profiles that didn't land.", file=sys.stderr)
            return 1
        print("\nDone. Read back and checked: every profile in the file is in the database"
              + (f", except the {skipped} skipped above." if skipped else "."))
        return 0
    finally:
        lib.close()


if __name__ == "__main__":
    sys.exit(main())
