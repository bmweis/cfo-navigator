"""One chart per answer, built by code from the same rows the tables use (2026-12).

The model never writes chart data. `range_spec` / `ai_spec` read the sent rows; `block()` puts the spec in the answer text
as a ":::chart" block with one JSON line; `chart_html()` draws it. The answer renderer (webapp/answer_render.py) calls
`chart_html()` on the block, and its JS twin `askChartHtml()` (CHART_JS below, run by the live page) draws the same
markup. tests/test_chart_render.py runs both on the same specs and compares the strings.

Design (BRAND.md "Charts in Buddy answers"): no background, border, gridline, tick, axis or legend; labels sit on the
data; the newest report in navy, the others gray; one shared 0-to-largest scale; text fixed at 11 to 13px at every
width; at most 420px wide, left-aligned. Arithmetic is limited to scaling a value onto the page; no value is derived.
"""
from __future__ import annotations

import json
import math
import re
from html import escape

from . import figures as fg
from . import standard_slices as ss
from . import table_render as tr

BLOCK_VERSION = 4            # the block format the server writes; the page (CHART_JS) knows the version it was built with
RELOAD_NOTE = "This chart needs a page reload."
RELOAD_NOTE_TOP = "This answer uses a newer format than this page."
W = 330                      # viewBox width (narrow); layout() sets it to WIDE_W for the wide pass
WIDE_W = 660                 # viewBox width of the wide layout, used above 480px
LBL_W = 262                  # the left label column of the wide layout
WIDE = False                 # True only while the wide pass runs
X0 = 8                       # left inset of the scale
X_SPAN = 284                 # 0 to the largest value maps to X0 .. X0 + X_SPAN (38px stay free on the right for an end label)
RANGE_ROWS_MAX = 4
PAIR_ROWS_MAX = 6
UNDER_H = 16                 # a pair row grows by this when one of its labels sits under its dot
COLLIDE_PX = 28              # an end label within this many px of the typical label is dropped
NAVY, GRAY_BAR, GRAY_DOT, GRAY_SOLO, GRAY_LINE = "#002975", "#888780", "#5F5E5A", "#B4B2A9", "#B4B2A9"
INK = "var(--ink,#1a1a1a)"
SOFT = "var(--ink-soft,#666)"
FONT = "var(--font-body,'DM Sans',sans-serif)"

_PLAN_WORDS = re.compile(r"plan|expect|forecast|estimate|target|budget|\dE\b", re.I)


# --- shared number and text helpers (the JS twin does the same arithmetic) ----------------------------------------

def fmt(x: float) -> str:
    """Round half up to one decimal, drop a trailing .0 ("35.5", "40")."""
    n = math.floor(x * 10 + 0.5)
    whole, tenth = divmod(n, 10)
    return str(whole) if tenth == 0 else f"{whole}.{tenth}"


def tw(s: str, size: float) -> float:
    """Estimated text width: the chart never measures text in a browser, so server and browser place labels alike."""
    return len(s) * size * 0.56


def _num(r: dict):
    v = r.get("value_num")
    if v is None:
        m = re.search(r"-?\d+(?:\.\d+)?", str(r.get("value") or "").replace(",", ""))
        v = float(m.group(0)) if m else None
    return v


def _is_plan(r: dict) -> bool:
    """A plan, estimate, expectation or forecast, however its period is written ("CY-26E", "2026 plan")."""
    return (fg.is_estimate(r) or fg.is_rule_of_thumb(r) or bool(_PLAN_WORDS.search(str(r.get("data_period") or "")))
            or bool(re.search(r"plan|expect|forecast", str(r.get("note") or ""), re.I)))


SHORT_SOURCE_MAX = 20
_TRAILING_YEAR = re.compile(r"\s*\(?\b(?:19|20)\d{2}\)?\s*$")
UNIT_SUFFIX = {"percent": "%", "%": "%", "months": " mo", "month": " mo", "weeks": " wk", "week": " wk", "wk": " wk",
               "ratio": "x", "x": "x", "multiple": "x", "turns": "x"}


def unit_suffix(unit) -> str | None:
    """The label suffix for a row's unit, or None when the unit is not one a chart draws (dollars, counts, days)."""
    return UNIT_SUFFIX.get(str(unit or "").strip().lower())


def _short(r: dict) -> str:
    """A chart row's report name: the report's short name, else its source when 20 characters or fewer, else the display
    name without its trailing year."""
    sn = str(r.get("short_name") or "").strip()
    if sn:
        return sn
    src = tr._cell(r.get("source"))
    if src and len(src) <= SHORT_SOURCE_MAX:
        return src
    name = _TRAILING_YEAR.sub("", fg.report_cite_name(r)).strip()
    return name or src


def _edition_key(r: dict) -> tuple:
    return (-fg.period_year(r.get("data_period")), -(fg.period_end_month(r.get("data_period")) or 0), -fg._year_num(r.get("report_year")))


def chart_metric_id(r: dict):
    """The metric a chart gate counts a row as. An expense line is ONE metric whatever each report calls it (round 16, item 10):
    "S&M expense", "Sales and marketing" and "S&M as % of revenue" are the same line, so a question for one line is not several metrics."""
    ln = fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or "")
    return ("line", ln) if ln in ("sm", "rd", "ga", "cs", "opex") else tr._metric_id(r)


def canon(rows: list[dict]) -> str:
    r = rows[0]
    return tr.canonical_display((r.get("std") or {}).get("metric") or r.get("metric"))


_ALL_COMPANY_SEGMENTS = frozenset({"private", "private companies", "private saas", "private saas companies"})


def chart_segment_ok(r: dict) -> bool:
    """A row's segment is the all-company case: blank or "All", or a plain "Private" (Mostly Metrics prints its private
    sample that way; the standard view's cohort is "all"). Public, IPO and performance-tier segments are not."""
    seg = " ".join(str(r.get("segment") or "").split()).casefold()
    # Round 7, B5: a row of the population the question names ("bootstrapped") is the asked case, not an off-sample segment. Its
    # chart says which population it is (asked_title_suffix); a pooled stand-in (pop_context) is never it.
    if r.get("asked_pop") and not r.get("pop_context"):
        return True
    return fg.segment_is_all(seg) or seg in _ALL_COMPANY_SEGMENTS


_UNSTATED = re.compile(r"not\s+stated|unstated|not\s+specified|unspecified", re.I)


_SUBDEF = re.compile(r"\b(?:subscription|software)\b", re.I)


def _def_key(r: dict, use_groups: bool):
    """The row's definition, or None when it is not known. A standard denominator (std.denominator) is a known
    definition; so is a stated raw denominator's group when no stamped row makes the groups incomparable. Anything that is a
    share of subscription (or software) revenue is ONE definition, ("sub",), however it is stamped or worded. A blank or "not
    stated" denominator is read from the metric's own name ("Subscription gross margin") before it is called unknown; with no
    such word it is compatible with any definition."""
    if r.get("def_label") == "Definition not stated":
        return ("nostate",)                                      # a report that prints no definition: its own section
    d = (r.get("std") or {}).get("denominator")
    if d:
        return ("sub",) if d == "pct_subscription_revenue" else ("std", str(d))
    raw = str(r.get("denominator") or "").strip()
    if raw and not _UNSTATED.search(raw):
        if _SUBDEF.search(raw):
            return ("sub",)
        g = str(fg.denominator_group(raw)[0])
        if g == "revenue":
            # "percent of revenue" and "percent of GAAP revenue" are stated TOTAL-revenue bases (E6): the same definition a stamped
            # pct_revenue row carries, so a row with no stamp still reads it when other rows in the set are stamped.
            return ("std", "pct_revenue")
        if use_groups:
            return ("grp", g)
    if _SUBDEF.search(str(r.get("metric") or "")):
        return ("sub",)
    return None


def one_definition(live: list[dict]) -> tuple[list[dict], list[str]]:
    """Keep one definition's rows. Two rows split only when both have a known definition and the two differ; a row whose
    denominator is blank or "not stated" goes with whichever definition wins. When two or more definitions remain the one
    held by the newest report wins, then the one with more reports. Returns (kept, names of the dropped reports)."""
    stamped = any((r.get("std") or {}).get("denominator") for r in live)
    groups: dict = {}
    unknown = []
    for r in live:
        k = _def_key(r, use_groups=not stamped)
        if k is None:
            unknown.append(r)
        else:
            groups.setdefault(k, []).append(r)
    if len(groups) < 2:
        return live, []
    def rank(item):
        k, rs = item
        return (min(_edition_key(r) for r in rs), -len({r.get("report_slug") for r in rs}), k)
    ordered = sorted(groups.items(), key=rank)
    kept = ordered[0][1] + unknown
    dropped = sorted({_short(r) for _, rs in ordered[1:] for r in rs})
    return kept, dropped


def one_variant(live: list[dict]) -> tuple[list[dict], list[str]]:
    """Two variants of one metric (new customer, expansion, blended) are never drawn in one range. Keeps the asked variant's
    rows; with none asked, the variant held by the most reports (then the newest edition). Returns (kept, names of the
    dropped variants). Unchanged when the rows hold under two variants and none was asked."""
    var = lambda r: (r.get("std") or {}).get("variant") or ""
    forms = {var(r) for r in live} - {""}
    asked = {var(r) for r in live if r.get("variant_asked") and var(r)}
    if len(forms) < 2 and not asked:
        return live, []
    if asked:
        keep = asked
    else:
        def rank(v):
            rs = [r for r in live if var(r) == v]
            return (-len({r.get("report_slug") for r in rs}), min(_edition_key(r) for r in rs), v)
        keep = {sorted(forms, key=rank)[0]}
    kept = [r for r in live if var(r) in keep]
    dropped = sorted(fg.VARIANT_LABELS.get(v, v) for v in forms - keep)
    return (kept or live), (dropped if kept else [])


def is_subscription_form(r: dict) -> bool:
    """Round 17, item 2: a row that is the subscription-revenue form of a metric ("Subscription gross margin", percent of subscription
    GAAP revenue) next to the metric's total form."""
    std = r.get("std") or {}
    return std.get("denominator") == "pct_subscription_revenue" or bool(re.search(r"\bsubscription\b", str(r.get("metric") or ""), re.I))


def one_form(live: list[dict]) -> tuple[list[dict], list[str]]:
    """The main chart draws one form of a metric: the total form unless the question named the subscription form. A row of the other
    form stays in "See the numbers", named in the chart's key. Unchanged when the rows hold one form only."""
    sub = [r for r in live if is_subscription_form(r)]
    if not sub or len(sub) == len(live):
        return live, []
    if any(r.get("form_asked") for r in sub):
        return live, []          # the question named the subscription form: both forms stay, as the two labelled sections (round 9)
    kept = [r for r in live if not is_subscription_form(r)]
    return kept, sorted({f"{_short(r)} (subscription form)" for r in sub})


SECTIONS_MAX = 2


def split_definitions(live: list[dict]) -> tuple[list[tuple], list[str]]:
    """The rows by known definition for a range chart: [(definition key, rows)], the larger group first (more reports, then
    the newest edition), at most SECTIONS_MAX; a row whose definition is unknown goes with the first group. Returns
    (groups, names of the reports in groups beyond the two shown). One group when the rows hold only one known definition."""
    stamped = any((r.get("std") or {}).get("denominator") for r in live)
    groups: dict = {}
    unknown = []
    for r in live:
        k = _def_key(r, use_groups=not stamped)
        if k is None:
            unknown.append(r)
        else:
            groups.setdefault(k, []).append(r)
    nostate = groups.pop(("nostate",), [])
    if not groups:
        return [(None, live)], []
    ordered = sorted(groups.items(), key=lambda kv: (-len({r.get("report_slug") for r in kv[1]}),
                                                     min(_edition_key(r) for r in kv[1]), kv[0]))
    shown = ordered[:SECTIONS_MAX]
    shown[0] = (shown[0][0], shown[0][1] + unknown)
    if nostate:
        shown.append((("nostate",), nostate))                    # always last, never inside the gross or net section
    dropped = sorted({_short(r) for _, rs in ordered[SECTIONS_MAX:] for r in rs})
    return shown, dropped


_DENOM_PHRASE = {
    "pct_prior_arr": "percent of beginning ARR", "pct_prior_mrr": "annualized from monthly MRR",
    "pct_prior_revenue": "percent of prior-year revenue", "pct_revenue": "percent of revenue", "pct_arr": "percent of ARR",
    "pct_headcount": "percent of headcount", "pct_subscription_revenue": "percent of subscription revenue",
    "months": "months", "months_gm_adjusted": "months, gross-margin adjusted", "ratio": "ratio", "dollars": "dollars",
    "dollars_per_fte": "dollars per employee", "count": "count", "points": "points",
}
SEC_WORDS_MAX = 60


