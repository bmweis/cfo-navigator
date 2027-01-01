"""Report metadata TSV loader: display name, series, sample note, kind and reprint URLs for many benchmark reports at once.

Columns (tab-separated, header row required): report_slug, display_name, series, sample_note, kind, reprint_urls (articles that reprint
the report, separated by |), short_name, published (a quarter, "4Q'26"), report_type ("Survey") and listed (yes or no: shown on the
members-only reports page). Extra columns are
ignored, so a review copy with notes still loads. A blank cell leaves the field unchanged; a cell holding exactly "-"
clears it. display_name is stored as report_override, series as series_override (both the same fields the per-report
edit page writes). Parse and plan write nothing; Library.apply_report_meta writes a plan all or none.

A display_name equal to the name the file loaded with is stored too (a confirmation: the report then counts as named
and is cited by that name alone). An export leaves display_name blank for a report with no display name stored, so it
still loads back as unchanged; the extra current_name column shows the name.

display_name must end in a four-digit year, or a month and year ("May 2026"): provider + title + year, one name for
every edition of a series. A display_name equal to the report's current name is never validated again, so an export
always loads back as unchanged even for a legacy name with no year.
"""
from __future__ import annotations

import csv
import io
import re

from . import figures as fg
from .db import Library

CLEAR = "-"
KINDS = Library.REPORT_KINDS
META_COLUMNS = ("report_slug", "display_name", "series", "sample_note", "kind", "reprint_urls", "short_name", "published",
                "report_type", "listed")
_YES, _NO = ("yes", "y", "1", "true"), ("no", "n", "0", "false")
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_NAME_END = re.compile(rf"(?:\b{_MONTH}\s+)?(?:19|20)\d{{2}}$", re.I)


def _clean(v) -> str:
    return " ".join(str(v or "").split())


def name_has_year(name: str) -> bool:
    """True when the name ends in a four-digit year or a month and year."""
    return bool(_NAME_END.search(_clean(name)))


def parse_meta_tsv(text: str) -> tuple[list[dict], list[str]]:
    """(rows, errors). Rows are {"line", "slug", "display_name", "series", "sample_note", "kind"} with the raw cell
    text (None for a column the file does not have). Only file-level problems are errors here; row problems are
    the planner's."""
    text = (text or "").lstrip("﻿")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return [], ["The file is empty."]
    rd = csv.reader(io.StringIO("\n".join(lines)), delimiter="\t", quotechar=None)
    head = [h.strip().lower() for h in next(rd)]
    if "report_slug" not in head:
        return [], ["The header line must include report_slug. Columns: " + ", ".join(META_COLUMNS) + "."]
    if not any(c in head for c in META_COLUMNS[1:]):
        return [], ["The header has no column to load. Add at least one of " + ", ".join(META_COLUMNS[1:]) + "."]
    col = {c: head.index(c) for c in META_COLUMNS if c in head}
    rows = []
    for i, rec in enumerate(rd, start=2):
        def cell(c):
            j = col.get(c)
            return None if j is None else (rec[j].strip() if j < len(rec) else "")
        slug = cell("report_slug") or ""
        if not slug:
            continue
        rows.append({"line": i, "slug": slug, **{c: cell(c) for c in META_COLUMNS[1:]}})
    return rows, []


def _fields_of(rep: dict) -> dict:
    return {"display_name": rep["report"], "series": rep.get("series_override") or "",
            "sample_note": _clean(rep.get("sample_note")), "kind": rep.get("kind") or "benchmark",
            "reprint_urls": _clean(rep.get("reprint_urls")), "short_name": _clean(rep.get("short_name")),
            "published": _clean(rep.get("published")), "report_type": _clean(rep.get("report_type")),
            "listed": "yes" if rep.get("listed") else "no"}


