"""Standard view, SV2 (2026-11): slices, size bucket, metric folds and the pulse level.

Everything here is a read-time mapping. A stored figure, its value and its printed labels are never
rewritten; a map edit takes effect on the next lookup. Nothing reads these fields yet (consumers start
in SV3); `standard_view` stamps them on each row.

- slice_map: one row per (dimension, raw string, optional report) -> a standard value. The raw string
  is a segment, a non-size band or a denominator (see SOURCES). Loaded from one TSV.
- size_bucket: a company-size band placed in one of six buckets, or left unplaced with the buckets it
  touches. Never forced.
- metric_fold: a registry canonical that is a form or variant of another standard metric (Gross Dollar
  Churn is the churn form of Gross Dollar Retention). Applied after the row's own canonical resolves.
- level: the pulse level of a statistic (p90 elite ... p10 lagging).

Pure functions plus plan/export helpers that take an open Library (`lib.conn`).
"""
from __future__ import annotations

import re
import sqlite3

from . import figures as fg

STATUSES = ("safe", "keep_separate", "decision")
SLICE_HEADER = ("dimension", "raw_name", "std_value", "status")
FOLD_HEADER = ("from_metric", "to_metric", "form", "variant")

# Which stored string each dimension reads. A non-size band is a band whose band_basis is not ARR or revenue.
SOURCES = {
    "market": ("segment",), "pricing": ("segment",), "stage": ("segment",), "cohort": ("segment",),
    "ownership": ("segment",), "ownership_detail": ("segment",),
    "ai_role": ("segment",), "entity": ("segment",), "motion": ("segment", "band"), "business_type": ("segment",),
    "employees": ("band", "segment"), "deal_size": ("band",), "rate_period": ("denominator",), "denominator": ("denominator",),
}

# --- size bucket -----------------------------------------------------------------------------------

_INF = float("inf")
SIZE_BUCKETS = (("<$1M", 0.0, 1e6), ("$1-5M", 1e6, 5e6), ("$5-20M", 5e6, 20e6), ("$20-50M", 20e6, 50e6),
                ("$50-100M", 50e6, 100e6), ("$100M+", 100e6, _INF))


def size_bucket(band, band_basis="") -> tuple[str, list[str]]:
    """(bucket, adjacent) for a printed band on a company-size basis. A band inside one bucket gets it
    (adjacent empty). A band that straddles buckets gets an empty bucket and the buckets it touches. An
    open top band (">$100M") maps to the open-ended bucket it starts in; one that starts below it
    (">$50M") is adjacent to every bucket from there up. A non-size basis (ACV, ARPA, employees, price),
    a count or percent band, or a band that cannot be read gets ("", [])."""
    if not fg.size_basis_comparable(band_basis):
        return "", []
    p = fg.parse_band(band)
    if p is None or p["kind"] != "money":
        return "", []
    lo, hi = p["lo"], p["hi"]
    if hi == _INF:
        if lo >= 100e6:
            return "$100M+", []
        touched = [n for n, blo, bhi in SIZE_BUCKETS if bhi > lo]
        return "", touched
    touched = [n for n, blo, bhi in SIZE_BUCKETS if (lo < bhi and hi > blo) or (lo == hi and blo <= lo < bhi)]
    if len(touched) == 1:
        return touched[0], []
    return "", touched


# --- pulse level -----------------------------------------------------------------------------------

LEVELS = {"p90": "elite", "p75": "strong", "top_quartile": "strong", "median": "typical", "mean": "typical",
          "p25": "weak", "bottom_quartile": "weak", "p10": "lagging"}


_LEVEL_MIRROR = {"p75": "weak", "top_quartile": "weak", "p25": "strong", "bottom_quartile": "strong", "p90": "lagging", "p10": "elite"}


