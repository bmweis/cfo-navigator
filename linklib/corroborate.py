"""Round 7 (2026-12-14): a big gap between groups, or a big move between editions, is checked against other reports before it
is presented as a finding. Code only, no model call, nothing averaged and nothing computed across reports.

Group gaps (a `pop` chart or the AI spread):
  - the trigger is a same-report pair whose relative gap (larger over smaller) exceeds CORROBORATE_GAP_PCT (admin setting, 20 by
    default); a percent metric whose smaller value is under 5 also needs a 3-point gap, so 2% vs 3% never fires;
  - the same metric, statistic and a compatible denominator are then looked up in other reports (editions up to 5 years back,
    labelled "older data"); a report never checks itself;
  - every report that prints two or more of the asked groups gets its pairwise gaps computed INSIDE that report only, and one
    pattern line counts, per pair, how many reports put the groups in the same order;
  - A6: when a report prints the groups by size band, those same-size comparisons are counted first, inside that report, and
    the all-size medians follow labelled "all sizes mixed". A question that names a band uses only that band.
Big moves (a computed shift the shift code already flags as a large move) are checked against other series the same way.
"""
from __future__ import annotations

import re

from . import chart_render as cr
from . import figures as fg
from . import table_render as tr

SETTING_KEY = "corroborate_gap_pct"
DEFAULT_GAP_PCT = 20.0
SMALL_VALUE = 5.0          # a percent metric with a smaller value under this needs FLOOR_POINTS as well
FLOOR_POINTS = 3.0
WINDOW_YEARS = 5           # other reports' data periods up to this many years before the lead's
NORMAL_BACK = 1            # the normal recency window: the newest period plus one year back
_ALL_BAND = {"", "all", "all sizes", "all companies", "overall", "all sizes (mixed)"}
_AI_OTHER = ("none", "supporting", "all")


# --- the threshold ------------------------------------------------------------------------------------------------

def gap_threshold(lib) -> float:
    """CORROBORATE_GAP_PCT: a stored admin value (positive number), else the default."""
    try:
        v = float(str(lib.get_setting(SETTING_KEY) or "").strip())
        return v if v > 0 else DEFAULT_GAP_PCT
    except (TypeError, ValueError):
        return DEFAULT_GAP_PCT


def is_pct(unit) -> bool:
    return cr.unit_suffix(unit) == "%"


def fires(a: float, b: float, unit, pct: float) -> bool:
    """True when two groups' values differ by more than `pct` percent (larger over smaller); a small percent value also needs
    a FLOOR_POINTS gap."""
    hi, lo = max(a, b), min(a, b)
    if hi == lo:
        return False
    rel = (hi - lo) / lo * 100 if lo > 0 else float("inf")
    if rel <= pct:
        return False
    if is_pct(unit) and lo < SMALL_VALUE and (hi - lo) < FLOOR_POINTS:
        return False
    return True


def _unit_word(unit) -> str:
    return {" mo": "months", " wk": "weeks", "x": "x"}.get(cr.unit_suffix(unit) or "", "")


def gap_text(a: float, b: float, unit, direction: str) -> str:
    """The gap between two values of ONE report: "18 points (72% lower)" for a percent, "9 months longer (82% longer)" otherwise.
    The base of the relative figure is the better group (the higher one when more is not better or worse)."""
    diff = abs(a - b)
    better = min(a, b) if direction == "lower" else max(a, b)
    worse = max(a, b) if direction == "lower" else min(a, b)
    rel = round(diff / better * 100) if better else 0
    word = "lower" if worse < better else ("longer" if _unit_word(unit) in ("months", "weeks") else "higher")
    if is_pct(unit):
        return f"{cr.fmt(diff)} points ({cr.fmt(rel)}% {word})"
    uw = _unit_word(unit)
    return f"{cr.fmt(diff)} {uw} {word} ({cr.fmt(rel)}% {word})".replace("  ", " ")


def diff_text(d: float, unit) -> str:
    """A signed first-minus-second difference, "21 points" or "-6 points"."""
    uw = "points" if is_pct(unit) else (_unit_word(unit) or "")
    return f"{cr.fmt(d)} {uw}".strip()


# --- cells: one report's printed figures for the asked groups ----------------------------------------------------

def report_name(r: dict) -> str:
    short = cr._short(r)
    yr = str(r.get("report_year") or "").strip()
    return f"{short} {yr}".strip() if yr and yr not in short else short


_LABELS = {"vc": "VC", "pe": "PE", "bootstrapped": "Bootstrapped", "equity_backed": "Equity-backed", "public": "Public"}


def group_label(g) -> str:
    """The name a group has in the pattern line: "VC", "PE", "Bootstrapped", "Equity-backed" (never "VC-backed")."""
    return _LABELS.get(g[1]) or fg.group_word(*g)


def _lc(name: str) -> str:
    first = name.split()[0] if name.split() else name
    return name if first.isupper() and len(first) > 1 else name[:1].lower() + name[1:]


POOLED_LABEL = fg.POOLED_NOTE          # "VC and PE pooled": a report's single equity-backed row; never counted as VC or PE


