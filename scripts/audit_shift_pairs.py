#!/usr/bin/env python3
"""Read-only audit of the benchmark shift pairs: what moved when the pairing key moved from the printed metric
name (`name_key`, the pre-SV4 key) to the standard view (`figures.pair_key`, SV4).

For every registry metric it looks up every stored row of every edition (the app's own `find_figures`, so the rows
are the rows FP&A Buddy sees, standard-view stamp included), computes the shift pairs twice with the app's own
`compute_shifts` (once with the stamp removed, which is the old printed-name key, once with it), and marks each pair
GAINED (only under the new key), LOST (only under the old key) or UNCHANGED. It also counts the pairs and series that
SV3's same-cell conflict flag blocks (a report that prints two different values for the same cell).

Columns of shift_pairs.csv: metric, band, level, change, report_pair, from_value, to_value, line.
By default pairs are computed under the recency window a plain question gets (`--no-window` for the history view).
Also written: unpaired.csv (the reasons candidates produced no line, old and new, including "span under 9 months": a pair
whose two periods end less than MIN_SHIFT_SPAN_MONTHS (9) apart is dropped, SV4.1), denominator_splits.csv (every pair of
figures from two reports of one publisher that match on everything but the printed denominator, with both strings, their
denominator groups and a count, so the strings can be classified into the slice map's `denominator` dimension) and
summary.txt (printed too).

Strictly read-only: the database is opened with SQLite `mode=ro` plus `PRAGMA query_only` and the `Library` class
is never constructed (its constructor writes). `--db` must be an absolute path. The only files written are in
--out-dir, which must not exist or be empty.

Usage (production, over `railway ssh`):
    python -m scripts.audit_shift_pairs --db /data/library.db --out-dir /data/shift-pairs-audit-YYYY-MM-DD
"""
from __future__ import annotations

import argparse
import copy
import csv
import os
import sqlite3
import sys
from collections import Counter
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from linklib import figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402

TABLES = ("benchmark_reports", "benchmark_figures", "metric_registry", "metric_aliases", "metric_name_map")
CONFLICT_TEXT = "the report prints different values for the same figure"


class _Lib:
    """Just enough of `Library` for find_figures and compute_shifts, borrowing the real methods."""
    effective_report = staticmethod(Library.effective_report)
    list_benchmark_reports = Library.list_benchmark_reports
    shift_rules = Library.shift_rules

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn


def _die(msg: str) -> int:
    print(msg, file=sys.stderr)
    return 2