def level_for(statistic: str, statistic_note: str = "", direction: str = "") -> str:
    """The pulse level of a standard statistic: p90 elite, p75/top quartile strong, median/mean typical,
    p25/bottom quartile weak, p10 lagging, anything else empty.

    Direction (E5, 2026-12): a percentile is POSITIONAL, so for a lower-is-better metric (CAC payback, churn, sales
    cycle) the lower percentile is the good end. A percentile read as a quartile by default (statistic_note
    quartile_by_default) or kept as a percentile is positional; a statistic a report prints in words ("top quartile",
    printed that way) is a performance label and stays as printed."""
    if direction == "lower" and statistic_note in ("quartile_by_default", "percentile_kept"):
        return _LEVEL_MIRROR.get(statistic or "", "")
    if direction == "lower" and statistic in ("p90", "p10", "p75", "p25"):
        return _LEVEL_MIRROR[statistic]
    return LEVELS.get(statistic or "", "")


def level_split(statistic: str, printed: set) -> bool:
    """True when the same report prints both p75 (or top quartile) and p90, or both p25 (or bottom quartile)
    and p10, for this metric, and this row is one of them. `printed` is the set of pulse statistics that
    report prints for the stored metric name (idx["pct_stats"])."""
    if statistic in ("p90", "p75", "top_quartile"):
        return "p90" in printed and bool(printed & {"p75", "top_quartile"})
    if statistic in ("p10", "p25", "bottom_quartile"):
        return "p10" in printed and bool(printed & {"p25", "bottom_quartile"})
    return False


# --- slices ----------------------------------------------------------------------------------------

def _lc(s) -> str:
    return " ".join(str(s or "").split()).casefold()


def load_slices(lib) -> dict:
    """{"global": {(dimension, raw): value}, "scoped": {(dimension, report_slug, raw): value}} from the safe
    slice_map rows. Empty when the table does not exist (a read-only database not yet migrated)."""
    out: dict = {"global": {}, "scoped": {}}
    try:
        found = list(lib.conn.execute(
            "SELECT dimension, raw_lower, std_value, report_slug FROM slice_map "
            "WHERE status = 'safe' AND std_value IS NOT NULL AND std_value <> ''"))
    except sqlite3.OperationalError:
        return out
    for r in found:
        raw = _lc(r["raw_lower"])
        if r["report_slug"]:
            out["scoped"][(r["dimension"], r["report_slug"], raw)] = r["std_value"]
        else:
            out["global"][(r["dimension"], raw)] = r["std_value"]
    return out


def slice_values(row: dict, slices: dict) -> dict:
    """{dimension: value or ""} for every slice dimension, read from the row's segment, non-size band or
    denominator. A row-scoped mapping beats the global one for that report only. `cohort` is returned
    here too; standard_view lets a name-map cohort win over it."""
    out = {d: "" for d in fg.SLICE_DIMENSIONS}
    if not slices or (not slices.get("global") and not slices.get("scoped")):
        return out
    for dim in fg.SLICE_DIMENSIONS:
        out[dim] = slice_lookup(row, slices, dim)[0]
    return out


# A band-sourced motion never stamps when the segment says the row splits companies on something else: skok-kbcm-2016/2017 print
# band "Mixed" with a segment "target customer ...", a customer-size mix, not a sales motion.
_MOTION_BAND_GUARD = re.compile(r"target customer|delivery mode|pricing model|licensing model", re.I)


def motion_band_guarded(row: dict) -> bool:
    return bool(_MOTION_BAND_GUARD.search(str(row.get("segment") or "")))


def motion_band_skipped(row: dict, slices: dict) -> bool:
    """True when the guard blocked a motion the band would have stamped (recorded in the drivers record)."""
    if fg.size_basis_comparable(row.get("band_basis")) or not motion_band_guarded(row):
        return False
    slug = row.get("report_slug") or ""
    glob, scoped = (slices or {}).get("global") or {}, (slices or {}).get("scoped") or {}
    raw = _lc(row.get("band"))
    return bool(raw and (scoped.get(("motion", slug, raw)) or glob.get(("motion", raw))))