def wants_pooled(groups: list) -> bool:
    return any(g[0] == "ownership_detail" for g in groups)


def is_all_band(b) -> bool:
    return str(b or "").strip().lower() in _ALL_BAND


def _basis_word(r: dict) -> str:
    t = str(r.get("band_basis") or "").lower()
    return "ARR" if "arr" in t else ("revenue" if "revenue" in t else "size")


def _gid_pop(r: dict, gi_of: dict):
    g = r.get("asked_pop")
    return gi_of.get(tuple(g)) if g else None


def _gid_ai(r: dict, _gi_of: dict):
    return None


def cells_from_rows(rows: list[dict], groups: list, kind: str, lead: dict) -> list[dict]:
    """One cell per (report, period, statistic, band): {slug, name, period, band, band_basis, vals {group index: float},
    rows {group index: row}}, only for cells printing two or more groups, the lead's statistic, unit and denominator group.
    kind "pop": groups are (dimension, value) pairs read from `asked_pop`; kind "ai": group 0 is AI-native, group 1 the other."""
    lead_stat = fg.stat_of(lead)
    lead_unit = cr.unit_suffix(fg.unit_of(lead))
    lead_den = fg.denominator_group(str(lead.get("denominator") or ""))[0]
    cells: dict = {}
    if kind == "ai":
        from . import ai_spread as sp
        for c in sp.cells(rows):
            if c.get("kind") != "same":
                continue
            got = {role: r for role, r in c["rows"]}
            a = got.get("core")
            orole = next((k for k in _AI_OTHER if k in got), None)
            if not a or not orole:
                continue
            for gi, r in ((0, a), (1, got[orole])):
                key = (a.get("report_slug"), str(a.get("data_period") or ""), fg.stat_of(a), fg._band_key(a.get("band")))
                cells.setdefault(key, {})[gi] = r
    else:
        gi_of = {g: i for i, g in enumerate(groups)}
        pooled_on = wants_pooled(groups)
        for r in cr._chartable(rows):
            gi = _gid_pop(r, gi_of)
            if pooled_on and r.get("pop_context") == fg.POOLED_NOTE:
                gi = len(groups)             # the report's pooled equity row is its own group, never VC or PE (A6.3)
            elif r.get("pop_context"):
                continue
            if gi is None or cr._is_plan(r) or fg.statistic_not_printed(r) or cr._num(r) is None:
                continue
            key = (r.get("report_slug"), str(r.get("data_period") or ""), fg.stat_of(r), fg._band_key(r.get("band")))
            cur = cells.setdefault(key, {})
            if gi not in cur or (cr._stat_pref(r), str(r.get("figure_key"))) < (cr._stat_pref(cur[gi]), str(cur[gi].get("figure_key"))):
                cur[gi] = r
    out = []
    for key, per in cells.items():
        if len(per) < 2 or key[2] != lead_stat:
            continue
        rs = list(per.values())
        if any(cr.unit_suffix(fg.unit_of(r)) != lead_unit or cr._num(r) is None for r in rs):
            continue
        if any(fg.denominator_group(str(r.get("denominator") or ""))[0] != lead_den for r in rs):
            continue
        first = rs[0]
        out.append({"slug": key[0], "name": report_name(first), "period": key[1], "band": str(first.get("band") or ""),
                    "band_basis": _basis_word(first), "year": fg._year_num(first.get("report_year")),
                    "vals": {gi: cr._num(r) for gi, r in per.items()}, "rows": dict(per), "row": first,
                    "cited_source": str(first.get("cited_source") or "")})
    return out


def split_cells(cells: list[dict], band: str = "") -> dict:
    """Per report: {"all": best all-sizes cell or None, "sized": [cells of the newest period that has two or more sized bands]}.
    A named band keeps only that band's cell (as "sized") and drops the all-size cell (A6.5)."""
    by: dict = {}
    for c in cells:
        by.setdefault(c["slug"], []).append(c)
    out: dict = {}
    want = fg._band_key(band) if band else None
    for slug, cs in by.items():
        if want is not None:
            same = [c for c in cs if fg._band_key(c["band"]) == want]
            same.sort(key=lambda c: (-fg.period_year(c["period"]), -len(c["vals"])))
            out[slug] = {"all": None, "sized": same[:1], "band_only": True, "ref": cs[0]}
            continue
        alls = sorted([c for c in cs if is_all_band(c["band"])], key=lambda c: (-len(c["vals"]), -fg.period_year(c["period"])))
        sized = [c for c in cs if not is_all_band(c["band"])]
        periods: dict = {}
        for c in sized:
            periods.setdefault(c["period"], []).append(c)
        best = []
        for per, group in sorted(periods.items(), key=lambda kv: -fg.period_year(kv[0])):
            if len(group) >= 2:
                best = sorted(group, key=lambda c: fg.band_sort_key(c["band"]))
                break
        out[slug] = {"all": alls[0] if alls else None, "sized": best, "band_only": False, "ref": cs[0]}
    return out


# --- pairwise counts ---------------------------------------------------------------------------------------------

def _pairs(n: int):
    return [(i, j) for i in range(n) for j in range(i + 1, n)]