def _cut_words(text: str, limit: int = SEC_WORDS_MAX) -> str:
    """The text cut at a word boundary under `limit` characters, with an ellipsis; never mid-word."""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:(-/+")
    return cut + "\u2026"


_FORMULA = re.compile(r"[()]|\s[-\u2212\u2013+/*\u00d7\u00f7]\s")


def measured_as(den: str) -> str | None:
    """A printed denominator that is a formula ("(beginning ARR - churn - downsell) / beginning ARR") reads as its own line,
    "Measured as ... ", with a real minus sign, never glued to the metric name after a comma. None for a plain phrase."""
    den = " ".join(str(den or "").split())
    if not den or not _FORMULA.search(den):
        return None
    return "Measured as " + _cut_words(den.replace(" - ", " \u2212 "), 140)


def clean_section_label(row: dict, metric: str) -> tuple[str, str]:
    """The heading of one definition section on the AI spread: the metric name plus a short plain phrase for the definition,
    and the stored field it came from. The phrase is the standard denominator's (`std.denominator`, "percent of beginning
    ARR"); with no standard denominator it is the report's printed `denominator` cut at a word boundary. The raw stored string is
    never printed whole (a 90-character formula ran off the card at 390px)."""
    std = str((row.get("std") or {}).get("denominator") or "")
    if std in _DENOM_PHRASE:
        return f"{metric}, {_DENOM_PHRASE[std]}", "std.denominator"
    den = tr._cell(str(row.get("denominator") or ""))
    if den:
        f = measured_as(den)
        if f:
            return f"{metric}\n{f}", "denominator"
        return f"{metric}, {_cut_words(den)}", "denominator"
    return metric, ""


def section_titles(groups: list[tuple], metric: str, clean: bool = False) -> list[str]:
    """One title per definition group. A subscription group is "Subscription <metric>" and the group beside it "Total
    <metric>"; any other pair is named from the first row's printed denominator ("CAC payback, months, (LTM S&M + COGS) / new ARR")."""
    first = metric.split()[0] if metric.split() else ""
    acronym = sum(c.isupper() for c in first) >= 2 or first.isupper()
    low = metric if acronym else metric[:1].lower() + metric[1:]             # "Subscription CAC payback", never "cAC payback"
    keys = [g[0] for g in groups]
    out = []
    for k, rows in groups:
        if rows and rows[0].get("def_label"):
            out.append(str(rows[0]["def_label"]))               # an approved definition note's own label (the method is in it)
        elif k == ("sub",):
            out.append(f"Subscription {low}")
        elif ("sub",) in keys:
            out.append(f"Total {low}")
        else:
            if clean:
                out.append(clean_section_label(rows[0], metric)[0])
                continue
            den = tr._cell(str(rows[0].get("denominator") or "")) or str((rows[0].get("std") or {}).get("denominator") or "")
            f = measured_as(den)
            if f:
                out.append(f"{metric}\n{f}")
                continue
            den = den[:60].rstrip()
            out.append(f"{metric}, {den}" if den else metric)
    return out


def _exact_first(live: list[dict], band: str = "", trim: bool = True) -> list[dict]:
    """Which reports the range chart draws. A report whose best row is exact, or whose printed band is in the asked size
    bucket (std.size_bucket), counts as exact whatever its match tag says. Those come first; the rest of the RANGE_ROWS_MAX
    slots fill from adjacent reports, ranked by bucket, then the larger overlap with the ask, then the narrower band, then
    the newest edition. Never stops at two."""
    # A kept older edition stands for its series: the NEWER edition's adjacent-band row is not drawn beside it (it stays in
    # "See the numbers"). The rule: an older exact row beats a newer adjacent one.
    # It applies inside every definition section on its own (a section holding only the older exact row and the newer adjacent
    # row used to keep both). `range_spec` turns it off only when applying it would leave the whole chart under two rows.
    older_fams = {fg._family(r) for r in live if r.get("older_edition")}
    if older_fams and trim:
        live = [r for r in live if r.get("older_edition") or fg._family(r) not in older_fams or r.get("match") == "exact"]
    best: dict = {}
    for r in live:
        k = _band_pref(r, band)
        slug = r.get("report_slug")
        if slug not in best or k < best[slug]:
            best[slug] = k
    order = sorted(best, key=lambda s: (best[s],) + min(_edition_key(r) for r in live if r.get("report_slug") == s))
    keep = set(order[:RANGE_ROWS_MAX])
    return [r for r in live if r.get("report_slug") in keep]


def _chartable(rows: list[dict]) -> list[dict]:
    """Actual, printed rows in a unit a chart draws (percent, months, ratio) that are one report's own all-company figures:
    never a plan, a "statistic not printed" row, a company, a top tier or a multi-year scorecard."""
    # A related_metric row is a figure whose NAME only partly matches the ask (a survey share about "pipeline velocity" is not
    # a velocity): never drawn (round 2, Part C).
    return [r for r in rows if not _is_plan(r) and not fg.is_long_run(r) and not fg.is_company_row(r)
            and r.get("match") != "related_metric"
            and unit_suffix(fg.unit_of(r)) is not None and _num(r) is not None]


# --- specs --------------------------------------------------------------------------------------------------------
# A spec is {"kind", "title", "key", "unit", "dir", "rows", "ops", "h"}. `rows` is the data (the description and the tests read it);
# `ops` is the drawing, laid out here once in Python and only serialised by both renderers (python and the live page's JS),
# so the two can never place a label differently. A spec with no "ops" (an answer stored before 2026-12-08) is drawn by the
# older layout below.

DIR_KEY_LOWER_MONTHS = "Lower is better, so the scale runs from longer on the left to shorter on the right."
DIR_KEY_LOWER_WEEKS = "Lower is better, so the scale runs from longer on the left to shorter on the right."
DIR_KEY_LOWER = "Lower is better, so the scale runs from higher on the left to lower on the right."
KEY_HIGHER = "Bar runs from the weak to the good figure; dot is the median."
KEY_NEUTRAL = "Bar runs from the low to the high figure; dot is the median. More is not better or worse, so there is no good end."
STACK_ROWS_MAX = 4
SHIFT_ROWS_MAX = 4
SHIFT_MIN_SPAN_PCT = 20.0        # minimum axis span of a before-and-after row: percent metrics, in points
SHIFT_MIN_SPAN_MONTHS = 12.0     # month metrics
SHIFT_MIN_SPAN_FRAC = 0.2        # any other unit: this share of the row's larger value
SHIFT_OPEN_EDGE = 7             # open dot radius 6 plus half its 2px ring
SHIFT_FILL_EDGE = 8             # filled dot radius 7 plus half its 2px ring
SHIFT_TAIL_GAP = 4              # the shaft starts this far after the open dot's edge
SHIFT_TIP_GAP = 6               # the arrowhead stops this far before the filled dot's edge
SHIFT_HEAD_LEN = 7              # the arrowhead, tip back to its base
SHIFT_MIN_SHAFT = 24            # the visible shaft (open-dot gap to arrowhead base) is never shorter than this
# minimum centre gap of a before-and-after row: the two gaps, the head and the shaft floor
SHIFT_MIN_GAP = SHIFT_OPEN_EDGE + SHIFT_TAIL_GAP + SHIFT_FILL_EDGE + SHIFT_TIP_GAP + SHIFT_HEAD_LEN + SHIFT_MIN_SHAFT
DRIVER_ROWS_MAX = 9
CLIP_RATIO = 2.0              # an end more than this times the next largest is clipped
CLIP_AT = 1.2                 # the axis then stops at this times the next largest
PAD_FRAC = 0.08
LABEL_GAP = 4
CORE_FUNCTIONS = ("S&M", "R&D", "G&A")


def _r(x) -> float:
    return round(float(x), 4)


def _T(x, y, text, size, weight, fill, anchor="start"):
    return ["t", _r(x), _r(y), str(text), size, weight, fill, anchor]


def _TT(x, y, anchor, spans):
    return ["tt", _r(x), _r(y), anchor, spans]


def _L(x1, y1, x2, y2, stroke, width, cap=0):
    return ["l", _r(x1), _r(y1), _r(x2), _r(y2), stroke, width, cap]


def _C(cx, cy, r, fill, stroke, sw):
    return ["c", _r(cx), _r(cy), r, fill, stroke, sw]


def _R(x, y, w, h, fill, stroke, sw):
    return ["r", _r(x), _r(y), _r(w), h, fill, stroke, sw]


def _P(d, stroke, sw):
    return ["p", d, stroke, sw]


def _clip_for(vals: list[float]) -> float | None:
    """The axis limit when one end is more than twice the next largest (a 104-month outlier beside 37): 1.2 times that next one."""
    sv = sorted({v for v in vals}, reverse=True)
    if len(sv) >= 2 and sv[1] > 0 and sv[0] > CLIP_RATIO * sv[1]:
        return CLIP_AT * sv[1]
    return None


def _fit(vals: list[float]) -> tuple[float, float]:
    """The scale fits the data with padding (a dot-and-range chart has no zero baseline); it never goes below zero when the data does not."""
    lo, hi = min(vals), max(vals)
    span = hi - lo
    if span <= 0:
        span = max(abs(hi) * 0.2, 1.0)
    pad = span * PAD_FRAC * 2
    lo_d, hi_d = lo - pad, hi + pad
    if lo >= 0 and lo_d < 0:
        lo_d = 0.0
    return lo_d, hi_d


def _axis(vals: list[float], rev: bool, clip: float | None = None):
    dv = [min(v, clip) if clip is not None else v for v in vals]
    lo_d, hi_d = _fit(dv)
    span = (hi_d - lo_d) or 1.0

    def X(v: float) -> float:
        v2 = min(v, clip) if clip is not None else v
        t = (v2 - lo_d) / span
        return X0 + ((1 - t) if rev else t) * X_SPAN
    return X


def _box(px: float, an: str, text: str, size: float) -> tuple[float, float]:
    wd = tw(text, size)
    return (px - wd, px) if an == "end" else ((px, px + wd) if an == "start" else (px - wd / 2, px + wd / 2))


def _put_labels(ops: list, labels: list, base_y: float, step: float = 16, max_lines: int = 2) -> int:
    """Place labels on up to two lines under their dots. A label that would overlap one already placed on a line goes to the
    next line down (the row grows `step`); one that fits on neither is dropped. Returns the number of lines used."""
    placed: list[list] = [[] for _ in range(max_lines)]
    used = 1
    for (x, text, size, weight, fill) in labels:
        px, an = _place(x, text, size)
        box = _box(px, an, text, size)
        for line in range(max_lines):
            if all(box[1] + LABEL_GAP <= b0 or box[0] >= b1 + LABEL_GAP for (b0, b1) in placed[line]):
                placed[line].append(box)
                ops.append(_T(px, base_y + line * step, text, size, weight, fill, an))
                used = max(used, line + 1)
                break
    return used


_X_DECIMALS = 1          # set per chart by layout(): 2 when any ratio on the chart needs two decimals


def _chart_values(spec: dict) -> list[float]:
    vals: list[float] = []
    for r in spec.get("rows") or []:
        for k in ("lo", "mid", "hi", "good_only", "v"):
            if isinstance(r.get(k), (int, float)):
                vals.append(float(r[k]))
        for k in ("a", "b"):
            if isinstance(r.get(k), dict) and isinstance(r[k].get("v"), (int, float)):
                vals.append(float(r[k]["v"]))
    return vals


def _set_x_decimals(spec: dict) -> None:
    global _X_DECIMALS
    _X_DECIMALS = 2 if str(spec.get("unit") or "").strip() == "x" and any(round(v, 2) != round(v, 1) for v in _chart_values(spec)) else 1


def _reset_x_decimals() -> None:
    global _X_DECIMALS
    _X_DECIMALS = 1


def fmt_u(v: float, unit: str) -> str:
    """A value as the chart prints it. A ratio (unit "x") on a chart where any ratio has two decimals prints every ratio on
    that chart with two, as the reports print them: 1.63x and 0.80x, never 1.6x and 1x (turn 192). Otherwise one decimal
    ("2.0x", "3.6x"), never a bare whole multiple beside a decimal one. Percent, months and weeks keep one trimmed decimal
    (a percent shows a decimal only where the figure has one, "53.7%" and "40%")."""
    if str(unit or "").strip() == "x":
        if _X_DECIMALS == 2:
            return f"{float(v):.2f}"
        t = fmt(v)
        return t if "." in t else t + ".0"       # a multiple always shows a decimal ("2.0x", "1.0x", "0.4x"), one precision per chart
    return fmt(v)


def _num_text(v: float, unit: str) -> str:
    return f"{fmt_u(v, unit)}{unit}"


def _nudge(items: list[tuple], gap: float = 6.0) -> list[float]:
    """Centre x for each (x, text, size) label on one line so no two overlap: spread sideways, then clamp inside 0..W. Never a
    new line (E1). Returns the new xs in the input order."""
    n = len(items)
    order = sorted(range(n), key=lambda i: items[i][0])
    xs = {i: float(items[i][0]) for i in range(n)}
    half = {i: tw(items[i][1], items[i][2]) / 2 for i in range(n)}
    for _ in range(8):
        for a, b in zip(order, order[1:]):
            need = half[a] + half[b] + gap
            if xs[b] - xs[a] < need:
                d = (need - (xs[b] - xs[a])) / 2
                xs[a] -= d
                xs[b] += d
        if order:
            first, last = order[0], order[-1]
            if xs[first] - half[first] < 0:
                xs[first] = half[first]
            if xs[last] + half[last] > W:
                xs[last] = W - half[last]
    return [xs[i] for i in range(n)]


LEFT_LABEL_KINDS = ("range", "shift", "driver")     # the pair chart puts its row label above the dots in both layouts


def _layout_range(spec: dict) -> None:
    """Range rows (E1, E2): the typical (median) label above its dot, the weak and good labels below the bar ends (nudged
    sideways when they would collide, never moved to a new line), an off-scale end below too. A lone figure is labelled with its
    level word and printed statistic ("12 mo · Good (top quartile)"). Wide layout: the row label in a left column, one line per row."""
    rows, unit, rev = spec["rows"], spec.get("unit", "%"), spec.get("dir") == "lower"
    ends = [v for r in rows for v in (r.get("lo"), r.get("mid"), r.get("hi"), r.get("good_only")) if v is not None]
    clip = _clip_for(ends)
    X = _axis(ends, rev, clip)
    ops: list = []
    y = 0.0
    h = 0.0
    sec = None
    for r in rows:
        if r.get("sec") and r["sec"] != sec:                  # a labelled section of a two-definition chart; one shared scale
            sec = r["sec"]
            y += 6 if y else 0
            y = _sec_heading(ops, y, sec)
        if WIDE:
            cy, rowh = y + 26, 56.0
            extra = _row_label(ops, r["label"], y, cy, wide_maxw=LBL_W + 8)      # the plot starts 14px past the column: a label that fits stays on one line
            rowh += extra
        else:
            cy, rowh = y + 40, 68.0
            extra = _row_label(ops, r["label"], y, cy)
            cy += extra
            rowh += extra
        known = [r[k] for k in ("lo", "mid", "hi") if r.get(k) is not None]
        mid, go = r.get("mid"), r.get("good_only")
        cb, cd = (NAVY, NAVY) if r.get("hl") else (GRAY_BAR, GRAY_DOT)
        if go is not None or (mid is not None and len(known) == 1):
            v = go if go is not None else mid
            x = X(v)
            if go is not None:
                ops.append(_C(x, cy, 7, "#ffffff", cd, 2))              # one printed figure, not a median: an open dot
            else:
                ops.append(_C(x, cy, 7, GRAY_SOLO, "#ffffff", 2))
            txt = _num_text(v, unit) + (" · " + r["lone_label"] if r.get("lone_label") else "")
            px, an = _place(x, txt, 12)
            ops.append(_T(px, cy - 12, txt, 12, 500, "ink", an))
        else:
            xs = [X(v) for v in known]
            if len(xs) > 1:
                ops.append(_L(min(xs), cy, max(xs), cy, cb, 6, 1))
                for v in known:
                    if clip is not None and v > clip:                     # the clipped end: an arrow at the edge of the axis
                        ex = X(v)
                        d = -1 if rev else 1
                        ops.append(_P(f"M{fmt(ex - d * 2)} {fmt(cy - 6)} L{fmt(ex + d * 5)} {fmt(cy)} L{fmt(ex - d * 2)} {fmt(cy + 6)}", cb, 2))
            if mid is not None:
                ops.append(_C(X(mid), cy, 7, cd, "#ffffff", 2))
                tm = _num_text(mid, unit)
                px, an = _place(X(mid), tm, 12)
                ops.append(_T(px, cy - 12, tm, 12, 500, "ink", an))   # the typical figure above its dot
            ends_l = []
            for k in ("lo", "hi"):
                v = r.get(k)
                if v is not None:
                    t = _num_text(v, unit)
                    if clip is not None and v > clip:
                        t = ("◂ " + t) if rev else (t + " ▸")
                    ends_l.append((X(v), t, 11))
            if ends_l:
                for (x0_, t, sz), nx in zip(ends_l, _nudge(ends_l)):
                    ops.append(_T(nx, cy + 21, t, sz, 0, "soft", "middle"))        # below the bar ends, nudged sideways
        h = y + rowh
        y += rowh + 2
    spec["ops"], spec["h"] = ops, int(math.ceil(h))


DOT_CLEAR = 16.0          # two 7px-radius dots closer than this (centre to centre) would touch


def _layout_dotpair(spec: dict) -> None:
    """The dot rows of a before-and-after style pair (the new customer against expansion chart; the AI spread is bars, see _layout_pair). (E8) Labels sit on the OUTER sides of the two dots; when the dots are within about two dot
    widths, or a label would leave the chart, the AI-native label goes above its dot and the other below. Wide layout: the row
    label in a left column."""
    rows, unit, rev = spec["rows"], spec.get("unit", "%"), spec.get("dir") == "lower"
    X = _axis([r[k]["v"] for r in rows for k in ("a", "b")], rev)
    ops: list = []
    y = 0.0
    sec = None
    for r in rows:
        if r.get("sec") and r["sec"] != sec:                  # a labelled definition section; one shared scale (as the range chart)
            sec = r["sec"]
            y += 6 if y else 0
            y = _sec_heading(ops, y, sec)
        a, b = r["a"], r["b"]
        xa, xb = X(a["v"]), X(b["v"])
        lo_side, hi_side = (a, b) if xa <= xb else (b, a)
        txt = lambda d: (_num_text(d["v"], unit), " " + d["name"])
        wid = lambda d: tw(txt(d)[0], 12) + tw(txt(d)[1], 11)
        left, right = lo_side, hi_side
        xl, xr = min(xa, xb), max(xa, xb)
        close = (xr - xl) < 28 or (xl - 12 - wid(left)) < 0 or (xr + 12 + wid(right)) > W
        # The row label sits on its own line (wrapped to the chart width) above the dots in both layouts, so a long label
        # ("Benchmarkit · CY-25 · new: $20-50M, expansion: all companies") never runs into the value labels (turn 192).
        lab_lines = _wrap(r["label"], 12, W - 2)
        extra = 15.0 * (len(lab_lines) - 1)
        for i, ln in enumerate(lab_lines):
            ops.append(_T(0, y + 14 + 15 * i, ln, 12, 0, "ink"))
        cy = y + extra + (46 if close else 36)
        ops.append(_L(xl, cy, xr, cy, GRAY_LINE, 2))
        # two dots that would overlap are nudged apart vertically on the same row (AI-native up, the other down); x stays exact
        gap = max(0.0, DOT_CLEAR - (xr - xl))
        nud = round(math.sqrt(DOT_CLEAR ** 2 - (xr - xl) ** 2) / 2, 1) if gap > 0 else 0.0
        for d, col, dyd in ((b, GRAY_DOT, nud), (a, NAVY, -nud)):
            x = X(d["v"])
            ops.append(_C(x, cy + dyd, 7, "#ffffff", col, 2) if d.get("hollow") else _C(x, cy + dyd, 7, col, "#ffffff", 2))
        if not close:
            for d, x, lx, an in ((left, xl, xl - 12, "end"), (right, xr, xr + 12, "start")):
                v, g = txt(d)
                ops.append(_TT(lx, cy + 4, an, [[v, 12, 500, "ink"], [g, 11, 0, "soft"]]))
            rowh = 56.0 + extra
        else:
            for d, x, dy in ((a, xa, -13 - nud), (b, xb, 24 + nud)):                   # AI-native above its dot, the other below
                v, g = txt(d)
                px, an = _place(x, v + g, 12)
                ops.append(_TT(px, cy + dy, an, [[v, 12, 500, "ink"], [g, 11, 0, "soft"]]))
            rowh = 84.0 + extra + 2 * nud
        y += rowh
    spec["ops"], spec["h"] = ops, int(math.ceil(y - 4))


BAR_H = 14                # bar thickness
BAR_PITCH = 22.0          # one bar row


def _name_lines(name: str, maxw: float) -> list[str]:
    """A bar's group name wrapped to its name column, at most two lines (the second cut with an ellipsis), so it never runs into the
    bar. A name that fits is one line, as before."""
    lines = _wrap(name, 11, max(maxw, 24.0))
    if len(lines) > 2:
        lines = [lines[0], lines[1].rstrip(" ,;:") + "\u2026"]
    return lines


def _bar_ctx(names: list[str], vals: list[float], unit: str) -> dict:
    """The geometry every block of one bar chart shares: the name column, the zero line and the scale. One zero and one scale
    for the whole chart, so equal figures are equal bars across blocks and sections."""
    nw = min(max([tw(n, 11) for n in names] or [0.0]) + 10, 0.42 * W)
    bx = nw + 4
    vals = list(vals) or [0.0]
    lo, hi = min(0.0, min(vals)), max(0.0, max(vals))
    room = max(tw(_num_text(v, unit), 12) for v in vals) + 16     # real DM Sans runs wider than the estimate: keep the end label inside the card
    x0 = bx + (room if lo < 0 else 0)
    scale = (W - bx - room - (room if lo < 0 else 0)) / ((hi - lo) or 1.0)
    return {"bx": bx, "zero": x0 + (0.0 - lo) * scale, "x0": x0, "lo": lo, "scale": scale}


def _bar_block(ops: list, y: float, label: str, items: list[dict], unit: str, ctx: dict) -> float:
    """One report's block of horizontal bars from zero. `items` are {name, v|None, hollow}; every bar is the one navy (the
    groups are told apart by their printed names, never by colour). The group name sits on the left, the value at the bar end.
    A group the report does not print (v None) reads "not printed" with no bar; a figure whose statistic is not printed is an
    outlined bar. A negative value draws left of the visible zero line."""
    lab = _wrap(label, 12, W - 2)
    for i, ln in enumerate(lab):
        ops.append(_T(0, y + 14 + 15 * i, ln, 12, 0, "ink"))
    top = y + 15.0 * len(lab) + 6
    bx, zero = ctx["bx"], ctx["zero"]
    X = lambda v: ctx["x0"] + (v - ctx["lo"]) * ctx["scale"]
    cy = top
    for it in items:
        mid = cy + BAR_H / 2
        nl = _name_lines(it["name"], ctx["bx"] - 8)
        for i, ln in enumerate(nl):
            ops.append(_T(0, mid + 4 + 13 * (i - 0.5 * (len(nl) - 1)), ln, 11, 0, "soft"))
        pitch = BAR_PITCH if len(nl) < 2 else 30.0            # a wrapped name gets the room it needs, so rows never crowd
        if it["v"] is None:
            ops.append(_T(bx + 4, mid + 4, "not printed", 11, 0, "soft"))
        else:
            v = it["v"]
            xl, xr = (zero, X(v)) if v >= 0 else (X(v), zero)
            w = max(xr - xl, 1.5)
            ops.append(_R(xl, cy, w, BAR_H, "#ffffff", NAVY, 2) if it.get("hollow") else _R(xl, cy, w, BAR_H, NAVY, NAVY, 0))
            txt = _num_text(v, unit)
            if v >= 0:
                ops.append(_T(xl + w + 6, mid + 4, txt, 12, 500, "ink"))
            else:
                ops.append(_T(xl - 6, mid + 4, txt, 12, 500, "ink", "end"))
        cy += pitch
    bottom = cy - (pitch - BAR_H)
    ops.append(_L(zero, top - 3, zero, bottom + 3, GRAY_LINE, 1))
    return bottom + 18


def _layout_barpair(spec: dict) -> None:
    """The AI-spread rows as grouped bars from zero: one block per report (every bar navy), definition
    sections kept as headings that wrap to the chart width. A bar chart compares two named groups at one point in time, so the
    scale starts at zero and a 5-point gap reads as 5 points."""
    rows, unit = spec["rows"], spec.get("unit", "%")
    ctx = _bar_ctx([r[k]["name"] for r in rows for k in ("a", "b")], [r[k]["v"] for r in rows for k in ("a", "b")], unit)
    ops: list = []
    y = 0.0
    sec = None
    for r in rows:
        if r.get("sec") and r["sec"] != sec:
            sec = r["sec"]
            y += 6 if y else 0
            y = _sec_heading(ops, y, sec) - 2
        items = [{"name": r["a"]["name"], "v": r["a"]["v"], "hollow": r["a"].get("hollow")},
                 {"name": r["b"]["name"], "v": r["b"]["v"], "hollow": r["b"].get("hollow")}]
        y = _bar_block(ops, y, r["label"], items, unit, ctx)
    spec["ops"], spec["h"] = ops, int(math.ceil(y - 10))


def _layout_pair(spec: dict) -> None:
    """The AI spread draws bars from zero (spec["bars"]); the new customer against expansion chart keeps its paired dots."""
    (_layout_barpair if spec.get("bars") else _layout_dotpair)(spec)


POP_GROUPS_MAX = 4


def _layout_pop(spec: dict) -> None:
    """The group comparison ("bootstrapped vs VC-backed") as grouped bars from zero: one block per report, one bar per asked
    group with its printed name on the left and its value at the bar end; a group the report does not print reads "not printed".
    Every bar is the one navy (the groups are told apart by name, never by colour, and no light-to-dark ramp implies a ranking)."""
    rows, unit = spec["rows"], spec.get("unit", "%")
    names = spec.get("groups") or []
    across = spec.get("across") or {}
    xb = across.get("bars") or []
    ctx = _bar_ctx(list(names) + [d["name"] for r in rows for d in r["dots"]] + [b["base"] for b in xb],
                   [d["v"] for r in rows for d in r["dots"]] + [b["v"] for b in xb], unit)
    ops: list = []
    y = 0.0
    for r in rows:
        items = []
        for gi, nm in enumerate(names):
            d = next((x for x in r["dots"] if x["gi"] == gi), None)
            items.append({"name": d["name"] if d else nm, "v": d["v"] if d else None})
        y = _bar_block(ops, y, r["label"], items, unit, ctx)
    if xb:
        # Round 6, B5: bars from other reports, below the same-report blocks, on the same zero and scale. Each bar is its own
        # small block whose heading names its report, period and n; the section heading says plainly they are different surveys.
        y += 6
        for i, ln in enumerate(_wrap(across["label"], 12, W - 2)):
            ops.append(_T(0, y + 14 + 15 * i, ln, 12, 0, "ink"))
            y += 15
        y += 12
        for b in xb:
            y = _bar_block(ops, y, b["label"], [{"name": b["base"], "v": b["v"]}], unit, ctx)
    spec["ops"], spec["h"] = ops, int(math.ceil(y - 10))


STACK_FILLS = ("#002975", "#4E6AA8", "#9DADD2", "#B4B2A9")
STACK_TEXT = ("#ffffff", "#ffffff", "ink", "ink")
# Six sequential navy steps for a bar of more than four parts (BRAND.md section 7, --ramp-1 to --ramp-6). No coral.
RAMP_FILLS = ("#002975", "#27458B", "#4E6AA8", "#7487BB", "#9DADD2", "#C9D2E8")
RAMP_TEXT = ("#ffffff", "#ffffff", "#ffffff", "ink", "ink", "ink")


def _fill_for(i: int, n: int) -> tuple[str, str]:
    """(fill, text colour) of part i of n in a stacked bar: the four-step set up to four parts, the six-step navy ramp beyond."""
    if n > 4:
        return RAMP_FILLS[min(i, 5)], RAMP_TEXT[min(i, 5)]
    return STACK_FILLS[min(i, 3)], STACK_TEXT[min(i, 3)]
BALANCE_FILL = "#E4E8F2"


def _layout_stack(spec: dict) -> None:
    rows = spec["rows"]
    scale = max([100.0] + [sum(s["v"] for s in r["segs"]) for r in rows])
    X = lambda v: v / scale * X_SPAN
    ops: list = []
    y = 0.0
    for r in rows:
        lab = _wrap(r["label"], 12, W - 2)
        for i, ln in enumerate(lab):
            ops.append(_T(0, y + 14 + 15 * i, ln, 12, 0, "ink"))
        y += 15.0 * (len(lab) - 1)
        x, by, bh = float(X0), y + 22, 26
        under = []
        for i, sg in enumerate(r["segs"]):
            w = X(sg["v"])
            bal = bool(sg.get("balance"))
            t = seg_text(sg)
            fill = BALANCE_FILL if bal else _fill_for(i, len(r["segs"]))[0]
            ops.append(_R(x, by, w, bh, fill, "#9DADD2" if bal else "#ffffff", 1))
            if tw(t, 11) + 8 <= w:
                ops.append(_T(x + w / 2, by + 17, t, 11, 500, "ink" if bal else _fill_for(i, len(r["segs"]))[1], "middle"))
            else:
                under.append((x + w / 2, t))
            x += w
        for cx, _t in under:
            ops.append(_L(cx, by + bh, cx, by + bh + 5, GRAY_LINE, 1))
        lines = _put_labels(ops, [(cx, t, 11, 500, "ink") for cx, t in under], by + bh + 17, max_lines=3) if under else 0
        rh = 22 + bh + 8 + (16 * lines if under else 0) + (4 if under else 0)
        for text in [t for t in (r.get("sub"), r.get("note")) if t]:
            for ln in _wrap(text, 11, W - 2):
                ops.append(_T(0, y + rh + 10, ln, 11, 0, "soft"))
                rh += 16
        y += rh + 10
    spec["ops"], spec["h"] = ops, int(math.ceil(y - 10))


def _wrap(text: str, size: float, maxw: float) -> list[str]:
    """Greedy word wrap by the same width estimate every label uses. Always at least one line."""
    lines, cur = [], ""
    for w in str(text).split(" "):
        t = (cur + " " + w).strip()
        if cur and tw(t, size) > maxw:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines or [""]


def _sec_heading(ops: list, y: float, sec: str) -> float:
    """A definition section's heading, wrapped inside the chart at every width. Its first line is the metric, a second
    "Measured as ..." line (a formula) is a lighter line under it. Returns the y below the heading."""
    head, _, formula = str(sec).partition("\n")
    for ln in _wrap(head, 13, W - 2):
        ops.append(_T(0, y + 14, ln, 13, 600, "ink"))
        y += 16
    if formula:
        for ln in _wrap(formula, 12, W - 2):
            ops.append(_T(0, y + 14, ln, 12, 0, "soft"))
            y += 15
    return y + 10


def _row_label(ops: list, label: str, y: float, cy: float, wide_maxw: float | None = None) -> float:
    """Draw a row label: narrow layouts put it above the row (wrapped to the chart width), wide layouts in the left column beside
    the row's line. Returns the extra height the label's extra lines need."""
    if WIDE:
        lines = _wrap(label, 12, wide_maxw if wide_maxw else LBL_W - 12)
        top = cy + 4 - 7.5 * (len(lines) - 1)
        for i, ln in enumerate(lines):
            ops.append(_T(0, top + 15 * i, ln, 12, 0, "ink"))
        return max(0.0, 15.0 * len(lines) - 36)
    lines = _wrap(label, 12, W - 2)
    for i, ln in enumerate(lines):
        ops.append(_T(0, y + 14 + 15 * i, ln, 12, 0, "ink"))
    return 15.0 * (len(lines) - 1)


def _shift_min_span(u: str, va: float, vb: float) -> float:
    """The smallest axis span a before-and-after row's scale may have, so a 4-point change draws a short arrow and a
    50-point change a long one (each row still has its own scale)."""
    u = (u or "").strip()
    if u == "%":
        return SHIFT_MIN_SPAN_PCT
    if u == "mo":
        return SHIFT_MIN_SPAN_MONTHS
    return SHIFT_MIN_SPAN_FRAC * max(abs(va), abs(vb))


SHIFT_LABEL_ROOM = 88          # room for an outer label (value over period) on either side of the arrow


def _layout_shift(spec: dict) -> None:
    """Before-and-after rows (E4). The older label sits on the open dot's OUTER side and the newer label on the filled dot's outer
    side, for both directions (a leftward arrow puts the newer label on the left). Each row has its own scale and a change line
    under it, written by code from the computed shift."""
    rows = spec["rows"]
    left0 = (LBL_W + 14) if WIDE else 0
    px0, px1 = left0 + SHIFT_LABEL_ROOM, W - SHIFT_LABEL_ROOM
    ops: list = []
    y = 0.0
    for r in rows:
        u = r.get("unit") or spec.get("unit", "%")
        rev = r.get("dir") == "lower"
        va, vb = r["a"]["v"], r["b"]["v"]
        lo_d, hi_d = _fit([va, vb])                              # each row has its own fitted scale
        need = _shift_min_span(u, va, vb)
        if need and (hi_d - lo_d) < need:                         # ... with a minimum span, centred on the change
            mid = (min(va, vb) + max(va, vb)) / 2
            lo_d, hi_d = mid - need / 2, mid + need / 2
            if min(va, vb) >= 0 and lo_d < 0:
                lo_d, hi_d = 0.0, need
        span = (hi_d - lo_d) or 1.0
        t = lambda v: (v - lo_d) / span
        X = lambda v: px0 + ((1 - t(v)) if rev else t(v)) * (px1 - px0)
        xa, xb = X(va), X(vb)
        if abs(xb - xa) < SHIFT_MIN_GAP:                        # a small change still reads as an arrow
            mid = (xa + xb) / 2
            d0 = 1 if xb >= xa else -1
            xa, xb = mid - SHIFT_MIN_GAP / 2 * d0, mid + SHIFT_MIN_GAP / 2 * d0
        d = 1 if xb >= xa else -1
        cy = y + (22 if WIDE else 40)
        extra = _row_label(ops, r["label"], y, cy)
        cy += extra if not WIDE else 0
        tail = xa + d * (SHIFT_OPEN_EDGE + SHIFT_TAIL_GAP)                          # clear of the open dot
        tip = xb - d * (SHIFT_FILL_EDGE + SHIFT_TIP_GAP)                            # clear of the filled dot
        base = tip - d * SHIFT_HEAD_LEN
        ops.append(_L(tail, cy, base + d * 1, cy, GRAY_LINE, 2))
        ops.append(_P(f"M{fmt(base)} {fmt(cy - 4)} L{fmt(tip)} {fmt(cy)} L{fmt(base)} {fmt(cy + 4)}", GRAY_LINE, 2))
        ops.append(_C(xa, cy, 6, "#ffffff", GRAY_DOT, 2))
        ops.append(_C(xb, cy, 7, NAVY, "#ffffff", 2))
        for e, x, outer in ((r["a"], xa, -d), (r["b"], xb, d)):                 # each label on its dot's outer side
            ax, an = (x + 13, "start") if outer > 0 else (x - 13, "end")
            wide_txt = max(tw(_num_text(e["v"], u), 12), tw(e["period"], 11))
            ax = min(max(ax, wide_txt + 2), W - 2) if an == "end" else max(min(ax, W - wide_txt - 2), 2)   # never past the chart edge
            ops.append(_T(ax, cy - 1, _num_text(e["v"], u), 12, 500, "ink", an))
            ops.append(_T(ax, cy + 13, e["period"], 11, 0, "soft", an))
        h_row = 22.0
        if r.get("change"):
            cl = _wrap(r["change"], 11, W - left0 - 2)
            for i, ln in enumerate(cl):
                ops.append(_T(left0, cy + 34 + 14 * i, ln, 11, 500, "ink"))
            h_row = 46.0 + 14 * (len(cl) - 1)
        y = cy + h_row + 12
    spec["ops"], spec["h"] = ops, int(math.ceil(y - 12))


def _layout_driver(spec: dict) -> None:
    """"What moves it": one dot per driver value on one fitted scale, the good end on the right, no connecting line and no
    range bar. Narrow: each row is its label, then its dot with the value beside it. Wide: labels in a left column, the dots on a
    track to the right, one line per row."""
    rows, unit, rev = spec["rows"], spec.get("unit", "%"), spec.get("dir") == "lower"
    X = _axis([r["v"] for r in rows], rev)
    ops: list = []
    y = 0.0
    for r in rows:
        if WIDE:
            cy = y + 16
            extra = _row_label(ops, r["label"], y, cy)
            rowh = 32.0 + extra
        else:
            cy = y + 28
            extra = _row_label(ops, r["label"], y - 1, cy)
            cy += extra
            rowh = 40.0 + extra
        x = X(r["v"])
        ops.append(_C(x, cy, 7, NAVY, "#ffffff", 2))
        t = _num_text(r["v"], unit)
        px, an = x + 14, "start"
        if px + tw(t, 12) > W:
            px, an = x - 14, "end"
        ops.append(_T(px, cy + 4, t, 12, 500, "ink", an))
        y += rowh
    spec["ops"], spec["h"] = ops, int(math.ceil(y - 8))


COST_COGS = "#888780"
COST_LOSS = "#5F5E5A"


def _layout_cost(spec: dict) -> None:
    """Cost structure against revenue (Part A): one horizontal bar per report, COGS then total opex (or S&M, R&D, G&A), on a scale
    that runs from 0 to the larger of 100% and the bar's total, with a thin vertical marker at 100% labelled "Revenue". A
    total under 100% leaves a light "Operating margin X% (balance)" segment; one over 100% runs past the marker and the overrun
    is labelled "Operating loss X% (balance)" (or "at least X%" when a department is not printed)."""
    rows = spec["rows"]
    scale = max([100.0] + [sum(s["v"] for s in r["segs"]) + (r.get("balance") or 0.0) for r in rows])
    X = lambda v: X0 + v / scale * X_SPAN
    ops: list = [_T(X(100), 8, "Revenue", 11, 500, "ink", "middle")]
    y = 14.0
    bars: list[tuple[float, float]] = []
    for r in rows:
        lines = _wrap(r["label"], 12, W - 2)
        for i, ln in enumerate(lines):
            ops.append(_T(0, y + 14 + 15 * i, ln, 12, 0, "ink"))
        by, bh = y + 22 + 15 * (len(lines) - 1), 26
        x = float(X0)
        under = []
        segs = list(r["segs"])
        if r.get("balance"):
            segs.append({"name": "Operating margin", "v": r["balance"], "kind": "balance"})
        opex_i = 0
        for sg in segs:
            w = X(sg["v"]) - X0
            kind = sg.get("kind", "opex")
            if kind == "cogs":
                fill, tx = COST_COGS, "#ffffff"
            elif kind == "balance":
                fill, tx = BALANCE_FILL, "ink"
            else:
                fill, tx = STACK_FILLS[min(opex_i, 3)], STACK_TEXT[min(opex_i, 3)]
                opex_i += 1
            t = f'{sg["name"]} {fmt(sg["v"])}%' + (" (balance)" if kind == "balance" else "")
            ops.append(_R(x, by, w, bh, fill, "#9DADD2" if kind == "balance" else "#ffffff", 1))
            mx = X(100)
            straddles = (x - 2 <= mx <= x + w + 2) and abs((x + w / 2) - mx) < tw(t, 11) / 2 + 4
            if tw(t, 11) + 8 <= w and not straddles:
                ops.append(_T(x + w / 2, by + 17, t, 11, 500, tx, "middle"))
            else:
                under.append((x + w / 2, t))
            x += w
        if r.get("outline"):                                  # a printed total that differs from its parts: a thin outline over them
            ox = X(r["outline"]["from"])
            ops.append(_R(ox, by - 3, X(r["outline"]["to"]) - ox, bh + 6, "none", "#1a1a1a", 1))
        for cx, _t in under:
            ops.append(_L(cx, by + bh, cx, by + bh + 5, GRAY_LINE, 1))
        n_under = _put_labels(ops, [(cx, t, 11, 500, "ink") for cx, t in under], by + bh + 17, max_lines=3) if under else 0
        yy = by + bh + (8 + 16 * n_under + 4 if under else 8)
        if r.get("loss"):
            x1, x2 = X(100), X(100 + r["loss"])
            ops.append(_L(x1, yy + 2, x2, yy + 2, COST_LOSS, 1.5))
            ops.append(_L(x1, yy - 2, x1, yy + 6, COST_LOSS, 1.5))
            ops.append(_L(x2, yy - 2, x2, yy + 6, COST_LOSS, 1.5))
            lab = r["loss_label"]
            px, an = _place((x1 + x2) / 2, lab, 11)
            ops.append(_T(px, yy + 17, lab, 11, 500, "ink", an))
            yy += 24
        for note in r.get("notes", []):
            for ln in _wrap(note, 11, W - 2):
                ops.append(_T(0, yy + 12, ln, 11, 0, "soft"))
                yy += 14
        bars.append((by - 2, by + bh + 2))
        y = yy + 14
    for a, b in bars:
        ops.append(_L(X(100), a, X(100), b, "#1a1a1a", 1.5))
    spec["ops"], spec["h"] = ops, int(math.ceil(y))




def reload_note_html(top: bool = False) -> str:
    """The one-line note shown for a block the page cannot draw (twin of askReloadNote in CHART_JS)."""
    return ('<p class="ask-reload-note" style="margin:6px 0;font-size:13px;color:var(--muted);">'
            + escape(RELOAD_NOTE_TOP if top else RELOAD_NOTE)
            + ' <a href="#" onclick="location.reload();return false;">Reload the page</a></p>')


_LAYOUT_FNS = {"range": "_layout_range", "pair": "_layout_pair", "pop": "_layout_pop", "stack": "_layout_stack", "shift": "_layout_shift",
               "driver": "_layout_driver", "cost": "_layout_cost"}


def _geo(wide: bool, left_labels: bool = False) -> None:
    """Set the layout geometry the layout functions read: the viewBox width, the left edge of the plot and its span, and
    whether the layout is the wide one. Always reset to the narrow geometry after a wide pass."""
    global W, X0, X_SPAN, WIDE
    WIDE = wide
    if wide:
        W = WIDE_W
        X0 = (LBL_W + 14) if left_labels else 8
        X_SPAN = W - X0 - 50
    else:
        W, X0, X_SPAN = 330, 8, 284


def layout(spec: dict) -> dict:
    """Attach the drawing to a spec: `ops`/`h` for the narrow layout (330px wide) and `wide` {w, h, ops} for the layout used above
    480px (660px wide). Both are laid out here, once, and only serialised by the two renderers."""
    fn = globals()[_LAYOUT_FNS[spec["kind"]]]
    _set_x_decimals(spec)
    _geo(False)
    fn(spec)
    wide = {k: v for k, v in spec.items() if k not in ("ops", "h", "wide")}
    _geo(True, spec["kind"] in LEFT_LABEL_KINDS)
    try:
        fn(wide)
    finally:
        _geo(False)
    spec["wide"] = {"w": WIDE_W, "h": wide["h"], "ops": wide["ops"]}
    _reset_x_decimals()
    spec["v"] = BLOCK_VERSION
    return spec


# --- spec builders -------------------------------------------------------------------------------------------------

def _dir_key(direction: str, unit: str) -> str:
    if direction == "lower":
        return DIR_KEY_LOWER_MONTHS if unit.strip() == "mo" else (DIR_KEY_LOWER_WEEKS if unit.strip() == "wk" else DIR_KEY_LOWER)
    return KEY_NEUTRAL if direction == "neutral" else KEY_HIGHER


def _row_levels(same: list[dict]) -> dict:
    lv: dict[int, float] = {}
    for r in same:
        i, _ = tr.level_of(r)
        if i in (0, 1, 2) and i not in lv:
            lv[i] = _num(r)
    return lv


def _band_pref(r: dict, band: str) -> tuple:
    """How well a row's printed band fits the asked one, for choosing one band per report and ordering the rows: tier 0 is a
    band in the asked size bucket (the standard view's size_bucket) or the very band asked, tier 1 a wider band that CONTAINS
    the ask (ICONIQ "<$100M" for $20M-$50M: the match tag reads it as exact, but it is the whole sample, not the size), tier
    2 an adjacent band. Then the match tag and the larger overlap."""
    if not band:
        return (0, 0 if r.get("match") == "exact" else 1, 0.0, 0.0)
    ask = fg.parse_band(band)
    want = ss.size_bucket(band, "")[0]
    bucket = (r.get("std") or {}).get("size_bucket") or ss.size_bucket(r.get("band"), r.get("band_basis") or "")[0]
    b = fg.parse_band(r.get("band"))
    same = fg._band_key(r.get("band")) == fg._band_key(band)
    contains = bool(ask and b and b["kind"] == ask["kind"] and b["lo"] <= ask["lo"] and ask["hi"] <= b["hi"])
    tier = 0 if (want and bucket == want) or same else (1 if contains else 2)
    overlap, width = 0.0, float("inf")
    if ask and b and b["kind"] == ask["kind"]:
        overlap = max(min(b["hi"], ask["hi"]) - max(b["lo"], ask["lo"]), 0.0)
    if b:
        try:
            width = float(b["hi"]) - float(b["lo"])
        except (TypeError, ValueError):
            pass
    return (tier, 0 if r.get("match") == "exact" else 1, -overlap, width)


def _row_level_stats(same: list[dict]) -> dict:
    """{level index: the printed statistic, in words} for the rows of one report, band and period."""
    out: dict[int, str] = {}
    for r in same:
        i, _ = tr.level_of(r)
        if i in (0, 1, 2) and i not in out:
            out[i] = tr.statistic_display(fg.stat_of(r)) or str(r.get("statistic") or "")
    return out


def _lone_label(idx: int, stat: str, neutral: bool) -> str:
    word = ("Low", "Typical", "High")[idx] if neutral else ("Weak", "Typical", "Good")[idx]
    return f"{word} ({stat})" if stat else word


def _plot_rows(live: list[dict], asked, band: str = "") -> list[dict]:
    """One chart row per report: its best band for the ask (the exact band before an adjacent one), newest period, the
    levels it prints. A report that prints only a median is a lone dot; one that prints only a good end is a hollow dot, and
    either carries its level word and printed statistic (E2). The label is one line joined with " · " (source, period, band
    when it is not the asked one). A row is navy when its band is the asked one or inside it (the standard view's size
    bucket), grey otherwise."""
    by: dict = {}
    for r in live:
        by.setdefault(r.get("report_slug"), []).append(r)
    items = []
    for slug, rr in by.items():
        rr.sort(key=lambda r: _band_pref(r, band) + _edition_key(r))
        top = rr[0]
        same = [r for r in rr if r.get("data_period") == top.get("data_period") and fg._band_key(r.get("band")) == fg._band_key(top.get("band"))]
        lv = _row_levels(same)
        if 1 not in lv and 2 not in lv:
            continue
        stats = _row_level_stats(same)
        neutral = fg.metric_direction(top) == "neutral"
        b = tr._cell(top.get("band"))
        parts = [_short(top)]
        if tr._cell(top.get("data_period")):
            parts.append(tr._cell(top.get("data_period")))
        if b and b.lower() not in ("all", "all sizes"):
            parts.append(tr.band_display(b))
        elif not b or b.lower() in ("all", "all sizes"):
            parts.append("all sizes")           # round 15 (item 7): every row carries its band label
        label = " · ".join(parts) + (" (older edition)" if top.get("older_edition") else "")
        tier = _band_pref(top, band)[0]
        key = (tier,) + _edition_key(top)
        it = {"label": label, "lo": lv.get(0), "mid": lv.get(1), "hi": lv.get(2), "_k": key, "_s": slug, "_t": tier, "_b": top.get("band") or ""}
        if 1 not in lv:                                   # only a good end printed
            it = {"label": label, "lo": None, "mid": None, "hi": None, "good_only": lv[2], "_k": key, "_s": slug, "_t": tier, "_b": top.get("band") or "",
                  "lone_label": _lone_label(2, stats.get(2, ""), neutral)}
        elif 0 not in lv and 2 not in lv:                 # only a median printed
            it["lone_label"] = _lone_label(1, stats.get(1, ""), neutral)
        items.append(it)
    return items


def _group_items(live: list[dict], band: str, trim: bool = True) -> list[dict]:
    """The chart rows (one per report, best band for the ask, newest period) of one definition's rows, in display order,
    at most RANGE_ROWS_MAX; the first row carries the highlight. [] when none plots."""
    if band:
        live = _exact_first(live, band, trim)
    else:
        # Round 15 (item 7): with no band asked the chart draws each report's ALL-SIZES row; a report that prints only size bands is
        # left to the size driver chart and "See the numbers". With no all-sizes row at all, the band most reports print.
        allsz = [r for r in live if not tr._cell(r.get("band")) or tr._cell(r.get("band")).lower() in ("all", "all sizes")]
        if allsz:
            live = allsz
        keys: dict = {}
        for r in live:
            keys.setdefault(fg._band_key(r.get("band")), set()).add(r.get("report_slug"))
        if keys:
            main = max(keys, key=lambda k: (len(keys[k]), str(k)))
            live = [r for r in live if fg._band_key(r.get("band")) == main]
    items = _plot_rows(live, fg._band_key(band) if band else None, band)
    items.sort(key=lambda x: x["_k"])
    items = items[:RANGE_ROWS_MAX]
    if items:
        if band:
            for it in items:                              # navy: the asked band or one inside it; grey: a nearby or wider band
                if it.get("_t") == 0:
                    it["hl"] = True
            if not any(it.get("hl") for it in items):
                items[0]["hl"] = True
        else:
            items[0]["hl"] = True
    return items


def asked_title_suffix(rows: list[dict]) -> str:
    """" · bootstrapped": the one population a question named, when every row the chart draws is that population's (round 7, B5);
    "" for a question that named none or several."""
    groups = {tuple(r["asked_pop"]) for r in rows if r.get("asked_pop") and not r.get("pop_context")}
    if len(groups) != 1 or any(not r.get("asked_pop") for r in rows if chart_segment_ok(r) and _num(r) is not None):
        return ""
    return " \u00b7 " + fg.group_word(*next(iter(groups)))


def range_spec(rows: list[dict], band: str = "", allow_context: bool = False, allow_single: bool = False) -> dict | None:
    """A level question (one metric): one row per report, newest first, at most RANGE_ROWS_MAX. The bar runs from the report's
    weak figure to its good figure (Low to High for a neutral metric) where it prints them. When the rows hold TWO known
    definitions (total and subscription gross margin; a payback that includes COGS and one that does not) the chart has two
    labelled sections on one shared scale, the larger first; a third definition is named in the key. None when fewer than two
    reports would plot, the rows are more than one metric or one unit, or no unit is one a chart draws.
    `allow_context` (round 3, A1) also draws a report's all-sizes row (grey) when the ask names a band; `allow_single` accepts a
    chart of one report. `build_chart` tries the strict form first and relaxes only when nothing would draw."""
    live = [r for r in _chartable(rows) if not fg.statistic_not_printed(r) and not tr._is_top_tier(r)
            and chart_segment_ok(r)]
    if band:
        live = [r for r in live if r.get("match") in ("exact", "adjacent_band") and (allow_context or not r.get("band_context"))]
    live = tr.drop_split_sm(live)
    live, v_dropped = one_variant(live)
    # Round 17, item 4: the main chart draws the asked basis only; a row on the other basis stays in "See the numbers", labelled there.
    basis_dropped: list[str] = []
    if any(r.get("other_basis") for r in live) and any(not r.get("other_basis") for r in live):
        basis_dropped = sorted({_basis_clause(r) for r in live if r.get("other_basis")})
        live = [r for r in live if not r.get("other_basis")]
    live, f_dropped = one_form(live)
    if not live or len({chart_metric_id(r) for r in live}) > 1 or len({unit_suffix(fg.unit_of(r)) for r in live}) > 1:
        return None
    need = 1 if allow_single else 2
    groups, dropped = split_definitions(live)
    parts = [(k, rs, _group_items(rs, band)) for k, rs in groups]
    parts = [p for p in parts if p[2]]
    if sum(len(p[2]) for p in parts) < need:              # trimming the newer adjacent rows left under two rows: keep them
        parts = [(k, rs, _group_items(rs, band, trim=False)) for k, rs in groups]
        parts = [p for p in parts if p[2]]
    if sum(len(p[2]) for p in parts) < need:
        return None
    if len(parts) == 1 and len(parts[0][2]) < need:
        return None
    metric = canon(live)
    flat: list[dict] = []
    slugs: list = []
    drawn_bands: list = []
    titles = section_titles([(k, rs) for k, rs, _ in parts], metric) if len(parts) > 1 else []
    for n, (k, rs, items) in enumerate(parts):
        for x in items:
            x.pop("_k")
            x.pop("_t", None)
            drawn_bands.append(x.pop("_b", ""))
            slugs.append(x.pop("_s"))
            if titles:
                x["sec"] = titles[n]
            flat.append(x)
    bt = tr.band_display(tr._cell(band)) if band else ""
    unit, direction = unit_suffix(live[0].get("unit")), fg.metric_direction(live[0])
    key = _dir_key(direction, unit)
    if band and any(x.get("hl") for x in flat) and not all(x.get("hl") for x in flat):
        key += " Navy: your band or a band inside it. Grey: a nearby or wider band."
    if any(x.get("good_only") is not None for x in flat):
        key += " An open dot is a single printed figure, not a median."
    elif any(x.get("lone_label") and x.get("mid") is not None and x.get("lo") is None and x.get("hi") is None for x in flat):
        key += " A single grey dot is the only figure that report prints."
    if len(parts) > 1:
        key += " Each section is a different definition; both share one scale."
    if dropped:
        key += " Not charted, a different definition: " + ", ".join(dropped) + " (see the numbers)."
    if v_dropped:
        key += " Not charted, another form of the metric: " + ", ".join(v_dropped) + " (see the numbers)."
    if f_dropped:
        key += " Not charted, another form of the metric: " + ", ".join(f_dropped) + " (see the numbers)."
    if basis_dropped:
        key += " Not charted: " + _join_and(basis_dropped) + " (in See the numbers)."
    return layout({"kind": "range", "title": f"{metric}{' at ' + bt if bt else ''}{asked_title_suffix(rows)}", "unit": unit, "dir": direction,
                   "subtitle": "Each report's typical figure, with its weak and good ends where it prints them",
                   "key": key, "rows": flat, "slugs": slugs, "bands": sorted({b for b in drawn_bands if b}), "by": "report"})


def _basis_clause(r: dict) -> str:
    """"High Alpha, which prints this as a percent of ARR": a report left off the chart for its basis, with that basis."""
    g = r.get("basis_group")
    if g == "unstated":
        return f"{_short(r)}, which does not state its basis"
    return f"{_short(r)}, which prints this " + fg.BASIS_LABELS.get(g, "on another basis")


def _join_and(items: list[str]) -> str:
    """One item as is; two or more joined with semicolons (each clause carries its own comma), the last after "and"."""
    if len(items) <= 1:
        return "".join(items)
    return "; ".join(items[:-1]) + "; and " + items[-1]


def metrics_spec(rows: list[dict], band: str = "") -> dict | None:
    """Several metrics from one report: the newest report that prints at least two of them for the asked band, one row per
    metric, the report's own weak / typical / good (or low / typical / high) figures. Every metric must share a direction and a
    unit. Other reports' lines stay in "See the numbers". None under two metrics."""
    live = [r for r in _chartable(rows) if not fg.statistic_not_printed(r) and not tr._is_top_tier(r)
            and chart_segment_ok(r)]
    if band:
        live = [r for r in live if r.get("match") in ("exact", "adjacent_band") and not r.get("band_context")]
    groups: dict = {}
    for r in live:
        groups.setdefault((r.get("report_slug"), fg._band_key(r.get("band")), r.get("data_period")), []).append(r)
    best = None
    for k, rr in groups.items():
        by_metric: dict = {}
        for r in rr:
            by_metric.setdefault(tr._metric_id(r), []).append(r)
        lines = []
        for mid_, mrows in by_metric.items():
            lv = _row_levels(mrows)
            if 1 in lv or 2 in lv:
                lines.append((mrows, lv))
        if len(lines) < 2:
            continue
        exact = min(0 if r.get("match") == "exact" else 1 for r in rr)
        rank = (exact, -len(lines)) + _edition_key(rr[0])
        if best is None or rank < best[0]:
            best = (rank, rr, lines)
    if best is None:
        return None
    _, rr, lines = best
    dirs = {fg.metric_direction(m[0]) for m, _ in lines}
    units = {unit_suffix(m[0].get("unit")) for m, _ in lines}
    if len(dirs) > 1 or len(units) > 1:
        return None
    direction, unit = dirs.pop(), units.pop()
    items = []
    for mrows, lv in sorted(lines, key=lambda t: tr.metric_row_key(t[0][0])):
        it = {"label": tr.chart_metric_label(mrows[0]), "lo": lv.get(0), "mid": lv.get(1), "hi": lv.get(2), "hl": True}
        if 1 not in lv:
            it = {"label": it["label"], "lo": None, "mid": None, "hi": None, "good_only": lv[2], "hl": True}
        items.append(it)
    top = rr[0]
    b = tr._cell(top.get("band"))
    kind_label = f"Spend as a {_spend_basis_phrase(rr)}" if direction == "neutral" else "Metrics"
    title = f"{kind_label}, {_short(top)}" + (f", {tr._cell(top.get('data_period'))}" if tr._cell(top.get("data_period")) else "") \
            + (f" ({tr.band_display(b)})" if b else "")
    return layout({"kind": "range", "title": title, "unit": unit, "dir": direction, "key": _dir_key(direction, unit), "rows": items,
                   "slugs": [top.get("report_slug")]})


def _spend_basis_phrase(rows: list[dict]) -> str:
    """"percent of revenue", "percent of ARR" or "percent" for the rows a spend chart draws, from the rows' own basis (turn 204:
    High Alpha's rows are percent of ending ARR and the title said revenue). Rows on both bases, or on none, say plain "percent"."""
    found = set()
    for r in rows:
        g = r.get("basis_group") if r.get("basis_group") in ("revenue", "arr") else \
            fg.denominator_basis(str(r.get("denominator") or ""), str(r.get("metric") or ""))
        if g:
            found.add(g)
    if len(found) == 1:
        return {"revenue": "percent of revenue", "arr": "percent of ARR"}[next(iter(found))]
    return "percent"


def _all_sizes_rank(a: dict) -> tuple:
    """No band asked (E9): a report's all-sizes row first, then its widest band (an unbounded one is the widest)."""
    b = tr._cell(a.get("band"))
    if not b or b.lower() in ("all", "all sizes"):
        return (0, 0.0)
    pb = fg.parse_band(b)
    if not pb:
        return (1, 0.0)
    try:
        return (1, -(float(pb["hi"]) - float(pb["lo"])))
    except (TypeError, ValueError, OverflowError):
        return (1, float("-inf"))


def ai_spec(rows: list[dict], band: str = "") -> dict | None:
    """The AI spread: per report, ONE row of the AI-native figure against the other group's, same-report pairs only (the cells
    ai_spread builds). With no band asked the report's all-sizes row (else its widest band); with a band asked the band nearest
    the ask (E9). Reports on different definitions are drawn in labelled sections, as the range chart does (ChartMogul's NRR
    annualised from monthly MRR is not beginning-ARR NRR). Hollow dots when the report does not print the statistic. At most
    PAIR_ROWS_MAX rows, newest edition first. None under two rows."""
    from . import ai_spread as sp
    cand: dict = {}
    units = set()
    for c in sp.cells(rows):
        if c["kind"] != "same":
            continue
        got = {role: r for role, r in c["rows"]}
        a = got.get("core")
        orole = next((k for k in ("none", "supporting", "all") if k in got), None)
        if not a or not orole:
            continue
        o = got[orole]
        if _num(a) is None or _num(o) is None or _is_plan(a) or _is_plan(o) or fg.is_long_run(a):
            continue
        if unit_suffix(fg.unit_of(a)) is None or unit_suffix(fg.unit_of(a)) != unit_suffix(fg.unit_of(o)):
            continue
        units.add(unit_suffix(fg.unit_of(a)))
        b = tr._cell(a.get("band"))
        band_txt = tr.band_display(b) if b and b.lower() not in ("all", "all sizes") else ""
        per = tr._cell(a.get("data_period"))
        label = " · ".join(x for x in (_short(a), per, band_txt) if x)
        pref = _band_pref(a, band)[:1] + _band_pref(a, band)[2:] if band else _all_sizes_rank(a)
        item = {"label": label, "band": a.get("band") or "",
                "a": {"name": sp.LABELS["core"], "v": _num(a), "hollow": fg.statistic_not_printed(a)},
                "b": {"name": sp.LABELS[orole], "v": _num(o), "hollow": fg.statistic_not_printed(o)},
                "_k": (-fg._year_num(a.get("report_year")),) + _edition_key(a)[:2] + (str(a.get("report_slug")), tr._size_rank(a)),
                "_d": fg.metric_direction(a), "_s": a.get("report_slug"), "_r": pref + (_edition_key(a),), "_def": _def_key(a, True), "_row": a}
        cur = cand.get(a.get("report_slug"))
        if cur is None or item["_r"] < cur["_r"]:
            cand[a.get("report_slug")] = item           # one row per report
    if len(units) != 1:
        return None
    items = sorted(cand.values(), key=lambda x: x["_k"])
    groups: dict = {}
    for it in items:
        groups.setdefault(it["_def"], []).append(it)
    known = {k: v for k, v in groups.items() if k is not None}
    order = sorted(known.items(), key=lambda kv: (-len({x["_s"] for x in kv[1]}), kv[1][0]["_k"]))[:SECTIONS_MAX]
    if order:
        order[0][1].extend(groups.get(None, []))        # an unknown definition goes with the first group
        shown = [(k, v) for k, v in order]
    else:
        shown = [(None, groups.get(None, []))]
    total = sum(len(v) for _, v in shown)
    if total < 2:
        return None
    # cap at PAIR_ROWS_MAX, newest first overall, keeping each group's rows together
    keep = {id(x) for x in sorted((x for _, v in shown for x in v), key=lambda x: x["_k"])[:PAIR_ROWS_MAX]}
    shown = [(k, [x for x in v if id(x) in keep]) for k, v in shown]
    shown = [(k, v) for k, v in shown if v]
    direction = shown[0][1][0]["_d"]
    metric = canon([r for r in rows if (r.get("std") or {}).get("ai_role")] or rows)
    titles = section_titles([(k, [x["_row"] for x in v]) for k, v in shown], metric, clean=True) if len(shown) > 1 else []
    out, slugs = [], []
    for n, (k, v) in enumerate(shown):
        for x in sorted(v, key=lambda x: x["_k"]):
            slugs.append(x["_s"])
            row = {kk: vv for kk, vv in x.items() if not kk.startswith("_")}
            if titles:
                row["sec"] = titles[n]
            out.append(row)
    unit = units.pop()
    key = "Same report only. An outlined bar means the report does not print the statistic. All bars start at zero on one scale."
    if len(shown) > 1:
        key += " Each section is a different definition."
    if direction == "lower":
        key = _dir_key(direction, unit) + " " + key
    return layout({"kind": "pair", "title": f"{metric}: AI-native vs other SaaS", "unit": unit, "dir": direction,
                   "subtitle": "One block per report: its all-sizes figures, or the band nearest your ask",
                   "key": key, "rows": out, "slugs": slugs, "bars": True})


def _stat_pref(r: dict) -> int:
    """Median first, then mean, then a row with no stated statistic: the chart's dot is the typical figure (turn 192 drew a row
    with no statistic, 1.0, beside a stored median of 0.80)."""
    st = str((r.get("std") or {}).get("statistic") or fg.stat_of(r) or "").lower()
    return 0 if st == "median" else (1 if st == "mean" else 2)


def variant_pair_spec(rows: list[dict], band: str = "") -> dict | None:
    """New customer against expansion for one metric (CAC Ratio): per report that prints both, ONE row of the paired-dot
    chart. The new-customer figure is the band nearest the ask; the expansion figure is the same band when the report prints
    it, else its all-companies figure, and the label says so (Benchmarkit 2026 prints New by band but Expansion for all
    companies only). Same report only. None when no report prints both forms."""
    var = lambda r: (r.get("std") or {}).get("variant") or ""
    cand: dict = {}
    units = set()
    for slug in {r.get("report_slug") for r in rows}:
        mine = [r for r in _chartable(rows) if r.get("report_slug") == slug and not _is_plan(r) and _num(r) is not None
                and not fg.statistic_not_printed(r) and r.get("std", {}).get("statistic") in ("median", "mean", "") ]
        new = [r for r in mine if var(r) == "new_customer"]
        exp = [r for r in mine if var(r) == "expansion"]
        if not new or not exp:
            continue
        n = sorted(new, key=lambda r: (_stat_pref(r), (_band_pref(r, band) if band else _all_sizes_rank(r)), str(r.get("data_period") or "")))[0]
        same = [r for r in exp if fg._band_key(r.get("band")) == fg._band_key(n.get("band"))
                and str(r.get("data_period") or "") == str(n.get("data_period") or "")]
        e = sorted(same, key=_stat_pref)[0] if same else sorted(exp, key=lambda r: (_stat_pref(r), _all_sizes_rank(r), str(r.get("data_period") or "")))[0]
        if unit_suffix(fg.unit_of(n)) is None or unit_suffix(fg.unit_of(n)) != unit_suffix(fg.unit_of(e)):
            continue
        units.add(unit_suffix(fg.unit_of(n)))
        nb = tr.band_display(tr._cell(n.get("band"))) if tr._cell(n.get("band")) and tr._cell(n.get("band")).lower() not in ("all", "all sizes") else ""
        per = tr._cell(n.get("data_period"))
        mixed = bool(nb) and not same
        label = " \u00b7 ".join(x for x in (_short(n), per, (f"new: {nb}, expansion: all companies" if mixed else nb)) if x)
        cand[slug] = {"label": label, "band": n.get("band") or "", "mixed": mixed,
                      "a": {"name": "New customer", "v": _num(n), "hollow": False},
                      "b": {"name": "Expansion", "v": _num(e), "hollow": False},
                      "_k": (-fg._year_num(n.get("report_year")),) + _edition_key(n)[:2] + (str(slug),), "_s": slug, "_d": fg.metric_direction(n)}
    if not cand or len(units) != 1:
        return None
    items = sorted(cand.values(), key=lambda x: x["_k"])[:PAIR_ROWS_MAX]
    out = [{k: v for k, v in x.items() if not k.startswith("_") and k != "mixed"} for x in items]
    unit = units.pop()
    direction = items[0]["_d"]
    key = "Same report only. New customer and expansion are two forms of one metric, each on its own definition."
    mixed_names = [x["label"].split(" \u00b7 ")[0] for x in items if x["mixed"]]
    if mixed_names:
        key += " Expansion is printed for all companies only in " + ", ".join(mixed_names) + "; the new-customer figure is for the band shown."
    if direction == "lower":
        key = _dir_key(direction, unit) + " " + key
    metric = canon(rows)
    return layout({"kind": "pair", "title": f"{metric}, new customer against expansion", "unit": unit, "dir": direction,
                   "subtitle": "One row per report that prints both forms", "key": key, "rows": out,
                   "slugs": [x["_s"] for x in items]})


ACROSS_HEADING = "Across reports: each bar is a different survey, period and sample"
ACROSS_MIN_N = 30          # a thin group (n under 10) gets another report's bar only when that report prints a per-group n this large
THIN_N = 10


def _cell_n(per: dict) -> dict:
    """{group index: n lower bound} for one report's cell. When every group of the cell carries the identical n text it is the
    chart's respondent total, not a group's own n (the schema cannot say which), so no group has a usable n."""
    texts = {str(r.get("n") or "").strip() for r in per.values()}
    if len(per) >= 2 and len(texts) == 1:
        return {}
    return {gi: fg.sample_n(r)[1] for gi, r in per.items() if fg.sample_n(r)[1] is not None}


def across_reports(cells: dict, items: list, groups: list, lead_row: dict, all_rows: list) -> dict | None:
    """Round 6, B5. A comparison draws each report's own groups in its own block (same-report blocks, unchanged). Below them, ONE
    block of bars from OTHER reports is added only when it adds something:
      gap: no single report in the window prints every asked group; each group missing from the lead report gets a bar from the
           best other report that prints it;
      thin: a charted group's printed n is under THIN_N and another report prints that group with a per-group n of at least
           ACROSS_MIN_N.
    A bar from another report must match the lead on the canonical metric, statistic, band, unit and a compatible standard
    denominator, and be one of the asked groups (a pooled row never stands in). Best = newest edition, then larger n. Returns
    {label, bars:[{base,label,v,gi,slug,why}], why} or None. Nothing is computed across reports."""
    lead_key, lead_per = items[0][1], items[0][2]
    lead_slug = lead_key[0]
    shown = {k[0] for _, k, _ in items}
    lead_id, lead_stat, lead_band = lead_key[1], lead_key[3], lead_key[4]
    lead_unit = unit_suffix(fg.unit_of(next(iter(lead_per.values()))))
    lead_den = fg.denominator_group(str(lead_row.get("denominator") or ""))[0]
    ngroups = len(groups)
    covered = any(len(per) == ngroups for _, _, per in items)
    thin_groups = {gi for _, k, per in items for gi, n in _cell_n(per).items() if n < THIN_N}
    gap_groups = {gi for gi in range(ngroups) if gi not in lead_per} if not covered else set()
    if not gap_groups and not thin_groups:
        return None
    best: dict = {}
    for key, rs in cells.items():
        slug = key[0]
        if slug == lead_slug:
            continue
        if key[1] != lead_id or key[3] != lead_stat or key[4] != lead_band:
            continue
        per: dict = {}
        for r in sorted(rs, key=lambda r: (_stat_pref(r), str(r.get("figure_key")))):
            per.setdefault(fg_group_index(r, groups), r)
        per.pop(None, None)
        ns = _cell_n(per)
        for gi, r in per.items():
            if gi not in gap_groups and gi not in thin_groups:
                continue
            if unit_suffix(fg.unit_of(r)) != lead_unit or fg.denominator_group(str(r.get("denominator") or ""))[0] != lead_den:
                continue
            why = "gap" if gi in gap_groups else "thin"
            if why == "gap" and slug in shown:
                continue                  # a report already drawn above shows its own groups; a gap bar comes from another report
            if why == "thin" and (ns.get(gi) is None or ns[gi] < ACROSS_MIN_N):
                continue
            rank = (-fg._year_num(r.get("report_year")), -(ns.get(gi) or 0), str(slug))
            cur = best.get(gi)
            if cur is None or rank < cur[0]:
                best[gi] = (rank, r, key, why, fg.sample_n(r)[0])
    bars = []
    for gi in sorted(best):
        _, r, key, why, nlabel = best[gi]
        base = tr._cell(r.get("segment")) or fg.group_word(*groups[gi])
        b = tr._cell(r.get("band"))
        bd = tr.band_display(b) if b and b.lower() not in ("all", "all sizes") else ""
        parts = [_short(r), tr._cell(r.get("data_period")), bd, nlabel]
        bars.append({"base": base, "label": f"{base} (" + " \u00b7 ".join(x for x in parts if x) + ")", "v": _num(r), "gi": gi,
                     "slug": key[0], "why": why})
    if not bars:
        return None
    return {"label": ACROSS_HEADING, "bars": bars, "why": sorted({b["why"] for b in bars})}


def fg_group_index(r: dict, groups: list):
    g = r.get("asked_pop")
    try:
        return groups.index(tuple(g)) if g else None
    except ValueError:
        return None


def population_pair_spec(rows: list[dict], dimension: str, groups: list[tuple[str, str]], band: str = "") -> dict | None:
    """The main chart of a question that sets two to four populations of one dimension against each other ("bootstrapped vs
    VC-backed", "sales-led vs hybrid vs product-led"): one row per report that prints at least two of the asked groups for
    one metric, period, statistic and band, one dot per group, values from that report only. A group the report does not print
    is named "not printed" on its row, never filled from another report. Reports printing every group first, then the newest
    edition, at most PAIR_ROWS_MAX of 3. A report printing one group only is left to "See the numbers". None when fewer than two
    groups, or no report prints two."""
    if not (2 <= len(groups) <= POP_GROUPS_MAX):
        return None
    gi_of = {g: i for i, g in enumerate(groups)}
    cells: dict = {}
    for r in _chartable(rows):
        g = r.get("asked_pop")
        if g not in gi_of or _is_plan(r) or _num(r) is None or fg.statistic_not_printed(r) or r.get("pop_context"):
            continue
        key = (r.get("report_slug"), tr._metric_id(r), str(r.get("data_period") or ""), fg.stat_of(r), fg._band_key(r.get("band")))
        cells.setdefault(key, []).append(r)
    best: dict = {}
    for key, rs in cells.items():
        per: dict = {}
        for r in sorted(rs, key=lambda r: (_stat_pref(r), str(r.get("figure_key")))):
            per.setdefault(gi_of[r["asked_pop"]], r)
        if len(per) < 2 or len({unit_suffix(fg.unit_of(x)) for x in per.values()}) != 1 or unit_suffix(fg.unit_of(next(iter(per.values())))) is None:
            continue
        slug = key[0]
        rank = (-len(per), -fg.period_year(key[2]), _stat_pref(next(iter(per.values()))))
        if slug not in best or rank < best[slug][0]:
            best[slug] = (rank, key, per)
    if not best:
        return None
    items = sorted(best.values(), key=lambda x: (x[0][0], -fg._year_num(next(iter(x[2].values())).get("report_year")), x[0][1:], str(x[1][0])))[:PAIR_ROWS_MAX]
    items = items[:3]
    units = {unit_suffix(fg.unit_of(next(iter(x[2].values())))) for x in items}
    if len(units) != 1:
        return None
    unit = units.pop()
    out, slugs = [], []
    for _, key, per in items:
        first = next(iter(per.values()))
        b = tr._cell(first.get("band"))
        bd = tr.band_display(b) if b and b.lower() not in ("all", "all sizes") else ""
        label = " \u00b7 ".join(x for x in (_short(first), tr._cell(first.get("data_period")), bd) if x)
        dots = []
        for gi, r in sorted(per.items()):
            base = tr._cell(r.get("segment")) or fg.group_word(*groups[gi])
            nlabel, nlo = fg.sample_n(r)
            # Round 6, B4: a group's printed n rides on its bar label ("PE / Control (n=8)"); nothing is computed.
            dots.append({"name": f"{base} ({nlabel})" if nlabel else base, "v": _num(r), "gi": gi, "base": base,
                         **({"n_label": nlabel, "n_lo": nlo} if nlabel else {})})
        out.append({"label": label, "dots": dots, "slug": key[0], "period": tr._cell(first.get("data_period"))})
        slugs.append(key[0])
    first_row = next(iter(items[0][2].values()))
    direction = fg.metric_direction(first_row)
    names = [fg.group_word(*g) for g in groups]
    xblock = across_reports(cells, items, groups, first_row, rows)
    if xblock:
        slugs += [b["slug"] for b in xblock["bars"] if b["slug"] not in slugs]
    key_txt = "Same report only: each block holds one report's own figures for the groups it prints. A group the report does not print reads not printed. All bars start at zero on one scale."
    if xblock:
        key_txt = ("Each block above the last holds one report's own figures for the groups it prints; a group the report does not print "
                   "reads not printed. The last block, across reports, is different surveys with different periods and samples. "
                   "All bars start at zero on one scale.")
    if direction == "lower":
        key_txt = _dir_key(direction, unit) + " " + key_txt
    return layout({"kind": "pop", "title": f"{canon(rows)}: " + " vs ".join(names), "unit": unit, "dir": direction,
                   "subtitle": "One block per report that prints at least two of the groups", "key": key_txt, "rows": out,
                   "groups": names, "dimension": dimension, "slugs": slugs,
                   "group_keys": [list(g) for g in groups], **({"across": xblock} if xblock else {})})


def _core_function(name: str) -> str | None:
    k = fg.function_key(name)
    if k in ("sales marketing", "s m", "sm", "go to market", "gtm"):
        return "S&M"
    if k in ("research development", "r d", "rd", "engineering product", "product engineering"):
        return "R&D"
    if k in ("general administrative", "g a", "ga"):
        return "G&A"
    return None


def with_balance(segs: list[dict]) -> tuple[list[dict], str]:
    """Shares of a whole add to 100%. A part the report does not print is the balance: one missing core part (S&M, R&D, G&A)
    names itself; two or more missing, or any department outside those three printed, is one "Other". No balance when the
    printed parts add to 99% or more; more than 100% is drawn as printed with a note. Returns (segments, note)."""
    tot = sum(s["v"] for s in segs)
    if tot >= 99:
        return segs, (f"Printed parts add to {fmt(tot)}%; drawn as printed." if tot > 100 else "")
    cores = {_core_function(s["name"]) for s in segs}
    missing = [c for c in CORE_FUNCTIONS if c not in cores]
    outside = any(_core_function(s["name"]) is None for s in segs)
    name = missing[0] if len(missing) == 1 and not outside else "Other"
    other = next((s_ for s_ in segs if s_["name"] == "Other"), None)
    if other is not None and name == "Other":          # grouped bars already hold five segments: the balance joins "Other"
        merged = [dict(s_) for s_ in segs]
        o = next(s_ for s_ in merged if s_["name"] == "Other")
        o["v"] = round(o["v"] + 100 - tot, 4)
        return merged, "Other includes the balance to 100%, not a figure the report prints."
    if name == "Other":
        # Round 3, A4: the report prints no Other or catch-all part, so the remainder is not "Other": it is what the printed
        # parts leave to 100%. It reads "Not labelled N%" and the key says what the printed shares add to.
        return segs + [{"name": UNLABELLED, "v": round(100 - tot, 4), "balance": True, "printed_total": round(tot, 4)}], ""
    return segs + [{"name": name, "v": round(100 - tot, 4), "balance": True}], ""


UNLABELLED = "Not labelled"


def seg_text(sg: dict) -> str:
    """The label of one stacked-bar segment. A balance reads "(balance)" except the unlabelled remainder, which is not a
    part the report names and says so by its name."""
    bal = bool(sg.get("balance")) and sg.get("name") != UNLABELLED
    return f'{sg["name"]} {fmt(sg["v"])}%' + (" (balance)" if bal else "")


SEG_MAX = 5


def _group_name(name: str) -> str | None:
    """The standard bucket a printed function belongs to, or None when it is a function of its own. S&M, R&D, G&A group their
    printed parts; Customer success and Support are two buckets and never merge (Emergence prints both); any other printed
    function (Professional services, Other) keeps its own printed name as its own segment."""
    c = _core_function(name)
    if c:
        return c
    low = str(name or "").casefold()
    if re.search(r"\b(sales|marketing|revenue ops|go to market|gtm)\b", low):
        return "S&M"
    if re.search(r"\b(engineering|product|design|research|development|r&d|technical)\b", low):
        return "R&D"
    if re.search(r"\bcustomer\s+(?:success|experience)\b|\bcs\b", low):
        return "Customer success"
    if re.search(r"\bsupport\b", low):
        return "Support"
    if re.search(r"\b(general|administrative|g&a|finance|hr|people|legal|it)\b", low):
        return "G&A"
    return None


GROUP_ORDER = ("S&M", "R&D", "Customer success", "Support", "G&A")


def group_segs_detail(segs: list[dict]) -> tuple[list[dict], str]:
    """More than SEG_MAX printed parts: sum them into S&M, R&D, Customer success, Support and G&A, and leave every other printed
    function (Professional services, Other) as its own segment under its printed name. Returns (segments, one sentence naming the
    printed parts of each grouped bucket with their own printed shares: "R&D: Engineering 28%, Product 8%."). Only printed parts,
    never computed; a bucket of one part writes nothing. Fewer parts are left as printed."""
    if len(segs) <= SEG_MAX:
        return segs, ""
    acc: dict = {}
    for sg in segs:
        g = _group_name(sg["name"]) or sg["name"]
        acc.setdefault(g, {"v": 0.0, "parts": []})
        acc[g]["v"] += sg["v"]
        acc[g]["parts"].append((sg["name"], sg["v"]))
    keys = [g for g in GROUP_ORDER if g in acc] + [g for g in acc if g not in GROUP_ORDER and g != "Other"] + (["Other"] if "Other" in acc else [])
    out = [{"name": g, "v": round(acc[g]["v"], 4)} for g in keys]
    sub = " ".join(f"{g}: " + ", ".join(f"{n} {fmt(v)}%" for n, v in acc[g]["parts"]) + "." for g in keys if len(acc[g]["parts"]) > 1)
    return out, sub


def group_segs(segs: list[dict]) -> tuple[list[dict], str]:
    return group_segs_detail(segs)


def _under_limit(band: str):
    p = fg.parse_band(band) if band else None
    if p and p["kind"] == "money" and p["lo"] == 0 and p["hi"] != float("inf"):
        return p["hi"]
    return None


def stack_spec(rows: list[dict], band: str = "") -> dict | None:
    """Headcount mix (shares of a whole): one stacked bar per report, newest first, at most STACK_ROWS_MAX, one edition and band
    per publisher. A bar needs two printed parts. The balance to 100% is drawn lighter and labelled "(balance)"."""
    share = [r for r in tr.mix_share_rows(rows) if not _is_plan(r) and _num(r) is not None]
    cols: dict = {}
    for r in share:
        cols.setdefault((fg._edition_key(r), fg._band_key(r.get("band")), fg.period_year(r.get("data_period"))), []).append(r)

    def rank(item):
        k, rs = item
        return (min(0 if r.get("match") == "exact" else 1 for r in rs), -k[0][1], -k[2], str(k[0][0]), str(k[1]))
    seen, chosen = set(), []
    lim = _under_limit(band)
    if lim is not None:
        printed = [(k, rs) for k, rs in cols.items() if any((fg.parse_band(tr._cell(r.get("band"))) or {}).get("lo") == 0
                                                          and (fg.parse_band(tr._cell(r.get("band"))) or {}).get("hi") == lim for r in rs)]
        if printed:
            cols = dict(printed)
        else:
            # No "<$X" band: one bar per band inside the range, from the newest report that prints any, smallest band first.
            inside = []
            for k, rs in cols.items():
                pb = fg.parse_band(tr._cell(rs[0].get("band")))
                if pb and pb["kind"] == "money" and pb["hi"] <= lim:
                    inside.append((k, rs, pb))
            if inside:
                newest = min(inside, key=lambda t: (rank((t[0], t[1])), ))[0][0][0]
                pick = sorted((t for t in inside if t[0][0][0] == newest), key=lambda t: (t[2]["lo"], t[2]["hi"]))[:STACK_ROWS_MAX]
                chosen = [(k, rs) for k, rs, _ in pick]
    if not chosen:
        for k, rs in sorted(cols.items(), key=rank):
            if k[0][0] in seen:
                continue
            seen.add(k[0][0])
            chosen.append((k, rs))
    out, bal_names, slugs = [], [], []
    for k, rs in chosen[:STACK_ROWS_MAX]:
        by: dict = {}
        for r in sorted(rs, key=lambda r: (str(r.get("report_slug")), r.get("figure_key") if isinstance(r.get("figure_key"), int) else 0)):
            by.setdefault(fg.function_key(fg.share_function(r)), []).append(r)
        picked = [(f, tr._prefer(g)) for f, g in by.items()]
        if len(picked) < 2:
            continue
        head = tr._prefer([r for _, r in picked])
        segs = []
        for f, r in picked:
            nm = _core_function(tr._function_name(r)) or tr._function_name(r)
            segs.append({"name": nm, "v": _num(r), "_o": CORE_FUNCTIONS.index(nm) if nm in CORE_FUNCTIONS else 9})
        segs.sort(key=lambda s: (s["_o"], -s["v"]))
        for s_ in segs:
            s_.pop("_o")
        segs, gnote = group_segs_detail(segs)
        segs, note = with_balance(segs)
        per = tr._cell(head.get("data_period"))
        b = tr._cell(head.get("band"))
        if lim is not None and not printed:
            label = tr.band_display(b) + (f", {_short(head)}" if len(out) == 0 else "")
        else:
            label = _short(head) + (f", {per}" if per else "") + (f" ({tr.band_display(b)})" if b and b.lower() not in ("all", "all sizes") else "")
        row = {"label": label, "segs": segs}
        slugs.append(head.get("report_slug"))
        if gnote:
            row["sub"] = gnote                 # the printed parts of a grouped bucket, under that report's bar
        unl_ = next((s_ for s_ in segs if s_.get("name") == UNLABELLED), None)
        if unl_:
            row["note"] = f"The report's printed shares add to {fmt(unl_['printed_total'])}%."
        elif note:
            row["note"] = note
        for s_ in segs:
            if s_.get("balance") and s_["name"] not in bal_names:
                bal_names.append(s_["name"])
        out.append(row)
    if not out:
        return None
    key = "Share of headcount; each bar adds to 100%."
    balance = ""
    unl = [s_.get("printed_total") for r_ in out for s_ in r_["segs"] if s_.get("name") == UNLABELLED]
    named = [n for n in bal_names if n != UNLABELLED]
    parts_ = []
    if named:
        parts_.append(" and ".join(named) + (" is" if len(named) == 1 else " are") + " the balance to 100%, not a figure the report prints.")
    if unl:
        totals = sorted({fmt(t) for t in unl})
        parts_.append("The report's printed shares add to " + " and ".join(f"{t}%" for t in totals) + ".")
    if parts_:
        balance = " ".join(parts_)
        key += " " + balance
    spec = {"kind": "stack", "title": "Headcount by department, share of total", "unit": "%", "dir": "neutral", "key": key, "rows": out, "slugs": slugs}
    if balance:
        spec["balance"] = balance
    return layout(spec)


_MONTH3 = {"january": "Jan", "february": "Feb", "march": "Mar", "april": "Apr", "may": "May", "june": "Jun", "july": "Jul",
           "august": "Aug", "september": "Sep", "sept": "Sep", "october": "Oct", "november": "Nov", "december": "Dec"}
_LTM_PERIOD = re.compile(r"^LTM(?:,)?(?:\s+(?:through|to|submitted|ending|thru))?\s+([A-Za-z]+)\s+(\d{4})$", re.I)


def short_period(period, other="") -> str:
    """One short form for a data period ("LTM May 2026", "LTM Jul 2025", "Q2 2025", "CY-22"). A bare year next to a CY- period
    reads as CY-YY, so "2022 to CY-25" is "CY-22 to CY-25"."""
    p = " ".join(str(period or "").split())
    m = _LTM_PERIOD.match(p)
    if m and m.group(1).lower() in _MONTH3:
        return f"LTM {_MONTH3[m.group(1).lower()]} {m.group(2)}"
    if re.fullmatch(r"(?:19|20)\d{2}", p) and re.match(r"CY-\d{2}\b", str(other or "").strip()):
        return "CY-" + p[2:]
    return p


def _span_words(a_period, b_period) -> str:
    sp = fg.span_text({"data_period": a_period}, {"data_period": b_period})
    m = re.match(r"a span of about (\d+) months?", sp)
    if m:
        return f"{m.group(1)} months"
    m = re.match(r"a (\d+)-year span", sp)
    if m:
        return "1 year" if m.group(1) == "1" else f"{m.group(1)} years"
    return ""


_CHANGE_UNIT = {" mo": ("mo", "longer", "shorter"), " wk": ("wk", "longer", "shorter")}


def change_line(delta: float, unit: str, direction: str, span: str) -> str:
    """The size and sense of one shift, in words (never colour): "9 mo shorter · better · 1 year", "+4 pts · better · 3 years"."""
    u = (unit or "").strip()
    d = abs(delta)
    if u == "%":
        size = f"{'+' if delta > 0 else '-'}{fmt(d)} pts"
    elif f" {u}" in _CHANGE_UNIT:
        size = f"{fmt(d)} {u} {'longer' if delta > 0 else 'shorter'}"
    else:
        size = f"{fmt(d)}{u} {'higher' if delta > 0 else 'lower'}"
    sense = ""
    if direction == "lower":
        sense = "better" if delta < 0 else "worse"
    elif direction == "higher":
        sense = "better" if delta > 0 else "worse"
    return " · ".join(x for x in (size, sense, span) if x)


def _chart_bands(main: dict | None, band: str) -> set:
    keys = {fg._band_key(band)} if band else set()
    for r in (main or {}).get("rows", []) or []:
        if r.get("band"):
            keys.add(fg._band_key(r.get("band")))
    for b in (main or {}).get("bands", []) or []:
        keys.add(fg._band_key(b))
    return keys


def pop_group_names(main: dict | None) -> set:
    """The printed group names a group-comparison chart draws ("Bootstrapped", "VC", "PE / Control"), casefolded."""
    out = set()
    for r in (main or {}).get("rows", []) or []:
        for d in r.get("dots") or []:
            if d.get("name"):
                out.add(" ".join(str(d["name"]).split()).casefold())
    return out


def shift_for_asked_group(sh: dict, main: dict | None) -> bool:
    """True when a computed shift is about one of the groups a group-comparison chart sets against each other: its printed
    segment is one of the chart's group names. An all-company size-band change is not."""
    seg = " ".join(str(sh.get("segment") or "").split()).casefold()
    return bool(seg) and seg in pop_group_names(main)


def shift_for_asked_population(sh: dict, asked: list | None) -> bool:
    """Round 7, B5: on a question that names a population (bootstrapped, VC-backed, AI-native ...), a computed shift counts only
    when its own figures are that population's, read from the standard view's tags. An all-company row, a segment the question
    did not ask about (an industry, "private") and a different population are out. A shift with no stored tags (one carried from
    an earlier answer) is kept, since nothing says it is off the population."""
    if not asked:
        return True
    tags = sh.get("pop_std")
    if tags is None:
        return True
    return any(tags.get(d) == v for d, v in asked)


def shift_in_scope(sh: dict, main: dict | None, band: str = "", allowed: set | None = None, asked: list | None = None) -> bool:
    """E10's band-and-population filter: a computed shift line is about what the main chart draws only when it is in the asked
    band or a band the chart draws, and, on an AI-spread turn, when it is an AI-split shift. The chart draws only these, and
    (2026-12-11) the lines handed to the model use the same test, so the prose never discusses a shift the chart left out."""
    allowed = _chart_bands(main, band) if allowed is None else allowed
    ai_turn = bool(main and main.get("kind") == "pair")
    if ai_turn and not sh.get("ai_role"):
        return False
    if main and main.get("kind") == "pop" and not shift_for_asked_group(sh, main):
        return False                                    # round 5 (R2): a group comparison charts only changes of the asked groups
    if not shift_for_asked_population(sh, asked):
        return False                                    # round 7 (B5): the same for a question that names one population
    if allowed and not ai_turn and fg._band_key(sh.get("band")) not in allowed:
        return False
    return True


_QUARTILE_SIDE = {"p25": "bottom", "bottom_quartile": "bottom", "lower_quartile": "bottom", "q1": "bottom",
                  "p75": "top", "top_quartile": "top", "upper_quartile": "top", "q3": "top"}
_DECILE_SIDE = {"p10": "bottom", "bottom_decile": "bottom", "p90": "top", "top_decile": "top"}


def stat_label(stat, direction: str = "higher", level: str = "") -> str:
    """A statistic as a chart label reads it (round 7, B3): never "p25" or "bottom_quartile". A quartile or decile follows the
    metric's direction: top and bottom when more is better or not better or worse, best and worst when LOWER is better (the
    answer rules ban "top quartile" there, it reads backwards). Any other statistic (median, mean) is its own words."""
    s = str(stat or "").strip().lower().replace("-", "_").replace(" ", "_")
    if level in ("strong", "weak", "elite", "lagging") and (s in _QUARTILE_SIDE or s in _DECILE_SIDE):
        return fg.level_words(s, level, direction)       # round 9 (D2): the row's own direction-aware level decides
    for table, noun in ((_QUARTILE_SIDE, "quartile"), (_DECILE_SIDE, "decile")):
        side = table.get(s)
        if side:
            word = ("best" if side == "bottom" else "worst") if direction == "lower" else side
            return f"{word} {noun}"
    return s.replace("_", " ")


def shift_spec(shifts: list[dict], max_rows: int = SHIFT_ROWS_MAX, main: dict | None = None, band: str = "",
               ranking: bool = False, asked: list | None = None) -> dict | None:
    """Before and after, one small dumbbell per computed shift line: the older figure to the newer, each labelled with its value
    and period on its dot's outer side, with a change line under it (size, better or worse, time). Per-row scale; a
    lower-is-better metric runs its axis high to low. Only rows about what the main chart draws (E4, E10): the asked band or a
    band the chart draws, and on an AI-spread turn only the AI-split shifts. The other lines stay in "See the numbers".
    None when no shift has two numeric ends in a unit a chart draws."""
    allowed = _chart_bands(main, band)
    out, slugs = [], []
    for sh in (shifts or []):
        if len(out) >= max_rows:
            break
        # A which-line-moves-most question (round 4, turn 205) charts every ranked line, whatever band or report it came from:
        # each row has its own scale, and its label names the basis.
        if not ranking and not shift_in_scope(sh, main, band, allowed, asked):
            continue
        a, b = sh.get("from") or {}, sh.get("to") or {}
        va, vb = _num({"value": a.get("value")}), _num({"value": b.get("value")})
        # A shift carried from the earlier answer was stored without its unit and with bare values (turn 205: the S&M line
        # never reached the chart); its own line text says "from 29% (...)".
        u = unit_suffix(sh.get("unit") or ("%" if ("%" in str(a.get("value")) or re.search(r"\bfrom\s+[\d.,]+%", str(sh.get("line") or ""))) else ""))
        if va is None or vb is None or u is None or not a.get("period") or not b.get("period"):
            continue
        who = str(sh.get("short") or sh.get("source") or b.get("source") or a.get("source") or "").strip()
        stat = stat_label(sh.get("stat_std") or sh.get("statistic"), fg.metric_direction(str(sh.get("canonical") or sh.get("metric") or "")), sh.get("level") or "")
        name = tr.canonical_display(sh.get("canonical") or sh.get("metric") or "")
        bt = tr.band_display(str(sh.get("band") or "").strip()) if str(sh.get("band") or "").strip() else "all sizes"
        seg = str(sh.get("segment") or "").strip()
        parts = [who, " ".join(x for x in (stat.lower(), name[:1].lower() + name[1:] if name and not name[:2].isupper() else name) if x), bt]
        if seg and seg.lower() not in ("all", "total population", "overall", "all respondents") and seg.lower() not in bt.lower():
            parts.append(seg)
        if ranking and sh.get("basis") in ("arr", "revenue"):
            parts.append("% of ARR" if sh["basis"] == "arr" else "% of revenue")
        label = " · ".join(x for x in parts if x)
        direction = fg.metric_direction(str(sh.get("canonical") or sh.get("metric") or ""))
        pa, pb = short_period(a["period"], b["period"]), short_period(b["period"], a["period"])
        slugs.extend(x for x in (a.get("report_slug"), b.get("report_slug")) if x)
        out.append({"label": label, "unit": u, "dir": direction, "a": {"v": va, "period": pa}, "b": {"v": vb, "period": pb},
                    "band": sh.get("band") or "",
                    "change": change_line(vb - va, u, direction, _span_words(a["period"], b["period"]))})
    if not out:
        return None
    return layout({"kind": "shift", "title": "Change between editions", "unit": "%",
                   "subtitle": "Each row compares one report's older edition with its newer one",
                   "key": "Open dot is the older edition, filled dot the newer. Each row has its own scale, so arrow lengths do not compare across rows.",
                   "rows": out, "slugs": slugs})


# --- cost structure against revenue (Part A, 2026-12) -----------------------------------------------------------------

_COGS_NAME = re.compile(r"\b(?:cogs|cost of (?:revenue|goods sold|sales))\b", re.I)
_OPEX_TOTAL_NAME = re.compile(r"opex margin|operating expense margin|total opex|total operating expenses?|^operating expenses?$|^opex$", re.I)
_GM_NAME = re.compile(r"gross margin|gross profit margin", re.I)
_COST_UNITS = ("percent", "%")
COST_ROWS_MAX = 4


def _cost_role(r: dict) -> str:
    """"cogs", "gm" (a gross margin on total revenue), "gm_sub" (a subscription or software gross margin), "opex" (total), or a
    department key: "sm", "sales", "mkt", "rd", "ga", "cs"; "" for anything else."""
    if unit_suffix(fg.unit_of(r)) != "%":
        return ""
    name, den, unit = str(r.get("metric") or ""), str(r.get("denominator") or ""), str(r.get("unit") or "")
    if _COGS_NAME.search(name) and not _GM_NAME.search(name):
        return "cogs"
    if _GM_NAME.search(name) or (r.get("std") or {}).get("metric") == "Gross Margin":
        return "gm_sub" if (_SUBDEF.search(name) or _SUBDEF.search(den) or (r.get("std") or {}).get("denominator") == "pct_subscription_revenue") else "gm"
    line = fg.expense_line_of(name, den, unit)
    if line:
        return {"mkt": "mkt"}.get(line, line)
    if _OPEX_TOTAL_NAME.search(name.strip()):
        return "opex"
    return ""


def _is_derived(r: dict) -> bool:
    return "derived" in str(r.get("note") or "").lower()


def _cost_basis(r: dict) -> str:
    return fg.denominator_basis(str(r.get("denominator") or ""), str(r.get("metric") or "")) or ""


def cost_spec(rows: list[dict], band: str = "") -> dict | None:
    """Cost structure against revenue: one horizontal bar per report (newest first, at most COST_ROWS_MAX), COGS then either total
    opex or S&M, R&D and G&A, on a scale from 0 to the larger of 100% and the bar's total, with a marker at 100% ("Revenue").
    Revenue-basis rows only (a percent-of-ARR report is named, not drawn); a derived row ("derived, not in report") is never a
    segment; COGS is the printed COGS or 100% minus the same report's TOTAL-revenue gross margin; one report, band, period and
    statistic per bar. Departments when the report prints at least two of the three core lines, else total opex. A balance
    (operating margin) is drawn only when all three departments, or the total opex, are printed. None when no bar can be drawn."""
    live = [r for r in rows if not _is_plan(r) and r.get("match") != "related_metric" and _num(r) is not None
            and not fg.statistic_not_printed(r) and chart_segment_ok(r) and not tr._is_top_tier(r) and not fg.is_company_row(r)]
    if band:
        live = [r for r in live if r.get("match") in ("exact", "adjacent_band") and not r.get("band_context")]
    arr_named: list[str] = []
    derived_named: list[str] = []
    groups: dict = {}
    for r in live:
        role = _cost_role(r)
        if not role:
            continue
        if _cost_basis(r) == "arr":
            if _short(r) not in arr_named:
                arr_named.append(_short(r))
            continue
        if role not in ("gm", "gm_sub") and _cost_basis(r) not in ("revenue", ""):
            continue
        if _is_derived(r) and role not in ("gm", "gm_sub", "cogs"):
            if _short(r) not in derived_named:
                derived_named.append(_short(r))
            continue
        st = str(fg.stat_of(r) or "").lower()
        if st not in ("median", "mean", "other", "", "value", "single value"):
            continue
        groups.setdefault((r.get("report_slug"), fg._band_key(r.get("band")), r.get("data_period")), []).append((role, r))
    bars = []
    for key, items in groups.items():
        by: dict = {}
        for role, r in items:
            by.setdefault(role, r)
        sub_only = "gm_sub" in by and "gm" not in by and "cogs" not in by
        if "cogs" in by:
            cogs, cogs_note = _num(by["cogs"]), None
        elif "gm" in by:
            cogs = round(100.0 - _num(by["gm"]), 4)
            cogs_note = f"COGS {fmt(cogs)}% is 100% minus the report's gross margin of {fmt(_num(by['gm']))}%."
        else:
            cogs, cogs_note = None, None
        sm_parts = [("S&M", by["sm"])] if "sm" in by else ([("Sales", by["sales"])] if "sales" in by else []) + ([("Marketing", by["mkt"])] if "mkt" in by else [])
        have_sm = "sm" in by or ("sales" in by and "mkt" in by)
        dept_have = {"S&M": have_sm, "R&D": "rd" in by, "G&A": "ga" in by}
        n_dept = sum(1 for v in dept_have.values() if v)
        head = next(iter(by.values()))
        sts = {str(fg.stat_of(r) or "").lower() for r in by.values()}
        if n_dept >= 2:
            segs = [{"name": n, "v": _num(r)} for n, r in sm_parts] + ([{"name": "R&D", "v": _num(by["rd"])}] if "rd" in by else []) \
                   + ([{"name": "G&A", "v": _num(by["ga"])}] if "ga" in by else [])
            variant = "dept"
        elif "opex" in by:
            segs, variant = [{"name": "Total opex", "v": _num(by["opex"])}], "total"
        else:
            continue
        if cogs is None and not sub_only:
            continue                                    # no COGS and no gross margin: nothing to put against revenue
        bar_segs = ([{"name": "COGS", "v": cogs, "kind": "cogs"}] if cogs is not None else []) + segs
        if cogs is None and not sub_only:
            continue
        total = round(sum(s["v"] for s in bar_segs), 4)
        missing = [n for n, ok in dept_have.items() if not ok] if variant == "dept" else []
        notes = []
        if cogs_note:
            notes.append(cogs_note)
        if sub_only:
            notes.append("Only a subscription gross margin is printed, so no COGS segment is drawn.")
        if missing:
            notes.append(", ".join(missing) + (" is" if len(missing) == 1 else " are") + " not printed in this report, so " + ("it is" if len(missing) == 1 else "they are") + " left out and nothing is inferred.")
        row = {"label": " · ".join(x for x in (_short(head), tr._cell(head.get("data_period")), tr.band_display(tr._cell(head.get("band"))) if tr._cell(head.get("band")) else "") if x),
               "segs": bar_segs, "notes": notes, "_stats": sts, "_tot": total, "_order": _edition_key(head), "_slug": head.get("report_slug"),
               "_exact": 0 if head.get("match") == "exact" else 1, "_pref": _band_pref(head, band) if band else (0, 0, 0, 0)}
        if variant == "dept" and "opex" in by and abs(_num(by["opex"]) - sum(s["v"] for s in segs)) > 0.5 and cogs is not None:
            row["outline"] = {"from": cogs, "to": cogs + _num(by["opex"])}
            notes.append(f"The report prints total opex of {fmt(_num(by['opex']))}%; its department lines add to {fmt(sum(s['v'] for s in segs))}%.")
        complete = variant == "total" or not missing
        if cogs is not None:
            if total > 100:
                over = round(total - 100, 4)
                row["loss"] = over
                row["loss_label"] = (f"Operating loss {fmt(over)}% (balance)" if complete
                                     else f"Operating loss at least {fmt(over)}% ({', '.join(missing)} not printed)")
            elif complete and total < 100:
                row["balance"] = round(100 - total, 4)
        bars.append(row)
    if not bars:
        return None
    # one bar per report (its best band for the ask), newest first
    best: dict = {}
    for b in bars:
        k = b["_slug"]
        rank = (b["_pref"], b["_order"])
        if k not in best or rank < best[k][0]:
            best[k] = (rank, b)
    chosen = sorted((v for _, v in best.values()), key=lambda b: (b["_pref"][:1], b["_order"]))[:COST_ROWS_MAX]
    chosen.sort(key=lambda b: b["_order"], reverse=True)
    stats = set().union(*(b["_stats"] for b in chosen))
    if stats <= {"mean"}:
        caption = "Each part is that line's mean, so the parts add and the total is real."
    elif stats <= {"median"}:
        caption = "Each part is that line's own median, so the total is indicative, not a typical company's P&L."
    else:
        caption = "A report's statistic is not always labelled, so the totals are indicative, not a typical company's P&L."
    key = caption + " The black line is revenue (100%)."
    if arr_named:
        key += " Stated as a percent of ARR, not drawn: " + ", ".join(arr_named) + "."
    if derived_named:
        key += " Department lines that are derived, not printed, are not drawn as segments: " + ", ".join(derived_named) + "."
    slugs = [b["_slug"] for b in chosen]
    rows_out = []
    for b in chosen:
        rows_out.append({k: v for k, v in b.items() if not k.startswith("_")})
    return layout({"kind": "cost", "title": "Cost structure against revenue",
                   "subtitle": "Cost of revenue plus operating expenses as a percent of revenue, one report per bar",
                   "unit": "%", "dir": "neutral", "key": key, "rows": rows_out, "slugs": slugs,
                   "not_drawn": {"arr": arr_named, "derived": derived_named}})


def printed_change_spec(rows: list[dict], title: str, subtitle: str, max_rows: int = 4) -> dict | None:
    """Before-and-after rows from a report's OWN two figures for one thing (a win rate in the 2025 and the 2026 survey, a
    sales cycle in two half-years). Shown as printed by the report: never a computed shift, so the 9-month floor for computed
    shifts does not apply. One row per (report, segment, statistic); the older period against the newer. None under one row."""
    groups: dict = {}
    for r in rows:
        if r.get("match") == "related_metric" or _num(r) is None or _is_plan(r) or unit_suffix(fg.unit_of(r)) is None:
            continue
        k = (r.get("report_slug"), fg._lc(r.get("segment")), fg._lc(fg.stat_of(r)), unit_suffix(fg.unit_of(r)), fg._band_key(r.get("band")))
        groups.setdefault(k, {}).setdefault(str(r.get("data_period") or ""), r)
    out, slugs = [], []
    for k, byp in sorted(groups.items(), key=lambda kv: str(kv[0])):
        ordered = sorted(byp.values(), key=lambda r: (fg.period_end_month(r.get("data_period")) or 0, str(r.get("data_period"))))
        if len(ordered) < 2 or fg.period_end_month(ordered[0].get("data_period")) is None \
                or fg.period_end_month(ordered[0].get("data_period")) == fg.period_end_month(ordered[-1].get("data_period")):
            continue
        a, b = ordered[-2], ordered[-1]
        u = unit_suffix(fg.unit_of(a))
        direction = fg.metric_direction(a)
        seg = tr._cell(a.get("segment"))
        stat = tr.statistic_display(fg.stat_of(a)) or ""
        label = " · ".join(x for x in (_short(a), seg.lower() if seg and seg.lower() not in ("all", "all respondents") else "", stat) if x)
        out.append({"label": label, "unit": u, "dir": direction,
                    "a": {"v": _num(a), "period": short_period(a.get("data_period"), b.get("data_period"))},
                    "b": {"v": _num(b), "period": short_period(b.get("data_period"), a.get("data_period"))},
                    "change": change_line(_num(b) - _num(a), u, direction, f"as printed by {_short(a)}")})
        slugs.append(a.get("report_slug"))
        if len(out) >= max_rows:
            break
    if not out:
        return None
    return layout({"kind": "shift", "title": title, "unit": "%", "subtitle": subtitle,
                   "key": "Open dot is the report's earlier figure, filled dot its later one. These are the report's own figures, not a change "
                          "worked out here. Each row has its own scale, so arrow lengths do not compare across rows.",
                   "rows": out, "slugs": slugs})


FORMULA_CHART_METRICS = (("Deal Conversion Rate (win rate)", "Win rate by opportunity source"), ("Sales Cycle", "Sales cycle"),
                         ("ACV (annual contract value)", "Average deal size"))


def formula_charts(rows: list[dict]) -> list[dict]:
    """One chart per input of a formula metric, from the sent rows of that input, in input order; callers keep at most two.
    An input with no pair of printed figures draws no chart (its figures stay in "See the numbers")."""
    out = []
    for canonical, title in FORMULA_CHART_METRICS:
        mine = [r for r in rows if canonical.lower() in (str((r.get("std") or {}).get("metric") or r.get("canonical_metric") or "")).lower()]
        spec = printed_change_spec(mine, title, "The report's own two figures for each row, as printed")
        if spec:
            out.append(spec)
    return out


def _bucket_key(label: str) -> tuple:
    """Order of a printed bucket ("<2.5x", "2.5x-3x", "3x-3.5x", ">5x"): by its lower bound, "<" first and ">" last."""
    s = str(label or "").strip()
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", s)]
    if s.startswith(("<", "under", "Under")):
        return (-1.0, 0.0)
    if s.startswith((">", "over", "Over", "above")) or s.endswith("+"):
        return (1e9, 0.0)
    return (nums[0] if nums else 1e8, nums[1] if len(nums) > 1 else 0.0)


def bucket_rows(grp: list[dict]):
    """(rows, label function) for one report's distribution. When three or more rows share one segment label and differ by band
    (Benchmarkit stores "pipeline coverage bucket" on each bucket and the bucket itself in band), those rows are the buckets,
    labelled by band, and a row with another segment is a total the report adds up from them ("pipeline coverage above 4x", 14 +
    11 = 25) and is left out (test run 19: that one row made the last-twelve-months bar disappear). Otherwise every row is a
    bucket, labelled by its printed segment, else its band."""
    by_seg: dict = {}
    for r in grp:
        by_seg.setdefault(tr._cell(r.get("segment")), []).append(r)
    seg, rows = max(by_seg.items(), key=lambda kv: len(kv[1]))
    if len(rows) >= 3 and len({tr._cell(r.get("band")) for r in rows}) == len(rows) and 2 * len(rows) > len(grp):
        return rows, (lambda r: tr._cell(r.get("band")))
    return list(grp), (lambda r: tr._cell(r.get("segment")) or tr._cell(r.get("band")))


def distribution_spec(rows: list[dict]) -> dict | None:
    """A distribution the report prints as shares of companies in buckets (Benchmarkit's pipeline coverage ratio, the share of
    companies in each coverage bucket): one stacked bar per report and period, the buckets in their printed order, adding to
    100% as the report prints it (99 to 101%, noted). Six or more buckets use the six-step navy ramp. None unless a group has
    three or more buckets that add up to about 100."""
    groups: dict = {}
    for r in rows:
        stat = str(fg.stat_of(r) or "").lower()
        den = str(r.get("denominator") or "").lower()
        if r.get("match") == "related_metric" or _is_plan(r) or unit_suffix(fg.unit_of(r)) != "%" or _num(r) is None:
            continue
        if "share" not in stat and "share of" not in den and "% of companies" not in den and "percent of companies" not in den:
            continue
        if tr._cell(r.get("band")).lower() == "all buckets" or tr._cell(r.get("segment")).lower().startswith("sum of"):
            continue            # a derived total row, not a bucket
        groups.setdefault((r.get("report_slug"), tr._metric_id(r), r.get("data_period"), den), []).append(r)
    labelled: dict = {}
    for key, grp in groups.items():
        grp, label_of = bucket_rows(grp)
        for r in grp:
            label = label_of(r)
            if not label or label.lower() in ("all", "all sizes", "all respondents"):
                continue
            labelled.setdefault(key, {}).setdefault(label, r)
    groups = labelled
    out, slugs = [], []
    metric = ""
    for key, byl in sorted(groups.items(), key=lambda kv: str(kv[0])):
        if len(byl) < 3:
            continue
        total = sum(_num(r) for r in byl.values())
        if not 97 <= total <= 103:
            continue
        ordered = sorted(byl.items(), key=lambda kv: _bucket_key(kv[0]))
        head = ordered[0][1]
        metric = metric or canon(list(byl.values()))
        row = {"label": " · ".join(x for x in (_short(head), tr._cell(head.get("data_period"))) if x),
               "segs": [{"name": n, "v": _num(r)} for n, r in ordered]}
        if abs(total - 100) > 0.5:
            row["note"] = f"The report's shares add to {fmt(total)}%, as printed."
        out.append(row)
        slugs.append(head.get("report_slug"))
    if not out:
        return None
    return layout({"kind": "stack", "title": f"{metric}, share of companies", "unit": "%", "dir": "neutral",
                   "subtitle": "Each bar is one report's distribution: the share of its companies in each bucket",
                   "key": "Each bar adds to 100%, as the report prints it.", "rows": out[:STACK_ROWS_MAX], "slugs": slugs[:STACK_ROWS_MAX]})


def printed_groups_spec(rows: list[dict]) -> dict | None:
    """Round 15 (item 6): measured rows that one report prints by group (ICONIQ's pipeline coverage by AI adoption) are the main
    chart when nothing else draws, one dot per printed group, in the report's own labels. A planning heuristic is never among them
    (it is its own, second chart). None under two groups of one report."""
    live = [r for r in _chartable(rows) if not fg.is_rule_of_thumb(r) and not fg.statistic_not_printed(r) and not _is_top_tier_row(r)
            and tr._cell(r.get("segment")) and not fg.segment_is_all(tr._cell(r.get("segment")))
            and fg.stat_of(r) in ("median", "mean", "single_value", "")]
    by_report: dict = {}
    for r in live:
        by_report.setdefault(r.get("report_slug"), {}).setdefault(tr._cell(r.get("segment")), r)
    best = max(by_report.items(), key=lambda kv: (len(kv[1]), str((next(iter(kv[1].values())).get("report_year") or ""))), default=None)
    if not best or len(best[1]) < 2:
        return None
    slug, by = best
    head = next(iter(by.values()))
    ordered = sorted(by.items(), key=lambda kv: _num(kv[1]))
    u = unit_suffix(fg.unit_of(head))
    metric = canon(list(by.values()))
    d = fg.metric_direction(head)
    return layout({"kind": "driver", "title": f"{metric}, by printed group", "unit": u, "dir": d,
                   "subtitle": f"{_short(head)}: {fg.stat_of(head) or 'figure'} by the groups the report prints",
                   "key": "One dot per group, in the report's own labels.",
                   "rows": [{"label": seg, "v": _num(r)} for seg, r in ordered], "slugs": [slug]})


def _is_top_tier_row(r: dict) -> bool:
    return tr._is_top_tier(r)


def rule_of_thumb_spec(rows: list[dict]) -> dict | None:
    """A planning heuristic a report states (2x for SMB, 2.5x mid-market, 3x enterprise) is its own chart, one dot per
    segment, and never part of a chart of actuals. None under two values."""
    live = [r for r in rows if fg.is_rule_of_thumb(r) and r.get("match") != "related_metric" and _num(r) is not None
            and unit_suffix(fg.unit_of(r)) is not None]
    if len({tr._cell(r.get("segment")) for r in live}) < 2:
        return None
    head = live[0]
    by = {}
    for r in live:
        if r.get("report_slug") == head.get("report_slug"):
            by.setdefault(tr._cell(r.get("segment")), r)
    if len(by) < 2:
        return None
    ordered = sorted(by.items(), key=lambda kv: _num(kv[1]))
    u = unit_suffix(fg.unit_of(head))
    metric = canon(live)
    return layout({"kind": "driver", "title": f"{metric}, planning heuristic by segment", "unit": u, "dir": "neutral",
                   "subtitle": f"{_short(head)}: a planning heuristic, not survey data",
                   "key": "A planning heuristic the report states. It is not a measured result and is not shown with the survey figures.",
                   "rows": [{"label": seg, "v": _num(r)} for seg, r in ordered], "slugs": [head.get("report_slug")]})


def build_chart(rows: list[dict], band: str = "", kinds: tuple = (), pops: list | None = None, only_line: str = "") -> dict | None:
    """The one main chart (see _build_chart). Round 12, G6b: a range chart that is one dot (one row, no low or high end) says nothing a
    sentence does not, so it is not drawn; the sentence carries the figure."""
    spec = _build_chart(rows, band, kinds, pops, only_line)
    if spec and spec.get("kind") == "range" and len(spec.get("rows") or []) == 1 \
            and all((spec["rows"][0].get(k) is None) for k in ("lo", "hi")):
        return None
    return spec


def _build_chart(rows: list[dict], band: str = "", kinds: tuple = (), pops: list | None = None, only_line: str = "") -> dict | None:
    """The one main chart for a turn, or None (the answer still gets the shape). The AI spread gets the paired-dot chart; a
    headcount mix gets the stacked bar; several metrics get the metric-rows range chart from the newest report that prints
    two; one metric gets the range chart. Never more than one."""
    # A carried-in older edition never adds a metric: it is drawn only for a metric the newest editions carry (a second
    # metric from an older edition once tipped a cross-report range chart into a one-report metrics chart).
    # Round 3, A9: older-data fallback rows show in "See the numbers" only; never in a chart, a range or a shift.
    rows = [r for r in rows if not r.get("older_fallback")]
    if only_line:
        # Round 12, G6a: a question about one expense line charts that line across reports, never one report's cost structure.
        rows = [r for r in rows if fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or "") == only_line]
    if not rows:
        return None
    base_metrics = {tr._metric_id(r) for r in rows if not r.get("older_edition")}
    if base_metrics:
        rows = [r for r in rows if not r.get("older_edition") or tr._metric_id(r) in base_metrics]
    if "variant_pair" in kinds:
        vp = variant_pair_spec(rows, band)
        if vp:
            return vp
    if "ai_spread" in kinds:
        return ai_spec(rows, band)
    if pops and "mix" not in kinds:
        ps_ = population_pair_spec(rows, pops[0][0], pops, band)
        if ps_:
            return ps_
    if "mix" in kinds:
        spec = stack_spec(rows, band)
        if spec:
            return spec
    # Round 7, B5: a question that names one population charts that population's rows; an all-company row (or another segment)
    # stays in "See the numbers" and never rides in a chart titled for the population.
    pop_only = False
    if not pops and any(r.get("asked_pop") and not r.get("pop_context") for r in _chartable(rows)):
        rows = [r for r in rows if r.get("asked_pop") and not r.get("pop_context")]
        pop_only = True
    dist = distribution_spec(rows)
    if dist:
        return dist
    if len({chart_metric_id(r) for r in tr.drop_split_sm(_chartable(rows))}) > 1:
        spec = cost_spec(rows, band)
        if spec:
            return spec
        return metrics_spec(rows, band)
    spec = range_spec(rows, band)
    if spec is None and band:
        # Round 3, A1: the strict chart wants two reports with a row in the asked band. When that leaves nothing (one report
        # printing several bands, or one report in the band plus another that prints only an all-sizes row) draw the all-sizes
        # rows as grey context; failing that, the one report there is. Any answer with a charted row gets its one main chart.
        spec = range_spec(rows, band, allow_context=True) or range_spec(rows, band, allow_context=True, allow_single=True)
    elif spec is None and pop_only:
        # Round 8, C7: no band asked and only one report prints the rows left after the asked-population filter (turn 222:
        # SaaS Capital's bootstrapped all-size growth, the one report that splits the metric by ownership). The rule is the
        # same as with a band: any answer with a charted row gets its one main chart.
        spec = range_spec(rows, band, allow_single=True)
    if spec is None and not band and not pop_only:
        spec = range_spec(rows, band, allow_single=True)      # no band asked: one report's all-sizes row is still the chart
    if spec is None:
        spec = printed_groups_spec(rows)
    return spec


