"""The AI spread: AI-native next to the comparison groups, side by side (2026-12).

When a question names an AI group, or says "vs" one, the answer shows how the groups compare as figures the
reports print, never as a number the code computes. Order of preference:

1. SAME REPORT FIRST. A report that prints two or more AI roles (core, supporting, none) for one metric, band,
   statistic and denominator is one split; the same cell's all-company row rides with it when the report prints one.
   Every report that prints a split for the metric is shown, up to AI_SPREAD_MAX_REPORTS, newest edition first; a
   report's cells stay together, so rows from two reports are never interleaved. Each row keeps its own basis.
2. CROSS-REPORT only for a metric no report splits itself. One report's AI-native row is then set beside another
   report's non-AI, AI-enabled or all-company row, only when both are the same metric, denominator family and
   statistic, in the same size band (or both unbanded), and both survived the window. It is labelled "directional,
   two reports". A metric that has a same-report split anywhere never gets a cross-report pair, so a cross-report
   direction can never disagree with a same-report one.

Pure functions over the rows `find_figures` returns (each carries `std`); no database, no model call, no arithmetic
on values. Rows with no AI role and no all-company segment are never part of a spread."""
from __future__ import annotations

import re

from . import figures as fg

ROLES = ("core", "supporting", "none")
ORDER = ("core", "supporting", "none", "all")
LABELS = {"core": "AI-native", "supporting": "AI-enabled", "none": "Non-AI", "all": "All companies"}
CROSS_LABEL = "directional, two reports"
AI_SPREAD_MAX_REPORTS = 3      # same-report splits shown from at most this many reports, newest edition first
AI_SPREAD_UNITS_PER_REPORT = 3  # cells (band, statistic) one report keeps whole in the capped row set


def _norm_label(text) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split())


def group_label(role: str, r: dict) -> str:
    """The Group cell: the standard label, then the report's own printed label in parentheses when it differs
    ("AI-native (AI-native/enabled)", "Non-AI (AI-interested)"); one label when they match. The all-company row prints its
    standard label only (its printed segment is "All" or blank)."""
    std = LABELS[role]
    printed = str(r.get("segment") or "").strip()
    if role == "all" or not printed or _norm_label(printed) == _norm_label(std):
        return std
    return f"{std} ({printed})"


def _role(r: dict) -> str:
    return (r.get("std") or {}).get("ai_role") or ""


def _is_all_row(r: dict) -> bool:
    """An all-company row: no AI role, no population slice, the report's whole sample."""
    return not _role(r) and fg.segment_is_all(r.get("segment")) and not fg.row_populations(r) and not fg.is_estimate(r)


def _cell(r: dict) -> tuple:
    return (fg._metric_key(r), fg._band_key(r.get("band")), fg.stat_of(r).lower(), fg.denominator_group(r.get("denominator"))[0])


def _year(r: dict) -> tuple:
    return (-fg.period_year(r.get("data_period")), -fg._year_num(r.get("report_year")), -(fg.period_end_month(r.get("data_period")) or 0))


def cells(rows: list[dict]) -> list[dict]:
    """[{"kind": "same"|"cross", "key": cell key, "rows": [(role, row), ...] in ORDER}], newest report first.
    Estimates and plans never take part (an AI group's plan is not a comparison with another group's actual)."""
    live = [r for r in rows if not fg.is_estimate(r) and not fg.is_company_row(r)]
    by_cell: dict[tuple, list[dict]] = {}
    for r in live:
        if _role(r) in ROLES or _is_all_row(r):
            by_cell.setdefault(_cell(r), []).append(r)
    out: list[dict] = []
    split_metrics: set = set()
    # 1. same report: one report, the cell's AI roles (two or more distinct), plus its all-company row
    for key, grp in by_cell.items():
        by_report: dict[str, list[dict]] = {}
        for r in grp:
            by_report.setdefault(r.get("report_slug"), []).append(r)
        for slug, rr in by_report.items():
            roles = {_role(r) for r in rr if _role(r) in ROLES}
            if len(roles) < 2:
                continue
            picked: list[tuple[str, dict]] = []
            for role in ORDER:
                cand = sorted([r for r in rr if (_role(r) == role if role != "all" else _is_all_row(r))], key=_year)
                if cand:
                    picked.append((role, cand[0]))
            out.append({"kind": "same", "key": key, "rows": picked, "slug": slug})
            split_metrics.add(key[0])
    # 2. cross report: only for a metric no report splits
    for key, grp in by_cell.items():
        if key[0] in split_metrics:
            continue
        ai = sorted([r for r in grp if _role(r) == "core"], key=_year)
        if not ai:
            continue
        pair = None
        for role in ("none", "supporting", "all"):
            comp = sorted([r for r in grp if r.get("report_slug") != ai[0].get("report_slug")
                           and (_role(r) == role if role != "all" else _is_all_row(r))], key=_year)
            if comp:
                pair = (role, comp[0])
                break
        if pair:
            out.append({"kind": "cross", "key": key, "rows": [("core", ai[0]), pair]})
    # Same-report cells keep each report together, reports newest edition first; only the first AI_SPREAD_MAX_REPORTS show.
    rank = {}
    for c in sorted((c for c in out if c["kind"] == "same"), key=lambda c: (min(_year(r) for _, r in c["rows"]), str(c["slug"]))):
        rank.setdefault(c["slug"], len(rank))
    out = [c for c in out if c["kind"] != "same" or rank[c["slug"]] < AI_SPREAD_MAX_REPORTS]
    out.sort(key=lambda c: (c["kind"] != "same", rank.get(c.get("slug"), 0), fg.band_sort_key(c["rows"][0][1].get("band")),
                            min(_year(r) for _, r in c["rows"]), str(c["key"])))
    return out


def spread_rows(rows: list[dict]) -> list[dict]:
    """The rows a spread table would print (each once), in table order."""
    seen: set = set()
    out: list[dict] = []
    for c in cells(rows):
        for _, r in c["rows"]:
            if id(r) not in seen:
                seen.add(id(r))
                out.append(r)
    return out


def split_units(rows: list[dict]) -> list[list[int]]:
    """Indexes (into `rows`) of each same-report split, for pick_rows to keep whole."""
    pos = {id(r): i for i, r in enumerate(rows)}
    kept: dict = {}
    out: list[list[int]] = []
    for c in cells(rows):
        if c["kind"] != "same" or kept.get(c["slug"], 0) >= AI_SPREAD_UNITS_PER_REPORT:
            continue
        kept[c["slug"]] = kept.get(c["slug"], 0) + 1
        out.append([pos[id(r)] for _, r in c["rows"] if id(r) in pos])
    return out