def _older(period, anchor: int) -> bool:
    y = fg.period_year(period)
    return y >= 0 and anchor >= 0 and y < anchor - NORMAL_BACK


def _label(c: dict, anchor: int) -> str:
    y = fg.period_year(c["period"])
    return f"{c['name']} (older data, {y})" if _older(c["period"], anchor) else c["name"]


def _count(cs: list[dict], i: int, j: int) -> dict:
    a = b = t = 0
    gaps = []
    for c in cs:
        if i in c["vals"] and j in c["vals"]:
            d = c["vals"][i] - c["vals"][j]
            if d > 1e-9:
                a += 1
            elif d < -1e-9:
                b += 1
            else:
                t += 1
            gaps.append((d, c))
    return {"i_above": a, "j_above": b, "ties": t, "n": a + b + t, "gaps": gaps}


def _order_phrase(ni: str, nj: str, k: dict, noun: str, signed: list | None = None, unit="", lead: bool = False) -> str:
    """"X above Y in 4 of 5 ARR bands (by -6 to 21 points)" or "X vs Y split 2 to 2"."""
    n = k["n"]
    if k["i_above"] == k["j_above"]:
        tail = f", {k['ties']} level" if k["ties"] else ""
        return f"{ni} vs {nj} split {k['i_above']} to {k['j_above']}{tail}"
    top, bot, cnt = (ni, nj, k["i_above"]) if k["i_above"] > k["j_above"] else (nj, ni, k["j_above"])
    s = f"{top} above {bot} in {cnt} of {n}{(' ' + noun) if noun else ''}"
    if k["ties"]:
        s += f" ({k['ties']} level)"
    return s


def build_pattern(cells: list[dict], names: list[str], band: str, lead_pair: tuple | None, unit, anchor: int,
                  metric_label: str = "") -> dict:
    """The pattern line and the per-pair counts. Same-size comparisons first, inside each report, then the all-size medians
    labelled "all sizes mixed". Returns {line, pairs, reports, all_n, sized}."""
    per = split_cells(cells, band)
    ng = len(names)
    sized_parts: list[str] = []
    sized_rec: list[dict] = []
    for slug, d in per.items():
        sc = d["sized"]
        if not sc or (not d.get("band_only") and len(sc) < 2 and not d.get("band_only")):
            continue
        for i, j in _pairs(ng):
            k = _count(sc, i, j)
            if k["n"] == 0:
                continue
            ref = sc[0]
            noun = ("ARR band" if ref["band_basis"] == "ARR" else "revenue band" if ref["band_basis"] == "revenue" else "size band")
            noun = noun + ("s" if k["n"] != 1 else "")
            diffs = [g for g, _ in k["gaps"]]
            if k["j_above"] > k["i_above"]:
                diffs = [-g for g in diffs]
            top, bot = (names[i], names[j]) if k["i_above"] >= k["j_above"] else (names[j], names[i])
            rng = (f"by {diff_text(min(diffs), unit)[:-len(' points')] if is_pct(unit) else diff_text(min(diffs), unit)} to "
                   f"{diff_text(max(diffs), unit)}") if diffs else ""
            if is_pct(unit) and rng:
                rng = f"by {cr.fmt(min(diffs))} to {cr.fmt(max(diffs))} points"
            yr = fg.period_year(ref["period"])
            who = f"{ref['name']} ({yr} data)" if yr >= 0 else ref["name"]
            if d.get("band_only"):
                txt = f"{who}: {_order_phrase(_lc(names[i]), _lc(names[j]), k, '')} at {ref['band']}"
            else:
                txt = f"{who}: {_order_phrase(_lc(names[i]), _lc(names[j]), k, noun)}" + (f", {rng}" if rng and k['i_above'] != k['j_above'] else "")
            sized_parts.append(txt)
            sized_rec.append({"slug": slug, "pair": [names[i], names[j]], "i_above": k["i_above"], "j_above": k["j_above"],
                              "ties": k["ties"], "n": k["n"], "bands": [c["band"] for c in sc], "text": txt})
    all_cells = [d["all"] for d in per.values() if d["all"]]
    all_cells.sort(key=lambda c: (-c["year"], c["name"]))
    pair_txt: list[str] = []
    pair_rec: list[dict] = []
    order = list(_pairs(ng))
    if lead_pair and tuple(lead_pair) in order:
        order.remove(tuple(lead_pair))
        order.insert(0, tuple(lead_pair))
    for i, j in order:
        k = _count(all_cells, i, j)
        if k["n"] == 0:
            continue
        ni, nj = names[i], names[j]
        if k["i_above"] == k["j_above"] and lead_pair and names[j] in {names[x] for x in lead_pair} and names[i] not in {names[x] for x in lead_pair}:
            ni, nj = nj, ni                      # a split reads with the lead pair's group first
        txt = _order_phrase(ni, nj, k, "")
        if lead_pair and (i, j) == tuple(lead_pair) and k["i_above"] != k["j_above"]:
            hi_first = k["i_above"] > k["j_above"]
            diffs = [(g if hi_first else -g, c) for g, c in k["gaps"] if (g > 0) == hi_first and g != 0]
            if diffs:
                lo = min(diffs, key=lambda x: x[0])
                hi = max(diffs, key=lambda x: x[0])
                txt += (f" (gap from {diff_text(lo[0], unit)}, {_label(lo[1], anchor)}, to {diff_text(hi[0], unit)}, "
                        f"{_label(hi[1], anchor)})")
        pair_txt.append(txt)
        pair_rec.append({"pair": [names[i], names[j]], "i_above": k["i_above"], "j_above": k["j_above"], "ties": k["ties"],
                         "n": k["n"], "text": txt})
    parts = []
    if sized_parts:
        parts.append("At the same size, " + "; ".join(sized_parts) + ".")
    if pair_txt:
        parts.append(f"Across {len(all_cells)} report{'s' if len(all_cells) != 1 else ''}, all sizes mixed: " + "; ".join(pair_txt) + ".")
    line = " ".join(parts)
    if line and metric_label:
        line = f"{metric_label}: " + line
    return {"line": line, "pairs": pair_rec, "sized": sized_rec, "all_n": len(all_cells), "per": per}


