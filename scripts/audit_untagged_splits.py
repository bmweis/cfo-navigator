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
    python -m scripts.audit_untagged_splits --db /data/library.db --out-dir /data/untagged-ownership-YYYY-MM-DD --dimension ownership
    python -m scripts.audit_untagged_splits --db /data/library.db --out-dir /data/untagged-ownership-detail-YYYY-MM-DD --dimension ownership_detail
    python -m scripts.audit_untagged_splits --db /data/library.db --out-dir /data/untagged-stage-YYYY-MM-DD --dimension stage
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from linklib import drivers as dv  # noqa: E402
from linklib import figures as fg  # noqa: E402
from linklib.standard_view import standard_view  # noqa: E402
from scripts.audit_benchmark_alignment import TABLES, _die, _Shim, _write_csv, open_readonly  # noqa: E402

# Bases whose band is a price or deal size (ACV, ARPA, a price tier, "other"). Employees and customer counts are not deal size.
SPLIT_BASES = frozenset({"acv", "arpa", "price", "other"})


# Strings that carry a motion word but are not a sales motion (a production dump of 727 strings, 2026-12-10): hybrid or usage
# pricing, a licensing or delivery model, a mixed team, a target customer, field marketing, an inside-sales representative.
NOT_MOTION = re.compile(
    r"hybrid\s+pricing|subscription\s*(?:\+|plus)\s*usage|licensing\s+model|delivery\s+mode|multi-?cloud|mixed\s+team|"
    r"target\s+customer|field\s+marketing|department\s*:\s*field\s+marketing|inside\s+sales\s+representative|zero-?based", re.I)


def _motion_text_hits(r: dict):
    """The (kind, printed text) of the row's segment and, on a non-size basis, band that read like a sales motion."""
    texts = [r.get("segment")]
    if not fg.size_basis_comparable(r.get("band_basis")):
        texts.append(r.get("band"))
    return [str(t) for t in texts if t and dv.MOTION_PRINTED.search(str(t))]


def _motion_unstamped(r: dict) -> bool:
    """A row whose printed band (on a non-size basis) or segment reads like a sales motion and has no std.motion, and is not one
    of the known non-motion forms."""
    if (r.get("std") or {}).get("motion"):
        return False
    return bool(_motion_text_hits(r)) and not NOT_MOTION.search(" ".join(str(r.get(k) or "") for k in ("band", "segment")))


def _motion_matched_excluded(r: dict) -> bool:
    return not (r.get("std") or {}).get("motion") and bool(_motion_text_hits(r)) and bool(NOT_MOTION.search(" ".join(str(r.get(k) or "") for k in ("band", "segment"))))


def motion_excluded_count(rows: list[dict]) -> int:
    """Rows that matched the motion pattern but are a known non-motion form (shown on their own summary line)."""
    return sum(1 for r in rows if _motion_matched_excluded(r))


# Ownership and stage (2026-12-13). Printed segment strings that name an ownership or stage group, the forms the reports use:
# KeyBanc's "VC", "Minority / Growth", "PE / Control", "Bootstrapped"; Benchmarkit's "VC backed"; SaaS Capital's "Equity-backed";
# "Independent"; "Late stage", "Pre-IPO". A string that matches and whose std value is empty is untagged. Public is not
# here: it is the cohort (and ownership public follows it).
OWNERSHIP_PRINTED = re.compile(
    r"\bvc\b|\bventure\b|\bpe\b|private\s+equity|equity[\s-]*backed|investor[\s-]*backed|\bminority\b|growth\s+equity|"
    r"\bbootstrap\w*|\bindependent\b|self[\s-]*funded|founder[\s-]*funded|\bsponsor[\s-]*backed|\bcontrol\b", re.I)
OWNERSHIP_DETAIL_PRINTED = re.compile(r"\bvc\b|\bventure\b|\bpe\b|private\s+equity|\bsponsor[\s-]*backed", re.I)
STAGE_PRINTED = re.compile(
    r"\b(?:early|growth|late|seed|pre[\s-]*seed)[\s-]*stage\b|\bpre[\s-]*ipo\b|\bseries\s+[a-f]\b|\bpre[\s-]*revenue\b", re.I)
PRINTED = {"ownership": OWNERSHIP_PRINTED, "ownership_detail": OWNERSHIP_DETAIL_PRINTED, "stage": STAGE_PRINTED}