def open_readonly(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{quote(path)}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def _write_csv(out_dir: str, name: str, header: list[str], rows) -> None:
    with open(os.path.join(out_dir, name), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _pair_by_identity(sh: dict) -> tuple:
    """What makes two shift lines the same pair across the two runs: band, level and both endpoints (report, period,
    value). The printed metric name is left out on purpose: a renamed metric is the point of the comparison."""
    f, t = sh["from"], sh["to"]
    return ((sh.get("band") or "").casefold(), sh.get("level") or "", f.get("report_slug", ""), str(f.get("period", "")),
            str(f.get("value", "")), t.get("report_slug", ""), str(t.get("period", "")), str(t.get("value", "")))


def build(conn: sqlite3.Connection, out_dir: str, window: bool = True) -> str:
    lib = _Lib(conn)
    rules = lib.shift_rules()
    canon = [r[0] for r in conn.execute("SELECT canonical_metric FROM metric_registry ORDER BY canonical_metric")]
    pair_rows: list[tuple] = []
    unpaired_rows: list[tuple] = []
    totals = Counter()
    conflict_blocked = Counter()
    splits: Counter = Counter()
    for metric in canon:
        res = fg.find_figures(lib, metric, all_editions=True, limit=1_000_000, include_illustrative=False)
        rows = res["rows"]
        if not rows:
            continue
        if window:
            # the recency window a plain (not history) question gets: the newest actual year and the year before it
            wb = fg.period_window_bounds(rows)
            if wb:
                for r in rows:
                    r["shift_window"] = (wb["kept_from"], wb["anchor"])
        stack = fg.load_stack_rows(lib, rows)
        for sp in fg.denominator_blocked_pairs(rows):
            splits[(metric, sp["series"], sp["report_a"], sp["report_b"], sp["denominator_a"], sp["denominator_b"],
                    sp["group_a"], sp["group_b"])] += 1
        new = fg.compute_shifts(rows, rules, stack_rows=stack)
        old_rows = copy.deepcopy(rows)
        for r in old_rows:
            r.pop("std", None)
        old = fg.compute_shifts(old_rows, rules, stack_rows=stack)
        old_by = {_pair_by_identity(s): s for s in old["shifts"]}
        new_by = {_pair_by_identity(s): s for s in new["shifts"]}
        for k, s in new_by.items():
            kind = "unchanged" if k in old_by else "gained"
            totals[kind] += 1
            pair_rows.append((metric, s.get("band") or "", s.get("level") or "", kind, f"{s['from'].get('report_slug', '')} -> {s['to'].get('report_slug', '')}",
                              s["from"].get("value", ""), s["to"].get("value", ""), s["line"]))
        for k, s in old_by.items():
            if k not in new_by:
                totals["lost"] += 1
                pair_rows.append((metric, s.get("band") or "", s.get("level") or "", "lost", f"{s['from'].get('report_slug', '')} -> {s['to'].get('report_slug', '')}",
                                  s["from"].get("value", ""), s["to"].get("value", ""), s["line"]))
        for label, out in (("old", old), ("new", new)):
            for reason, n in sorted(out["unpaired"].items()):
                unpaired_rows.append((metric, label, reason, n))
            conflict_blocked[label] += sum(1 for x in out["skipped"] if CONFLICT_TEXT in x)
        totals["rows"] += len(rows)
        totals["metrics_with_rows"] += 1
    pair_rows.sort(key=lambda t: (t[3], t[0], t[1], t[2], t[4]))
    _write_csv(out_dir, "shift_pairs.csv", ["metric", "band", "level", "change", "report_pair", "from_value", "to_value", "line"], pair_rows)
    _write_csv(out_dir, "unpaired.csv", ["metric", "key", "reason", "count"], unpaired_rows)
    _write_csv(out_dir, "denominator_splits.csv",
               ["metric", "series", "report_a", "report_b", "denominator_a", "denominator_b", "group_a", "group_b", "count"],
               [k + (n,) for k, n in sorted(splits.items(), key=lambda kv: (-kv[1], kv[0]))])
    short = Counter()
    for _m, label, reason, n in unpaired_rows:
        if reason == fg.SPAN_UNDER_REASON:
            short[label] += n
    by_level: dict[str, Counter] = {}
    for _m, _b, lv, kind, *_rest in pair_rows:
        by_level.setdefault(lv or "(no level)", Counter())[kind] += 1
    lines = [
        "Shift pair audit (SV4, SV4.1): the standard-view key against the printed-name key",
        f"Registry metrics with stored rows: {totals['metrics_with_rows']} of {len(canon)}; rows looked at: {totals['rows']}",
        f"Pairs gained under the new key: {totals['gained']}",
        f"Pairs lost under the new key: {totals['lost']}",
        f"Pairs unchanged: {totals['unchanged']}",
        f"Cells a same-cell conflict blocks (the report prints two different values for one figure): "
        f"{conflict_blocked['new']} with the new key, {conflict_blocked['old']} with the old key",
        f"Pairs dropped for a span under {fg.MIN_SHIFT_SPAN_MONTHS} months: {short['new']} (not printed in answers)",
        f"Pairs of figures blocked only by the printed denominator: {sum(splits.values())} in {len(splits)} distinct string pairs "
        "(denominator_splits.csv)",
        "By level:",
    ]
    for lv in sorted(by_level):
        c = by_level[lv]
        lines.append(f"  {lv}: gained {c['gained']}, lost {c['lost']}, unchanged {c['unchanged']}")
    text = "\n".join(lines) + "\n"
    with open(os.path.join(out_dir, "summary.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    return text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", required=True, help="absolute path to library.db, e.g. /data/library.db")
    ap.add_argument("--out-dir", required=True, help="directory for the output files (must not exist or be empty)")
    ap.add_argument("--no-window", action="store_true",
                    help="pair as a history question does (earliest to latest edition); the default is the recency window "
                         "a plain question gets (the newest actual year and the year before it, compared about a year back)")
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
        os.makedirs(out_dir, exist_ok=True)
        print(build(conn, out_dir, window=not args.no_window), end="")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