# --- the check itself ---------------------------------------------------------------------------------------------

def _lead_cells_pop(chart: dict, groups: list, rows: list[dict]) -> list[dict]:
    """The lead report cells exactly as drawn on a `pop` chart."""
    keys = [tuple(k) for k in (chart.get("group_keys") or [])]
    out = []
    for row in chart.get("rows") or []:
        vals = {d["gi"]: d["v"] for d in row.get("dots") or [] if d.get("gi") is not None}
        out.append({"slug": row.get("slug"), "label": row.get("label", ""), "period": row.get("period", ""), "vals": vals})
    return out


def _find_row(rows: list[dict], slug, gkey, period, value, kind: str, gi: int):
    for r in rows:
        if r.get("report_slug") != slug or str(r.get("data_period") or "") != str(period or ""):
            continue
        if kind == "pop" and r.get("asked_pop") != gkey:
            continue
        if kind == "ai":
            role = (r.get("std") or {}).get("ai_role") or ""
            if (gi == 0) != (role == "core"):
                continue
        v = cr._num(r)
        if v is not None and abs(v - value) < 1e-6:
            return r
    return None


def figure_rec(r: dict) -> dict:
    return {"report_slug": r.get("report_slug", ""), "figure_key": str(r.get("figure_key", "")), "value": str(r.get("value", "")),
            "page": str(r.get("page", "")), "metric": str(r.get("metric", "")), "band": str(r.get("band", "")),
            "segment": str(r.get("segment", "")), "report": report_name(r)}