# --- block --------------------------------------------------------------------------------------------------------

def block(spec: dict) -> str:
    return ":::chart\n" + json.dumps(spec, separators=(",", ":"), ensure_ascii=False) + "\n:::"


_OP_CODES = {"t": 8, "tt": 5, "l": 8, "c": 7, "r": 8, "p": 4}


def parse_block(body: str) -> dict | None:
    try:
        spec = json.loads((body or "").strip())
    except Exception:
        return None
    if not (isinstance(spec, dict) and spec.get("kind") in ("range", "pair", "pop", "stack", "shift", "driver", "cost") and isinstance(spec.get("rows"), list) and spec["rows"]):
        return None
    for r in spec["rows"]:
        if not isinstance(r, dict) or not isinstance(r.get("label"), str):
            return None
        if spec["kind"] == "range":
            if not (isinstance(r.get("mid"), (int, float)) or isinstance(r.get("good_only"), (int, float))):
                return None
        elif spec["kind"] == "driver":
            if not isinstance(r.get("v"), (int, float)):
                return None
        elif spec["kind"] == "pop":
            if not (isinstance(r.get("dots"), list) and r["dots"] and all(isinstance(d, dict) and isinstance(d.get("v"), (int, float))
                                                                           and isinstance(d.get("name"), str) for d in r["dots"])):
                return None
        elif spec["kind"] in ("pair", "shift"):
            if not all(isinstance(r.get(k), dict) and isinstance(r[k].get("v"), (int, float)) for k in ("a", "b")):
                return None
        elif not (isinstance(r.get("segs"), list) and r["segs"] and all(isinstance(g, dict) and isinstance(g.get("v"), (int, float))
                                                                        and isinstance(g.get("name"), str) for g in r["segs"])):
            return None
    ops = spec.get("ops")
    if ops is not None:
        if not isinstance(spec.get("h"), (int, float)) or not isinstance(ops, list):
            return None
        for op in ops:
            if not (isinstance(op, list) and op and op[0] in _OP_CODES and len(op) == _OP_CODES[op[0]]):
                return None
    wd = spec.get("wide")
    if wd is not None:
        if not (isinstance(wd, dict) and isinstance(wd.get("h"), (int, float)) and isinstance(wd.get("w"), (int, float))
                and isinstance(wd.get("ops"), list)):
            return None
        for op in wd["ops"]:
            if not (isinstance(op, list) and op and op[0] in _OP_CODES and len(op) == _OP_CODES[op[0]]):
                return None
    return spec


