#!/usr/bin/env python3
"""Read-only audit of the benchmark figures: the counts the MCP cannot return.

Answers, in files you can paste or upload: how many rows, which raw metric strings
exist and whether each resolves to a canonical metric, which denominators, statistics,
units, `read_from` values and bands are stored, which bands the parser cannot place,
which reports hold duplicate or conflicting cells (and which cells, in conflicts.csv), and which editions exist per report
family. Run it after each ingest.

It uses the app's own functions (`linklib.figures`: resolve_metric, parse_band,
_family, denominator_basis, is_illustrative, dedupe_cells), so what it reports is what
FP&A Buddy would do. Rows from worked examples (is_illustrative) are left out of every
count; how many there are is reported in summary.txt.

Strictly read-only: the database is opened with SQLite `mode=ro` plus
`PRAGMA query_only`, only benchmark_*, metric_*, slice_map tables are read, and the only files
written are the output files in --out-dir (which must not exist or be empty).
`--db` must be an absolute path (a relative one silently resolves against whatever
directory the shell is in).

Usage (production, over `railway ssh`):
    python -m scripts.audit_benchmark_alignment --db /data/library.db --out-dir /data/alignment-audit-sv2

Files written: metrics.csv (raw, raw_lower, name_key, resolved_by, canonical, rows, reports, unit_top,
denominator_top, three samples), canonical.csv, denominators.csv, statistics.csv,
read_from.csv, units.csv, band_basis.csv, bands.csv, duplicates.csv, conflicts.csv (one row
per conflicting cell: the cell key, then the figure ids, values, pages and read_from of the rows
that disagree), editions.csv, level_direction.csv (E5: per metric and statistic, the rows whose pulse level changed once percentiles follow direction), standard_view.csv (per report: rows, stamped, residue, conflicts, percentile_kept, pct_stamped, up to 5 residue
and 3 conflict samples, then rows with a size bucket, straddling, with any slice, folded, from_profile = rows carrying a tag inherited from the report's profile), segments.csv (every distinct
stored segment string: rows, reports, top 3 reports, 3 samples; the input to slice-map batches; bands.csv also gains a
size_bucket column), summary.txt (the same text is printed to stdout).
"""
from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from linklib import figures as fg  # noqa: E402
from linklib.standard_view import standard_view  # noqa: E402
from linklib.standard_slices import size_bucket  # noqa: E402
from linklib.standard_slices import LEVELS as ss_levels  # noqa: E402

TABLES = ("benchmark_reports", "benchmark_figures", "metric_registry", "metric_aliases", "metric_name_map")
TOP_DENOMINATOR_METRICS = 40


class _Shim:
    """linklib.figures only reaches for `.conn`; this keeps the script off the Library
    class, whose constructor can write (migrations, seeding)."""

    def __init__(self, conn):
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


def _parsed_text(band) -> str:
    p = fg.parse_band(band)
    if p is None:
        return ""
    return ", ".join(f"{k}={'inf' if v == float('inf') else (int(v) if isinstance(v, float) and v == int(v) else v)}"
                     for k, v in p.items())


def _join(vals, limit=None) -> str:
    s = ";".join(sorted(v for v in vals if v))
    return s[:limit] if limit else s