def slice_lookup(row: dict, slices: dict, dim: str) -> tuple[str, str]:
    """(value, source) for one dimension: the standard value and which stored string it was read from ("segment", "band" or
    "denominator"), or ("", ""). Segment comes before band. A band is read only when its basis is not company size
    (ACV, ARPA, a price tier, headcount; `motion` reads it for splits printed as band strings such as "Field Sales")."""
    slug = row.get("report_slug") or ""
    glob, scoped = (slices or {}).get("global") or {}, (slices or {}).get("scoped") or {}
    non_size_band = not fg.size_basis_comparable(row.get("band_basis"))
    for src in SOURCES[dim]:
        if src == "band" and not non_size_band:
            continue
        if src == "band" and dim == "motion" and motion_band_guarded(row):
            continue
        raw = _lc(row.get(src))
        if not raw:
            continue
        v = scoped.get((dim, slug, raw)) or glob.get((dim, raw))
        if v:
            return v, src
    return "", ""


def profile_values(row: dict, slices: dict) -> dict:
    """{dimension: value} from the row's REPORT PROFILE (SV4.2): the slice_map rows whose raw_name is `@report` and whose
    report_slug is this row's report. Only dimensions that have one are returned. standard_view lets a row's own tag win
    and records which dimensions came from here (std.from_profile)."""
    slug = row.get("report_slug") or ""
    if not slug or not slices:
        return {}
    scoped = slices.get("scoped") or {}
    return {d: scoped[(d, slug, fg.PROFILE_MARKER)] for d in fg.PROFILE_DIMENSIONS if scoped.get((d, slug, fg.PROFILE_MARKER))}


def parse_slice_tsv(text: str) -> tuple[list[dict], list[str]]:
    """(rows, errors) for a slice-map file: header dimension, raw_name, std_value, status (tab-separated),
    then optionally report_slug. Format errors only; plan_slice_map checks report slugs against the database.
    Refused: an unknown dimension, a safe value not on that dimension's list, a value on a keep_separate or
    decision row, a safe row with no value, the same (dimension, raw, report) twice with different values."""
    rows: list[dict] = []
    errors: list[str] = []
    seen: dict[tuple, tuple] = {}
    lines = [(i, ln) for i, ln in enumerate((text or "").splitlines(), start=1) if ln.strip()]
    if not lines:
        return [], ["The file has no rows."]
    head = [c.strip().lower() for c in lines[0][1].split("\t")]
    if head[:4] != list(SLICE_HEADER) or head[4:] not in ([], ["report_slug"]):
        return [], ["The first line must be the header: dimension, raw_name, std_value, status (tab-separated), "
                    "then optionally report_slug."]
    expected = len(head)
    for i, ln in lines[1:]:
        cells = ln.split("\t")
        if len(cells) < expected:
            cells += [""] * (expected - len(cells))
        if len(cells) != expected:
            errors.append(f"Line {i} has {len(cells)} fields, not {expected}.")
            continue
        cells = [" ".join(c.split()) for c in cells]
        dim, raw, value, status = cells[0].lower(), cells[1], cells[2].lower(), cells[3].lower()
        slug = cells[4] if expected == 5 else ""
        if dim not in fg.SLICE_DIMENSIONS:
            errors.append(f"Line {i}: dimension {dim!r} is not one of {', '.join(fg.SLICE_DIMENSIONS)}.")
            continue
        if not _lc(raw):
            errors.append(f"Line {i} has no raw_name.")
            continue
        if _lc(raw) == fg.PROFILE_MARKER:
            # a report profile (SV4.2): tags every row of ONE report; it must name the report and be a real safe value
            if not slug:
                errors.append(f"Line {i}: {fg.PROFILE_MARKER} is a report profile and needs a report_slug.")
                continue
            if dim not in fg.PROFILE_DIMENSIONS:
                errors.append(f"Line {i}: a report profile can set {', '.join(fg.PROFILE_DIMENSIONS)}, not {dim}.")
                continue
            if status != "safe":
                errors.append(f"Line {i}: a report profile row must have status safe.")
                continue
        if status not in STATUSES:
            errors.append(f"Line {i}: status {status!r} is not one of safe, keep_separate, decision.")
            continue
        if status == "safe":
            if not value:
                errors.append(f"Line {i}: {raw!r} is safe but has no std_value.")
                continue
            if value not in fg.SV_ALLOWED[dim]:
                errors.append(f"Line {i}: {dim} value {value!r} for {raw!r} is not one of {', '.join(fg.SV_ALLOWED[dim])}.")
                continue
        elif value:
            errors.append(f"Line {i}: {raw!r} is {status}, so std_value must be empty.")
            continue
        key = (dim, _lc(raw), slug.casefold())
        val = (value, status)
        if key in seen:
            if seen[key] != val:
                errors.append(f"Line {i}: {raw!r} appears twice for {dim} with different values.")
            continue
        seen[key] = val
        rows.append({"line": i, "dimension": dim, "raw": raw, "raw_lower": _lc(raw), "value": value,
                     "status": status, "report_slug": slug})
    # A detail implies its parent (vc and pe are under equity_backed), so an explicit parent row for the same string that says
    # anything else contradicts it: the file is refused, naming both lines.
    parents = {(r["raw_lower"], r["report_slug"].casefold()): r for r in rows
               if r["dimension"] == "ownership" and r["status"] == "safe"}
    for r in rows:
        if r["dimension"] == "ownership_detail" and r["status"] == "safe":
            par = parents.get((r["raw_lower"], r["report_slug"].casefold()))
            if par and par["value"] != "equity_backed":
                errors.append(f"Line {r['line']}: {r['raw']!r} is ownership_detail {r['value']}, which means equity_backed, but "
                              f"line {par['line']} says ownership {par['value']}.")
    if not rows and not errors:
        errors.append("The file has no rows.")
    return rows, errors