def plan_meta(lib, rows: list[dict]) -> dict:
    """What loading these rows would do, nothing written. Returns
    {"rows": [{"line","slug","status": changed|unchanged|error,"changes": [(label, current, new)],"error"}],
     "writes": [change dicts for Library.apply_report_meta], "warnings": [...], "errors": [...],
     "new": n changed, "unchanged": n, "bad": n}. Any row error blocks the whole load (errors is non-empty)."""
    reports = {r["report_slug"]: r for r in lib.list_benchmark_reports()}
    out_rows, writes, errors = [], [], []
    new_state: dict[str, dict] = {}                     # slug -> effective report/series after the load
    seen: set[str] = set()
    for row in rows:
        slug = row["slug"]
        rep = reports.get(slug)
        entry = {"line": row["line"], "slug": slug, "status": "unchanged", "changes": [], "error": ""}
        out_rows.append(entry)
        if rep is None:
            entry["status"], entry["error"] = "error", "unknown slug"
            errors.append(f"Line {row['line']}: {slug} is not a loaded report.")
            continue
        if slug in seen:
            entry["status"], entry["error"] = "error", "listed twice"
            errors.append(f"Line {row['line']}: {slug} is listed twice.")
            continue
        seen.add(slug)
        cur = _fields_of(rep)
        change: dict = {"slug": slug}
        bad = []
        # display name
        v = row.get("display_name")
        if v:
            loaded = _clean(rep.get("report_loaded"))
            cur_override = _clean(rep.get("report_override"))
            if v == CLEAR:
                if cur_override:                          # back to the name the file loaded with, cited with its source
                    change["report_override"] = ""
                    entry["changes"].append(("Display name", cur["display_name"], loaded + " (cleared: cited with its source again)"))
            else:
                v = _clean(v)
                # The name the file loaded with, given again as the display name, is a confirmation: it is stored, so
                # the report counts as named and is cited by that name alone.
                confirm = v == loaded and not cur_override
                if v != cur["display_name"] or confirm:
                    if len(v) > 300:
                        bad.append("display_name is over 300 characters")
                    elif not name_has_year(v) and (confirm or v != loaded):
                        bad.append("display_name must end in a four-digit year, or a month and year, for example \u201cKeyBanc Private SaaS Survey 2025\u201d")
                    else:
                        change["report_override"] = v
                        entry["changes"].append(("Display name confirmed" if confirm else "Display name", cur["display_name"], v))
        # series
        v = row.get("series")
        if v:
            v = "" if v == CLEAR else _clean(v)
            if len(v) > 120:
                bad.append("series is over 120 characters")
            elif v != cur["series"]:
                change["series_override"] = v
                entry["changes"].append(("Series", cur["series"] or "(none)", v or "(none)"))
        # sample note
        v = row.get("sample_note")
        if v:
            v = "" if v == CLEAR else _clean(v)
            if len(v) > Library.SAMPLE_NOTE_MAX:
                bad.append(f"sample_note is {len(v)} characters; the limit is {Library.SAMPLE_NOTE_MAX}")
            elif v != cur["sample_note"]:
                change["sample_note"] = v or None
                entry["changes"].append(("Sample note", cur["sample_note"] or "(none)", v or "(none)"))
                if len(v) > Library.SAMPLE_NOTE_TARGET:
                    entry.setdefault("amber", []).append(f"sample_note is {len(v)} characters; aim for {Library.SAMPLE_NOTE_TARGET}")
        # kind
        v = row.get("kind")
        if v:
            if v == CLEAR:
                bad.append("kind can't be cleared; use benchmark or reference")
            elif v not in KINDS:
                bad.append(f"kind must be {' or '.join(KINDS)}, not “{v}”")
            elif v != cur["kind"]:
                change["kind"] = v
                entry["changes"].append(("Kind", cur["kind"], v))
        # short name (chart row labels)
        v = row.get("short_name")
        if v:
            v = "" if v == CLEAR else _clean(v)
            if len(v) > Library.SHORT_NAME_MAX:
                bad.append(f"short_name is {len(v)} characters; the limit is {Library.SHORT_NAME_MAX}")
            elif v != cur["short_name"]:
                change["short_name"] = v
                entry["changes"].append(("Short name", cur["short_name"] or "(none)", v or "(none)"))
        # reports page: quarter, type, listed (2026-12-31)
        v = row.get("published")
        if v:
            try:
                v = "" if v == CLEAR else Library.clean_published(v)
            except ValueError as e:
                bad.append(str(e).rstrip("."))
            else:
                if v != cur["published"]:
                    change["published"] = v
                    entry["changes"].append(("Published", cur["published"] or "(none)", v or "(none)"))
        v = row.get("report_type")
        if v:
            v = "" if v == CLEAR else _clean(v)
            if len(v) > Library.REPORT_TYPE_MAX:
                bad.append(f"report_type is {len(v)} characters; the limit is {Library.REPORT_TYPE_MAX}")
            elif v != cur["report_type"]:
                change["report_type"] = v
                entry["changes"].append(("Type", cur["report_type"] or "(none)", v or "(none)"))
        v = row.get("listed")
        if v:
            t = v.strip().lower()
            if t == CLEAR or t in _NO:
                t = "no"
            elif t in _YES:
                t = "yes"
            else:
                bad.append(f"listed must be yes or no, not \u201c{v}\u201d")
                t = None
            if t and t != cur["listed"]:
                change["listed"] = 1 if t == "yes" else 0
                entry["changes"].append(("Listed on the reports page", cur["listed"], t))
        # reprint URLs
        v = row.get("reprint_urls")
        if v:
            if v == CLEAR:
                urls = ""
            else:
                parts = [_clean(u) for u in v.split("|") if _clean(u)]
                badu = [u for u in parts if not re.match(r"^https?://\S+$", u, re.I)]
                if badu:
                    bad.append(f"reprint_urls must be web addresses starting with http:// or https://, separated by |; not “{badu[0]}”")
                urls = "|".join(dict.fromkeys(parts))
            if not bad and urls != cur["reprint_urls"]:
                change["reprint_urls"] = urls
                entry["changes"].append(("Reprint URLs", cur["reprint_urls"] or "(none)", urls or "(none)"))
        if bad:
            entry["status"], entry["error"] = "error", "; ".join(bad)
            errors.extend(f"Line {row['line']} ({slug}): {b}." for b in bad)
            continue
        if entry["changes"]:
            entry["status"] = "changed"
            writes.append(change)
            sim = dict(rep)
            if "report_override" in change:
                sim["report"] = change["report_override"] or rep["report_loaded"]
            if "series_override" in change:
                sim["series_override"] = change["series_override"]
            new_state[slug] = sim
    return {"rows": out_rows, "writes": writes, "errors": errors,
            "warnings": series_split_warnings(list(reports.values()), new_state),
            "new": sum(1 for r in out_rows if r["status"] == "changed"),
            "unchanged": sum(1 for r in out_rows if r["status"] == "unchanged"),
            "bad": sum(1 for r in out_rows if r["status"] == "error")}


