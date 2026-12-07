"""The shape of a benchmark answer, assembled by code (2026-12).

Top to bottom: the model's bottom line and "who says what" prose, one chart, "See the numbers" (collapsed: the level
tables, plan figures, computed shift lines, the 2020-2022 note and what was left out), "About these reports" (collapsed),
and one line naming each cited report. Everything but the prose is built here from the sent rows; the model writes none of
it. A turn with no chart (several metrics: spend by function, margins by line, headcount) keeps its tables inline where
the model put their placeholders, and gets only the footer.
"""
from __future__ import annotations

import re

from . import chart_render
from . import figures as fg
from . import table_render as tr

SEE_TITLE = "See the numbers"
_DERIVED_PHRASE = re.compile(r"\s*\(?\s*;?\s*derived from stored reports\s*\)?(?=[.,;\s]|$)", re.I)
_WHAT_SHIFTED_HEAD = re.compile(r"^\s*(?:#{1,6}\s*|\*\*)?what(?:'s| is)? (?:shifted|changing)\b[^\n]*$", re.I)


def clean_model_text(text: str, clauses: list[str]) -> str:
    """The model's prose without anything code now writes: table and shift placeholders, a stray "What shifted" heading, and
    any line the model copied from a clause the system places itself."""
    t = tr.PLACEHOLDER.sub("", tr._PARTIAL_TAIL.sub("", text or ""))
    t = tr.SHIFTS_PLACEHOLDER.sub("", t)
    t = _DERIVED_PHRASE.sub("", t)          # the system labels a computed line once, inside "See the numbers"
    keep = []
    for para in re.split(r"\n\s*\n", t):
        p = para.strip()
        if not p or _WHAT_SHIFTED_HEAD.match(p) or any(c and c.strip() and p == c.strip() for c in clauses):
            continue
        keep.append(p)
    return "\n\n".join(keep)


def report_names(rows: list[dict], cite) -> list[tuple[int, str]]:
    """[(n, name)] for each cited report among `rows`, in citation order."""
    seen: dict[int, str] = {}
    for r in rows:
        n = cite(r)
        if n and n not in seen:
            seen[n] = fg.report_cite_name(r)
    return sorted(seen.items())


def sources_block(rows: list[dict], cite) -> str:
    items = report_names(rows, cite)
    if not items:
        return ""
    return ":::srcline\n" + " · ".join(f"[{n}] {name}" for n, name in items) + "\n:::"


def see_title(n_reports: int = 0, plans: bool = False, left_out: bool = False) -> str:
    """The link label. Always "See the numbers": a longer label wrapped on a phone. What the block holds is the block's job."""
    return SEE_TITLE


def assemble_chart_answer(text: str, ps, shifts: list[dict], cite, wants=None, max_shift_lines: int = tr.SHIFT_LINES,
                          note: str = "") -> tuple[str, dict]:
    """(answer text, tinfo) for a turn with a chart. `note` is the site's 2020 to 2022 note text ("" for none)."""
    from . import period_note as pn
    rows = list(ps.table_rows)
    bands = {b for b in ((getattr(s, "band", "") or "").strip() for s in getattr(ps, "subs", []) or []) if b}
    band = next(iter(bands)) if len(bands) == 1 else ""
    prose = clean_model_text(text, list(ps.see_clauses))
    tables_md, tinfo = tr.render_tables("", rows, cite, wants=wants, band=band)     # "" puts every table at the end, in order
    tinfo["fallback"] = []                                                           # the tables are meant to go in the block
    about = tinfo.pop("about", "")
    shift_md, sinfo = tr.render_shifts("{{shifts}}", shifts, cite, max_lines=max_shift_lines)
    shift_md, n_cited = tr.cite_shifts(shift_md, shifts, cite)
    if sinfo.get("lines"):
        tinfo["shifts"] = sinfo
    if n_cited:
        tinfo["shift_lines_cited"] = n_cited
    body = [b for b in (tables_md.strip(),) if b]
    if shift_md.strip():
        body.append("**Changes between editions**\n\n" + shift_md.strip())
    body.extend(c for c in ps.see_clauses if c)
    see = "\n\n".join(body)
    trig = pn.triggering_periods(list(tinfo.get("periods") or []), getattr(ps, "shifts", None))
    see, pinfo = pn.apply_note(see, note, trig)
    ps.period_note = pinfo
    n_reports = len(report_names(rows, cite))
    title = see_title(n_reports, bool(tinfo.get("plans_line")), bool(ps.see_clauses))
    parts = [prose, chart_render.block(ps.chart)]
    if see.strip():
        parts.append(f"::: {title}\n{see}\n:::")
    if about:
        parts.append(about)
    src = sources_block(rows, cite)
    if src:
        parts.append(src)
    tinfo["chart"] = ps.chart.get("kind")
    return "\n\n".join(p for p in parts if p), tinfo