def plan_slice_map(lib, rows: list[dict]) -> dict:
    """What loading these rows would do. Reads only. {"errors", "writes", "new", "changed", "unchanged"}; a
    write is (dimension, raw_lower, value, status, report_slug). An unknown report_slug is an error."""
    slugs = {r["report_slug"].casefold(): r["report_slug"]
             for r in lib.conn.execute("SELECT report_slug FROM benchmark_reports")}
    try:
        existing = {(r["dimension"], r["raw_lower"], r["report_slug"] or ""): (r["std_value"] or "", r["status"])
                    for r in lib.conn.execute("SELECT dimension, raw_lower, std_value, status, report_slug FROM slice_map")}
    except sqlite3.OperationalError:
        existing = {}
    errors: list[str] = []
    writes: list[tuple] = []
    counts = {"new": 0, "changed": 0, "unchanged": 0}
    for r in rows:
        slug = r["report_slug"].strip()
        if slug:
            real = slugs.get(slug.casefold())
            if real is None:
                errors.append(f"Line {r['line']}: report_slug {slug!r} is not a loaded report.")
                continue
            slug = real
        old = existing.get((r["dimension"], r["raw_lower"], slug))
        new = (r["value"], r["status"])
        if old is None:
            counts["new"] += 1
        elif old == new:
            counts["unchanged"] += 1
            continue
        else:
            counts["changed"] += 1
        writes.append((r["dimension"], r["raw_lower"], r["value"], r["status"], slug))
    profiles = sum(1 for r in rows if r["raw_lower"] == fg.PROFILE_MARKER)
    return {"errors": errors, "writes": writes, "profiles": profiles, **counts}


DEPRECATED_ALIAS = ("cohort", "single_company")


def deprecated_alias_count(lib) -> int:
    """How many stored slice_map rows are still on the deprecated cohort=single_company alias (SV4). They behave exactly
    like entity=single_company; the count should read 0 once the replacement batch is loaded."""
    try:
        return lib.conn.execute("SELECT COUNT(*) FROM slice_map WHERE dimension = ? AND std_value = ?", DEPRECATED_ALIAS).fetchone()[0]
    except sqlite3.OperationalError:
        return 0


def deprecated_alias_errors(lib, rows: list[dict]) -> list[str]:
    """Errors for rows that would NEW-ly write cohort=single_company (SV4). A row already stored with that value and
    loaded back unchanged (an export round trip) is allowed; a new or changed one is refused, naming `entity`."""
    try:
        existing = {(r["dimension"], r["raw_lower"], r["report_slug"] or ""): (r["std_value"] or "")
                    for r in lib.conn.execute("SELECT dimension, raw_lower, std_value, report_slug FROM slice_map")}
    except sqlite3.OperationalError:
        existing = {}
    errors = []
    for r in rows:
        if r["status"] == "safe" and (r["dimension"], r["value"]) == DEPRECATED_ALIAS:
            key = (r["dimension"], r["raw_lower"], r["report_slug"].strip())
            if existing.get(key) != r["value"]:
                errors.append(f"Line {r['line']}: cohort single_company is deprecated. Use dimension entity with "
                              f"std_value single_company for {r['raw']!r}.")
    return errors


