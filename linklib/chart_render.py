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
from . import table_render as tr

W = 330                      # viewBox width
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
    return (fg.is_estimate(r) or bool(_PLAN_WORDS.search(str(r.get("data_period") or "")))
            or bool(re.search(r"plan|expect|forecast", str(r.get("note") or ""), re.I)))


def _short(r: dict) -> str:
    return tr._cell(r.get("source")) or fg.report_cite_name(r)


def _edition_key(r: dict) -> tuple:
    return (-fg.period_year(r.get("data_period")), -(fg.period_end_month(r.get("data_period")) or 0), -fg._year_num(r.get("report_year")))


def canon(rows: list[dict]) -> str:
    r = rows[0]
    return tr.canonical_display((r.get("std") or {}).get("metric") or r.get("metric"))


def _chartable(rows: list[dict]) -> list[dict]:
    """Actual, printed, percent rows that are one report's own all-company figures: never a plan, a "statistic not printed"
    row, a company, a top tier or a multi-year scorecard."""
    return [r for r in rows if not _is_plan(r) and not fg.is_long_run(r) and not fg.is_company_row(r)
            and r.get("unit") in ("percent", "%") and _num(r) is not None]


# --- specs --------------------------------------------------------------------------------------------------------

def range_spec(rows: list[dict], band: str = "") -> dict | None:
    """A level question (one metric, percent): one row per report, newest first, at most RANGE_ROWS_MAX. The bar runs from
    the report's weak figure to its good figure where both are printed; the dot is typical. None when fewer than two
    reports would plot or the rows are more than one metric."""
    live = [r for r in _chartable(rows) if not fg.statistic_not_printed(r) and not tr._is_top_tier(r)
            and fg.segment_is_all(r.get("segment"))]
    if band:
        live = [r for r in live if r.get("match") in ("exact", "adjacent_band") and not r.get("band_context")]
    if not live or len({tr._metric_id(r) for r in live}) > 1:
        return None
    # One band: the asked one when it has rows, else the band most reports print.
    keys: dict = {}
    for r in live:
        keys.setdefault(fg._band_key(r.get("band")), set()).add(r.get("report_slug"))
    if not band:
        main = max(keys, key=lambda k: (len(keys[k]), str(k)))
        live = [r for r in live if fg._band_key(r.get("band")) == main]
    by: dict = {}
    for r in live:
        by.setdefault(r.get("report_slug"), []).append(r)
    asked = fg._band_key(band) if band else None
    items = []
    for slug, rr in by.items():
        # The report's best band for the ask: the exact band before an adjacent one.
        rr.sort(key=lambda r: (0 if r.get("match") == "exact" else 1,) + _edition_key(r))
        top = rr[0]
        same = [r for r in rr if r.get("data_period") == top.get("data_period") and fg._band_key(r.get("band")) == fg._band_key(top.get("band"))]
        lv: dict[int, float] = {}
        for r in same:
            i, _ = tr.level_of(r)
            if i in (0, 1, 2) and i not in lv:
                lv[i] = _num(r)
        if 1 not in lv:
            continue
        b = tr._cell(top.get("band"))
        label = _short(top) + (", " + tr._cell(top.get("data_period")) if tr._cell(top.get("data_period")) else "")
        if asked is not None and fg._band_key(top.get("band")) != asked and b:
            label += f" ({tr.band_display(b)})"
        items.append({"label": label, "lo": lv.get(0), "mid": lv[1], "hi": lv.get(2), "_k": _edition_key(top)})
    items.sort(key=lambda x: x["_k"])
    items = items[:RANGE_ROWS_MAX]
    if len(items) < 2:
        return None
    for x in items:
        x.pop("_k")
    items[0]["hl"] = True
    bt = tr.band_display(tr._cell(band)) if band else ""
    return {"kind": "range", "title": f"{canon(live)}{' at ' + bt if bt else ''}",
            "key": "Bar runs from the weak to the good figure; dot is the median.", "rows": items}


def ai_spec(rows: list[dict]) -> dict | None:
    """The AI spread: per report and band, the AI-native figure against the other group's, same-report pairs only (the
    cells ai_spread builds). Hollow dots when the report does not print the statistic. At most PAIR_ROWS_MAX rows, newest
    edition first, then band ascending. None under two rows."""
    from . import ai_spread as sp
    out = []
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
        b = tr._cell(a.get("band"))
        band_txt = tr.band_display(b) if b and b.lower() not in ("all", "all sizes") else ""
        per = tr._cell(a.get("data_period"))
        label = _short(a) + (f", {per}" if per else "") + (f" ({band_txt})" if band_txt else "")
        out.append({"label": label,
                    "a": {"name": sp.LABELS["core"], "v": _num(a), "hollow": fg.statistic_not_printed(a)},
                    "b": {"name": sp.LABELS[orole], "v": _num(o), "hollow": fg.statistic_not_printed(o)},
                    "_k": (-fg._year_num(a.get("report_year")),) + _edition_key(a)[:2] + (str(a.get("report_slug")), tr._size_rank(a))})
    out.sort(key=lambda x: x["_k"])
    out = out[:PAIR_ROWS_MAX]
    if len(out) < 2:
        return None
    for x in out:
        x.pop("_k")
    metric = canon([r for r in rows if (r.get("std") or {}).get("ai_role")] or rows)
    return {"kind": "pair", "title": f"{metric}, AI-native against other SaaS",
            "key": "Same report only. A hollow dot means the report does not print the statistic.", "rows": out}