def _slice_hit(r: dict, dimension: str):
    """The printed segment (or non-size band) string that reads like this ownership or stage dimension while the standard view
    has no value for it, else ""."""
    if (r.get("std") or {}).get(dimension):
        return ""
    texts = [r.get("segment")]
    if not fg.size_basis_comparable(r.get("band_basis")):
        texts.append(r.get("band"))
    for t in texts:
        if t and PRINTED[dimension].search(str(t)):
            return " ".join(str(t).split())
    return ""


def untagged_by_report(rows: list[dict], dimension: str = "deal_size") -> dict:
    """{report_slug: {"source", "count", "bands"}} for rows with an empty std stamp on `dimension`. For deal_size: rows on a
    deal-size-like basis (ACV, ARPA, price, other) with an empty std.deal_size. For motion: rows whose printed band (non-size
    basis) or segment matches the motion pattern in drivers.py and whose std.motion is empty. `rows` carry `std` (the
    standard-view stamp). Bands are the printed strings (the band, or the segment when only the segment reads as a motion),
    smallest first."""
    out: dict = {}
    for r in rows:
        if dimension in PRINTED:
            shown = _slice_hit(r, dimension)
            if not shown:
                continue
            d = out.setdefault(r.get("report_slug"), {"source": r.get("source") or "", "count": 0, "bands": set()})
            d["count"] += 1
            d["bands"].add(shown)
            continue
        if dimension == "motion":
            if not _motion_unstamped(r):
                continue
            shown = r.get("band") if (not fg.size_basis_comparable(r.get("band_basis")) and dv.MOTION_PRINTED.search(str(r.get("band") or ""))) else r.get("segment")
            r = dict(r, band=shown)
        elif fg._basis_key(r.get("band_basis")) not in SPLIT_BASES or (r.get("std") or {}).get("deal_size"):
            continue
        d = out.setdefault(r.get("report_slug"), {"source": r.get("source") or "", "count": 0, "bands": set()})
        d["count"] += 1
        if str(r.get("band") or "").strip():
            d["bands"].add(str(r["band"]).strip())
    for d in out.values():
        d["bands"] = sorted(d["bands"], key=(lambda b: b.lower()) if dimension in PRINTED else fg.band_sort_key)
    return out


def build(conn, out_dir: str, dimension: str = "deal_size") -> str:
    shim = _Shim(conn)
    idx = fg._load_metric_index(shim)
    rows = [dict(r) for r in conn.execute("SELECT * FROM benchmark_figures ORDER BY id")]
    for r in rows:
        r["std"] = standard_view(r, idx)
    names = {x["report_slug"]: x["report"] for x in (dict(r) for r in conn.execute("SELECT report_slug, report FROM benchmark_reports"))}
    found = untagged_by_report(rows, dimension)
    table = [(slug, d["source"], names.get(slug, ""), d["count"], "; ".join(d["bands"])) for slug, d in sorted(found.items())]
    os.makedirs(out_dir, exist_ok=True)
    _write_csv(out_dir, "untagged_splits.csv", ["report_slug", "source", "report", "rows", "bands"], table)
    what = ("a printed sales motion and no std.motion" if dimension == "motion"
            else f"a printed ownership or stage group and no std.{dimension}" if dimension in PRINTED
            else "an ACV, deal-size or price-point basis and no std.deal_size")
    lines = [f"Reports with figures on {what}: {len(table)}",
             f"Figures: {sum(t[3] for t in table)}"]
    if dimension == "motion":
        lines.append(f"Matched the motion pattern but excluded as not a sales motion (hybrid pricing, licensing or delivery model, "
                     f"mixed team, target customer, field marketing, inside sales representative, zero-based): {motion_excluded_count(rows)} figures")
    lines += [f"  {t[0]}: {t[3]} rows; {t[4]}" for t in table]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", required=True, help="absolute path to library.db, e.g. /data/library.db")
    ap.add_argument("--out-dir", required=True, help="directory for the output file (must not exist or be empty)")
    ap.add_argument("--dimension", choices=("deal_size", "motion", "ownership", "ownership_detail", "stage"), default="deal_size",
                    help="deal_size (default): ACV-like bands with no std.deal_size; motion: printed sales-motion strings with no std.motion; "
                         "ownership, ownership_detail, stage: printed ownership or stage groups (VC, Equity-backed, Late stage...) with no std value")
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
        print(build(conn, out_dir, args.dimension), end="")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