# --- drawing ------------------------------------------------------------------------------------------------------

def _text(x, y, s, size, weight, fill, anchor="start") -> str:
    w = f' font-weight="{weight}"' if weight else ""
    return (f'<text x="{fmt(x)}" y="{fmt(y)}" text-anchor="{anchor}" font-size="{size}"{w} style="fill:{fill}">{escape(str(s))}</text>')


def _place(cx: float, text: str, size: float) -> tuple[float, str]:
    """(x, anchor) for a label centered on cx that must stay inside 0..W."""
    half = tw(text, size) / 2
    if cx + half > W:
        return float(W), "end"
    if cx - half < 0:
        return 0.0, "start"
    return cx, "middle"


def _desc(spec: dict) -> str:
    _set_x_decimals(spec)
    try:
        return _desc_text(spec)
    finally:
        _reset_x_decimals()


def _desc_text(spec: dict) -> str:
    out = []
    u = spec.get("unit", "%")
    names = ("low", "typical", "high") if spec.get("dir") == "neutral" else ("weak", "typical", "good")
    for r in spec["rows"]:
        k = spec["kind"]
        if k == "range":
            seg = [f"{n} {fmt_u(r[key], u)}{u}" for key, n in (("lo", names[0]), ("mid", names[1]), ("hi", names[2])) if r.get(key) is not None]
            if r.get("good_only") is not None:
                seg.append(f"good end {fmt_u(r['good_only'], u)}{u}")
            out.append(f"{r['label']}: " + ", ".join(seg))
        elif k == "driver":
            out.append(f"{r['label']}: {fmt_u(r['v'], u)}{u}")
        elif k == "pair":
            tail = " (statistic not printed)" if r["a"].get("hollow") or r["b"].get("hollow") else ""
            out.append(f"{r['label']}: {r['a']['name']} {fmt_u(r['a']['v'], u)}{u}, {r['b']['name']} {fmt_u(r['b']['v'], u)}{u}{tail}")
        elif k == "pop":
            out.append(f"{r['label']}: " + ", ".join(f"{d['name']} {fmt_u(d['v'], u)}{u}" for d in r["dots"]))
        elif k in ("stack", "cost"):
            out.append(f"{r['label']}: " + ", ".join(seg_text(g) for g in r["segs"]))
        else:
            ru = r.get("unit") or u
            out.append(f"{r['label']}: {fmt_u(r['a']['v'], ru)}{ru} ({r['a']['period']}) to {fmt_u(r['b']['v'], ru)}{ru} ({r['b']['period']})")
    xb = (spec.get("across") or {}).get("bars") or []
    if xb:
        out.append("Across reports (different surveys): " + ", ".join(f"{b['label']} {fmt_u(b['v'], u)}{u}" for b in xb))
    return ". ".join(out) + "."


