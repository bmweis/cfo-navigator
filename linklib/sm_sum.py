"""Round 16: when code may add a report's separate Sales and Marketing lines into one S&M figure (Brian, 2026-12-19).

The rule: both lines are MEANS, from the same report, band, period and population (and the same denominator and unit). Then the sum is
a real figure and is labelled "Sales plus marketing, added from two lines {Report} prints separately", marked as ours, never the
report's. Anything else (a median, a quartile, an unlabelled or "other" statistic) is shown side by side and never summed: the line
says "Sales and marketing are printed separately; their medians can't be added." (the word "medians" only when every figure is a median,
"means" when every one is a mean, "figures" for anything else, since an unlabelled statistic is not a median).

No loaded report prints separate mean Sales and Marketing lines today (Mostly Metrics' lines carry the stored statistic "other", and the
report's own text treats them as medians), so in production only the "can't be added" sentence appears. The addition path is built and
tested on synthetic mean rows."""
from __future__ import annotations

from . import figures as fg
from . import table_render as tr

def not_added(word: str = "figures") -> str:
    return f"Sales and marketing are printed separately; their {word} can't be added."


NOT_ADDED = not_added()          # the generic wording; pairs() names the statistic when both lines print the same one


def _stat_word(rows: list[dict]) -> str:
    """"medians" only when every row is a median, "means" when every row is a mean, else "figures" (a "not printed" or "other"
    statistic is not a median, and Mostly Metrics' spend rows store exactly that)."""
    stats = {str(fg.stat_of(r) or "").strip().lower() for r in rows}
    if stats == {"median"}:
        return "medians"
    if stats == {"mean"}:
        return "means"
    return "figures"


def _dept(r: dict) -> str:
    d = fg.dept_spend_key(r.get("metric"))
    if d in ("sales", "marketing"):
        return d
    line = fg.expense_line_of(str(r.get("metric") or ""), str(r.get("denominator") or ""), str(r.get("unit") or ""))
    return {"sales": "sales", "mkt": "marketing"}.get(line, "")


def _is_mean(r: dict) -> bool:
    return str(fg.stat_of(r) or "").strip().lower() == "mean"


def _cell(r: dict) -> tuple:
    return (r.get("report_slug"), fg._band_key(r.get("band")), str(r.get("data_period") or ""), fg._seg_key(r.get("segment")),
            fg.denominator_group(r.get("denominator"))[0], fg.unit_of(r))


def pairs(rows: list[dict]) -> list[dict]:
    """One record per report cell that prints BOTH a Sales line and a Marketing line (and no combined S&M line of its own):
    {report, band, period, added (bool), value (float|None), sales, marketing, line}."""
    cells: dict[tuple, dict] = {}
    for r in rows:
        d = _dept(r)
        if d and r.get("value_num") is not None:
            cells.setdefault(_cell(r), {}).setdefault(d, []).append(r)
    out = []
    for k, by in cells.items():
        if "sales" not in by or "marketing" not in by:
            continue
        s_rows, m_rows = by["sales"], by["marketing"]
        s, m = s_rows[0], m_rows[0]
        means = all(_is_mean(x) for x in s_rows + m_rows)
        one_each = len(s_rows) == 1 and len(m_rows) == 1
        unit = "%" if tr._cell(s.get("unit")) in ("%", "percent") else (tr._cell(s.get("unit")) or "")
        rec = {"report": fg.report_cite_name(s), "report_slug": s.get("report_slug"), "band": s.get("band") or "", "period": s.get("data_period") or "",
               "sales": s.get("figure_key"), "marketing": m.get("figure_key"), "added": False, "value": None,
               "line": not_added(_stat_word(s_rows + m_rows))}
        if means and one_each:
            total = s["value_num"] + m["value_num"]
            v = lambda x: fg._num(x) + unit
            rec.update(added=True, value=total,
                       line=(f"Sales plus marketing, added from two lines {rec['report']} prints separately: {v(total)} "
                             f"({v(s['value_num'])} plus {v(m['value_num'])}, means, {rec['period']}). "
                             "This is our sum, not a figure the report prints."))
        out.append(rec)
    return out


def see_lines(rows: list[dict]) -> list[str]:
    """The lines for "See the numbers": each combined figure, then the can't-be-added sentence once when any pair could not be added."""
    ps = pairs(rows)
    lines = [p["line"] for p in ps if p["added"]]
    for p in ps:
        if not p["added"] and p["line"] not in lines:
            lines.append(p["line"])           # one sentence per distinct wording, so mixed pairs name no statistic they lack
    return lines