def check_groups(lib, chart: dict, table_rows: list[dict], text: str, groups: list, kind: str, band: str = "", force: bool = False) -> dict | None:
    """The corroboration record for a `pop` or AI-spread chart, or None when no same-report pair fires. See the module doc."""
    if not chart or chart.get("kind") not in ("pop", "pair"):
        return None
    if kind == "ai" and not (chart.get("rows") and chart.get("bars")):
        return None
    pct = gap_threshold(lib)
    if kind == "pop":
        names = [group_label(g) for g in groups]
        lead_cells = _lead_cells_pop(chart, groups, table_rows)
    else:
        from . import ai_spread as sp
        names = [sp.LABELS["core"], "Other SaaS"]
        slugs = chart.get("slugs") or []
        lead_cells = []
        for n_, row in enumerate(chart.get("rows") or []):
            lead_cells.append({"slug": slugs[n_] if n_ < len(slugs) else "", "label": row.get("label", ""), "period": "",
                               "vals": {0: row["a"]["v"], 1: row["b"]["v"]}})
    unit = chart.get("unit") or ""
    direction = chart.get("dir") or "higher"
    uf = _unit_for(unit)
    n_asked = len(names)
    if kind == "pop" and wants_pooled(groups):
        names = names + [POOLED_LABEL]
    lead_slugs = {c["slug"] for c in lead_cells if c.get("slug")}
    lead_rows = [r for r in table_rows if cr._num(r) is not None]
    anchor = max([fg.period_year(c.get("period")) for c in lead_cells] + [-1])
    lead_row = next((r for r in table_rows if r.get("report_slug") in lead_slugs and cr._num(r) is not None), None)
    if lead_row is None:
        return None
    other_rows: list[dict] = []
    metric = lead_row.get("canonical_metric") or lead_row.get("metric")
    try:
        res = fg.find_figures(lib, metric, all_editions=True, limit=800, population_text=text, basis_hint=text)
        other_rows = list(res.get("rows") or [])
    except Exception:
        other_rows = []
    canon_key = fg.name_key(lead_row.get("canonical_metric") or "")
    other_rows = [r for r in other_rows if fg.name_key(r.get("canonical_metric") or "") == canon_key and r.get("match") != "related_metric"]
    if anchor < 0:
        anchor = max([fg.period_year(r.get("data_period")) for r in other_rows if r.get("report_slug") in lead_slugs] + [-1])
    pool = {(r.get("report_slug"), r.get("figure_key")): r for r in other_rows}
    for r in lead_rows:
        pool.setdefault((r.get("report_slug"), r.get("figure_key")), r)
    allrows = list(pool.values())
    cells = cells_from_rows(allrows, groups if kind == "pop" else [], kind, lead_row)
    # The trigger reads the lead report's own cells: the all-size figures drawn AND its same-size (band) cells (A6).
    want = fg._band_key(band) if band else None
    fired = []
    for c in cells:
        if c["slug"] not in lead_slugs:
            continue
        if want is not None and fg._band_key(c["band"]) != want:
            continue
        for i, j in _pairs(n_asked):
            if i in c["vals"] and j in c["vals"] and fires(c["vals"][i], c["vals"][j], uf, pct):
                a, b = c["vals"][i], c["vals"][j]
                rel = (max(a, b) - min(a, b)) / min(a, b) * 100 if min(a, b) > 0 else float("inf")
                fired.append((rel, abs(a - b), i, j, c))
    if not fired and force:
        # A related measure prints a same-size count: the asked metric's all-size line is built too, so the two read side by side.
        for c in cells:
            if c["slug"] in lead_slugs and not (want is not None and fg._band_key(c["band"]) != want):
                ks = sorted(k for k in c["vals"] if k < n_asked)
                if len(ks) >= 2:
                    a, b = c["vals"][ks[0]], c["vals"][ks[1]]
                    fired.append((0.0, abs(a - b), ks[0], ks[1], c))
                    break
    if not fired:
        return None
    fired.sort(key=lambda x: (-x[0], -x[1]))
    _, _, li, lj, lcell = fired[0]
    top, bot = (li, lj) if lcell["vals"][li] >= lcell["vals"][lj] else (lj, li)
    forced = not any(fires(c["vals"][i], c["vals"][j], uf, pct) for _, _, i, j, c in fired)
    rec: dict = {"trigger": "context" if forced else "gap", "threshold": pct, "lead_pair": [names[top], names[bot]], "lead_report": lcell.get("slug"),
                 "fired": [{"pair": [names[i], names[j]], "report": c.get("slug"), "band": c["band"],
                            "gap": gap_text(c["vals"][i], c["vals"][j], uf, direction)} for _, _, i, j, c in fired[:12]]}
    rep_cited = {c["slug"]: c["cited_source"] for c in cells}
    lead_ref = lead_row
    dropped = []
    kept = []
    for c in cells:
        y = fg.period_year(c["period"])
        if c["slug"] not in lead_slugs and anchor >= 0 and y >= 0 and y < anchor - WINDOW_YEARS:
            dropped.append(f"{c['name']}: data period {c['period']} is more than {WINDOW_YEARS} years before the lead's")
            continue
        if c["slug"] not in lead_slugs and _same_data(c, lead_slugs, rep_cited, lead_ref):
            dropped.append(f"{c['name']}: a republication of a report already counted")
            continue
        kept.append(c)
    pat = build_pattern(kept, names, band, (top, bot), uf, anchor)
    rec["line"] = pat["line"]
    rec["pairs"] = pat["pairs"]
    rec["sized"] = pat["sized"]
    rec["dropped"] = dropped
    rec["names"] = names
    rec["unit"] = unit
    rec["direction"] = direction
    # same-report gaps, for the model's notes and the admin row
    gl = []
    for c in sorted(kept, key=lambda c: (-c["year"], c["name"])):
        if not is_all_band(c["band"]) and not band:
            continue
        for i, j in _pairs(len(names)):
            if i in c["vals"] and j in c["vals"]:
                gl.append(f"{_label(c, anchor)}{(' at ' + c['band']) if not is_all_band(c['band']) else ''} "
                          f"({c['period']}): {names[i]} {cr.fmt(c['vals'][i])}, {names[j]} {cr.fmt(c['vals'][j])}; gap "
                          f"{gap_text(c['vals'][i], c['vals'][j], _unit_for(unit), direction)}")
    rec["report_gaps"] = gl
    # verdict for the lead pair (A2/A3). Same-size counts, when a report prints them, decide that report's direction.
    per = pat["per"]
    agree = disagree = 0
    others = 0
    for slug, d in per.items():
        if slug == lcell.get("slug"):         # the report holding the largest gap never checks itself; another charted report may
            continue
        dirn = None
        if d["sized"] and len(d["sized"]) >= 1 and (d.get("band_only") or len(d["sized"]) >= 2):
            k = _count(d["sized"], top, bot)
            if k["n"]:
                dirn = (k["i_above"] > k["j_above"]) - (k["j_above"] > k["i_above"])
        if dirn is None and d["all"]:
            k = _count([d["all"]], top, bot)
            if k["n"]:
                dirn = (k["i_above"] > k["j_above"]) - (k["j_above"] > k["i_above"])
        if dirn is None:
            continue
        others += 1
        if dirn > 0:
            agree += 1
        else:
            disagree += 1
    rec["others"] = others
    rec["agree"] = agree
    rec["verdict"] = "nothing_to_check" if others == 0 else ("seen" if agree else "in_none")
    if forced:
        extra = ""
        rec["verdict"] = "seen"                  # nothing fired: no claim is held back
    elif rec["verdict"] == "nothing_to_check":
        extra = "No other report on file prints this split."
    elif rec["verdict"] == "in_none":
        extra = f"Not seen in {others} other report{'s' if others != 1 else ''} on file."
    else:
        extra = ""
    rec["line"] = (rec["line"] + " " + extra).strip() if rec["line"] else extra
    figs = []
    if rec["verdict"] != "seen" and not forced:
        gk = (names[top], names[bot])
        for gi, nm in ((top, names[top]), (bot, names[bot])):
            r = _find_row(lead_rows + allrows, lcell.get("slug"), groups[gi] if kind == "pop" else None, lcell.get("period"),
                          lcell["vals"][gi], kind, gi)
            if r is not None:
                f = figure_rec(r)
                f["trigger"] = "gap"
                f["check_line"] = rec["line"]
                figs.append(f)
    rec["figures"] = figs
    rec["cited_rows"] = [c["row"] for c in kept]
    return rec