def plan_slice_map_for_load(lib, rows: list[dict]) -> dict:
    """plan_slice_map plus the deprecated-alias refusal; what the admin preview and load use."""
    plan = plan_slice_map(lib, rows)
    errs = deprecated_alias_errors(lib, rows)
    if errs:
        plan = {**plan, "errors": plan["errors"] + errs}
    return plan


def export_slice_map_tsv(lib) -> str:
    """Every slice_map row in the upload format, report_slug always last (empty = global); loads back unchanged."""
    clean = lambda v: " ".join(str(v or "").split())
    out = ["\t".join(SLICE_HEADER + ("report_slug",))]
    for r in lib.conn.execute("SELECT * FROM slice_map ORDER BY dimension, raw_lower, report_slug"):
        out.append("\t".join(clean(r[c]) for c in ("dimension", "raw_lower", "std_value", "status", "report_slug")))
    return "\n".join(out) + "\n"


# --- metric folds ----------------------------------------------------------------------------------

def load_folds(lib) -> dict:
    """{from canonical: {"to", "form", "variant"}} from metric_fold. Empty when the table does not exist."""
    try:
        return {r["from_metric"]: {"to": r["to_metric"], "form": r["form"] or "", "variant": r["variant"] or ""}
                for r in lib.conn.execute("SELECT from_metric, to_metric, form, variant FROM metric_fold")}
    except sqlite3.OperationalError:
        return {}


def parse_fold_tsv(text: str) -> tuple[list[dict], list[str]]:
    """(rows, errors) for a fold file: header from_metric, to_metric, form, variant (tab-separated). A fold
    needs a form or a variant (a label); form is retention or churn, variant at most 40 characters. The
    same from_metric twice with different values is an error."""
    rows: list[dict] = []
    errors: list[str] = []
    seen: dict[str, tuple] = {}
    lines = [(i, ln) for i, ln in enumerate((text or "").splitlines(), start=1) if ln.strip()]
    if not lines:
        return [], ["The file has no rows."]
    head = [c.strip().lower() for c in lines[0][1].split("\t")]
    if head != list(FOLD_HEADER):
        return [], ["The first line must be the header: from_metric, to_metric, form, variant (tab-separated)."]
    for i, ln in lines[1:]:
        cells = ln.split("\t")
        if len(cells) < 4:
            cells += [""] * (4 - len(cells))
        if len(cells) != 4:
            errors.append(f"Line {i} has {len(cells)} fields, not 4.")
            continue
        frm, to, form, variant = (" ".join(c.split()) for c in cells)
        form = form.lower()
        if not frm or not to:
            errors.append(f"Line {i} needs both from_metric and to_metric.")
            continue
        if frm.casefold() == to.casefold():
            errors.append(f"Line {i}: {frm!r} cannot fold into itself.")
            continue
        if not form and not variant:
            errors.append(f"Line {i}: {frm!r} needs a form or a variant, so the fold is a label, never a silent merge.")
            continue
        if form and form not in fg.SV_ALLOWED["form"]:
            errors.append(f"Line {i}: form {form!r} is not one of {', '.join(fg.SV_ALLOWED['form'])}.")
            continue
        if len(variant) > fg.SV_VARIANT_MAX:
            errors.append(f"Line {i}: variant for {frm!r} is {len(variant)} characters; the limit is {fg.SV_VARIANT_MAX}.")
            continue
        val = (to.casefold(), form, variant)
        if frm.casefold() in seen:
            if seen[frm.casefold()] != val:
                errors.append(f"Line {i}: {frm!r} appears twice with different values.")
            continue
        seen[frm.casefold()] = val
        rows.append({"line": i, "from": frm, "to": to, "form": form, "variant": variant})
    if not rows and not errors:
        errors.append("The file has no rows.")
    return rows, errors


