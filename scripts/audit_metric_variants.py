#!/usr/bin/env python3
"""Read-only audit: stored metric names that carry a variant word (new, new customer, expansion, upsell, blended, net, gross)
and resolve to ONE canonical metric with no variant set.

Why: the registry's aliases for "CAC Ratio" say "blended CAC ratio, new CAC ratio, expansion CAC ratio", so all three are
one metric to FP&A Buddy and one range unless a metric_name_map row gives each its own `variant` (closed list: new_customer,
expansion, blended; linklib.figures.SV_ALLOWED["variant"]). The same raw name can mean different things in two reports (a
"blended CAC ratio" dividing by new ARR in one, by new plus expansion ARR in another), so rows are listed per report slug and
denominator. Send the file back; the name-map TSV batches are written from it, then loaded at /admin/fpa-buddy/figures.

Strictly read-only: SQLite `mode=ro` plus `PRAGMA query_only`, the Library class is never constructed, the only file written is
the output TSV (`--out`, which must not exist). `--db` must be an absolute path.

Usage (production, over `railway ssh`):
    python -m scripts.audit_metric_variants --db /data/library.db --out /data/metric-variants-audit.tsv

Columns: canonical_metric, raw_name, report_slug, denominator, unit, rows, current_variant (empty = none set),
suggested_variant (a guess from the words in the raw name and the denominator, for a human to confirm; empty when unclear).
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sqlite3
import sys
from collections import defaultdict
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from linklib import figures as fg  # noqa: E402

WORDS = re.compile(r"\b(?:new|expansion|upsell\w*|cross-?sell\w*|blended|net|gross|customer|logo|existing)\b", re.I)


class _Shim:
    def __init__(self, conn):
        self.conn = conn


def open_readonly(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{quote(path)}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def suggest(raw: str, denominator: str) -> str:
    """A guess for a human to confirm. Expansion words win, then "new customer"/"new logo", then "blended" (or a
    denominator of new plus expansion ARR); a bare "new" in a denominator ("$ S&M per $1 new ARR") is left unclear."""
    text = f"{raw} {denominator}"
    found = fg.detect_variants(text)
    if "expansion" in found and "new_customer" not in found:
        return "expansion"
    if "new_customer" in found and "expansion" not in found:
        return "new_customer"
    if "blended" in found or re.search(r"new\s+(?:plus|and|\+)\s+expansion", denominator or "", re.I):
        return "blended"
    return ""


def build(conn) -> list[list]:
    shim = _Shim(conn)
    idx = fg._load_metric_index(shim)
    fam = idx.get("fam")
    groups: dict = defaultdict(int)
    for r in conn.execute("SELECT report_slug, metric, denominator, unit, COUNT(*) AS n FROM benchmark_figures "
                          "GROUP BY report_slug, metric, denominator, unit"):
        if not WORDS.search(r["metric"] or ""):
            continue
        groups[(r["report_slug"], r["metric"], r["denominator"] or "", r["unit"] or "")] += r["n"]
    out = []
    for (slug, raw, den, unit), n in sorted(groups.items()):
        via, cans = fg.classify_metric_name(None, raw, idx, fam)
        if via == "none" or not cans:
            continue
        lc = raw.casefold()
        scoped = (idx.get("map_scoped") or {}).get((slug, lc)) or {}
        mapped = (idx.get("map_rows") or {}).get(lc) or {}
        current = scoped.get("variant") or (mapped.get("variant") if mapped.get("canonical") in cans else "") or ""
        out.append([" / ".join(cans), raw, slug, den, unit, n, current, "" if current else suggest(raw, den)])
    out.sort(key=lambda r: (r[0].casefold(), r[1].casefold(), r[2]))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True, help="absolute path to library.db (e.g. /data/library.db)")
    ap.add_argument("--out", required=True, help="TSV to write; must not exist")
    a = ap.parse_args(argv)
    if not os.path.isabs(a.db) or not os.path.isfile(a.db):
        print(f"--db must be an absolute path to an existing database: {a.db}", file=sys.stderr)
        return 2
    if os.path.exists(a.out):
        print(f"{a.out} already exists; choose a new file.", file=sys.stderr)
        return 2
    conn = open_readonly(a.db)
    try:
        rows = build(conn)
    finally:
        conn.close()
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["canonical_metric", "raw_name", "report_slug", "denominator", "unit", "rows", "current_variant", "suggested_variant"])
        w.writerows(rows)
    unset = [r for r in rows if not r[6]]
    print(f"{len(rows)} (metric, report, denominator) groups carry a variant word; {len(unset)} have no variant set. Wrote {a.out}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