def _unit_for(unit) -> str:
    """The row-unit text the helpers read from the chart's suffix ("%", " mo", " wk", "x")."""
    return {"%": "percent", " mo": "months", " wk": "weeks", "x": "ratio"}.get(str(unit), str(unit))


def _same_data(c: dict, lead_slugs: set, cited: dict, lead_ref: dict) -> bool:
    cs = (c.get("cited_source") or "").lower()
    if cs and any(s and s.lower() in cs for s in lead_slugs):
        return True
    for slug in lead_slugs:
        other = (cited.get(slug) or "").lower()
        if other and c["slug"].lower() in other:
            return True
    return False


# --- moves --------------------------------------------------------------------------------------------------------

def check_moves(lib, shifts: list[dict], text: str) -> dict | None:
    """A computed shift flagged as a large move is checked against other series (same metric, statistic and band) in other
    reports: another series moving the same way is "seen elsewhere"; otherwise other reports' own values for the band are named."""
    big = [s for s in shifts if s.get("large_move")]
    if not big:
        return None
    out_lines = []
    figures = []
    recs = []
    cite_rows: list[dict] = []
    for sh in big:
        ends = {sh["from"].get("report_slug"), sh["to"].get("report_slug")}
        same_dir = [x for x in shifts if x is not sh and x.get("series") != sh.get("series") and x.get("canonical") == sh.get("canonical")
                    and fg._band_key(x.get("band")) == fg._band_key(sh.get("band")) and x.get("stat_std") == sh.get("stat_std")
                    and (x.get("delta", 0) > 0) == (sh.get("delta", 0) > 0)]
        vals = []
        try:
            res = fg.find_figures(lib, sh.get("canonical") or sh["metric"], band=sh.get("band") or None, all_editions=True, limit=400,
                                  population_text=text)
        except Exception:
            res = {"rows": []}
        anchor = fg.period_year(sh["to"].get("period"))
        seen_src = set()
        for r in sorted(res["rows"], key=lambda r: (-fg.period_year(r.get("data_period")), -fg._year_num(r.get("report_year")))):
            if r.get("report_slug") in ends or r.get("match") not in ("exact", "adjacent_band") or cr._is_plan(r) or cr._num(r) is None:
                continue
            if fg.stat_of(r) != sh.get("stat_std") or cr.unit_suffix(fg.unit_of(r)) is None:
                continue
            if (r.get("source") or "") == (sh.get("series") or "") or r.get("source") in seen_src:
                continue
            y = fg.period_year(r.get("data_period"))
            if anchor >= 0 and y >= 0 and y < anchor - WINDOW_YEARS:
                continue
            seen_src.add(r.get("source"))
            b = tr._cell(r.get("band"))
            bd = tr.band_display(b) if b and not is_all_band(b) else "all sizes"
            cite_rows.append(r)
            vals.append(f"{report_name(r)} {tr._cell(r.get('data_period'))} puts {bd} at {cr.fmt(cr._num(r))}{cr.unit_suffix(fg.unit_of(r))}".replace("  ", " "))
            if len(vals) == 2:
                break
        if same_dir:
            verdict = "seen"
            line = "Also seen elsewhere: " + "; ".join(f"{x.get('series')} {x['from']['period']} to {x['to']['period']}" for x in same_dir[:2]) + "."
        elif vals:
            verdict = "in_none"
            line = "Not seen elsewhere: " + "; ".join(vals) + "."
        else:
            verdict = "nothing_to_check"
            line = "No other report on file prints this band."
        recs.append({"metric": sh["metric"], "band": sh["band"], "verdict": verdict, "line": line})
        for end in ("from", "to"):
            e = sh[end]
            if e.get("report_slug"):
                cite_rows.append({"report_slug": e["report_slug"], "source": e.get("source", ""), "report": e.get("report", ""),
                                  "report_year": e.get("year", ""), "report_named": bool(e.get("report_named"))})
        out_lines.append(line)
        if verdict != "seen":
            for end in ("from", "to"):
                e = sh[end]
                if e.get("figure_key"):
                    figures.append({"report_slug": e.get("report_slug", ""), "figure_key": str(e["figure_key"]), "value": str(e.get("value", "")),
                                    "page": str(e.get("page", "")), "metric": sh["metric"], "band": sh["band"], "segment": sh.get("segment", ""),
                                    "report": f"{e.get('source', '')} {e.get('year', '')}".strip(), "trigger": "move", "check_line": line})
    return {"trigger": "move", "moves": recs, "line": " ".join(dict.fromkeys(out_lines)), "figures": figures, "cite_rows": cite_rows,
            "verdict": "seen" if all(r["verdict"] == "seen" for r in recs) else recs[0]["verdict"]}