def _legacy_svg(spec: dict) -> str:
    rows = spec["rows"]
    pair = spec["kind"] == "pair"
    vals = ([r["a"]["v"] for r in rows] + [r["b"]["v"] for r in rows]) if pair else \
        [v for r in rows for v in (r.get("lo"), r["mid"], r.get("hi")) if v is not None]
    vmax = max(vals) if vals and max(vals) > 0 else 1.0
    X = lambda v: X0 + v / vmax * X_SPAN
    rh = 52 if pair else 60
    parts: list[str] = []
    last_h = rh
    y = 0
    row_h = rh
    for i, r in enumerate(rows):
        if i:
            y += row_h                                 # the previous row's height: a pair row grows when a label sits under its dot
        row_h = rh
        parts.append(_text(0, y + 14, r["label"], 12, 0, INK))
        if not pair:
            lo, mid, hi = r.get("lo"), r["mid"], r.get("hi")
            cy = y + 30
            xm = X(mid)
            if lo is not None and hi is not None:
                col_bar, col_dot = (NAVY, NAVY) if r.get("hl") else (GRAY_BAR, GRAY_DOT)
                xl, xh = X(lo), X(hi)
                parts.append(f'<line x1="{fmt(xl)}" y1="{cy}" x2="{fmt(xh)}" y2="{cy}" stroke="{col_bar}" stroke-width="6" stroke-linecap="round"/>')
                parts.append(f'<circle cx="{fmt(xm)}" cy="{cy}" r="7" fill="{col_dot}" stroke="#ffffff" stroke-width="2"/>')
                tl, tm, th = f"{fmt(lo)}%", f"{fmt(mid)}%", f"{fmt(hi)}%"
                if abs(xl - xm) >= COLLIDE_PX:
                    px, an = _place(xl, tl, 11)
                    parts.append(_text(px, y + 50, tl, 11, 0, SOFT, an))
                px, an = _place(xm, tm, 12)
                parts.append(_text(px, y + 50, tm, 12, 500, INK, an))
                if abs(xh - xm) >= COLLIDE_PX:
                    px, an = _place(xh, th, 11)
                    parts.append(_text(px, y + 50, th, 11, 0, SOFT, an))
                last_h = 58
            else:
                parts.append(f'<circle cx="{fmt(xm)}" cy="{cy}" r="7" fill="{GRAY_SOLO}" stroke="#ffffff" stroke-width="2"/>')
                tm = f"{fmt(mid)}%"
                px, an = (xm + 17, "start")
                if px + tw(tm, 12) > W:
                    px, an = (xm - 17, "end")
                parts.append(_text(px, y + 34, tm, 12, 500, INK, an))
                last_h = 48
        else:
            cy = y + 34
            a, b = r["a"], r["b"]
            xa, xb = X(a["v"]), X(b["v"])
            parts.append(f'<line x1="{fmt(min(xa, xb))}" y1="{cy}" x2="{fmt(max(xa, xb))}" y2="{cy}" stroke="{GRAY_LINE}" stroke-width="2"/>')
            lower, higher = (a, b) if a["v"] <= b["v"] else (b, a)
            for d, col in ((b, GRAY_DOT), (a, NAVY)):
                x = X(d["v"])
                if d.get("hollow"):
                    parts.append(f'<circle cx="{fmt(x)}" cy="{cy}" r="7" fill="#ffffff" stroke="{col}" stroke-width="2"/>')
                else:
                    parts.append(f'<circle cx="{fmt(x)}" cy="{cy}" r="7" fill="{col}" stroke="#ffffff" stroke-width="2"/>')
            for d, side in ((lower, "left"), (higher, "right")):
                x = X(d["v"])
                val, grp = f"{fmt(d['v'])}%", " " + d["name"]
                wid = tw(val, 12) + tw(grp, 11)
                if side == "left":
                    lx, an = x - 12, "end"
                    fits = lx - wid >= 0
                else:
                    lx, an = x + 12, "start"
                    fits = lx + wid <= W
                if fits:
                    parts.append(f'<text x="{fmt(lx)}" y="{cy + 4}" text-anchor="{an}" style="fill:{INK}">'
                                 f'<tspan font-size="12" font-weight="500">{escape(val)}</tspan>'
                                 f'<tspan font-size="11" style="fill:{SOFT}">{escape(grp)}</tspan></text>')
                else:
                    row_h = rh + UNDER_H
                    px, an2 = _place(x, val + grp, 12)
                    parts.append(f'<text x="{fmt(px)}" y="{cy + 16}" text-anchor="{an2}" style="fill:{INK}">'
                                 f'<tspan font-size="12" font-weight="500">{escape(val)}</tspan>'
                                 f'<tspan font-size="11" style="fill:{SOFT}">{escape(grp)}</tspan></text>')
            last_h = 56 + (row_h - rh)
    h = y + last_h
    return (f'<svg viewBox="0 0 {W} {h}" width="100%" role="img" aria-label="{escape(spec["title"], quote=True)}" '
            f'style="display:block;font-family:{FONT}"><title>{escape(spec["title"])}</title><desc>{escape(_desc(spec))}</desc>'
            + "".join(parts) + "</svg>")


