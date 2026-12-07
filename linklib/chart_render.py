"""One chart per answer, built by code from the same rows the tables use (2026-12, Phase 1 prototype).

The model never writes chart data. `range_spec`/`ai_spec` read the sent rows; `block()` puts the spec in the answer text as
a ":::chart" block with one JSON line; `svg()` draws it. The answer renderer (Python, and its JS twin in Phase 2) calls
`svg()` on the block. Rules, from Dark Horse Analytics' "Data Looks Better Naked": no background, border, gridline,
legend, shadow or 3D; labels sit on the data; secondary labels lighter; one highlight color (navy) for the newest
report, gray for the others; newest first.
"""
from __future__ import annotations

import json
import re
from html import escape

from . import figures as fg
from . import table_render as tr

W = 320                      # viewBox width: about 1:1 on a phone answer column (~330px), so 12.5px text reads as 12px or more
PAD_L, PAD_R = 28, 30
RANGE_ROWS_MAX = 4
PAIR_ROWS_MAX = 6
NAVY = "var(--navy)"
GRAY = "var(--muted)"
LIGHT = "var(--ink-soft)"
FONT = "font-family:var(--font-body,'DM Sans',sans-serif);"


def _num(r: dict):
    v = r.get("value_num")
    if v is None:
        m = re.search(r"-?\d+(?:\.\d+)?", str(r.get("value") or "").replace(",", ""))
        v = float(m.group(0)) if m else None
    return v


def _fmt(v: float) -> str:
    s = f"{v:.1f}".rstrip("0").rstrip(".")
    return s


def _label(r: dict) -> str:
    """A short row label: provider and edition year ("Benchmarkit 2026"). The full report names sit in "About these reports"."""
    return " ".join(x for x in (tr._cell(r.get("source")), tr._cell(r.get("report_year"))) if x) or fg.report_cite_name(r)


# --- specs --------------------------------------------------------------------------------------------------------

def range_spec(rows: list[dict], cite, band: str = "") -> dict | None:
    """A level question (one metric, one band, percent): one row per report, newest first, at most RANGE_ROWS_MAX.
    The bar runs from the report's weak figure to its good figure where both are printed; the dot is typical.
    None when fewer than two figures would plot or the rows are more than one metric."""
    live = [r for r in rows if not fg.is_estimate(r) and not fg.statistic_not_printed(r) and _num(r) is not None
            and r.get("unit") in ("percent", "%", None, "") and not tr._is_top_tier(r) and fg.segment_is_all(r.get("segment"))]
    if band:
        live = [r for r in live if r.get("match") == "exact" and not r.get("band_context")]
    if not live or len({tr._metric_id(r) for r in live}) > 1:
        return None
    by: dict = {}
    for r in live:
        by.setdefault(r.get("report_slug"), []).append(r)
    items = []
    for slug, rr in by.items():
        top = min(rr, key=lambda r: (-fg.period_year(r.get("data_period")), -(fg.period_end_month(r.get("data_period")) or 0)))
        same = [r for r in rr if r.get("data_period") == top.get("data_period")]
        lv: dict[int, float] = {}
        for r in same:
            i, _ = tr.level_of(r)
            if i in (0, 1, 2) and i not in lv:
                lv[i] = _num(r)
        if 1 not in lv:
            continue
        lo = lv.get(0)
        hi = lv.get(2)
        items.append({"label": _label(top), "period": tr._cell(top.get("data_period")), "n": cite(top) or 0,
                      "lo": lo, "mid": lv[1], "hi": hi,
                      "_k": (-fg.period_year(top.get("data_period")), -(fg.period_end_month(top.get("data_period")) or 0))})
    items.sort(key=lambda x: x["_k"])
    items = items[:RANGE_ROWS_MAX]
    if len(items) < 2:
        return None
    for x in items:
        x.pop("_k")
    items[0]["hl"] = True
    b = tr._cell(rows[0].get("band")) if band else ""
    return {"kind": "range", "title": f"{canon(rows)}{', ' + tr.band_display(b) if b else ''}, by report",
            "key": "Bar runs weak to good; dot is typical.", "rows": items}


def canon(rows: list[dict]) -> str:
    r = rows[0]
    return tr.canonical_display((r.get("std") or {}).get("metric") or r.get("metric"))


def ai_spec(rows: list[dict], cite) -> dict | None:
    """The AI spread: per report and band, the AI-native figure against the other group's, same-report pairs only.
    Hollow dots when the report does not print the statistic. None under two points."""
    from . import ai_spread as sp
    out = []
    for c in sp.cells(rows):
        if c["kind"] != "same":
            continue
        got = {role: r for role, r in c["rows"]}
        a = got.get("core")
        o = got.get("none") or got.get("supporting") or got.get("all")
        if not a or not o or _num(a) is None or _num(o) is None:
            continue
        oname = sp.LABELS.get(next(k for k, v in got.items() if v is o), "Other")
        out.append({"label": _label(a), "period": tr._cell(a.get("data_period")), "n": cite(a) or 0,
                    "band": tr.band_display(tr._cell(a.get("band"))) if (a.get("band") or "").strip() else "All sizes",
                    "a": {"name": sp.LABELS["core"], "v": _num(a), "hollow": fg.statistic_not_printed(a)},
                    "b": {"name": oname, "v": _num(o), "hollow": fg.statistic_not_printed(o)},
                    "_k": (-fg.period_year(a.get("data_period")), -(fg.period_end_month(a.get("data_period")) or 0), tr._size_rank(a))})
    out.sort(key=lambda x: x["_k"])
    out = out[:PAIR_ROWS_MAX]
    if len(out) < 2:
        return None
    for x in out:
        x.pop("_k")
    newest = out[0]["label"]
    for x in out:
        x["hl"] = x["label"] == newest
    return {"kind": "pair", "title": f"{canon(rows)}: AI-native vs other SaaS",
            "key": "Same report only. Hollow dot: statistic not printed.", "rows": out}