# --- text the model and the page see -------------------------------------------------------------------------------

def notes_block(rec: dict) -> str:
    """The lookup note that hands the model the code-built check. The model never invents a count or a gap."""
    if not rec:
        return ""
    lines = ["CORROBORATION (computed by the system from stored reports; quote it, never recompute it)."]
    if rec["trigger"] == "gap":
        lines.append(f"The charted groups differ by more than {rec['threshold']:g}% in one report ({rec['lead_pair'][0]} vs {rec['lead_pair'][1]}). "
                     "Pattern line, printed under the chart by the system: " + rec["line"])
        if rec.get("report_gaps"):
            lines.append("Same-report gaps (each inside one report only): " + " | ".join(rec["report_gaps"][:8]))
        lines.append("Write the first sentence as the same-report comparison. The second sentence states the pattern from the pattern line, "
                     "as a secondary observation: name the pairs that hold in every report or most, and the gap range by its two named ends. "
                     "Use the same-size count when the pattern line has one and say 'at the same size'. Never claim an order the counts do not support "
                     "('highest', 'fastest', 'lowest' over a pair that splits). Points are the default for a percent metric; the relative drop may sit beside them.")
        if rec["verdict"] != "seen":
            lines.append("This gap is NOT seen in other reports (or none prints the split): do not present it as a finding. Give the figure, "
                         "name the report and n, and say it is not seen elsewhere or that no other report prints it.")
    else:
        lines.append("A computed change is a large move. " + rec["line"] + " "
                     "Do not present a move that is not seen elsewhere as a finding: give the figures, the periods and the report, and say it is not seen elsewhere.")
    return " ".join(lines)


def render_line(rec: dict, cite, rows: list[dict]) -> str:
    """The code-built, cited pattern line that goes under the chart. `cite(row)` gives a report's [n]; a report it cannot cite
    adds no marker."""
    if not rec or not rec.get("line"):
        return ""
    marks = []
    for r in list(rec.get("cited_rows") or []) + list(rec.get("cite_rows") or []):
        n = cite(r) if cite else None
        if n and f"[{n}]" not in marks:
            marks.append(f"[{n}]")
    return rec["line"] + ((" " + " ".join(marks)) if marks else "")


def companion_pattern(lib, metric: str, groups: list, text: str, band: str = "") -> dict | None:
    """A6.4: the pattern line of a RELATED measure, its own metric named at the front. Same rules as the asked metric's line
    (same-size counts first, all sizes mixed after) over the asked groups, but no trigger: it is printed whenever the related
    measure has a report that prints two or more of the groups. Never mixed into the asked metric's line."""
    if len(groups) < 2:
        return None
    try:
        res = fg.find_figures(lib, metric, all_editions=True, limit=800, population_text=text, basis_hint=text)
    except Exception:
        return None
    rows = [r for r in res.get("rows") or [] if (r.get("asked_pop") in set(groups) or r.get("pop_context") == fg.POOLED_NOTE)
            and r.get("match") != "related_metric"]
    lead = next((r for r in rows if cr._num(r) is not None and not cr._is_plan(r)), None)
    if lead is None:
        return None
    cells = cells_from_rows(rows, groups, "pop", lead)
    if not cells:
        return None
    anchor = max(fg.period_year(c["period"]) for c in cells)
    names = [group_label(g) for g in groups] + ([POOLED_LABEL] if wants_pooled(groups) else [])
    uf = _unit_for(cr.unit_suffix(fg.unit_of(lead)))
    pat = build_pattern(cells, names, band, None, uf, anchor, metric_label=metric)
    if not pat["line"]:
        return None
    return {"metric": metric, "line": pat["line"], "pairs": pat["pairs"], "sized": pat["sized"],
            "cited_rows": [c["row"] for c in cells]}


def record_view(rec: dict) -> dict:
    """The stored (JSON-safe) form of a corroboration record: no row objects."""
    if not rec:
        return {}
    skip = {"cited_rows", "cite_rows"}
    out = {k: v for k, v in rec.items() if k not in skip and k != "move"}
    if rec.get("move"):
        out["move"] = {k: v for k, v in rec["move"].items() if k not in skip}
    return out


# --- lints (A3): flag-only here, repair triggers in answer_repair ---------------------------------------------------