def _col(tok: str) -> str:
    return INK if tok == "ink" else (SOFT if tok == "soft" else tok)


def _op_svg(op: list) -> str:
    c = op[0]
    if c == "t":
        _, x, y, text, size, weight, fill, anchor = op
        w = f' font-weight="{weight}"' if weight else ""
        return f'<text x="{fmt(x)}" y="{fmt(y)}" text-anchor="{anchor}" font-size="{size}"{w} style="fill:{_col(fill)}">{escape(str(text))}</text>'
    if c == "tt":
        _, x, y, anchor, spans = op
        inner = "".join(
            f'<tspan font-size="{sz}"' + (f' font-weight="{wt}"' if wt else "") + (f' style="fill:{_col(fl)}"' if fl != "ink" else "") + f'>{escape(str(tx))}</tspan>'
            for tx, sz, wt, fl in spans)
        return f'<text x="{fmt(x)}" y="{fmt(y)}" text-anchor="{anchor}" style="fill:{INK}">{inner}</text>'
    if c == "l":
        _, x1, y1, x2, y2, stroke, width, cap = op
        return (f'<line x1="{fmt(x1)}" y1="{fmt(y1)}" x2="{fmt(x2)}" y2="{fmt(y2)}" stroke="{_col(stroke)}" stroke-width="{width}"'
                + (' stroke-linecap="round"' if cap else "") + "/>")
    if c == "c":
        _, cx, cy, r, fill, stroke, sw = op
        return f'<circle cx="{fmt(cx)}" cy="{fmt(cy)}" r="{r}" fill="{_col(fill)}" stroke="{_col(stroke)}" stroke-width="{sw}"/>'
    if c == "r":
        _, x, y, w, h, fill, stroke, sw = op
        return f'<rect x="{fmt(x)}" y="{fmt(y)}" width="{fmt(w)}" height="{h}" fill="{_col(fill)}" stroke="{_col(stroke)}" stroke-width="{sw}"/>'
    _, d, stroke, sw = op
    return f'<path d="{escape(str(d), quote=True)}" fill="none" stroke="{_col(stroke)}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round"/>'