# --- block --------------------------------------------------------------------------------------------------------

def block(spec: dict) -> str:
    return ":::chart\n" + json.dumps(spec, separators=(",", ":"), ensure_ascii=False) + "\n:::"


def parse_block(body: str) -> dict | None:
    try:
        spec = json.loads(body.strip())
    except Exception:
        return None
    return spec if isinstance(spec, dict) and spec.get("kind") in ("range", "pair") and isinstance(spec.get("rows"), list) else None


# --- drawing ------------------------------------------------------------------------------------------------------

def _t(x, y, s, *, size=12.5, weight=400, anchor="middle", fill=LIGHT) -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" style="{FONT}font-size:{size}px;font-weight:{weight};'
            f'fill:{fill};">{escape(str(s))}</text>')


def _desc(spec: dict) -> str:
    parts = []
    for r in spec["rows"]:
        if spec["kind"] == "range":
            seg = [f"{_fmt(r[k])}% {n}" for k, n in (("lo", "weak"), ("mid", "typical"), ("hi", "good")) if r.get(k) is not None]
            parts.append(f"{r['label']}, {r['period']}: " + ", ".join(seg))
        else:
            parts.append(f"{r['label']}, {r['period']}, {r['band']}: {r['a']['name']} {_fmt(r['a']['v'])}%, "
                         f"{r['b']['name']} {_fmt(r['b']['v'])}%" + (", statistic not printed" if r["a"]["hollow"] or r["b"]["hollow"] else ""))
    return "; ".join(parts)


def svg(spec: dict) -> str:
    rows = spec["rows"]
    pair = spec["kind"] == "pair"
    vals = [v for r in rows for v in ([r["a"]["v"], r["b"]["v"]] if pair else [r.get("lo"), r.get("mid"), r.get("hi")]) if v is not None]
    top = max(vals) * 1.0 if vals else 1.0
    x0, x1 = PAD_L, W - PAD_R
    X = lambda v: x0 + (x1 - x0) * (v / top)
    rh = 66 if pair else 58
    head = 30
    H = head + rh * len(rows) + 8
    out = [f'<svg class="ask-chart" viewBox="0 0 {W} {H:.0f}" width="100%" role="img" aria-labelledby="ch-t ch-d" '
           f'style="display:block;max-width:460px;margin:6px 0 2px;overflow:visible;">',
           f'<title id="ch-t">{escape(spec["title"])}</title><desc id="ch-d">{escape(_desc(spec))}</desc>',
           _t(0, 14, spec["title"], size=13.5, weight=700, anchor="start", fill="var(--ink)"),
           _t(0, 28, spec["key"], anchor="start")]
    for i, r in enumerate(rows):
        y = head + rh * i
        col = NAVY if r.get("hl") else GRAY
        lab = (r['label'] if r['period'] in r['label'] else f"{r['label']}, {r['period']}") + (f" [{r['n']}]" if r.get("n") else "")
        out.append(_t(0, y + 14, lab + (f", {r['band']}" if pair else ""), anchor="start", fill=NAVY if r.get("hl") else LIGHT, weight=600 if r.get("hl") else 400))
        if not pair:
            yy = y + 44
            lo, mid, hi = r.get("lo"), r["mid"], r.get("hi")
            if lo is not None and hi is not None:
                out.append(f'<rect x="{X(lo):.1f}" y="{yy-4}" width="{max(X(hi)-X(lo),1):.1f}" height="8" rx="4" style="fill:{col};opacity:.28;"/>')
                out.append(_t(X(lo) - 5, yy + 4.5, f"{_fmt(lo)}%", anchor="end"))
                out.append(_t(X(hi) + 5, yy + 4.5, f"{_fmt(hi)}%", anchor="start"))
            out.append(f'<circle cx="{X(mid):.1f}" cy="{yy}" r="5.5" style="fill:{col};"/>')
            out.append(_t(X(mid), yy - 10, f"{_fmt(mid)}%", weight=700, fill=col if r.get("hl") else "var(--ink)"))
        else:
            yy = y + 42
            a, b = r["a"], r["b"]
            xa, xb = X(a["v"]), X(b["v"])
            out.append(f'<line x1="{min(xa,xb):.1f}" y1="{yy}" x2="{max(xa,xb):.1f}" y2="{yy}" style="stroke:{col};opacity:.35;stroke-width:2;"/>')
            close = abs(xa - xb) < 46
            for d, x, other in ((a, xa, xb), (b, xb, xa)):
                if d["hollow"]:
                    out.append(f'<circle cx="{x:.1f}" cy="{yy}" r="5.5" style="fill:#fff;stroke:{col};stroke-width:2;"/>')
                else:
                    out.append(f'<circle cx="{x:.1f}" cy="{yy}" r="5.5" style="fill:{col};"/>')
                if close:
                    anchor, tx = ("end", x - 4) if x <= other else ("start", x + 4)
                else:
                    anchor, tx = "middle", x
                out.append(_t(tx, yy - 10, f"{_fmt(d['v'])}%", weight=700, anchor=anchor, fill=col if r.get("hl") else "var(--ink)"))
                out.append(_t(tx, yy + 20, d["name"], size=12, anchor=anchor))
    out.append("</svg>")
    return "".join(out)