def _fam_text(fam: tuple) -> str:
    """A family key in plain words: the series name, or the source and title it is derived from."""
    return fam[1] if fam[0] == fg.SERIES_KEY else f"{fam[0]}: {fam[1]}"


def series_split_warnings(reports: list[dict], new_state: dict[str, dict]) -> list[str]:
    """A warning for every edition series the load would break apart: editions of one series that, after the load,
    belong to two or more series. Names the editions that moved and the ones left behind. A change to a title with no
    series set also counts, since the family then follows the title."""
    if not new_state:
        return []
    before = {r["report_slug"]: fg._family(r) for r in reports}
    after_rows = {r["report_slug"]: new_state.get(r["report_slug"], r) for r in reports}
    after = {s: fg._family(r) for s, r in after_rows.items()}
    by_old: dict[tuple, list[str]] = {}
    for s, f in before.items():
        by_old.setdefault(f, []).append(s)
    names = {r["report_slug"]: _clean(r["report"]) + (f" ({r['report_year']})" if r.get("report_year") else "") for r in reports}
    out = []
    for fam, slugs in sorted(by_old.items(), key=lambda kv: fg.family_label(kv[0])):
        if len(slugs) < 2 or not any(s in new_state for s in slugs):
            continue
        groups: dict[tuple, list[str]] = {}
        for s in slugs:
            groups.setdefault(after[s], []).append(s)
        if len(groups) < 2:
            continue
        parts = "; ".join(f"{', '.join(names[s] for s in sorted(g))} would be in “{fg.family_label(f)}”"
                          for f, g in sorted(groups.items(), key=lambda kv: fg.family_label(kv[0])))
        out.append(f"Series “{fg.family_label(fam)}” would split: {parts}. Give every edition the same series to keep them together.")
    return out


def export_meta_tsv(lib) -> str:
    """Every report in the load columns, so the file loads back as all unchanged. A report with no display name stored
    has a blank display_name cell (blank leaves it alone; giving the loaded name again would confirm it) and its
    current name in the extra current_name column, which the loader ignores."""
    lines = ["\t".join(META_COLUMNS + ("current_name",))]
    for r in lib.list_benchmark_reports():
        f = _fields_of(r)
        named = bool(_clean(r.get("report_override")))
        lines.append("\t".join([r["report_slug"], f["display_name"] if named else "", f["series"], f["sample_note"],
                                f["kind"], f["reprint_urls"], f["short_name"], f["published"], f["report_type"], f["listed"],
                                f["display_name"]]))
    return "\n".join(lines) + "\n"
