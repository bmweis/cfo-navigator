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

import sqlite3

from . import figures as fg

STATUSES = ("safe", "keep_separate", "decision")
SLICE_HEADER = ("dimension", "raw_name", "std_value", "status")
FOLD_HEADER = ("from_metric", "to_metric", "form", "variant")

# Which stored string each dimension reads. A non-size band is a band whose band_basis is not ARR or revenue.
SOURCES = {
    "market": ("segment",), "pricing": ("segment",), "stage": ("segment",), "cohort": ("segment",),
    "ai_role": ("segment",), "entity": ("segment",), "motion": ("segment",),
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


def level_for(statistic: str, statistic_note: str = "") -> str:
    """The pulse level of a standard statistic: p90 elite, p75/top quartile strong, median/mean typical,
    p25/bottom quartile weak, p10 lagging, anything else empty. Derived only from the statistic (the note
    says how p75 was read, and either reading is strong)."""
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
    slug = row.get("report_slug") or ""
    glob, scoped = slices["global"], slices["scoped"]
    non_size_band = not fg.size_basis_comparable(row.get("band_basis"))
    for dim in fg.SLICE_DIMENSIONS:
        for src in SOURCES[dim]:
            if src == "band" and not non_size_band:
                continue
            raw = _lc(row.get(src))
            if not raw:
                continue
            v = scoped.get((dim, slug, raw)) or glob.get((dim, raw))
            if v:
                out[dim] = v
                break
    return out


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
                errors.append(f"Line {i}: {dim} value {value!r} is not one of {', '.join(fg.SV_ALLOWED[dim])}.")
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


def export_folds_tsv(lib) -> str:
    """Every metric_fold row in the upload format (loads back unchanged)."""
    clean = lambda v: " ".join(str(v or "").split())
    out = ["\t".join(FOLD_HEADER)]
    for r in lib.conn.execute("SELECT * FROM metric_fold ORDER BY from_metric"):
        out.append("\t".join(clean(r[c]) for c in ("from_metric", "to_metric", "form", "variant")))
    return "\n".join(out) + "\n"