def plan_folds(lib, rows: list[dict]) -> dict:
    """What loading these folds would do. Reads only. Both names must be registry canonicals (stored in the
    registry's spelling); a fold may not chain (a target that itself folds, or a source that is a target).
    A write is (from_metric, to_metric, form, variant)."""
    canon = {r["canonical_metric"].casefold(): r["canonical_metric"]
             for r in lib.conn.execute("SELECT canonical_metric FROM metric_registry")}
    try:
        existing = {r["from_metric"]: (r["to_metric"], r["form"] or "", r["variant"] or "")
                    for r in lib.conn.execute("SELECT from_metric, to_metric, form, variant FROM metric_fold")}
    except sqlite3.OperationalError:
        existing = {}
    errors: list[str] = []
    planned: dict[str, tuple] = {}
    for r in rows:
        f, t = canon.get(r["from"].casefold()), canon.get(r["to"].casefold())
        if f is None:
            errors.append(f"Line {r['line']}: {r['from']!r} is not a canonical metric in the registry.")
        if t is None:
            errors.append(f"Line {r['line']}: {r['to']!r} is not a canonical metric in the registry.")
        if f is None or t is None:
            continue
        planned[f] = (t, r["form"], r["variant"])
    final = {**existing, **planned}
    for f, (t, _form, _var) in planned.items():
        if t in final:
            errors.append(f"{f!r} folds into {t!r}, which itself folds into {final[t][0]!r}; folds do not chain.")
    counts = {"new": 0, "changed": 0, "unchanged": 0}
    writes: list[tuple] = []
    if not errors:
        for f, new in planned.items():
            old = existing.get(f)
            if old is None:
                counts["new"] += 1
            elif old == new:
                counts["unchanged"] += 1
                continue
            else:
                counts["changed"] += 1
            writes.append((f, *new))
    return {"errors": errors, "writes": writes, **counts}


# --- drivers (Phase 2) --------------------------------------------------------------------------------

DRIVER_HEADER = ("metric", "dimension", "rank")
# The dimensions a driver row may name. `size` is the printed company-size band; the rest are standard-view fields.
DRIVER_DIMENSIONS = ("business_type", "size", "deal_size", "motion", "pricing", "ai_role", "stage", "ownership", "market", "employees")
# The starting map (Brian, 2026-12-09), most useful first. Metric names are registry canonicals as seeded; a lookup also
# matches by name family, so a registry that spells one slightly differently still finds its row.
DRIVER_SEED = (
    ("Gross Margin", ("business_type", "size")),
    ("CAC Payback", ("deal_size", "motion", "pricing")),
    ("Net Dollar Retention (NRR / NDR)", ("deal_size", "pricing", "ai_role")),
    ("Gross Dollar Retention (GRR / GDR)", ("deal_size", "pricing", "size")),
    ("ARR growth", ("size", "stage", "ai_role", "motion")),
    ("Burn Multiple", ("stage", "size", "market")),
    ("Expenses as a % of Revenue", ("size", "motion", "stage")),
    ("Operating Expenses", ("size", "motion", "stage")),
    ("Pipeline Coverage", ("motion",)),
    ("CAC Ratio", ("motion", "deal_size")),
)


def load_drivers(lib) -> dict:
    """{lower-case metric: [dimension, ...] in rank order} from metric_drivers. Empty when the table does not exist."""
    try:
        rows = lib.conn.execute("SELECT metric, dimension, rank FROM metric_drivers ORDER BY metric, rank, dimension").fetchall()
    except sqlite3.OperationalError:
        return {}
    out: dict[str, list[str]] = {}
    for r in rows:
        out.setdefault(_lc(r["metric"]), []).append(r["dimension"])
    return out


def drivers_for(table: dict, metric: str) -> list[str]:
    """The driver dimensions for a standard metric: an exact (case-insensitive) name, else a metric of the same name family."""
    if not metric:
        return []
    hit = table.get(_lc(metric))
    if hit:
        return list(hit)
    key = fg.name_key(metric)
    if key:
        for name, dims in table.items():
            if fg.name_key(name) == key:
                return list(dims)
    return []


