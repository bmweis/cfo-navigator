"""Code-built figure tables for FP&A Buddy answers (spend and gross margin).

The model used to write these tables from the sent figure rows and kept getting them wrong (swapped labels,
an invented "Match note" column, rows out of size order, pasted prose in cells, two editions in one column).
Now the model writes a placeholder, {{table:spend}} or {{table:margins}}, where each table belongs, and this
module replaces it with a markdown pipe table built from the rows that were actually sent. Every cell comes
from a sent row's own fields; nothing is looked up, averaged or rewritten. The model never sees the table.

A leaf module apart from linklib.figures (pure functions, no I/O) so the agent and the tests share one copy.
Order: public (band-less) rows first, then bands smallest to largest by upper then lower edge, newest edition
first inside a band. Medians, means, targets and different bases are never merged into one range."""
from __future__ import annotations

import re

from . import ai_spread as sp
from . import figures as fg

KINDS = ("ai_spread", "headcount", "mix", "spend", "margins")
PLACEHOLDER = re.compile(r"\{\{\s*table\s*:\s*([A-Za-z_]+)\s*\}\}")
_PARTIAL_TAIL = re.compile(r"\{\{[^}]*$")
SPEND_ROW_CAP = 16
MARGIN_ROW_CAP = 12
COUNT_ROW_CAP = 12
MIX_COLS_CAP = 4
HEADER_MAX = 40       # characters of a mix column header before the period moves under the table

_ITEM_ORDER = ("sm", "rd", "ga", "cs", "opex")
_ITEM_LABEL = {"sales": "Sales", "mkt": "Marketing", "sm": "S&M", "rd": "R&D", "ga": "G&A", "cs": "Customer success", "opex": "Total opex"}


def placeholder(kind: str) -> str:
    return "{{table:" + kind + "}}"


_BANNED_THUMB = re.compile(r"rule[\s-]of[\s-]thumb", re.I)


def _cell(s) -> str:
    """One value or a short label: no pipes, no line breaks, no stray spaces. A stored heuristic label that uses the banned phrase reads "planning
    heuristic" here (rendering only; nothing stored is rewritten)."""
    return _BANNED_THUMB.sub("planning heuristic", re.sub(r"\s+", " ", str(s if s is not None else "")).replace("|", "/").strip())


_COUNT_UNITS = ("count", "fte", "ftes", "employees", "people", "headcount")
_LONG_DECIMAL = re.compile(r"(?<![\d.])([-+]?\d[\d,]*)\.(\d{3,})")


def _unit(r: dict) -> str:
    u = (r.get("unit") or "").strip()
    if "%" in u or u.lower() in ("percent", "pct"):
        return "%"
    if u.lower() in _COUNT_UNITS:
        return ""
    if u.lower() in ("x", "\u00d7"):
        return "x"                    # a ratio reads "1.46x", never "1.46 x"
    return " " + u if u else ""


def round_text(v: str) -> str:
    """Never more digits than a report prints: a number with three or more decimals (74.5783946473) is shown to
    one decimal (74.6). One or two decimals are left as stored. Display only; the stored figure is unchanged."""
    def one(m: re.Match) -> str:
        try:
            return f"{round(float(m.group(1).replace(',', '') + '.' + m.group(2)), 1):.1f}"
        except ValueError:
            return m.group(0)
    return _LONG_DECIMAL.sub(one, v)


def value_text(r: dict) -> str:
    v = round_text(_cell(r.get("value")))
    if "%" in v:
        return v
    return v + _unit(r)


_PLAIN_BAND = re.compile(r"^(?:under |over |<|>)?\$\d[\d.,]*[mkb]?(?:\s*(?:-|to)\s*\$?\d[\d.,]*[mkb]?)?\+?$", re.I)


def _money(x: float) -> str:
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if x >= div:
            n = x / div
            return (str(int(n)) if float(n).is_integer() else f"{n:g}") + suf
    return str(int(x))


def band_display(b: str) -> str:
    """One spelling for a size band in a table: "$20M-$50M" and "$20-50M" both read "$20-50M"; "Under $1M" reads
    "<$1M". Only a plain money band is respelled; anything else (a caveat in the text, a segment, "All") is
    shown as printed. Display only; the stored band is unchanged."""
    t = _cell(b)
    if not t or not _PLAIN_BAND.match(t):
        return t
    p = fg.parse_band(t)
    if p is None or p["kind"] != "money":
        return t
    lo, hi = p["lo"], p["hi"]
    if hi == float("inf"):
        return f"${_money(lo)}+"
    if lo == 0:
        return f"<${_money(hi)}"
    if lo == hi:
        return t
    a, bb = _money(lo), _money(hi)
    return f"${a[:-1]}-{bb}" if a[-1] == bb[-1] else f"${a}-${bb}"


def _basis_text(r: dict) -> str:
    g = r.get("basis_group")
    if g in ("revenue", "arr"):
        return {"revenue": "percent of revenue", "arr": "percent of ARR"}[g]
    d = _cell(r.get("denominator"))
    return d or "not stated"


def _is_target(r: dict) -> bool:
    return fg.is_estimate(r) or fg.is_rule_of_thumb(r) or _stat_is_target(r)


def _stat_is_target(r: dict) -> bool:
    return bool(re.search(r"\b(?:targets?|benchmark target|plan|goal)\b", (r.get("statistic") or "").lower()))


# One display map for a stored statistic: plain words and spaces, never an underscore. p25, p75 and p90 stay as printed.
_STAT_DISPLAY = {"top_quartile": "top quartile", "bottom_quartile": "bottom quartile",
                 "upper_quartile": "upper quartile", "lower_quartile": "lower quartile", "top_decile": "top decile",
                 "bottom_decile": "bottom decile"}


def statistic_display(stat) -> str:
    s = _cell(stat)
    return _STAT_DISPLAY.get(s.lower()) or s.replace("_", " ")


def statistic_text(r: dict) -> str:
    """The standard statistic in plain words (median, mean, top quartile, bottom quartile, p90, p75, p25, p10), else
    the stored one (display map applied): the printed label stays in the report the row links to. Only a statistic that
    itself says target, plan or goal prints "target"; a forward estimate keeps its statistic and is marked in the
    Report and period cell."""
    if _stat_is_target(r) or (r.get("std") or {}).get("statistic") == "target":
        return "target"
    if fg.is_rule_of_thumb(r):
        return "planning heuristic"
    if fg.statistic_not_printed(r):
        return fg.STAT_NOT_PRINTED_TEXT
    return statistic_display(fg.stat_of(r)) or "not stated"


def _band_text(r: dict) -> str:
    b = _cell(r.get("band"))
    if not b or fg.parse_band(b) is None and b.lower() in ("all", "n/a", "na", "none"):
        txt = "All sizes" if not b or b.lower() == "all" else b
    else:
        txt = band_display(b)
    if r.get("match") == "adjacent_band" or r.get("band_context"):
        txt += " (adjacent band)" if b and fg.parse_band(b) is not None else " (context)"
    return txt


def _edition_rank(r: dict) -> tuple:
    return (-fg._year_num(r.get("report_year")), -fg.period_year(r.get("data_period")))


def _size_rank(r: dict) -> tuple:
    """Band-less (public index) first, then smallest to largest by upper then lower edge."""
    b = (r.get("band") or "").strip()
    if not b or fg.parse_band(b) is None:
        return (0 if not b else 2, 0.0, 0.0, "")
    k = fg.band_sort_key(b)
    return (1, k[1], k[2], "")


def _hygiene_rank(r: dict) -> tuple:
    """(estimate, segment, company) flags, each 0 first. An estimate or forecast row ("2026E") ranks after actual-period rows;
    a segment-specific row ranks after all-segment rows UNLESS a segment was asked (the prestep stamps segment_asked on
    every row it gathers: then the rows are what was asked and none ranks by segment). Never a drop."""
    seg = 0 if r.get("segment_asked") or fg.segment_is_all(r.get("segment")) else 1
    return (1 if fg.is_estimate(r) else 0, seg, 1 if fg.is_company_row(r) else 0)


_LEVEL_ORDER = {"typical": 0, "strong": 1, "elite": 2, "weak": 3, "lagging": 4}


def level_rank(r: dict) -> int:
    """Pulse order inside one edition and band: typical, strong, elite, weak, lagging (std.level). A row with no level
    (an unstamped row, a target, "other") is 0, so unstamped rows keep the order they had."""
    return _LEVEL_ORDER.get((r.get("std") or {}).get("level") or "", 0)


def row_order_key(r: dict) -> tuple:
    return (_size_rank(r) + _hygiene_rank(r) + _edition_rank(r) + (level_rank(r), fg.statistic_rank(fg.stat_of(r)))
            + (str(r.get("source") or ""), str(r.get("figure_key"))))


