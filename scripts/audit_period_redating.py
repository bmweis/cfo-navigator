#!/usr/bin/env python3
"""Read-only list of the stored `data_period` strings whose year or month reading changed when `figures.period_end_year`
began taking the numerically latest year named, not the last one printed (round 16: "LTM to Jan-Feb 2026 submission
(about CY2025)" is February 2026, not February 2025).

For every distinct data_period in benchmark_figures it computes the end month under the old rule (last year printed) and
the new one (`figures.period_end_month`) and prints each string that differs, with its row count and the reports using it.
Opens the database with SQLite mode=ro (the Library class is never constructed). `--db` must be an absolute path.

Usage (production, over `railway ssh`):
    python -m scripts.audit_period_redating --db /data/library.db
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from linklib import figures as fg  # noqa: E402


def old_end_year(period) -> int | None:
    text = str(period or "")
    hits = [(m.start(), int(m.group())) for m in fg._PE_YEAR4.finditer(text)]
    hits += [(m.start(), 2000 + int(m.group(1))) for m in fg._PE_YEAR2.finditer(text)]
    if hits:
        return max(hits)[1]
    y = fg._year_num(text)
    return y if y > 0 else None


def label(ym: int | None) -> str:
    return "none" if ym is None else f"{ym // 12}-{ym % 12 or 12:02d}" if ym % 12 else f"{ym // 12 - 1}-12"


def redated(periods) -> list[tuple[str, str, str]]:
    out = []
    for p in sorted(set(periods)):
        oy, ny = old_end_year(p), fg.period_end_year(p)
        if oy == ny:
            continue
        nm = fg.period_end_month(p)
        om = None if oy is None else (nm - (ny - oy) * 12 if nm is not None else None)
        out.append((p, label(om), label(nm)))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", required=True)
    a = ap.parse_args(argv)
    if not os.path.isabs(a.db) or not os.path.exists(a.db):
        print("--db must be the absolute path of an existing database, e.g. /data/library.db")
        return 2
    con = sqlite3.connect(f"file:{quote(a.db)}?mode=ro", uri=True)
    con.execute("PRAGMA query_only=1")
    rows = con.execute("SELECT data_period, COUNT(*), GROUP_CONCAT(DISTINCT report_slug) FROM benchmark_figures GROUP BY data_period").fetchall()
    info = {p: (n, s) for p, n, s in rows}
    ch = redated(info)
    print(f"{len(info)} distinct data_period strings; {len(ch)} re-dated")
    for p, o, n in ch:
        print(f"{p!r}\told {o}\tnew {n}\t{info[p][0]} rows\t{info[p][1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
