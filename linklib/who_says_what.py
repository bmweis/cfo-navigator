"""The "who says what" grid on the members-only reports page (/tools/fpa-buddy/reports/compare, reports page PR 2, 2026-12-31).

One row per report for one metric (and an optional size band): each report's own figure, statistic, band, period, definition and
page, exactly as stored. Nothing is averaged, blended or converted. Reports agree, or split, only under the consensus rule: the
same metric (one metric per grid), the same definition group (`figures.denominator_group`, never an empty or "not stated" basis),
the same band, the same period and the same statistic. Reads only."""
from __future__ import annotations

from . import code_lead as cl
from . import figures as fg
from . import table_render as tr

KEEP_MATCHES = ("exact", "adjacent_band", "different_statistic", "different_definition", "different_basis")
NO_TWO = ("No two of these measure it the same way for the same band and period, so none of them is called agreement or "
          "a split.")


def _pick(rows: list[dict]) -> dict:
    """A report's row for the grid: its central figure (median, then mean, then an unlabelled figure), else its first row."""
    return min(rows, key=lambda r: (cl._central_rank(r), rows.index(r)))


def grid(lib, metric: str, band: str = "") -> dict:
    """{"metric", "band", "rows": [...], "lines": [...]} for one metric. Rows are one per report (newest edition per publisher,
    as `find_figures` returns them), dropping planning heuristics, plans and estimates, other segments and related metrics."""
    res = fg.find_figures(lib, metric, band=band or None, limit=400)
    by: dict[str, list[dict]] = {}
    for r in res.get("rows") or []:
        if r.get("match") not in KEEP_MATCHES or fg.is_rule_of_thumb(r) or fg.is_estimate(r):
            continue
        by.setdefault(r.get("report_slug") or "", []).append(r)
    out = []
    for slug, rs in by.items():
        r = _pick(rs)
        den = str(r.get("denominator") or "")
        stated = cl.states_basis(den)
        out.append({"slug": slug, "report": fg.report_cite_name(r), "link": r.get("link") or "",
                    "figure": tr.value_text(r), "value_num": r.get("value_num"),
                    "statistic": cl.stat_word(r) or fg.STAT_NOT_PRINTED_TEXT,
                    "stat_key": str(fg.stat_of(r) or "").strip().lower() if cl.stat_word(r) else "",
                    "band": tr.band_display(r.get("band") or "") or "All sizes",
                    "period": cl.lead_period(r.get("data_period") or "") or "Not stated",
                    "period_key": str(r.get("data_period") or "").strip().lower(),
                    "definition": cl.basis_words(den) if stated else "Not stated",
                    "def_key": fg.denominator_group(den)[0] if stated and fg.denominator_group(den)[1] != "own" else "",
                    "page": str(r.get("page") or "").strip()})
    out.sort(key=lambda x: (x["band"] != (tr.band_display(band) if band else "All sizes"), x["report"].lower()))
    return {"metric": metric, "band": band, "rows": out, "lines": consensus_lines(out)}


def consensus_lines(rows: list[dict]) -> list[str]:
    """Agreement and split sentences under the consensus rule, else the one "no two" sentence. A row with no stated
    definition, no printed statistic or no number never joins a group."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        if not (r["def_key"] and r["stat_key"] and r["value_num"] is not None):
            continue
        groups.setdefault((r["def_key"], r["band"], r["period_key"], r["stat_key"]), []).append(r)
    lines = []
    for key, rs in groups.items():
        if len({r["slug"] for r in rs}) < 2:
            continue
        names = cl._join_and([r["report"] for r in rs])
        if len({r["value_num"] for r in rs}) == 1:
            lines.append(f"{names} agree: {rs[0]['figure']} ({rs[0]['statistic']}, {rs[0]['band']}, {rs[0]['period']}).")
        else:
            figs = cl._join_and([f"{r['figure']} ({r['report']})" for r in rs])
            lines.append(f"{names} measure it the same way for {rs[0]['band']} in {rs[0]['period']} and print different "
                         f"figures: {figs}.")
    return lines or [NO_TWO]