def canonical_display(name) -> str:
    """A canonical metric name in sentence case: first letter capital, other words lower case, acronyms (ARR, NDR)
    and words with digits or symbols as written. "Net Dollar Retention" gives "Net dollar retention"."""
    out = []
    text = _cell(name)
    # K12: an expense line reads as its abbreviation everywhere (chart titles, table headings): "S&M expense", never "Sales & marketing expense"
    for rx, abbr in ((r"\bsales\s*(?:&|&amp;|and)\s*marketing\b", "S&M"), (r"\bresearch\s*(?:&|&amp;|and)\s*development\b", "R&D"),
                     (r"\bgeneral\s*(?:&|&amp;|and)\s*administrative\b", "G&A")):
        text = re.sub(rx, abbr, text, flags=re.I)
    for i, w in enumerate(text.split()):
        keep = (w.isupper() and len(w) > 1) or any(c.isdigit() or c in "&/" for c in w)
        out.append(w if keep else (w[:1].upper() + w[1:].lower() if i == 0 else w.lower()))
    return " ".join(out)


def _item_of(r: dict) -> tuple[str, str]:
    """(sort key, label) for the line item a spend row is."""
    line = fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or "")
    if line:
        return (f"0{_ITEM_ORDER.index(line) if line in _ITEM_ORDER else 9}", _ITEM_LABEL.get(line, line))
    # A metric the registry resolved prints its one canonical name; an unresolved one keeps the raw name.
    canon = _cell(r.get("canonical_metric"))
    name = canonical_display(canon) if canon else _cell(r.get("metric"))
    return ("1" + name.lower(), name)


_PERIOD_SAYS_ESTIMATE = re.compile(r"\b(?:estimates?|estimated|forecasts?|forecasted|projected|projections?|budgets?|guidance|outlook)\b", re.I)


def _std_stamped(rows: list[dict]) -> bool:
    """True when every row resolves to a standard metric (SV1). One unstamped row sends the whole table down the
    unchanged path, so a table never mixes two ways of naming its lines."""
    return bool(rows) and all((r.get("std") or {}).get("metric") for r in rows)


# Round 15 (turn 285): a variant stored as shorthand reads in plain words ("LTM" is a trailing-12-months label the name map stores).
_VARIANT_WORDS = {"LTM": "trailing 12 months"}


def _std_item(r: dict, with_metric: bool) -> str:
    """The Line item label of a stamped row: its variant and form ("MRR", "churn"), led by the standard metric when the
    table holds more than one."""
    std = r.get("std") or {}
    lab = ", ".join(_VARIANT_WORDS.get(str(x), x) for x in (std.get("variant"), std.get("form")) if x)
    if with_metric:
        return canonical_display(std.get("metric")) + (f" ({lab})" if lab else "")
    return lab


def publisher_text(r: dict) -> str:
    """The publisher a table cell names: the report's short name when one is set ("KeyBanc"), else its source as stored
    ("KeyBanc Capital Markets"). The same name the chart rows use, so a table and the chart above it agree. Display only;
    the Sources entry still carries the full report name."""
    return _cell(r.get("short_name")) or _cell(r.get("source"))


def _report_text(r: dict, n: int | None) -> str:
    t = " ".join(x for x in (publisher_text(r), _cell(r.get("report_year"))) if x)
    per = _cell(r.get("data_period"))
    if per:
        t += f", {per}"
    if fg.is_estimate(r) and not _stat_is_target(r):
        # a forward estimate keeps its stored statistic; the period cell says what it is, once: a period that already
        # says "(estimate)" is not followed by ", estimate"
        if re.search(r"expectation", str(r.get("note") or ""), re.I):
            t += ", respondent expectation"
        elif not _PERIOD_SAYS_ESTIMATE.search(per):
            t += ", estimate"
    if r.get("older_fallback"):
        t += f" (older data, {r.get('older_data_year') or fg._year_num(r.get('report_year'))})"
    return t + (f" [{n}]" if n else "")


NO_PAGE = "page not recorded"


def _use(cite, r: dict):
    """cite(r), and when cite can, note that this row is printed so its page joins its report's Sources entry."""
    if cite is None:
        return None
    u = getattr(cite, "use", None)
    return u(r) if u else cite(r)


def _plain(cite):
    """A fresh callable around `cite` (a builder never changes the caller's), keeping `use` so a printed row's page still reaches
    its Sources entry."""
    if cite is None:
        return None
    f = lambda r, _c=cite: _c(r)
    if getattr(cite, "use", None):
        f.use = cite.use
        f.peek = getattr(cite, "peek", None)
    return f


def page_cell(rows: list[dict], cite) -> str:
    """The Page cell of a table row built from `rows`: their pages, ascending ("p. 16", "pp. 16 and 26"), or "page not
    recorded" when none of them stored one. Each row is noted as used so its page reaches the Sources entry."""
    for r in rows:
        _use(cite, r)
    return fg.pages_text(r.get("page") for r in rows) or NO_PAGE


def _table(head: list[str], body: list[list[str]]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(row) + " |" for row in body]
    return "\n".join(out)


def _fmt_num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:.1f}".rstrip("0").rstrip(".")


def _publisher(r: dict) -> str:
    """The publisher family a point belongs to: the "Same series as" family where one is set, a republisher's
    cited original when it names one, else the source. A publisher's two editions are ONE source."""
    return str(r.get("series") or r.get("family_key") or r.get("source") or "").strip().lower()


def _dropped(rows: list[dict], kept: list[dict]) -> list[dict]:
    keep = {id(r) for r in kept}
    return [{"figure_key": r.get("figure_key"), "report": r.get("report_slug"), "metric": _cell(r.get("metric")),
             "band": _cell(r.get("band"))} for r in rows if id(r) not in keep][:20]


ORDER_NOTE = "Rows run public first, then by size band, newest edition first."


def select_rows(rows: list[dict], cap: int, within) -> list[dict]:
    """The rows a capped table keeps, chosen BEFORE the display sort so the cap never cuts the newest data.
    Rule: every publisher's newest edition per band comes first, taking one row from each publisher-and-band group
    in turn (public, band-less groups ahead of banded ones, then the more recent edition), then the next row of
    each group, and so on; rows of an older edition fill what is left. Estimate rows ("2026E") rank after every
    actual row and, when no segment was asked, segment-specific rows after all-segment rows (_hygiene_rank); both
    are printed when room allows, never dropped here. `within` orders the rows inside one group.
    Returns at most `cap` rows; the caller sorts them for display."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((fg._edition_key(r)[0], fg._band_key(r.get("band"))), []).append(r)
    ranked: list[tuple] = []
    for g in groups.values():
        newest = min(g, key=_edition_rank).get("report_slug")
        cur = sorted([r for r in g if r.get("report_slug") == newest], key=within)
        old = sorted([r for r in g if r.get("report_slug") != newest], key=lambda r: (_edition_rank(r), within(r)))
        for i, r in enumerate(cur):
            ranked.append(_hygiene_rank(r) + (0, i, _size_rank(r)[0] != 0) + _edition_rank(r) + _size_rank(r)[1:3] + (str(r.get("source") or ""), str(r.get("figure_key")), id(r), r))
        for i, r in enumerate(old):
            ranked.append(_hygiene_rank(r) + (1,) + _edition_rank(r) + (i,) + (str(r.get("source") or ""), str(r.get("figure_key")), id(r), r))
    ranked.sort(key=lambda t: t[:-2])
    return [t[-1] for t in ranked[:cap]]


def _group_key(r: dict) -> tuple:
    """The table row a figure lands in, for the row cap: item, band, report, period, segment (a top-tier name joins its
    report's all-company row), estimate or not. Close to the display grouping, independent of which columns show."""
    seg = "" if _is_top_tier(r) or fg.segment_is_all(r.get("segment")) else str(r.get("segment") or "").casefold()
    return (_item_of(r)[0], fg._band_key(r.get("band")), r.get("report_slug"), str(r.get("data_period") or ""), seg,
            fg.is_estimate(r))


def select_groups(rows: list[dict], cap: int, within) -> list[dict]:
    """select_rows with the cap counted in TABLE ROWS (one band, report and period) rather than figures, since a level
    table puts a report's weak, typical and good figures in one row. Rows come in select_rows' priority order."""
    ordered = select_rows(rows, len(rows), within)
    seen: set = set()
    kept: list[dict] = []
    for r in ordered:
        k = _group_key(r)
        if k in seen or len(seen) < cap:
            seen.add(k)
            kept.append(r)
    return kept


def table_statistic_intent(rows: list[dict], wants: dict | None) -> tuple[list[dict], int]:
    """The statistic rule for a code-built table (fg.apply_statistic_intent still serves the shift lookup). A level table
    has a column for every level, so weak, good and better figures are kept for a plain or "typical" question; what a
    plain question leaves out is the rest: minimum, maximum, target and "other" rows, and only when a central or level
    figure is present (a question never ends up with an empty table). A best, range or extreme question keeps all."""
    wants = wants or {}
    if wants.get("best") or wants.get("range") or wants.get("extreme"):
        return rows, 0
    keep_if = lambda r: level_of(r)[0] is not None
    if not any(keep_if(r) or fg.statistic_rank(fg.stat_of(r)) <= 2 for r in rows):
        return rows, 0
    keep = [r for r in rows if keep_if(r) or fg.statistic_rank(fg.stat_of(r)) <= 2]
    return keep, len(rows) - len(keep)


def _is_expense_row(r: dict) -> bool:
    return bool(fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or ""))