NARROW_W = 330


def _svg_one(spec: dict, ops: list, w: float, h: float) -> str:
    return (f'<svg viewBox="0 0 {fmt(w)} {fmt(h)}" width="100%" role="img" aria-label="{escape(spec["title"], quote=True)}" '
            f'style="display:block;font-family:{FONT}"><title>{escape(spec["title"])}</title><desc>{escape(_desc(spec))}</desc>'
            + "".join(_op_svg(o) for o in ops) + "</svg>")


def svg(spec: dict) -> str:
    """The chart's SVG. A spec with a layout (`ops`) is serialised as laid out: the narrow drawing, and when the spec carries a
    wide one (`wide`, 660px) both, in two wrappers the CSS switches at 480px. An older stored spec is drawn the old way."""
    if not spec.get("ops"):
        return _legacy_svg(spec)
    n = _svg_one(spec, spec["ops"], NARROW_W, spec["h"])
    wd = spec.get("wide")
    if not wd:
        return n
    return '<div class="ask-chart-n">' + n + '</div><div class="ask-chart-w">' + _svg_one(spec, wd["ops"], wd["w"], wd["h"]) + "</div>"


def chart_html(spec: dict) -> str:
    return ('<div class="ask-chart"><div class="ask-chart-title">' + escape(spec.get("title", "")) + '</div>'
            + ('<div class="ask-chart-sub">' + escape(spec["subtitle"]) + "</div>" if spec.get("subtitle") else "")
            + '<div class="ask-chart-key">' + escape(spec.get("key", "")) + "</div>" + svg(spec) + "</div>")