def build_chart(rows: list[dict], band: str = "", kinds: tuple = ()) -> dict | None:
    """The one chart for a turn, or None. An answer that built the AI spread table gets the paired-dot chart; a one-metric
    level answer gets the range chart; everything else (spend by function, margins by line, several metrics) none."""
    if "ai_spread" in kinds:
        return ai_spec(rows)
    if len({tr._metric_id(r) for r in _chartable(rows)}) != 1:
        return None
    return range_spec(rows, band)


# --- block --------------------------------------------------------------------------------------------------------

def block(spec: dict) -> str:
    return ":::chart\n" + json.dumps(spec, separators=(",", ":"), ensure_ascii=False) + "\n:::"


def parse_block(body: str) -> dict | None:
    try:
        spec = json.loads((body or "").strip())
    except Exception:
        return None
    if not (isinstance(spec, dict) and spec.get("kind") in ("range", "pair") and isinstance(spec.get("rows"), list) and spec["rows"]):
        return None
    for r in spec["rows"]:
        if not isinstance(r, dict) or not isinstance(r.get("label"), str):
            return None
        if spec["kind"] == "range":
            if not isinstance(r.get("mid"), (int, float)):
                return None
        elif not all(isinstance(r.get(k), dict) and isinstance(r[k].get("v"), (int, float)) for k in ("a", "b")):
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
    out = []
    for r in spec["rows"]:
        if spec["kind"] == "range":
            seg = [f"{n} {fmt(r[k])}%" for k, n in (("lo", "weak"), ("mid", "typical"), ("hi", "good")) if r.get(k) is not None]
            out.append(f"{r['label']}: " + ", ".join(seg))
        else:
            tail = " (statistic not printed)" if r["a"].get("hollow") or r["b"].get("hollow") else ""
            out.append(f"{r['label']}: {r['a']['name']} {fmt(r['a']['v'])}%, {r['b']['name']} {fmt(r['b']['v'])}%{tail}")
    return ". ".join(out) + "."


def svg(spec: dict) -> str:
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


def chart_html(spec: dict) -> str:
    return ('<div class="ask-chart"><div class="ask-chart-title">' + escape(spec.get("title", "")) + '</div>'
            '<div class="ask-chart-key">' + escape(spec.get("key", "")) + "</div>" + svg(spec) + "</div>")


CSS = """.ask-chart{max-width:420px;margin:14px 0 0;text-align:left;}
.ask-chart-title{font-size:13px;font-weight:500;color:var(--ink);line-height:1.4;}
.ask-chart-key{font-size:12px;color:var(--ink-soft);line-height:1.4;margin:8px 0 10px;}
.ask-chart svg{overflow:visible;max-width:330px;}   /* 1:1, so text never scales up */"""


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
  var out = [];
  spec.rows.forEach(function(r) {
    if (spec.kind === 'range') {
      var seg = [];
      [['lo', 'weak'], ['mid', 'typical'], ['hi', 'good']].forEach(function(p) { if (r[p[0]] != null) seg.push(p[1] + ' ' + chFmt(r[p[0]]) + '%'); });
      out.push(r.label + ': ' + seg.join(', '));
    } else {
      var tail = (r.a.hollow || r.b.hollow) ? ' (statistic not printed)' : '';
      out.push(r.label + ': ' + r.a.name + ' ' + chFmt(r.a.v) + '%, ' + r.b.name + ' ' + chFmt(r.b.v) + '%' + tail);
    }
  });
  return out.join('. ') + '.';
}
function chSvg(spec) {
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
function askChartHtml(spec) {
  return '<div class="ask-chart"><div class="ask-chart-title">' + chEsc(spec.title || '') + '</div><div class="ask-chart-key">' + chEsc(spec.key || '') + '</div>' + chSvg(spec) + '</div>';
}
function askChartParse(body) {
  var spec;
  try { spec = JSON.parse(String(body || '').trim()); } catch (e) { return null; }
  if (!spec || typeof spec !== 'object' || (spec.kind !== 'range' && spec.kind !== 'pair') || !Array.isArray(spec.rows) || !spec.rows.length) return null;
  for (var i = 0; i < spec.rows.length; i++) {
    var r = spec.rows[i];
    if (!r || typeof r.label !== 'string') return null;
    if (spec.kind === 'range') { if (typeof r.mid !== 'number') return null; }
    else if (!(r.a && r.b && typeof r.a.v === 'number' && typeof r.b.v === 'number')) return null;
  }
  return spec;
}
"""