def _segment_text(r: dict) -> str:
    seg = _cell(r.get("segment"))
    return "All" if fg.segment_is_all(seg) else seg


def _basis_line(shown: list[dict]) -> str:
    """"Basis as printed: ..." for a table whose rows all share one denominator group: the most frequent raw
    wording, and a note when publishers worded it differently."""
    raws: dict[str, int] = {}
    for r in shown:
        raws[_basis_text(r)] = raws.get(_basis_text(r), 0) + 1
    top = max(raws, key=lambda k: (raws[k], -len(k)))
    return f"Basis as printed: {top}" + (" (publisher wording varies slightly)" if len(raws) > 1 else "")


# --- level columns (Weak, Typical, Good, Better, Best in class) ----------------------------------------------------
# A benchmark table has one row per band and report, with the report's own figures across the page by level instead of a
# Statistic column down it. Nothing is averaged or inferred: a figure sits in the column its own statistic names, a
# statistic that is not the column's default is shown beside the figure ("101% (mean)", "40% (p10)"), and a cell with no
# figure is "\u2014". A report's named top-performer group (ICONIQ Pacesetters) fills Best in class only in that report's
# own row for the same band and period, labelled with its printed name. A "statistic not printed" figure never goes in
# a level column; it is listed under the table.
LEVEL_NAMES = ("Weak", "Typical", "Good", "Better", "Best in class")
_BEST = 4
_LEVEL_OF_STAT = {"p25": (0, ""), "bottom_quartile": (0, ""), "lower_quartile": (0, ""), "p10": (0, "p10"),
                  "bottom_decile": (0, "p10"),
                  "median": (1, ""), "mean": (1, "mean"),
                  "p75": (2, ""), "top_quartile": (2, ""), "upper_quartile": (2, ""),
                  "p90": (3, ""), "top_decile": (3, "")}


# Direction (figures.metric_direction). A lower-is-better metric mirrors the positional statistics: p25 is its Good figure and
# p75 its Weak one. Performance-labelled statistics (top / bottom quartile) stay as printed. A neutral metric (a spend line, a
# headcount share) has no good end: its columns read Low, Typical, High.
_LEVEL_OF_STAT_LOWER = {"p25": (2, ""), "lower_quartile": (2, ""), "p10": (3, ""), "p75": (0, ""), "upper_quartile": (0, ""),
                        "p90": (0, "p90")}
_LEVEL_OF_STAT_NEUTRAL = {"p25": (0, ""), "bottom_quartile": (0, ""), "lower_quartile": (0, ""), "p10": (0, "p10"),
                          "bottom_decile": (0, "p10"), "p75": (2, ""), "top_quartile": (2, ""), "upper_quartile": (2, ""),
                          "p90": (2, "p90"), "top_decile": (2, "p90")}
LEVEL_NAMES_NEUTRAL = ("Low", "Typical", "High", "High", "High")


def level_names(rows: list[dict]) -> tuple:
    """The level column names for a table: Low, Typical, High when every row is a neutral metric, else Weak..Best in class."""
    return LEVEL_NAMES_NEUTRAL if rows and all(fg.metric_direction(r) == "neutral" for r in rows) else LEVEL_NAMES


def _is_top_tier(r: dict) -> bool:
    """A named top-performer group of the report (Pacesetters). "Others" is the rest of that split, not the best."""
    seg = " ".join(str(r.get("segment") or "").split()).casefold()
    if not seg or seg == "others":
        return False
    return seg in fg.PERFORMANCE_TIER_SEGMENTS or (r.get("std") or {}).get("cohort") == "performance_tier"


def level_of(r: dict):
    """(column index, label) for a figure row: the level its statistic names and the statistic when it is not that
    column's default; (None, label) for a statistic with no level (a target, a minimum, a single value)."""
    from . import standard_view as sv
    if _is_top_tier(r):
        return _BEST, _cell(r.get("segment"))
    if _stat_is_target(r):
        return None, "target"
    st = sv.normalize_statistic(fg.stat_of(r)).casefold().replace(" ", "_")
    d = fg.metric_direction(r)
    if d == "lower" and (r.get("std") or {}).get("statistic_note") == "quartile_by_default":
        # A printed p25/p75 that the standard view read as a quartile is still POSITIONAL: for a lower-is-better metric
        # the lower percentile is the good end (E5). Quartiles a report prints in words keep their performance meaning.
        st = {"bottom_quartile": "p25", "top_quartile": "p75"}.get(st, st)
    hit = None
    if d == "lower":
        hit = _LEVEL_OF_STAT_LOWER.get(st)
    elif d == "neutral":
        hit = _LEVEL_OF_STAT_NEUTRAL.get(st)
    hit = hit or _LEVEL_OF_STAT.get(st)
    if hit:
        return hit
    return None, statistic_display(fg.stat_of(r)) or "not stated"


def _level_cell(r: dict, label: str) -> str:
    return value_text(r) + (f" ({label})" if label else "")


def level_grid(shown: list[dict], lead, tail):
    """Group `shown` rows (already in display order) into one row per lead+tail cells, a figure per level.
    lead(r) and tail(r) return the cells before and after the level columns; two rows that print the same cells share a
    row unless a level is already filled (a second median starts a new row). Returns (groups, not_printed) where a group
    is {"r": first row, "cells": [str|None]*5, "other": [str]}."""
    groups: list[dict] = []
    index: dict[tuple, list[dict]] = {}
    not_printed: list[dict] = []
    tops: list[dict] = []

    def key_of(r: dict) -> tuple:
        return (tuple(lead(r)), tuple(tail(r)))

    for r in shown:
        if fg.statistic_not_printed(r):
            not_printed.append(r)
        elif _is_top_tier(r):
            tops.append(r)
        else:
            i, label = level_of(r)
            k = key_of(r)
            g = None
            for cand in index.get(k, []):
                if i is None or cand["cells"][i] is None:
                    g = cand
                    break
            if g is None:
                g = {"r": r, "cells": [None] * 5, "other": [], "rows": []}
                groups.append(g)
                index.setdefault(k, []).append(g)
            g["rows"].append(r)
            if i is None:
                g["other"].append(_level_cell(r, label))
            else:
                g["cells"][i] = _level_cell(r, label)
    for r in tops:
        # Same report, band and period as an all-company row of the group; no such row gives it its own row.
        k = key_of(dict(r, segment="", _orig=r))
        g = next((c for c in index.get(k, []) if c["cells"][_BEST] is None), None)
        if g is None:
            g = {"r": r, "cells": [None] * 5, "other": [], "rows": []}
            groups.append(g)
            index.setdefault(key_of(r), []).append(g)
        g.setdefault("rows", []).append(r)
        g["cells"][_BEST] = _level_cell(r, _cell(r.get("segment")))
    return groups, not_printed


