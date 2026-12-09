#!/usr/bin/env python3
"""Read-only audit: figures printed on a non-size basis (ACV, deal size, price point) that the standard view has NOT tagged.

A "What moves it" chart finds a report's split by `std.deal_size`, which a slice-map row stamps from the printed band string.
A report that prints a metric by ACV band but has no slice-map row for those bands is invisible to the chart. This lists, by
report, the figures banded on a non-size basis whose `std.deal_size` is empty, with the count and the printed band strings,
so the slice map can be completed.

Output: untagged_splits.csv (report_slug, source, report, rows, bands) and a summary (also printed). Strictly read-only: the
database is opened with SQLite `mode=ro` plus `PRAGMA query_only`, the `Library` class is never constructed, `--db` must be an
absolute path, and the only file written is in --out-dir, which must not exist or be empty.

Usage (production, over `railway ssh`):
    python -m scripts.audit_untagged_splits --db /data/library.db --out-dir /data/untagged-splits-YYYY-MM-DD
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from linklib import figures as fg  # noqa: E402
from linklib.standard_view import standard_view  # noqa: E402
from scripts.audit_benchmark_alignment import TABLES, _die, _Shim, _write_csv, open_readonly  # noqa: E402

# Bases whose band is a price or deal size (ACV, ARPA, a price tier, "other"). Employees and customer counts are not deal size.
SPLIT_BASES = frozenset({"acv", "arpa", "price", "other"})


def untagged_by_report(rows: list[dict]) -> dict:
    """{report_slug: {"source", "count", "bands"}} for rows on a deal-size-like basis with an empty std.deal_size. `rows` carry
    `std` (the standard-view stamp). Bands are the printed strings, smallest first."""
    out: dict = {}
    for r in rows:
        if fg._basis_key(r.get("band_basis")) not in SPLIT_BASES or (r.get("std") or {}).get("deal_size"):
            continue
        d = out.setdefault(r.get("report_slug"), {"source": r.get("source") or "", "count": 0, "bands": set()})
        d["count"] += 1
        if str(r.get("band") or "").strip():
            d["bands"].add(str(r["band"]).strip())
    for d in out.values():
        d["bands"] = sorted(d["bands"], key=fg.band_sort_key)
    return out


def build(conn, out_dir: str) -> str:
    shim = _Shim(conn)
    idx = fg._load_metric_index(shim)
    rows = [dict(r) for r in conn.execute("SELECT * FROM benchmark_figures ORDER BY id")]
    for r in rows:
        r["std"] = standard_view(r, idx)
    names = {x["report_slug"]: x["report"] for x in (dict(r) for r in conn.execute("SELECT report_slug, report FROM benchmark_reports"))}
    found = untagged_by_report(rows)
    table = [(slug, d["source"], names.get(slug, ""), d["count"], "; ".join(d["bands"])) for slug, d in sorted(found.items())]
    os.makedirs(out_dir, exist_ok=True)
    _write_csv(out_dir, "untagged_splits.csv", ["report_slug", "source", "report", "rows", "bands"], table)
    lines = [f"Reports with figures on an ACV, deal-size or price-point basis and no std.deal_size: {len(table)}",
             f"Figures: {sum(t[3] for t in table)}"]
    lines += [f"  {t[0]}: {t[3]} rows; {t[4]}" for t in table]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", required=True, help="absolute path to library.db, e.g. /data/library.db")
    ap.add_argument("--out-dir", required=True, help="directory for the output file (must not exist or be empty)")
    args = ap.parse_args(argv)
    if not os.path.isabs(args.db):
        return _die(f"--db must be an absolute path (got {args.db!r}); use /data/library.db in production.")
    if not os.path.isfile(args.db):
        return _die(f"Database file not found at {args.db}. Nothing was created.")
    out_dir = os.path.abspath(args.out_dir)
    if os.path.exists(out_dir) and (not os.path.isdir(out_dir) or os.listdir(out_dir)):
        return _die(f"Output directory {out_dir} is not empty (or not a directory). Name a new or empty one.")
    conn = open_readonly(args.db)
    try:
        have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = [t for t in TABLES if t not in have]
        if missing:
            return _die("This database has no benchmark figure tables (missing: " + ", ".join(missing) + ").")
        print(build(conn, out_dir), end="")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