def parse_driver_tsv(text: str) -> tuple[list[dict], list[str]]:
    """(rows, errors) for a driver file: header metric, dimension, rank (tab-separated). The dimension must be on
    DRIVER_DIMENSIONS and the rank a whole number from 1. The same (metric, dimension) twice with different ranks is an error."""
    rows: list[dict] = []
    errors: list[str] = []
    seen: dict[tuple, int] = {}
    lines = [(i, ln) for i, ln in enumerate((text or "").splitlines(), start=1) if ln.strip()]
    if not lines:
        return [], ["The file has no rows."]
    head = [c.strip().lower() for c in lines[0][1].split("\t")]
    if head != list(DRIVER_HEADER):
        return [], ["The first line must be the header: metric, dimension, rank (tab-separated)."]
    for i, ln in lines[1:]:
        cells = ln.split("\t")
        if len(cells) != 3:
            errors.append(f"Line {i} has {len(cells)} fields, not 3.")
            continue
        metric, dim, rank = (" ".join(c.split()) for c in cells)
        dim = dim.lower()
        if not metric:
            errors.append(f"Line {i} has no metric.")
            continue
        if dim not in DRIVER_DIMENSIONS:
            errors.append(f"Line {i}: dimension {dim!r} for {metric!r} is not one of {', '.join(DRIVER_DIMENSIONS)}.")
            continue
        if not rank.isdigit() or int(rank) < 1:
            errors.append(f"Line {i}: rank {rank!r} for {metric!r} must be a whole number from 1.")
            continue
        key = (metric.casefold(), dim)
        if key in seen:
            if seen[key] != int(rank):
                errors.append(f"Line {i}: {metric!r} lists {dim} twice with different ranks.")
            continue
        seen[key] = int(rank)
        rows.append({"line": i, "metric": metric, "dimension": dim, "rank": int(rank)})
    if not rows and not errors:
        errors.append("The file has no rows.")
    return rows, errors


def plan_drivers(lib, rows: list[dict]) -> dict:
    """What loading these rows would do. Reads only. The metric must be a registry canonical (stored in the registry's
    spelling). A write is (metric, dimension, rank)."""
    canon = {r["canonical_metric"].casefold(): r["canonical_metric"]
             for r in lib.conn.execute("SELECT canonical_metric FROM metric_registry")}
    try:
        existing = {(r["metric"], r["dimension"]): r["rank"] for r in lib.conn.execute("SELECT metric, dimension, rank FROM metric_drivers")}
    except sqlite3.OperationalError:
        existing = {}
    errors: list[str] = []
    counts = {"new": 0, "changed": 0, "unchanged": 0}
    writes: list[tuple] = []
    for r in rows:
        m = canon.get(r["metric"].casefold())
        if m is None:
            errors.append(f"Line {r['line']}: {r['metric']!r} is not a canonical metric in the registry.")
            continue
        old = existing.get((m, r["dimension"]))
        if old is None:
            counts["new"] += 1
        elif old == r["rank"]:
            counts["unchanged"] += 1
            continue
        else:
            counts["changed"] += 1
        writes.append((m, r["dimension"], r["rank"]))
    return {"errors": errors, "writes": [] if errors else writes, **counts}


def export_drivers_tsv(lib) -> str:
    """Every metric_drivers row in the upload format (loads back unchanged)."""
    clean = lambda v: " ".join(str(v or "").split())
    out = ["\t".join(DRIVER_HEADER)]
    for r in lib.conn.execute("SELECT metric, dimension, rank FROM metric_drivers ORDER BY metric, rank, dimension"):
        out.append("\t".join(clean(r[c]) for c in DRIVER_HEADER))
    return "\n".join(out) + "\n"


def export_folds_tsv(lib) -> str:
    """Every metric_fold row in the upload format (loads back unchanged)."""
    clean = lambda v: " ".join(str(v or "").split())
    out = ["\t".join(FOLD_HEADER)]
    for r in lib.conn.execute("SELECT * FROM metric_fold ORDER BY from_metric"):
        out.append("\t".join(clean(r[c]) for c in ("from_metric", "to_metric", "form", "variant")))
    return "\n".join(out) + "\n"