def _or_list(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " or " + words[-1]


def _levels_note(present: list[int]) -> str:
    """One note, only when Typical is the only level column left (Brian, 2026-12-07). Never names a missing level."""
    return "*Only typical figures in these reports.*" if present == [1] else ""


def level_table(shown: list[dict], lead_head: list[str], tail_head: list[str], lead, tail, cite) -> tuple[str, list[dict]]:
    """(markdown, rows not placed). The pipe table with level columns (only the levels some row fills), an "Other"
    column only when a figure has no level, the dropped-levels note, and the "statistic not printed" line. When every
    row is not printed only the line is left."""
    groups, not_printed = level_grid(shown, lead, tail)
    out: list[str] = []
    if groups:
        present = [i for i in range(5) if any(g["cells"][i] for g in groups)]
        has_other = any(g["other"] for g in groups)
        names = level_names(shown)
        head = lead_head + [names[i] for i in present] + (["Other"] if has_other else []) + tail_head
        body = [lead(g["r"]) + [g["cells"][i] or "\u2014" for i in present]
                + ([", ".join(g["other"]) or "\u2014"] if has_other else []) + tail(g["r"]) for g in groups]
        # A field that is the same in every row (Period, Basis) is printed once above the table, not in every row.
        caption = []
        if len(body) > 1:
            for name in ("Period", "Basis"):
                if name in head[len(head) - len(tail_head):]:
                    ci = head.index(name, len(head) - len(tail_head))
                    vals = {b[ci] for b in body}
                    if len(vals) == 1:
                        caption.append(f"{name}: {next(iter(vals))}")
                        head.pop(ci)
                        for b in body:
                            b.pop(ci)
        head.append("Page")
        for b, g in zip(body, groups):
            b.append(page_cell(g.get("rows") or [g["r"]], cite))
        if caption:
            out.append("*" + ". ".join(caption) + ".*")
        out.append(_table(head, body))
        note = _levels_note(present)
        if note:
            out.append(note)
    if not_printed:
        parts = [f"{_band_text(r)}, {value_text(r)} in {_report_text(r, _use(cite, r))}" for r in not_printed]
        out.append("Statistic not printed (not placed in a level column): " + "; ".join(parts) + ".")
    return "\n\n".join(out), not_printed


def build_metric_table(rows: list[dict], cite) -> tuple[str, dict]:
    """The table for percent rows that are not expense lines (ARR growth, retention, ...). Headed by the canonical
    metric name(s), never "Spend by function". The Line item column shows only when more than one metric is printed;
    the Basis column only when the printed bases differ in substance (otherwise one line under the table); a Segment
    column only when some printed row has a segment other than all."""
    kept = select_groups(rows, SPEND_ROW_CAP, lambda r: (_item_of(r)[0], fg.statistic_rank(fg.stat_of(r))))
    shown = sorted(kept, key=lambda r: (_item_of(r)[0],) + row_order_key(r))
    capped = max(len(rows) - len(shown), 0)
    names: list[str] = []
    for r in shown:
        n = _item_of(r)[1]
        if n not in names:
            names.append(n)
    multi = len(names) > 1
    item_of = lambda r: _item_of(r)[1]
    if _std_stamped(shown):
        # Standard view: the heading is the standard metric; the Line item column shows only a variant or form that
        # differs between rows ("MRR", "churn"), never the raw printed name.
        metrics = []
        for r in shown:
            m = canonical_display(r["std"]["metric"])
            if m not in metrics:
                metrics.append(m)
        labels = {id(r): _std_item(r, len(metrics) > 1) for r in shown}
        multi = len(set(labels.values())) > 1
        item_of = lambda r: labels[id(r)] or metrics[0]
        names = metrics
        if not multi and len(metrics) == 1 and next(iter(labels.values()), ""):
            names = [f"{metrics[0]} ({next(iter(labels.values()))})"]
    groups = {fg.denominator_group(r.get("denominator"))[0] for r in shown}
    one_basis = len(groups) == 1
    segs = any(_segment_text(r) != "All" for r in shown if not _is_top_tier(r))      # a top-tier name sits in its Best in class cell
    lead_head = (["Line item"] if multi else []) + ["Band"] + (["Segment"] if segs else [])
    tail_head = ([] if one_basis else ["Basis"]) + ["Report and period"]
    lead = lambda r: ([item_of(r)] if multi else []) + [_band_text(r)] + ([_segment_text(r)] if segs else [])
    tail = lambda r: ([] if one_basis else [_basis_text(r)]) + [_report_text(r, cite(r))]
    tbl, _np = level_table(shown, lead_head, tail_head, lead, tail, cite)
    md = f"**{' and '.join(names)}**\n\n" + tbl
    if one_basis:
        md += "\n\n" + _basis_line(shown)
    return md, {"rows": len(shown), "capped": capped, "dropped": _dropped(rows, kept),
                "periods": [r.get("data_period") for r in shown]}


def build_spend(rows: list[dict], cite) -> tuple[str, dict]:
    """(markdown, info). rows: the sent percent rows; cite(row) -> the [n] of the row's report document. Expense-line
    rows (S&M, R&D, G&A, ...) get the "Spend by function" table; any other percent row (ARR growth, retention) gets its
    own table headed by its canonical metric, so growth is never shown as spend."""
    exp = [r for r in rows if _is_expense_row(r)]
    other = [r for r in rows if not _is_expense_row(r)]
    if other and not exp:
        return build_metric_table(other, cite)
    if other:
        md1, i1 = _build_expense_table(exp, cite)
        md2, i2 = build_metric_table(other, cite)
        return md1 + "\n\n" + md2, {"rows": i1["rows"] + i2["rows"], "capped": i1["capped"] + i2["capped"],
                                    "dropped": i1["dropped"] + i2["dropped"],
                                    "periods": i1["periods"] + i2["periods"]}
    return _build_expense_table(exp, cite)


def _build_expense_table(rows: list[dict], cite) -> tuple[str, dict]:
    kept = select_groups(rows, SPEND_ROW_CAP, lambda r: (_item_of(r)[0], fg.statistic_rank(fg.stat_of(r))))
    shown = sorted(kept, key=lambda r: (_item_of(r)[0],) + row_order_key(r))
    capped = max(len(rows) - len(shown), 0)
    bases = []
    for r in shown:
        b = _basis_text(r)
        if b not in bases:
            bases.append(b)
    head_txt = "Spend by function, " + (" and ".join(bases) if bases else "percent of revenue")
    lead = lambda r: [_item_of(r)[1], _band_text(r)]
    tail = lambda r: [_basis_text(r), _report_text(r, cite(r))]
    tbl, _np = level_table(shown, ["Line item", "Band"], ["Basis", "Report and period"], lead, tail, cite)
    md = f"**{head_txt}**\n\n" + tbl
    return md, {"rows": len(shown), "capped": capped, "dropped": _dropped(rows, kept),
                "periods": [r.get("data_period") for r in shown]}


AI_SPREAD_LAYOUT = "per_report"      # "per_report": one small table under each report's name; "single": one table, Report first


def _spread_cells_by_report(cells: list[dict]) -> list[tuple[str, list[dict]]]:
    """[(report slug, its cells)] in table order; a cross-report cell has no single report and goes last, as its own group."""
    order: list[str] = []
    by: dict[str, list[dict]] = {}
    for c in cells:
        slug = c.get("slug") if c["kind"] == "same" else "\x00cross"
        if slug not in by:
            by[slug] = []
            order.append(slug)
        by[slug].append(c)
    return [(k, by[k]) for k in order]


def build_ai_spread(rows: list[dict], cite, layout: str | None = None) -> tuple[str, dict]:
    """The "AI spread" table: each AI group's own figure side by side, the groups in the order AI-native, AI-enabled,
    non-AI, all companies. Every report that prints the split for the metric shows it (up to AI_SPREAD_MAX_REPORTS, newest
    edition first), each report's cells together and each row with its own basis (a monthly-revenue retention is never
    set under an ARR basis). Same-report cells first, then (only for a metric no report splits) cross-report pairs, each
    labelled "directional, two reports". Never computes a gap: the table shows the figures the reports print.
    layout "per_report": a small table under each report's name; "single": one table with Report as the first column."""
    layout = layout or AI_SPREAD_LAYOUT
    cells = sp.cells(rows)
    shown: list[dict] = []
    metrics = []
    for c in cells:
        for _, r in c["rows"]:
            m = canonical_display(((r.get("std") or {}).get("metric")) or r.get("canonical_metric") or r.get("metric"))
            if m not in metrics:
                metrics.append(m)
    multi = len(metrics) > 1
    banded = any((r.get("band") or "").strip() for c in cells for _, r in c["rows"])
    cross = any(c["kind"] == "cross" for c in cells)

    owner: dict[int, tuple[dict, str]] = {}
    for c in cells:
        for role, r in c["rows"]:
            owner[id(r)] = (c, role)

    def met(r: dict) -> str:
        return canonical_display(((r.get("std") or {}).get("metric")) or r.get("canonical_metric") or r.get("metric"))

    def group_cell(r: dict) -> str:
        c, role = owner.get(id(r)) or owner[id(r["_orig"])]
        return sp.group_label(role, r) + (" (directional, two reports)" if c["kind"] == "cross" else "")

    def lead_for(with_report: bool):
        return lambda r: (([_report_text(r, cite(r))] if with_report else []) + ([met(r)] if multi else [])
                          + ([_band_text(r)] if banded else []) + [group_cell(r)])

    def tail_for(with_report: bool):
        return lambda r: ([] if with_report else [_cell(r.get("data_period")) or "not stated"]) + [_basis_text(r)]

    parts: list[str] = []
    if layout == "single":
        rows_in = [r for c in cells for _, r in c["rows"]]
        shown.extend(rows_in)
        head_l = ["Report and period"] + (["Metric"] if multi else []) + (["Band"] if banded else []) + ["Group"]
        tbl, _np = level_table(rows_in, head_l, ["Basis"], lead_for(True), tail_for(True), cite)
        md = "**AI spread**\n\n" + tbl
    else:
        for slug, grp in _spread_cells_by_report(cells):
            rows_in = [r for c in grp for _, r in c["rows"]]
            shown.extend(rows_in)
            first = grp[0]["rows"][0][1]
            if slug == "\x00cross":
                title = "Across two reports"
            else:
                title = fg.report_cite_name(first)          # the one citation format (display name alone when it has one)
                n = cite(first)
                title += f" [{n}]" if n else ""
            head_l = (["Metric"] if multi else []) + (["Band"] if banded else []) + ["Group"]
            tbl, _np = level_table(rows_in, head_l, ["Period", "Basis"], lead_for(False), tail_for(False), cite)
            parts.append(f"**{title}**\n\n" + tbl)
        md = "**AI spread**\n\n" + "\n\n".join(parts)
    if cross:
        md += ("\n\nRows marked directional, two reports come from two different reports (no report prints the split itself); "
               "they are not one survey's comparison.")
    return md, {"rows": len(shown), "capped": 0, "cells": len(cells), "cross": sum(1 for c in cells if c["kind"] == "cross"),
                "reports": len({c.get("slug") for c in cells if c["kind"] == "same"}),
                "dropped": [], "periods": [r.get("data_period") for r in shown]}


PLANS_CAP = 6


def split_plans(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """(rows for the table, plans for the plans line). A plan, estimate or expectation never takes an actual's place: when
    the same report prints an actual for the same line item and band, its plan rows leave the table for the plans line.
    A plan with no actual beside it in its report stays in the table (labelled as an estimate there), as before."""
    actual = {(r.get("report_slug"), _item_of(r)[1], fg._band_key(r.get("band"))) for r in rows if not fg.is_estimate(r)}
    keep, plans = [], []
    for r in rows:
        if fg.is_estimate(r) and (r.get("report_slug"), _item_of(r)[1], fg._band_key(r.get("band"))) in actual:
            plans.append(r)
        else:
            keep.append(r)
    return keep, plans


def plans_line(plans: list[dict], cite) -> str:
    """"Plans and expectations (not actuals): ..." one line under the table naming each plan row with its report and
    period. Never feeds a shift line. "" when there are none."""
    if not plans:
        return ""
    shown = sorted(plans, key=lambda r: (_item_of(r)[0], -fg.period_year(r.get("data_period")), str(r.get("figure_key"))))[:PLANS_CAP]
    parts = [f"{_item_of(r)[1]}{', ' + _band_text(r) if _band_text(r) else ''}, {statistic_text(r)} {value_text(r)}, {_report_text(r, cite(r))}"
             for r in shown]
    for r in shown:
        _use(cite, r)
    more = len(plans) - len(shown)
    return "Plans and expectations (not actuals): " + "; ".join(parts) + (f"; {more} more not shown" if more > 0 else "") + "."


def margin_sort_key(r: dict) -> tuple:
    """Public (band-less) rows first, then bands smallest to largest by upper then lower edge, the newest edition
    first inside a band, gross margin before another margin, then metric name and statistic."""
    m = _cell(r.get("metric")).lower()
    return _size_rank(r) + _edition_rank(r) + ("gross" not in m, m, fg.statistic_rank(fg.stat_of(r)),
                                              str(r.get("source") or ""), str(r.get("figure_key")))


def _margin_labels(rows: list[dict]) -> dict:
    """One display form per margin name: the first letter capitalised, the rest as printed, and where two names differ
    only by case ("gross margin", "Gross margin", "Gross Margin") the first one met in row order stands for all."""
    out: dict = {}
    for r in rows:
        std = r.get("std") or {}
        name = (canonical_display(std["metric"]) + (f" ({std['variant']})" if std.get("variant") else "")
                if std.get("metric") else _cell(r.get("metric"))) or "Margin"
        out.setdefault(_margin_key(r), name[:1].upper() + name[1:])
    return out


def _margin_key(r: dict) -> str:
    """One key per margin line: the standard metric and variant when stamped, else the printed name, lower case."""
    std = r.get("std") or {}
    if std.get("metric"):
        return (std["metric"] + "|" + (std.get("variant") or "")).lower()
    return (_cell(r.get("metric")) or "Margin").lower()


def build_margins(rows: list[dict], cite) -> tuple[str, dict]:
    kept = select_groups(rows, MARGIN_ROW_CAP, lambda r: ("gross" not in _cell(r.get("metric")).lower(), _cell(r.get("metric")).lower(),
                                                       fg.statistic_rank(fg.stat_of(r))))
    shown = sorted(kept, key=margin_sort_key)
    capped = max(len(rows) - len(shown), 0)
    labels = _margin_labels(shown)
    show_seg = len({(_cell(r.get("segment")).lower()) for r in shown if not _is_top_tier(r)}) > 1
    lead = lambda r: [labels[_margin_key(r)], _band_text(r)] + ([_cell(r.get("segment")) or "All"] if show_seg else [])
    tail = lambda r: [_cell(r.get("denominator")) or "not stated", _report_text(r, cite(r))]
    tbl, _np = level_table(shown, ["Metric", "Band"] + (["Segment"] if show_seg else []), ["Basis", "Report and period"], lead, tail, cite)
    note = "\n\n" + ORDER_NOTE
    return ("**Margins**\n\n" + tbl + note,
            {"rows": len(shown), "capped": capped, "dropped": _dropped(rows, kept), "periods": [r.get("data_period") for r in shown], "sort": "public first, band upper then lower edge, newest edition first, gross before other margins"})


# --- headcount counts and headcount mix --------------------------------------------------------------

def _is_delta(r: dict) -> bool:
    return (r.get("data_period") or "").strip().lower().startswith("change")


def _prefer(rows: list[dict]) -> dict:
    """Of rows that print one figure, the original publisher's row before a republisher's (cited_source set)."""
    return sorted(rows, key=lambda r: (bool(r.get("cited_source")), str(r.get("source") or ""), str(r.get("figure_key"))))[0]


def _not_a_count(r: dict) -> bool:
    """A hiring target, a plan or an estimate is not a total headcount figure: it never goes in the total headcount table."""
    return _is_target(r) or fg.is_estimate(r) or fg.is_rule_of_thumb(r) or str(r.get("statistic") or "").strip().lower() in ("context", "target", "plan", "goal")


def excluded_counts(rows: list[dict]) -> list[dict]:
    """Total-headcount-shaped rows the table leaves out because they are a target, plan or estimate (one per report and period)."""
    seen, out = set(), []
    for r in rows:
        if fg.row_table_kind(r) == "headcount_count" and fg.is_total_fte_row(r) and not _is_delta(r) and r.get("value_num") is not None and _not_a_count(r):
            k = (r.get("report_slug"), r.get("data_period"), str(r.get("statistic") or "").lower())
            if k not in seen:
                seen.add(k)
                out.append(r)
    return out


def count_rows(rows: list[dict]) -> list[dict]:
    """Total headcount (FTE) rows: a number of people, never a change row, one per edition, band, period, statistic
    and denominator. Different denominators or statistics are different rows."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        if fg.row_table_kind(r) != "headcount_count" or not fg.is_total_fte_row(r) or _is_delta(r) or r.get("value_num") is None \
                or _not_a_count(r):
            continue
        k = (fg._edition_key(r), fg._band_key(r.get("band")), fg.period_year(r.get("data_period")),
             (r.get("statistic") or "").strip().lower(), fg._denom_key(r.get("denominator")))
        groups.setdefault(k, []).append(r)
    return [_prefer(g) for g in groups.values()]


def build_headcount(rows: list[dict], cite) -> tuple[str, dict]:
    picked = sorted(count_rows(rows), key=row_order_key)
    shown, capped = picked[:COUNT_ROW_CAP], max(len(picked) - COUNT_ROW_CAP, 0)
    lead = lambda r: [_report_text(r, cite(r)), _band_text(r)]
    tail = lambda r: [_cell(r.get("denominator")) or "not stated"]
    tbl, _np = level_table(shown, ["Report and period", "Band"], ["Basis"], lead, tail, cite)
    md = "**Total headcount (a number of people)**\n\n" + tbl
    out = excluded_counts(rows)
    if out:
        names = "; ".join(f"{publisher_text(r)} {_cell(r.get('report_year'))} ({_cell(r.get('data_period'))}, {statistic_text(r)})"
                          for r in out[:4])
        md += f"\n\nNot shown, not a headcount count: {names}."
    return md, {"rows": len(shown), "capped": capped, "excluded": len(out),
                "periods": [r.get("data_period") for r in shown]}


def mix_share_rows(rows: list[dict]) -> list[dict]:
    return [r for r in rows if fg.row_table_kind(r) == "headcount_share" and not fg.is_total_fte_row(r)
            and fg.mix_function_ok(r) and not _is_delta(r) and r.get("value_num") is not None]


def _function_name(r: dict) -> str:
    f = fg.share_function(r).strip()
    return (f[:1].upper() + f[1:]) if f and f[0].islower() else f


def _find_total(share: dict, totals: list[dict]):
    """The same edition's total headcount for a share's band and period (a republisher's share matches its
    original's). Same statistic first, then the median; None when there is no total for that band and period."""
    k = (fg._edition_key(share), fg._band_key(share.get("band")), fg.period_year(share.get("data_period")))
    cands = [t for t in totals
             if (fg._edition_key(t), fg._band_key(t.get("band")), fg.period_year(t.get("data_period"))) == k
             and (t.get("report_slug") == share.get("report_slug") or share.get("cited_source") or t.get("cited_source"))]
    if not cands:
        return None
    st = (share.get("statistic") or "").strip().lower()
    return (next((t for t in cands if (t.get("statistic") or "").strip().lower() == st), None)
            or next((t for t in cands if (t.get("statistic") or "").strip().lower() == "median"), None) or cands[0])


SMALL_SAMPLE = 15      # a mix column whose report prints fewer respondents than this says so under the table


def build_mix(rows: list[dict], cite) -> tuple[str, dict]:
    """Functions down, one edition per value column (newest first, exact band before adjacent), functions in the
    order the report prints them, then a derived people-count column for the first column that has a matching
    total. An older edition, a column past the cap and a row whose function the data does not name are listed in
    one line under the table; none of them is added as a row or merged."""
    share = mix_share_rows(rows)
    unnamed = [r for r in rows if fg.row_table_kind(r) == "headcount_share" and not fg.is_total_fte_row(r)
               and not _is_delta(r) and not fg.mix_function_ok(r)]
    cols: dict[tuple, list[dict]] = {}
    for r in share:
        cols.setdefault((fg._edition_key(r), fg._band_key(r.get("band")), fg.period_year(r.get("data_period"))), []).append(r)

    def col_rank(item):
        k, rs = item
        exact = min((0 if r.get("match") == "exact" else 1) for r in rs)
        return (exact, -k[0][1], -k[2], str(k[0][0]), str(k[1]))
    ordered = sorted(cols.items(), key=col_rank)
    # one column per publisher edition: when a publisher prints two bands, only the closest stays a column
    seen_ed: set = set()
    chosen, older = [], []
    for k, rs in ordered:
        if k[0][0] in seen_ed:                       # one column per publisher: its newest edition, closest band
            older.append((k, rs))
        else:
            seen_ed.add(k[0][0])
            chosen.append((k, rs))
    extra_cols = chosen[MIX_COLS_CAP:]
    chosen = chosen[:MIX_COLS_CAP]

    totals = count_rows(rows)
    col_data = []                       # (header, {fkey: row})
    fnames: dict[str, str] = {}
    forder: list[str] = []
    allowed_extra: list[str] = []
    for k, rs in chosen:
        by_f: dict[str, list[dict]] = {}
        for r in sorted(rs, key=lambda r: (str(r.get("report_slug")), r.get("figure_key") if isinstance(r.get("figure_key"), int) else 0)):
            by_f.setdefault(fg.function_key(fg.share_function(r)), []).append(r)
        picked = {f: _prefer(g) for f, g in by_f.items()}
        head_row = _prefer(list(picked.values()))
        for f, g in by_f.items():
            vals = {value_text(x) for x in g}
            if len(vals) > 1:
                allowed_extra.append("conflict:" + f)
        for f, r in sorted(picked.items(), key=lambda kv: (kv[1].get("figure_key") if isinstance(kv[1].get("figure_key"), int) else 0)):
            if f not in fnames:
                fnames[f] = _function_name(r)
                forder.append(f)
        col_data.append((head_row, picked))

    if not col_data:
        return "", {"rows": 0, "capped": 0}

    # the derived column: the first value column with a matching total
    derived_idx, derived_total = None, None
    for i, (hr, picked) in enumerate(col_data):
        t = _find_total(hr, totals)
        if t is not None:
            derived_idx, derived_total = i, t
            break

    head = ["Function"]
    col_notes: list[str] = []
    reprint_only: list[str] = []
    small: list[str] = []
    for hr, picked in col_data:
        label = " ".join(x for x in (publisher_text(hr), _cell(hr.get("report_year"))) if x)
        period = _cell(hr.get("data_period"))
        # A header is the report, its edition and its period; a long period, the band, "adjacent band" and the
        # statistic go in one line under the table so the header stays short.
        short = f"{label} ({period})" if period and len(label) + len(period) + 3 <= HEADER_MAX else label
        n = cite(hr)
        head.append(short + (f" [{n}]" if n else ""))
        details = ", ".join(x for x in (period if short == label else "", _band_text(hr), statistic_text(hr)) if x)
        col_notes.append(f"{label}: {details}")
        sn = re.sub(r"^n\s*=\s*", "", str(hr.get("n") or "").strip(), flags=re.I)
        if sn.isdigit() and int(sn) < SMALL_SAMPLE:
            small.append(f"{label} n={sn}")
        # A function only a reprint prints (a row from another report than the column's own) is named once.
        own = [f for f, r in picked.items() if r.get("report_slug") == hr.get("report_slug")]
        extra = [fnames[f] for f, r in picked.items() if r.get("report_slug") != hr.get("report_slug") and f not in own]
        if extra:
            other = next((r for r in picked.values() if r.get("report_slug") != hr.get("report_slug")), None)
            reprint_only.append(f"{', '.join(extra)} ({publisher_text(other or {})} {_cell((other or {}).get('report_year'))} prints "
                                f"{'it' if len(extra) == 1 else 'them'}; {label} does not)")
    if derived_idx is not None:
        head.append("Derived people")
    body = []
    for f in forder:
        row = [fnames[f]]
        for i, (hr, picked) in enumerate(col_data):
            r = picked.get(f)
            if r is None:
                row.append("")
                continue
            cell = value_text(r)
            if r.get("report_slug") != hr.get("report_slug"):
                n = cite(r)
                cell += f" [{n}]" if n else ""
            row.append(cell)
        if derived_idx is not None:
            r = col_data[derived_idx][1].get(f)
            if r is None:
                row.append("")
            else:
                cnt = int(r["value_num"] * derived_total["value_num"] / 100 + 0.5)
                allowed_extra.append(str(cnt))
                row.append(str(cnt))
        body.append(row)
    # The mix table has a column per report, so its Page cells are one last row.
    prow = ["Page"]
    for hr, picked in col_data:
        prow.append(page_cell(list(picked.values()), cite))
    if derived_idx is not None:
        prow.append(page_cell([derived_total], cite))
    body.append(prow)
    md = "**Headcount mix (percent of headcount)**\n\n" + _table(head, body)
    if derived_idx is not None:
        dn = cite(derived_total)
        md += (f"\n\nDerived people = share x total headcount ({value_text(derived_total)}, {_report_text(derived_total, dn)}), "
               "rounded; derived, not in the report.")
    out_notes = ["Column details: " + "; ".join(col_notes)]
    if small:
        out_notes.append("Small sample, read with care: " + "; ".join(small))
    if reprint_only:
        out_notes.append("Only in a reprint: " + "; ".join(reprint_only))
    if older or extra_cols:
        names = []
        for k, rs in older + extra_cols:
            r = rs[0]
            names.append(f"{publisher_text(r)} {_cell(r.get('report_year'))} ({_cell(r.get('data_period'))}, {_band_text(r)})".replace("  ", " "))
        out_notes.append("Not shown, another edition or band: " + "; ".join(names))
    if unnamed:
        out_notes.append("Not shown, the data does not name the function: " + "; ".join(sorted({_cell(r.get("metric")) for r in unnamed})[:6]))
    if out_notes:
        md += "\n\n" + ". ".join(out_notes) + "."
    return md, {"rows": len(forder), "capped": 0, "columns": len(col_data), "derived": derived_idx is not None,
                "periods": [r.get("data_period") for _hr, picked in col_data for r in picked.values()]
                           + ([derived_total.get("data_period")] if derived_idx is not None else []),
                "allowed_extra": allowed_extra, "not_shown": len(older) + len(extra_cols), "unnamed": len(unnamed)}


_COGS = re.compile(r"cost of revenue|\bcogs\b|cost of goods|\bhosting\b|cost of (?:subscription|services)|gross (?:margin|profit)", re.I)


def is_margin_row(r: dict) -> bool:
    """Gross margin, cost of revenue and its parts are results, not spend lines: they go in the margins table."""
    kind = fg.row_table_kind(r)
    return kind == "margin" or (kind == "spend_share" and bool(_COGS.search(r.get("metric") or "")))


def build_heuristics(rows: list[dict], cite) -> tuple[str, dict]:
    """"Planning heuristics": a ratio a report states as a planning rule (not survey data), one row per report and segment.
    Never mixed into a measured table."""
    ordered = sorted(rows, key=lambda r: (str(r.get("source") or ""), str(r.get("report_slug") or ""),
                                          _segment_text(r), str(r.get("value_num") if r.get("value_num") is not None else r.get("value"))))
    body = [[_segment_text(r), value_text(r), _report_text(r, cite(r)), page_cell([r], cite)] for r in ordered]
    md = "**Planning heuristics**\n\n" + _table(["Segment", "Value", "Report and period", "Page"], body)
    md += "\n\n*A planning heuristic the report states. It is not a measured result.*"
    return md, {"rows": len(ordered), "capped": 0, "dropped": [], "periods": []}


def rows_for(kind: str, rows: list[dict]) -> list[dict]:
    if kind == "ai_spread":
        return sp.spread_rows(rows)
    taken = {id(r) for r in sp.spread_rows(rows)}      # the spread replaces the general table for the rows it shows
    if taken:
        rows = [r for r in rows if id(r) not in taken]
    if kind == "margins":
        return [r for r in rows if is_margin_row(r)]
    if kind == "headcount":
        return count_rows(rows)
    if kind == "mix":
        return mix_share_rows(rows)
    return [r for r in rows if (fg.row_table_kind(r) == "spend_share" or _is_unit_metric_row(r)) and not is_margin_row(r)]


# A metric printed in months or as a ratio or multiple (CAC payback, burn multiple) is not a percent row, so no other table
# takes it; the metric table shows it so a chart's figures always have their exact values in "See the numbers".
UNIT_METRIC_UNITS = ("months", "month", "ratio", "x", "multiple", "turns")


def _is_unit_metric_row(r: dict) -> bool:
    return fg.row_table_kind(r) == "other" and str(r.get("unit") or "").strip().lower() in UNIT_METRIC_UNITS and r.get("value_num") is not None


def kinds_present(rows: list[dict]) -> list[str]:
    return [k for k in KINDS if rows_for(k, rows)]


_BUILD = {}


def _builder(kind: str):
    return {"ai_spread": build_ai_spread, "headcount": build_headcount, "mix": build_mix, "spend": build_spend,
            "margins": build_margins}[kind]


def not_in_any_table(rows: list[dict]) -> list[dict]:
    """Sent rows no code-built table took (a kind of figure none of the tables covers), for the admin row."""
    taken = {id(r) for k in KINDS for r in rows_for(k, rows)}
    return [{"figure_key": r.get("figure_key"), "report": r.get("report_slug"), "metric": _cell(r.get("metric")),
             "kind": fg.row_table_kind(r)} for r in rows if id(r) not in taken][:20]


def render_tables(text: str, rows: list[dict], cite, wants: dict | None = None, band: str = "", keep_cited: bool = False) -> tuple[str, dict]:
    """Replace each table placeholder in `text` with its table; returns (text, info).
    Fallbacks (recorded in info["fallback"], never raised): a kind with rows and no placeholder is appended once
    at the end; a repeated placeholder is dropped after its first use; an unknown or row-less placeholder is
    removed. Nothing the model wrote outside a placeholder is touched."""
    info: dict = {"rendered": {}, "fallback": []}
    rows = [r for r in rows if r.get("match") != "related_metric"]     # a name that only partly matches is never a table row
    present = kinds_present(rows)
    done: set = set()
    cited: list[dict] = []      # every row a table printed (for the "About these reports" block)

    def one(kind: str) -> str:
        # The mix builder needs the sent totals too (for the derived people column); it picks its own share rows.
        use = rows if kind == "mix" else rows_for(kind, rows)
        heur: list[dict] = []
        if kind in ("spend", "margins"):
            # A planning heuristic a report states (Mostly Metrics' pipeline coverage by segment) is never a measured figure:
            # its own table, after the measured one (taken out first, so no statistic rule can drop it).
            heur = [r for r in use if fg.is_rule_of_thumb(r)]
            use = [r for r in use if not fg.is_rule_of_thumb(r)]
        if kind == "spend":
            use, gone = table_statistic_intent(use, wants)
            if gone:
                info["stat_left_out"] = gone      # quartile, extreme, "other" and target rows a typical question did not ask for
        plans: list[dict] = []
        if kind in ("spend", "margins"):
            use, plans = split_plans(use)
        if not use and plans:
            use, plans = plans, []              # nothing but plans: the table shows them, labelled as estimates
        if use:
            md, meta = _builder(kind)(use, _plain(cite))
        else:
            md, meta = "", {"rows": 0, "capped": 0, "dropped": [], "periods": []}
        cited.extend(use)
        if heur:
            hmd, hmeta = build_heuristics(heur, _plain(cite))
            md = (md + "\n\n" if md else "") + hmd
            cited.extend(heur)
            info["heuristics"] = info.get("heuristics", 0) + len(heur)
        pl = plans_line(plans, cite)
        if pl:
            md += "\n\n" + pl
            info["plans_line"] = info.get("plans_line", 0) + len(plans)
        info["rendered"][kind] = {k: v for k, v in meta.items() if k not in ("allowed_extra", "dropped", "periods")}
        # The data periods of the rows this table really printed (read by the period note, not shown in the admin row).
        info.setdefault("periods", []).extend(str(x) for x in (meta.get("periods") or []) if x)
        if meta.get("dropped"):
            info.setdefault("cap_dropped", []).extend(dict(d, kind=kind) for d in meta["dropped"])
        bad = selfcheck(md, rows, extra=meta.get("allowed_extra"))
        if kind == "mix":
            bad += mix_selfcheck(md, rows)
        if bad:
            info.setdefault("selfcheck", []).extend(bad)
        return md

    def sub(m: re.Match) -> str:
        kind = m.group(1).lower()
        if kind not in KINDS:
            info["fallback"].append(f"unknown placeholder: {m.group(0)}")
            return ""
        if kind not in present:
            info["fallback"].append(f"no rows for {kind}")
            return ""
        if kind in done:
            info["fallback"].append(f"repeated placeholder: {kind}")
            return ""
        done.add(kind)
        return "\n\n" + one(kind) + "\n\n"

    out = PLACEHOLDER.sub(sub, _PARTIAL_TAIL.sub("", text or ""))
    for kind in present:
        if kind not in done:
            info["fallback"].append(f"missing placeholder: {kind} table appended")
            out = out.rstrip() + "\n\n" + one(kind) + "\n"
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    cite_n = {r.get("report_slug"): cite(r) for r in cited if cite(r)}
    about = about_block(cited, cite_n)
    info["cited_slugs"] = sorted(str(k) for k in cite_n)
    if keep_cited:
        info["_cited_rows"] = cited          # the caller pops this; it is never stored
    if about:
        info["about"] = about        # appended at the very end of the answer by the caller, after the shift lines
    stray = not_in_any_table(rows)
    if stray:
        info["not_in_table"] = stray
    return out, info


# --- "About these reports" ---------------------------------------------------------------------------

def chart_metric_label(r: dict) -> str:
    """A metric's name as a chart row label: an expense line as its line item ("Sales and marketing"), else the canonical name."""
    if _is_expense_row(r):
        return _item_of(r)[1]
    std = r.get("std") or {}
    name = (canonical_display(std["metric"]) + (f" ({std['variant']})" if std.get("variant") else "")) if std.get("metric") else _cell(r.get("metric"))
    return name[:1].upper() + name[1:]


def metric_row_key(r: dict) -> tuple:
    return (0, str(_item_of(r)[0])) if _is_expense_row(r) else (1, chart_metric_label(r).lower())


def _metric_id(r: dict):
    return (r.get("std") or {}).get("metric") or fg.name_key(r.get("metric") or "") or str(r.get("metric") or "").lower()


def drop_split_sm(rows: list) -> list:
    """Round 15: Mostly Metrics prints Sales and Marketing as separate lines, and neither is S&M. In an answer that holds an S&M row
    those two lines are not a second metric for the chart gate; they stay in "See the numbers" under their own labels."""
    rows = list(rows or [])
    lines = [fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or "") for r in rows]
    if "sm" not in lines:
        return rows
    return [r for r, ln in zip(rows, lines) if ln not in ("sales", "mkt", "marketing")]


def about_block(reports: list[dict], cite_n: dict) -> str:
    """The collapsed "About these reports (N)" block: each cited report once, with its [n] and its sample note, or
    "Sample not stated." Rendered by the answer renderer's "::: title" ... ":::" block (never raw HTML). "" for none."""
    seen: set = set()
    items: list[str] = []
    for r in reports:
        slug = r.get("report_slug")
        n = cite_n.get(slug)
        if not n or slug in seen:
            continue
        seen.add(slug)
        note = " ".join(str(r.get("sample_note") or "").split()) or "Sample not stated."
        items.append(f"- **{fg.report_cite_name(r)} [{n}]:** {note}")
    if not items:
        return ""
    return f"::: About these reports ({len(items)})\n" + "\n".join(items) + "\n:::"


_NUMERIC_CELL = re.compile(r"[-+]?\d[\d.,]*(?: ?%| [A-Za-z$]+)?")


def selfcheck(markdown: str, rows: list[dict], extra=None) -> list[str]:
    """Flag-only: every number-looking cell of a rendered table equals a sent row's own value (rounded the way the
    table rounds it) or a count the table derived from two sent rows."""
    values = {value_text(r) for r in rows} | {str(x) for x in (extra or [])}
    bad: list[str] = []
    for line in (markdown or "").split("\n"):
        if not line.startswith("|") or set(line.replace("|", "").strip()) <= set("-: "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0] in ("Line item", "Metric", "Function", "Report and period"):
            continue
        for c in cells[1:] if cells and cells[0] == "Function" else cells:
            c2 = re.sub(r"\s*\[\d+\]$", "", c)
            c2 = re.sub(r"\s+\([^()]*\)$", "", c2)          # a level cell's label: "101% (mean)", "180% (Pacesetters)"
            if _NUMERIC_CELL.fullmatch(c2) and c2 not in values:
                bad.append(f"value not in a sent row: {c2} ({' '.join(cells)[:60]})")
    return bad


def mix_selfcheck(markdown: str, rows: list[dict]) -> list[str]:
    """Flag-only: each function row's share cells equal a sent share row for that same function. Catches a label
    sitting on another function's number."""
    sent: dict[str, set] = {}
    for r in mix_share_rows(rows):
        sent.setdefault(fg.function_key(fg.share_function(r)), set()).add(value_text(r))
    bad: list[str] = []
    for line in (markdown or "").split("\n"):
        if not line.startswith("|") or set(line.replace("|", "").strip()) <= set("-: "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] == "Function":
            continue
        want = sent.get(fg.function_key(cells[0]))
        for c in cells[1:]:
            c2 = re.sub(r"\s*\[\d+\]$", "", c)
            if c2.endswith("%") and (want is None or c2 not in want):
                bad.append(f"function label does not match its share: {cells[0]} {c2}")
    return bad


_DERIVED_TAG = "(derived from stored reports)"


def cite_shifts(text: str, shifts: list[dict], cite) -> tuple[str, int]:
    """Add the [n] of each computed shift's two reports to the sentence that prints it. The model writes the
    shift lines in order, each ending "(derived from stored reports)"; a line already carrying a marker is left
    alone, and a report that was not sent gets none. Returns (text, lines changed)."""
    if not shifts or _DERIVED_TAG not in (text or ""):
        return text, 0
    lines = text.split("\n")
    changed, idx = 0, 0
    for i, ln in enumerate(lines):
        if _DERIVED_TAG not in ln or ln.lstrip().startswith("|") or idx >= len(shifts):
            continue
        sh = shifts[idx]
        idx += 1
        if re.search(r"\[\d{1,2}\]", ln):
            continue
        marks = []
        for end in ("from", "to"):
            e = sh.get(end) or {}
            row = {"report_slug": e.get("report_slug", ""), "source": e.get("source", ""), "report": e.get("report", ""),
                   "report_year": e.get("year", ""), "report_named": bool(e.get("report_named"))}
            n = cite(row) if row["report_slug"] else None
            if n and f"[{n}]" not in marks:
                marks.append(f"[{n}]")
        if marks:
            lines[i] = ln.replace(_DERIVED_TAG, " ".join(marks) + " " + _DERIVED_TAG, 1).replace("  ", " ")
            changed += 1
    return "\n".join(lines), changed


# --- the "What shifted" lines, built in code ---------------------------------------------------------------

SHIFTS_PLACEHOLDER = re.compile(r"\{\{\s*shifts\s*\}\}", re.I)
SHIFT_LINES = 4       # was 2: the gross margin shift ranked third and never printed (ask_questions id 78)
_WHAT_SHIFTED = re.compile(r"^\s*(?:#{1,6}\s*|\*\*)?what shifted\b", re.I)
_SECTION_END = re.compile(r"^\s*(?:#{1,6}\s+\S|\*\*[^*]+\*\*\s*$|(?:\*\*|_)?left out\b)", re.I)
_DERIVED_SUFFIX = "; derived from stored reports"


def shift_line(sh: dict, cite) -> str:
    """One computed shift as a sentence: the exact computed text, the [n] of both endpoint reports, the derived tag."""
    base = str(sh.get("line", "")).strip()
    base = re.sub(r"\s*[;(]\s*derived from stored reports\s*\)?\s*\.?\s*$", "", base, flags=re.I)   # the tag is added once, below
    marks = []
    for end in ("from", "to"):
        e = sh.get(end) or {}
        row = {"report_slug": e.get("report_slug", ""), "source": e.get("source", ""), "report": e.get("report", ""),
               "report_year": e.get("year", ""), "report_named": bool(e.get("report_named")), "page": e.get("page", "")}
        n = _use(cite, row) if row["report_slug"] else None
        if n and f"[{n}]" not in marks:
            marks.append(f"[{n}]")
    base = base[:1].upper() + base[1:]
    carried = "(computed on the earlier answer in this conversation)" if sh.get("carried") else ""
    return " ".join(x for x in (base, " ".join(marks), carried, _DERIVED_TAG) if x) + "."


def render_shifts(text: str, shifts: list[dict], cite, max_lines: int = SHIFT_LINES) -> tuple[str, dict]:
    """Put the computed shift lines into the answer in code, so the model never retypes a computed number.
    The lines go at the {{shifts}} placeholder. Fallbacks, recorded in info["fallback"]: no placeholder and a
    "What shifted" section: the model's lines that carry a number are replaced by the computed ones (a sentence of cause
    with no number stays); no placeholder and no section: one section is appended at the end;
    a placeholder with no computed shifts is removed. Returns (text, info)."""
    info: dict = {"fallback": [], "lines": 0}
    text = text or ""
    lines_md = [shift_line(sh, cite) for sh in (shifts or [])[:max_lines]]
    block = "\n\n".join(lines_md)
    if SHIFTS_PLACEHOLDER.search(text):
        first = True

        def one(_m):
            nonlocal first
            if first and block:
                first = False
                return "\n\n" + block + "\n\n"
            info["fallback"].append("repeated or empty {{shifts}} placeholder removed")
            return ""
        out = SHIFTS_PLACEHOLDER.sub(one, text)
        info["lines"] = len(lines_md)
        return re.sub(r"\n{3,}", "\n\n", out).strip(), info
    if not lines_md:
        return text, info
    src = text.split("\n")
    start = next((i for i, ln in enumerate(src) if _WHAT_SHIFTED.match(ln)), None)
    if start is None:
        info["fallback"].append("missing placeholder: What shifted section appended")
        at = next((i for i, ln in enumerate(src) if re.match(r"^\s*(?:\*\*|_)?left out\b", ln, re.I)), len(src))
        out = src[:at] + ["**What shifted**", "", block, ""] + src[at:]
        info["lines"] = len(lines_md)
        return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip(), info
    end = next((i for i in range(start + 1, len(src)) if _SECTION_END.match(src[i])), len(src))
    kept = [ln for ln in src[start + 1:end] if ln.strip() and not re.search(r"\d", ln)]
    replaced = sum(1 for ln in src[start + 1:end] if ln.strip() and re.search(r"\d", ln))
    info["fallback"].append(f"missing placeholder: {replaced} model-written line(s) with a number replaced by the computed lines")
    out = src[:start + 1] + ["", block, ""] + [x for ln in kept for x in (ln, "")] + src[end:]
    info["lines"] = len(lines_md)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip(), info


# --- the ranking lead, built in code (round 4, 2026-12-13, turn 205) ------------------------------------------------
_LINE_NAME_ALIASES = {"sm": ("s&m", "sales and marketing", "sales & marketing"), "rd": ("r&d", "research and development"),
                      "ga": ("g&a", "general and administrative"), "cs": ("customer success",),
                      "opex": ("opex", "operating expense", "total opex"), "sales": ("sales",), "mkt": ("marketing",)}
_BASIS_WORD = {"arr": " of ARR", "revenue": " of revenue"}


def ranking_names(sh: dict) -> list[str]:
    """The lowercase names a lead may use for a computed shift's line."""
    key = fg.shift_line_key(sh)
    return list(_LINE_NAME_ALIASES.get(key, ())) + [fg.shift_line_label(sh).lower()]


def _rank_value(e: dict, unit: str) -> str:
    v = str((e or {}).get("value", "")).strip()
    return v + ("%" if unit == "percent" and v and not v.endswith("%") else (f" {unit}" if unit not in ("", "percent") and v else ""))


def _rank_detail(sh: dict, cite) -> str:
    """"29% to 35% of ARR, High Alpha, Q2 2025 to Q2 2026, a 1-year span [n] [m]" for one computed shift."""
    a, b = sh.get("from") or {}, sh.get("to") or {}
    unit = sh.get("unit") or ("percent" if "%" in str(a.get("value", "")) or re.search(r"\bfrom\s+[\d.,]+%", str(sh.get("line") or "")) else "")
    basis = sh.get("basis") or fg.denominator_basis(str(sh.get("line") or "")) if unit == "percent" else ""
    vals = f"{_rank_value(a, unit)} to {_rank_value(b, unit)}" + _BASIS_WORD.get(basis or "", "")
    who = str(sh.get("short") or b.get("source") or a.get("source") or "").strip()
    pa, pb = str(a.get("period") or "").strip(), str(b.get("period") or "").strip()
    sp = re.search(r"(a \d+-year span|a span of about \d+ months?)", str(sh.get("line") or ""))
    marks = []
    for end in (a, b):
        row = {"report_slug": end.get("report_slug", ""), "source": end.get("source", ""), "report": end.get("report", ""),
               "report_year": end.get("year", ""), "report_named": bool(end.get("report_named"))}
        n = cite(row) if (cite and row["report_slug"]) else None
        if n and f"[{n}]" not in marks:
            marks.append(f"[{n}]")
    out = vals + (f", {who}" if who else "") + (f", {pa} to {pb}" if pa and pb else "") + (f", {sp.group(1)}" if sp else "")
    return out + (" " + " ".join(marks) if marks else "")


def ranking_sentence(ranked: list[dict], intent: str, cite=None, none_lines: list[str] | tuple = ()) -> str:
    """One bottom-line sentence that ranks the computed changes, the line moving most first, each with its size, span, report
    and basis. When the lines come from more than one report or basis it says so in the same sentence. A line with no computed
    change is named as having none. Built only from the computed shift dicts; nothing is worked out here."""
    if not ranked:
        return ""
    how = {"up": "from the fastest-growing line", "down": "from the fastest-falling line"}.get(intent, "from the line that moved most")
    parts = []
    for sh in ranked:
        d = fg.shift_delta(sh)
        unit = "points" if sh.get("kind") == "points" else "percent"
        parts.append(f"{fg.shift_line_label(sh)} {'rose' if d > 0 else 'fell'} {fg._num(abs(float(sh.get('size') or abs(d))))} {unit} "
                     f"({_rank_detail(sh, cite)})")
    srcs = {str((sh.get("to") or {}).get("source") or "") for sh in ranked}
    bases = {sh.get("basis") or "" for sh in ranked if (sh.get("basis") or "")}
    mixed = " These come from different reports and bases, so the sizes do not compare directly." if len(srcs) > 1 or len(bases) > 1 else ""
    none = f" No change was computed for {', '.join(none_lines)}." if none_lines else ""
    return f"Ranked {how}, the computed changes are: " + "; ".join(parts) + "." + mixed + none