def build(conn: sqlite3.Connection, out_dir: str) -> str:
    shim = _Shim(conn)
    idx = fg._load_metric_index(shim)
    all_rows = [dict(r) for r in conn.execute("SELECT * FROM benchmark_figures ORDER BY id")]
    for r in all_rows:
        r["figure_key"] = r["id"]
        r["gaps"] = []
    illustrative = [r for r in all_rows if fg.is_illustrative(r)]
    rows = [r for r in all_rows if not fg.is_illustrative(r)]

    # --- name_map_reach.csv (A10): rows a report-scoped name-map row makes findable under its canonical metric.
    # "before" is the old candidate rule (known names plus stored names of the same name_key family); a scoped
    # row whose stored name that rule already reached adds nothing. "mapped_away" counts rows a scoped row sends
    # to a metric other than the one a name would otherwise reach.
    reach: dict[str, list[int]] = {}
    reach_rows = []
    for (slug, raw), ent in sorted(idx.get("map_scoped", {}).items()):
        canon = ent["canonical"]
        names = fg._names_for(idx, canon)
        keys = {k for k in (fg.name_key(n) for n in names) if k}
        reached = raw in names or (fg.name_key(raw) in keys)
        n = sum(1 for r in all_rows if r["report_slug"] == slug and fg._lc(r["metric"] or "") == raw)
        new = 0 if reached else n
        tot = reach.setdefault(canon, [0, 0])
        tot[0] += new
        tot[1] += n
        reach_rows.append((canon, slug, raw, n, new))
    _write_csv(out_dir, "name_map_reach.csv", ["canonical_metric", "report_slug", "raw_name", "rows", "newly_reachable"],
               reach_rows)
    scoped_new = sum(v[0] for v in reach.values())

    # --- metrics.csv: one row per raw metric string -------------------------------------
    by_metric: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_metric[r["metric"]].append(r)
    fam = fg.family_index(idx)
    resolved: dict[str, tuple[str, list[str]]] = {m: fg.classify_metric_name(shim, m, idx, fam) for m in by_metric}
    metric_out = []
    for m, rs in by_metric.items():
        via, cans = resolved[m]
        to = (";".join(cans) if via != "ambiguous_alias" else "ambiguous:" + ";".join(cans)) if cans else ""
        top = lambda col: Counter(x[col] for x in rs).most_common(1)[0][0]
        samples = [f"{x['report_slug']} | {x['band']} | {x['statistic']} | {x['denominator']} | {x['value']}"
                   for x in sorted(rs, key=lambda x: x["id"])[:3]]
        samples += [""] * (3 - len(samples))
        key = " ".join(sorted(fg.name_key(m)))
        metric_out.append((m, m.strip().casefold(), key, via, to, len(rs), len({x["report_slug"] for x in rs}),
                           top("unit"), top("denominator"), *samples))
    metric_out.sort(key=lambda t: (-t[5], t[0]))
    _write_csv(out_dir, "metrics.csv",
               ["raw", "raw_lower", "name_key", "resolved_by", "canonical", "rows", "reports", "unit_top",
                "denominator_top", "sample_1", "sample_2", "sample_3"], metric_out)

    # --- canonical.csv: one row per registry metric (an ambiguous string counts under every owner)
    owners: dict[str, list[str]] = defaultdict(list)       # canonical -> raw strings
    for m, (_via, cans) in resolved.items():
        for c in cans:
            owners[c].append(m)
    canon_out = []
    for c in sorted(idx["canon"].values()):
        raws = owners.get(c, [])
        rs = [r for m in raws for r in by_metric[m]]
        n_alias = sum(1 for owners_ in idx["claims"].values() if c in owners_)
        canon_out.append((c, len(raws), len({r["report_slug"] for r in rs}), len(rs), n_alias))
    _write_csv(out_dir, "canonical.csv", ["canonical_metric", "raw_strings", "reports", "rows", "aliases"], canon_out)

    # --- denominators.csv: the 40 canonical metrics with the most rows -------------------
    top = sorted(canon_out, key=lambda t: (-t[3], t[0]))[:TOP_DENOMINATOR_METRICS]
    den_out = []
    for c, _raws, _reps, nrows, _al in top:
        if not nrows:
            continue
        groups: dict[str, list[dict]] = defaultdict(list)
        for m in owners[c]:
            for r in by_metric[m]:
                groups[r["denominator"]].append(r)
        for d, rs in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            den_out.append([c, d, len(rs), len({x["report_slug"] for x in rs}), fg.denominator_basis(d)])
    # group and tier (what pairing sees): a string alone in its group, or empty / "not stated", is "own"; a group of
    # several raw strings is "mechanical" (formatting only) unless a tier-2 synonym joined it ("synonym").
    members: dict[tuple, set] = defaultdict(set)
    for row in den_out:
        members[(row[0], fg.denominator_group(row[1])[0])].add(row[1])
    for row in den_out:
        g, tier = fg.denominator_group(row[1])
        if tier != "synonym":
            tier = "own" if tier == "own" or len(members[(row[0], g)]) == 1 else "mechanical"
        row += [g or "(empty)", tier]
    den_out = [tuple(r) for r in den_out]
    den_out.sort(key=lambda t: (t[0], -t[2]))
    _write_csv(out_dir, "denominators.csv", ["canonical_metric", "denominator", "rows", "reports", "basis", "group", "tier"], den_out)

    # --- plain value counts ----------------------------------------------------------------
    for col, fname in (("statistic", "statistics.csv"), ("read_from", "read_from.csv"),
                       ("unit", "units.csv"), ("band_basis", "band_basis.csv")):
        cnt = Counter(r[col] for r in rows)
        _write_csv(out_dir, fname, ["value", "rows"], sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0])))

    # --- bands.csv ---------------------------------------------------------------------------
    by_band: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_band[r["band"]].append(r)
    band_out = []
    for b, rs in by_band.items():
        placed = fg.parse_band(b) is not None
        # size_bucket: the standard company-size bucket for this band on its size bases ("" when the band is
        # a non-size basis, or straddles buckets; the buckets a straddling band touches follow in brackets).
        bk = [size_bucket(b, x["band_basis"]) for x in rs]
        kinds = Counter((bucket, tuple(adj)) for bucket, adj in bk)
        bucket, adj = kinds.most_common(1)[0][0]
        band_out.append((b, len(rs), len({x["report_slug"] for x in rs}),
                         _join({x["source"] for x in rs}, 120), _parsed_text(b), "yes" if placed else "no",
                         _join({x["band_basis"] for x in rs}),
                         bucket + (f"[{'|'.join(adj)}]" if adj else "")))
    band_out.sort(key=lambda t: (-t[1], t[0]))
    _write_csv(out_dir, "bands.csv",
               ["band", "rows", "reports", "sources", "parsed", "placed", "band_basis_values", "size_bucket"], band_out)
    # One count per distinct band: fits one bucket, straddles (or is open below the top bucket), or is
    # unparseable / on a non-size basis (no size bucket is ever given to those).
    bucket_counts = {"one": 0, "straddle": 0, "none": 0}
    for t in band_out:
        if t[7] and "[" not in t[7]:
            bucket_counts["one"] += 1
        elif "[" in t[7]:
            bucket_counts["straddle"] += 1
        else:
            bucket_counts["none"] += 1

    # --- segments.csv: every distinct stored segment string, so slice-map batches can be classified.
    by_seg: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_seg[r["segment"]].append(r)
    seg_out = []
    for seg, rs in by_seg.items():
        slugs = Counter(x["report_slug"] for x in rs)
        top3 = ";".join(f"{sl} ({n})" for sl, n in sorted(slugs.items(), key=lambda kv: (-kv[1], kv[0]))[:3])
        samples = [f"{x['report_slug']} | {x['metric']} | {x['band']} | {x['statistic']} | {x['value']}"
                   for x in sorted(rs, key=lambda x: x["id"])[:3]]
        samples += [""] * (3 - len(samples))
        seg_out.append((seg, len(rs), len(slugs), top3, *samples))
    seg_out.sort(key=lambda t: (-t[1], t[0]))
    _write_csv(out_dir, "segments.csv",
               ["segment", "rows", "reports", "top_reports", "sample_1", "sample_2", "sample_3"], seg_out)

    # --- duplicates.csv: find_figures collapses with figures.dedupe_cells, whose cell key is
    # (report, data_period, band_basis, band, segment, metric, denominator, statistic, unit);
    # the same cell + the same value is an exact duplicate, the same cell + a different value
    # is a conflict. The function itself is called, so the key cannot drift.
    by_report: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_report[r["report_slug"]].append(r)
    dup_out = []
    for slug in sorted(by_report):
        rs = by_report[slug]
        _kept, removed, conflicts = fg.dedupe_cells([dict(r, gaps=[]) for r in rs])
        dup_out.append((slug, len(rs), removed, conflicts))
    _write_csv(out_dir, "duplicates.csv",
               ["report_slug", "rows", "exact_duplicate_cells", "conflicting_cells"], dup_out)

    # --- conflicts.csv: every conflicting cell (same cell key, different values), so each can be
    # checked against the report. One row per cell; figure_ids, values, pages and read_from are
    # ";"-joined in the same order (lowest figure id first). Same cell key as dedupe_cells.
    conf_out = []
    for slug in sorted(by_report):
        for grp in fg.cell_conflicts([dict(r, gaps=[]) for r in by_report[slug]]):
            grp = sorted(grp, key=lambda x: x["id"])
            f = grp[0]
            conf_out.append((slug, f["data_period"], f["band_basis"], f["band"], f["segment"], f["metric"],
                             f["denominator"], f["statistic"], f["unit"], len(grp),
                             ";".join(str(g["id"]) for g in grp), ";".join(str(g["value"]) for g in grp),
                             ";".join(str(g["page"]) for g in grp), ";".join(str(g["read_from"]) for g in grp)))
    _write_csv(out_dir, "conflicts.csv",
               ["report_slug", "data_period", "band_basis", "band", "segment", "metric", "denominator",
                "statistic", "unit", "differing_rows", "figure_ids", "values", "pages", "read_from"], conf_out)

    # --- editions.csv: effective names (an admin override wins, as in the app) --------------
    ed_out = []
    for rep in conn.execute("SELECT * FROM benchmark_reports"):
        rep = dict(rep)
        src = rep.get("source_override") or rep["source"]
        name = rep.get("report_override") or rep["report"]
        year = rep.get("year_override") or rep["report_year"]
        fam = fg._family({"source": src, "report": name, "series_override": rep.get("series_override") or ""})
        ed_out.append((rep["report_slug"], src, name, year, fg.family_label(fam),
                       len(by_report.get(rep["report_slug"], [])), rep["loaded_at"]))
    ed_out.sort(key=lambda t: (t[4], t[3], t[0]))
    _write_csv(out_dir, "editions.csv",
               ["report_slug", "source", "report", "report_year", "family", "rows", "loaded_at"], ed_out)

    # --- standard_view.csv: per report, how many rows the standard view stamps with a registry metric
    # (std.metric non-empty), how many are residue (no single metric: none or ambiguous), and how many
    # carry a name-map statistic conflict. The same function find_figures stamps rows with.
    sv_out = []
    sv_tot = {"rows": 0, "stamped": 0, "residue": 0, "conflicts": 0, "kept": 0,
              "bucketed": 0, "straddling": 0, "sliced": 0, "folded": 0}
    scoped_rows = 0
    level_changed: Counter = Counter()      # E5: rows whose pulse level changed when percentiles started following direction
    for slug in sorted(by_report):
        rs = by_report[slug]
        res_names: Counter = Counter()
        conf_rows: list[tuple[str, str]] = []
        stamped = conflicts = kept = 0
        bucketed = straddling = sliced = folded = profiled = 0
        for r in rs:
            sv = standard_view(r, idx)
            if sv["statistic_note"] == "percentile_kept":
                kept += 1
            if sv["level"] != ss_levels.get(sv["statistic"], ""):
                level_changed[(sv["metric"] or r["metric"], sv["statistic"], ss_levels.get(sv["statistic"], ""), sv["level"])] += 1
            if sv["size_bucket"]:
                bucketed += 1
            elif sv["size_adjacent"]:
                straddling += 1
            if any(sv[d] for d in fg.SLICE_DIMENSIONS if d != "cohort") or sv["cohort"]:
                sliced += 1
            if sv["folded_from"]:
                folded += 1
            if sv.get("from_profile"):
                profiled += 1          # SV4.2: a tag inherited from the report's profile, not printed on the row
            if sv["scope"] == "report":
                scoped_rows += 1
            if sv["metric"]:
                stamped += 1
            else:
                res_names[r["metric"]] += 1
            if sv["conflict"]:
                conflicts += 1
                conf_rows.append((r["metric"], sv["conflict"]))
        residue = len(rs) - stamped
        top_res = [f"{m} ({n})" for m, n in sorted(res_names.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
        top_conf = [f"{m} | {c}" for m, c in conf_rows[:3]]
        sv_out.append((slug, len(rs), stamped, residue, conflicts, kept,
                       f"{100.0 * stamped / len(rs):.1f}" if rs else "0.0", ";".join(top_res), ";".join(top_conf),
                       bucketed, straddling, sliced, folded, profiled))
        for k, v in (("rows", len(rs)), ("stamped", stamped), ("residue", residue), ("conflicts", conflicts), ("kept", kept),
                     ("bucketed", bucketed), ("straddling", straddling), ("sliced", sliced), ("folded", folded)):
            sv_tot[k] += v
    sv_out.sort(key=lambda t: (-t[3], t[0]))
    _write_csv(out_dir, "level_direction.csv", ["metric", "statistic", "old_level", "new_level", "rows"],
               [(m, s, o, n, c) for (m, s, o, n), c in sorted(level_changed.items(), key=lambda kv: (-kv[1], kv[0]))])
    _write_csv(out_dir, "standard_view.csv",
               ["report_slug", "rows", "stamped", "residue", "conflicts", "percentile_kept", "pct_stamped",
                "residue_samples", "conflict_samples", "with_size_bucket", "straddling", "with_any_slice",
                "folded", "from_profile"], sv_out)

    # --- summary.txt ------------------------------------------------------------------------
    L = ["Benchmark alignment audit (read-only)"]
    L.append("Table rows: " + ", ".join(
        f"{t}={conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]}" for t in TABLES))
    L.append(f"Figure rows counted: {len(rows)} (illustrative rows left out: {len(illustrative)})")
    distinct = ", ".join(f"{c}={len({r[c] for r in rows})}" for c in
                         ("metric", "denominator", "statistic", "unit", "read_from", "band", "band_basis",
                          "segment", "data_period"))
    L.append("Distinct values: " + distinct)
    unresolved = [t for t in metric_out if t[3] == "none"]
    ambiguous = [t for t in metric_out if t[3] == "ambiguous_alias"]
    by_via = Counter(t[3] for t in metric_out)
    exact_phrase_unresolved = [t for t in metric_out if t[3] in ("none", "name_key_family")]
    L.append(f"Metric strings: {len(metric_out)}; do not resolve (resolved_by none): {len(unresolved)} "
             f"({sum(t[5] for t in unresolved)} rows); ambiguous: {len(ambiguous)} ({sum(t[5] for t in ambiguous)} rows)")
    L.append("Resolved by: " + ", ".join(f"{v}={by_via.get(v, 0)}" for v in fg.RESOLVED_BY))
    L.append(f"Old exact-phrase count (none + name_key_family, what the audit used to call unresolved): "
             f"{len(exact_phrase_unresolved)} ({sum(t[5] for t in exact_phrase_unresolved)} rows)")
    unplaced = [t for t in band_out if t[5] == "no"]
    L.append(f"Bands: {len(band_out)}; unplaced: {len(unplaced)} ({sum(t[1] for t in unplaced)} rows)")
    L.append(f"Reports: {len(ed_out)}; duplicate rows: {sum(t[2] for t in dup_out)}; "
             f"conflicting cells: {sum(t[3] for t in dup_out)}")
    L.append(f"Standard view: stamped {sv_tot['stamped']}, residue {sv_tot['residue']}, conflicts {sv_tot['conflicts']} "
             f"(of {sv_tot['rows']} rows)")
    L.append(f"Standard view p75/p25 kept as percentiles (report also prints p90 or p10): {sv_tot['kept']} rows")
    L.append(f"Bands by size bucket (distinct bands): fit one bucket {bucket_counts['one']}, straddle or open "
             f"{bucket_counts['straddle']}, no size bucket (unparseable or non-size basis) {bucket_counts['none']}")
    L.append(f"Standard view rows: with a size bucket {sv_tot['bucketed']}, straddling {sv_tot['straddling']}, "
             f"with any slice {sv_tot['sliced']}, folded {sv_tot['folded']}; "
             f"resolved by a report-scoped name-map row {scoped_rows}")
    L.append(f"Report-scoped name-map rows make {scoped_new} stored rows newly findable (A10), by canonical metric:")
    for c, (new, n) in sorted(reach.items(), key=lambda kv: -kv[1][0]):
        L.append(f"  {new:>6} new of {n:>6} mapped  {c}")
    L.append("Ten largest unresolved metric strings (rows):")
    for t in unresolved[:10]:
        L.append(f"  {t[5]:>6}  {t[0]}")
    if not unresolved:
        L.append("  none")
    L.append("Files: metrics, canonical, denominators, statistics, read_from, units, band_basis, bands, "
             "duplicates, conflicts, editions, standard_view, segments, name_map_reach (.csv)")
    L.append(f"Output folder: {os.path.abspath(out_dir)}")
    L.append("Reminder: /tmp output is lost at the next deploy; copy the files off the container before then.")
    text = "\n".join(L) + "\n"
    with open(os.path.join(out_dir, "summary.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    return text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", required=True, help="absolute path to library.db, e.g. /data/library.db")
    ap.add_argument("--out-dir", required=True, help="directory for the output files (must not exist or be empty)")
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
        print(build(conn, out_dir), end="")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