CSS = """.ask-chart{margin:14px 0 0;text-align:left;}
.ask-chart-title{font-size:13px;font-weight:500;color:var(--ink);line-height:1.4;overflow-wrap:anywhere;}
.ask-chart-sub{font-size:12px;color:var(--ink-soft);line-height:1.4;margin-top:2px;overflow-wrap:anywhere;}
.ask-chart-key{font-size:12px;color:var(--ink-soft);line-height:1.4;margin:8px 0 10px;overflow-wrap:anywhere;}
.ask-chart svg{overflow:visible;max-width:330px;}   /* 1:1, so text never scales up */
.ask-chart-w{display:none;}
.ask-chart-w svg{max-width:660px;}
@media(min-width:481px){.ask-chart-n{display:none;}.ask-chart-w{display:block;}}"""


# The live page's twin of chart_html(): the same arithmetic and the same markup, string for string.
CHART_JS = r"""
var CH_W = 330, CH_X0 = 8, CH_SPAN = 284, CH_COLLIDE = 28, CH_UNDER = 16;
var CH_NAVY = '#002975', CH_GBAR = '#888780', CH_GDOT = '#5F5E5A', CH_GSOLO = '#B4B2A9', CH_GLINE = '#B4B2A9';
var CH_INK = "var(--ink,#1a1a1a)", CH_SOFT = "var(--ink-soft,#666)", CH_FONT = "var(--font-body,'DM Sans',sans-serif)";
function chEsc(s) {
  return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#x27;');
}
function chFmt(x) {
  var n = Math.floor(x * 10 + 0.5), whole = Math.floor(n / 10), tenth = n - whole * 10;
  return tenth === 0 ? String(whole) : whole + '.' + tenth;
}
function chTw(s, size) { return s.length * size * 0.56; }
function chText(x, y, s, size, weight, fill, anchor) {
  var w = weight ? ' font-weight="' + weight + '"' : '';
  return '<text x="' + chFmt(x) + '" y="' + chFmt(y) + '" text-anchor="' + (anchor || 'start') + '" font-size="' + size + '"' + w +
         ' style="fill:' + fill + '">' + chEsc(s) + '</text>';
}
function chPlace(cx, text, size) {
  var half = chTw(text, size) / 2;
  if (cx + half > CH_W) return [CH_W, 'end'];
  if (cx - half < 0) return [0, 'start'];
  return [cx, 'middle'];
}
function chDesc(spec) {
  var out = [], u = spec.unit == null ? '%' : spec.unit;
  var names = spec.dir === 'neutral' ? ['low', 'typical', 'high'] : ['weak', 'typical', 'good'];
  spec.rows.forEach(function(r) {
    if (spec.kind === 'range') {
      var seg = [];
      [['lo', names[0]], ['mid', names[1]], ['hi', names[2]]].forEach(function(p) { if (r[p[0]] != null) seg.push(p[1] + ' ' + chFmt(r[p[0]]) + u); });
      if (r.good_only != null) seg.push('good end ' + chFmt(r.good_only) + u);
      out.push(r.label + ': ' + seg.join(', '));
    } else if (spec.kind === 'driver') {
      out.push(r.label + ': ' + chFmt(r.v) + u);
    } else if (spec.kind === 'pair') {
      var tail = (r.a.hollow || r.b.hollow) ? ' (statistic not printed)' : '';
      out.push(r.label + ': ' + r.a.name + ' ' + chFmt(r.a.v) + u + ', ' + r.b.name + ' ' + chFmt(r.b.v) + u + tail);
    } else if (spec.kind === 'pop') {
      out.push(r.label + ': ' + r.dots.map(function(d) { return d.name + ' ' + chFmt(d.v) + u; }).join(', '));
    } else if (spec.kind === 'stack' || spec.kind === 'cost') {
      out.push(r.label + ': ' + r.segs.map(function(g) { return g.name + ' ' + chFmt(g.v) + '%' + (g.balance && g.name !== 'Not labelled' ? ' (balance)' : ''); }).join(', '));
    } else {
      var ru = r.unit || u;
      out.push(r.label + ': ' + chFmt(r.a.v) + ru + ' (' + r.a.period + ') to ' + chFmt(r.b.v) + ru + ' (' + r.b.period + ')');
    }
  });
  return out.join('. ') + '.';
}
function chLegacySvg(spec) {
  var rows = spec.rows, pair = spec.kind === 'pair', vals = [];
  rows.forEach(function(r) {
    if (pair) { vals.push(r.a.v); vals.push(r.b.v); }
    else { [r.lo, r.mid, r.hi].forEach(function(v) { if (v != null) vals.push(v); }); }
  });
  var vmax = vals.length && Math.max.apply(null, vals) > 0 ? Math.max.apply(null, vals) : 1;
  var X = function(v) { return CH_X0 + v / vmax * CH_SPAN; };
  var rh = pair ? 52 : 60, parts = [], lastH = rh, y = 0, rowH = rh;
  rows.forEach(function(r, i) {
    if (i) y += rowH;
    rowH = rh;
    parts.push(chText(0, y + 14, r.label, 12, 0, CH_INK, 'start'));
    if (!pair) {
      var lo = r.lo == null ? null : r.lo, mid = r.mid, hi = r.hi == null ? null : r.hi, cy = y + 30, xm = X(mid);
      if (lo !== null && hi !== null) {
        var cb = r.hl ? CH_NAVY : CH_GBAR, cd = r.hl ? CH_NAVY : CH_GDOT, xl = X(lo), xh = X(hi);
        parts.push('<line x1="' + chFmt(xl) + '" y1="' + cy + '" x2="' + chFmt(xh) + '" y2="' + cy + '" stroke="' + cb + '" stroke-width="6" stroke-linecap="round"/>');
        parts.push('<circle cx="' + chFmt(xm) + '" cy="' + cy + '" r="7" fill="' + cd + '" stroke="#ffffff" stroke-width="2"/>');
        var tl = chFmt(lo) + '%', tm = chFmt(mid) + '%', th = chFmt(hi) + '%', p;
        if (Math.abs(xl - xm) >= CH_COLLIDE) { p = chPlace(xl, tl, 11); parts.push(chText(p[0], y + 50, tl, 11, 0, CH_SOFT, p[1])); }
        p = chPlace(xm, tm, 12); parts.push(chText(p[0], y + 50, tm, 12, 500, CH_INK, p[1]));
        if (Math.abs(xh - xm) >= CH_COLLIDE) { p = chPlace(xh, th, 11); parts.push(chText(p[0], y + 50, th, 11, 0, CH_SOFT, p[1])); }
        lastH = 58;
      } else {
        parts.push('<circle cx="' + chFmt(xm) + '" cy="' + cy + '" r="7" fill="' + CH_GSOLO + '" stroke="#ffffff" stroke-width="2"/>');
        var tm2 = chFmt(mid) + '%', px = xm + 17, an = 'start';
        if (px + chTw(tm2, 12) > CH_W) { px = xm - 17; an = 'end'; }
        parts.push(chText(px, y + 34, tm2, 12, 500, CH_INK, an));
        lastH = 48;
      }
    } else {
      var cy2 = y + 34, a = r.a, b = r.b, xa = X(a.v), xb = X(b.v);
      parts.push('<line x1="' + chFmt(Math.min(xa, xb)) + '" y1="' + cy2 + '" x2="' + chFmt(Math.max(xa, xb)) + '" y2="' + cy2 + '" stroke="' + CH_GLINE + '" stroke-width="2"/>');
      var lower = a.v <= b.v ? a : b, higher = a.v <= b.v ? b : a;
      [[b, CH_GDOT], [a, CH_NAVY]].forEach(function(q) {
        var x = X(q[0].v);
        if (q[0].hollow) parts.push('<circle cx="' + chFmt(x) + '" cy="' + cy2 + '" r="7" fill="#ffffff" stroke="' + q[1] + '" stroke-width="2"/>');
        else parts.push('<circle cx="' + chFmt(x) + '" cy="' + cy2 + '" r="7" fill="' + q[1] + '" stroke="#ffffff" stroke-width="2"/>');
      });
      [[lower, 'left'], [higher, 'right']].forEach(function(q) {
        var d = q[0], x = X(d.v), val = chFmt(d.v) + '%', grp = ' ' + d.name, wid = chTw(val, 12) + chTw(grp, 11), lx, an, fits;
        if (q[1] === 'left') { lx = x - 12; an = 'end'; fits = lx - wid >= 0; }
        else { lx = x + 12; an = 'start'; fits = lx + wid <= CH_W; }
        var inner = '<tspan font-size="12" font-weight="500">' + chEsc(val) + '</tspan><tspan font-size="11" style="fill:' + CH_SOFT + '">' + chEsc(grp) + '</tspan></text>';
        if (fits) parts.push('<text x="' + chFmt(lx) + '" y="' + (cy2 + 4) + '" text-anchor="' + an + '" style="fill:' + CH_INK + '">' + inner);
        else { rowH = rh + CH_UNDER; var pp = chPlace(x, val + grp, 12); parts.push('<text x="' + chFmt(pp[0]) + '" y="' + (cy2 + 16) + '" text-anchor="' + pp[1] + '" style="fill:' + CH_INK + '">' + inner); }
      });
      lastH = 56 + (rowH - rh);
    }
  });
  var h = y + lastH;
  return '<svg viewBox="0 0 ' + CH_W + ' ' + h + '" width="100%" role="img" aria-label="' + chEsc(spec.title) + '" style="display:block;font-family:' + CH_FONT +
         '"><title>' + chEsc(spec.title) + '</title><desc>' + chEsc(chDesc(spec)) + '</desc>' + parts.join('') + '</svg>';
}
function chCol(t) { return t === 'ink' ? CH_INK : (t === 'soft' ? CH_SOFT : t); }
function chOp(op) {
  var c = op[0];
  if (c === 't') {
    return '<text x="' + chFmt(op[1]) + '" y="' + chFmt(op[2]) + '" text-anchor="' + op[7] + '" font-size="' + op[4] + '"' + (op[5] ? ' font-weight="' + op[5] + '"' : '') +
           ' style="fill:' + chCol(op[6]) + '">' + chEsc(op[3]) + '</text>';
  }
  if (c === 'tt') {
    var inner = op[4].map(function(q) {
      return '<tspan font-size="' + q[1] + '"' + (q[2] ? ' font-weight="' + q[2] + '"' : '') + (q[3] !== 'ink' ? ' style="fill:' + chCol(q[3]) + '"' : '') + '>' + chEsc(q[0]) + '</tspan>';
    }).join('');
    return '<text x="' + chFmt(op[1]) + '" y="' + chFmt(op[2]) + '" text-anchor="' + op[3] + '" style="fill:' + CH_INK + '">' + inner + '</text>';
  }
  if (c === 'l') {
    return '<line x1="' + chFmt(op[1]) + '" y1="' + chFmt(op[2]) + '" x2="' + chFmt(op[3]) + '" y2="' + chFmt(op[4]) + '" stroke="' + chCol(op[5]) + '" stroke-width="' + op[6] + '"' + (op[7] ? ' stroke-linecap="round"' : '') + '/>';
  }
  if (c === 'c') {
    return '<circle cx="' + chFmt(op[1]) + '" cy="' + chFmt(op[2]) + '" r="' + op[3] + '" fill="' + chCol(op[4]) + '" stroke="' + chCol(op[5]) + '" stroke-width="' + op[6] + '"/>';
  }
  if (c === 'r') {
    return '<rect x="' + chFmt(op[1]) + '" y="' + chFmt(op[2]) + '" width="' + chFmt(op[3]) + '" height="' + op[4] + '" fill="' + chCol(op[5]) + '" stroke="' + chCol(op[6]) + '" stroke-width="' + op[7] + '"/>';
  }
  return '<path d="' + chEsc(op[1]) + '" fill="none" stroke="' + chCol(op[2]) + '" stroke-width="' + op[3] + '" stroke-linecap="round" stroke-linejoin="round"/>';
}
function chSvgOne(spec, ops, w, h) {
  return '<svg viewBox="0 0 ' + chFmt(w) + ' ' + chFmt(h) + '" width="100%" role="img" aria-label="' + chEsc(spec.title) + '" style="display:block;font-family:' + CH_FONT +
         '"><title>' + chEsc(spec.title) + '</title><desc>' + chEsc(chDesc(spec)) + '</desc>' + ops.map(chOp).join('') + '</svg>';
}
function chSvg(spec) {
  if (!spec.ops || !spec.ops.length) return chLegacySvg(spec);
  var n = chSvgOne(spec, spec.ops, CH_W, spec.h);
  if (!spec.wide) return n;
  return '<div class="ask-chart-n">' + n + '</div><div class="ask-chart-w">' + chSvgOne(spec, spec.wide.ops, spec.wide.w, spec.wide.h) + '</div>';
}
function askChartHtml(spec) {
  return '<div class="ask-chart"><div class="ask-chart-title">' + chEsc(spec.title || '') + '</div>' +
         (spec.subtitle ? '<div class="ask-chart-sub">' + chEsc(spec.subtitle) + '</div>' : '') +
         '<div class="ask-chart-key">' + chEsc(spec.key || '') + '</div>' + chSvg(spec) + '</div>';
}
var ASK_BLOCK_VERSION = __BLOCK_VERSION__;
function askReloadNote(top) {
  return '<p class="ask-reload-note" style="margin:6px 0;font-size:13px;color:var(--muted);">' +
         (top ? '__NOTE_TOP__' : '__NOTE__') + ' <a href="#" onclick="location.reload();return false;">Reload the page</a></p>';
}
function askChartParse(body) {
  var spec;
  try { spec = JSON.parse(String(body || '').trim()); } catch (e) { return null; }
  if (!spec || typeof spec !== 'object' || ['range', 'pair', 'pop', 'stack', 'shift', 'driver', 'cost'].indexOf(spec.kind) < 0 || !Array.isArray(spec.rows) || !spec.rows.length) return null;
  for (var i = 0; i < spec.rows.length; i++) {
    var r = spec.rows[i];
    if (!r || typeof r.label !== 'string') return null;
    if (spec.kind === 'range') { if (typeof r.mid !== 'number' && typeof r.good_only !== 'number') return null; }
    else if (spec.kind === 'driver') { if (typeof r.v !== 'number') return null; }
    else if (spec.kind === 'pop') { if (!Array.isArray(r.dots) || !r.dots.length) return null; for (var q = 0; q < r.dots.length; q++) { if (!r.dots[q] || typeof r.dots[q].v !== 'number' || typeof r.dots[q].name !== 'string') return null; } }
    else if (spec.kind === 'pair' || spec.kind === 'shift') { if (!(r.a && r.b && typeof r.a.v === 'number' && typeof r.b.v === 'number')) return null; }
    else {
      if (!Array.isArray(r.segs) || !r.segs.length) return null;
      for (var j = 0; j < r.segs.length; j++) { if (!r.segs[j] || typeof r.segs[j].v !== 'number' || typeof r.segs[j].name !== 'string') return null; }
    }
  }
  if (spec.ops != null) {
    var codes = {t: 8, tt: 5, l: 8, c: 7, r: 8, p: 4};
    if (typeof spec.h !== 'number' || !Array.isArray(spec.ops)) return null;
    for (var k = 0; k < spec.ops.length; k++) {
      var op = spec.ops[k];
      if (!Array.isArray(op) || !op.length || !(op[0] in codes) || op.length !== codes[op[0]]) return null;
    }
  }
  if (spec.wide != null) {
    var wd = spec.wide;
    if (!wd || typeof wd.h !== 'number' || typeof wd.w !== 'number' || !Array.isArray(wd.ops)) return null;
    for (var m = 0; m < wd.ops.length; m++) {
      var wop = wd.ops[m];
      if (!Array.isArray(wop) || !wop.length || !(wop[0] in {t: 8, tt: 5, l: 8, c: 7, r: 8, p: 4}) || wop.length !== {t: 8, tt: 5, l: 8, c: 7, r: 8, p: 4}[wop[0]]) return null;
    }
  }
  return spec;
}
"""

CHART_JS = (CHART_JS.replace("__BLOCK_VERSION__", str(BLOCK_VERSION))
            .replace("__NOTE_TOP__", RELOAD_NOTE_TOP).replace("__NOTE__", RELOAD_NOTE))