PHRASE_FINDING = "gap or move stated as a finding without its pattern line"
PHRASE_ORDER = "order claimed that the pairwise counts do not support"
_ALIASES = {
    "VC": r"vc(?:-backed)?|venture(?:[- ]backed)?",
    "PE": r"pe(?:-backed)?|pe\s*/\s*control|private equity(?:[- ]backed)?",
    "Bootstrapped": r"bootstrapped|independent",
    "Equity-backed": r"equity[- ]backed|investor[- ]backed",
    "Public": r"public(?: companies)?",
    "AI-native": r"ai[- ]native",
    "Other SaaS": r"other saas|non-ai|other compan(?:y|ies)",
}
_UP = re.compile(r"\b(?:faster|higher|above|ahead of|outgrows?|outgrew|beats?|exceeds?|stronger|better|more than|leads?)\b", re.I)
_DOWN = re.compile(r"\b(?:slower|lower|below|behind|trails?|lags?|weaker|worse|less than)\b", re.I)
_SUPER = re.compile(r"\b(?:fastest|highest|strongest|best|leads?|top)\b", re.I)
_SUPER_LOW = re.compile(r"\b(?:slowest|lowest|weakest|worst|trails|lags)\b", re.I)
_HEDGE = re.compile(r"not seen (?:in|elsewhere)|isn'?t seen|no other report|only (?:one|this|a single) (?:report|source)|single (?:report|source)|"
                    r"no other source|not corroborated|unconfirmed|one report", re.I)
_SENT = re.compile(r"(?<=[.!?])\s+")


def _alias_rx(name: str):
    if name == "VC and PE pooled":
        return re.compile(r"\bVC and PE pooled\b", re.I)
    pat = _ALIASES.get(name, re.escape(name))
    return re.compile(r"\b(?:" + pat + r")\b", re.I)


def authoritative_counts(rec: dict, a: str, b: str) -> tuple[int, int] | None:
    """(a_above, b_above) for two group names: the same-size counts when a report printed them, else the all-size counts.
    None when no report printed both."""
    def collect(items, key_first):
        ai = bi = 0
        found = False
        for p in items:
            x, y = p["pair"]
            if {x, y} != {a, b}:
                continue
            found = True
            if x == a:
                ai, bi = ai + p["i_above"], bi + p["j_above"]
            else:
                ai, bi = ai + p["j_above"], bi + p["i_above"]
        return (ai, bi) if found else None
    return collect(rec.get("sized") or [], True) or collect(rec.get("pairs") or [], False)


def _prose_sents(text: str):
    for line in (text or "").split("\n"):
        t = line.strip()
        if not t or t.startswith(("|", "#", "{{", ":::", "```")):
            continue
        for s in _SENT.split(t):
            if s.strip():
                yield s.strip()


def order_problems(text: str, rec: dict | None) -> list[dict]:
    """A sentence that puts one asked group above or below another, or names one 'fastest', when the code's counts do not show
    that order (a split pair, or the other direction). Same-size counts outrank all-size counts."""
    if not rec or rec.get("trigger") not in ("gap", "context") or not rec.get("names"):
        return []
    names = rec["names"]
    rxs = {n: _alias_rx(n) for n in names}
    out = []
    for sent in _prose_sents(text):
        pos = []
        for n, rx in rxs.items():
            m = rx.search(sent)
            if m:
                pos.append((m.start(), n))
        pos.sort()
        if len(pos) >= 2:
            (p1, g1), (p2, g2) = pos[0], pos[1]
            between = sent[p1:p2 + 1]
            up, down = bool(_UP.search(sent)), bool(_DOWN.search(sent))
            claim = None
            if up and not down:
                claim = (g1, g2)
            elif down and not up:
                claim = (g2, g1)
            if claim:
                c = authoritative_counts(rec, claim[0], claim[1])
                if c is not None and c[0] <= c[1]:
                    out.append({"phrase": PHRASE_ORDER, "snippet": sent[:200], "pattern": rec.get("line", "")})
                    continue
        if len(pos) >= 1:
            g = pos[0][1]
            sup, low = bool(_SUPER.search(sent)), bool(_SUPER_LOW.search(sent))
            if sup != low:
                for h in names:
                    if h == g or h == "VC and PE pooled":
                        continue
                    c = authoritative_counts(rec, g, h) if sup else authoritative_counts(rec, h, g)
                    if c is not None and c[0] <= c[1]:
                        out.append({"phrase": PHRASE_ORDER, "snippet": sent[:200], "pattern": rec.get("line", "")})
                        break
    return out


def finding_problems(text: str, rec: dict | None) -> list[dict]:
    """When the check came back "not seen elsewhere" or "no other report prints it", a sentence that states the gap as a finding
    (both lead groups named, a comparison word, no hedge) is flagged."""
    if not rec or rec.get("verdict") not in ("in_none", "nothing_to_check") or rec.get("trigger") != "gap":
        return []
    a, b = rec["lead_pair"]
    ra, rb = _alias_rx(a), _alias_rx(b)
    out = []
    for n, sent in enumerate(_prose_sents(text)):
        if n > 2:
            break
        if ra.search(sent) and rb.search(sent) and (_UP.search(sent) or _DOWN.search(sent) or re.search(r"\bgap\b|\bthan\b", sent, re.I)) \
                and not _HEDGE.search(sent):
            out.append({"phrase": PHRASE_FINDING, "snippet": sent[:200], "pattern": rec.get("line", "")})
    return out
