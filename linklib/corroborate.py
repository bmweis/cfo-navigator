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
MAX_MOVES = 3              # round 9 (D3): at most this many move lines reach an answer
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
    """How the pattern line names a report: its admin display name when it has one (the provider and year are already in
    it, so nothing is added), else the short name with the edition year once. The data period is added by the caller, once."""
    if r.get("report_named") and str(r.get("report") or "").strip():
        return fg.report_cite_name(r)
    short = cr._short(r)
    yr = str(r.get("report_year") or "").strip()
    return f"{short} {yr}".strip() if yr and yr not in short else short


_LABELS = {"vc": "VC", "pe": "PE", "bootstrapped": "Bootstrapped", "equity_backed": "Equity-backed", "public": "Public"}


def group_label(g) -> str:
    """The name a group has in the pattern line: "VC", "PE", "Bootstrapped", "Equity-backed" (never "VC-backed")."""
    return _LABELS.get(g[1]) or fg.group_word(*g)


def _lc(name: str) -> str:
    """The name inside a sentence: lower-case a leading capital ("Bootstrapped" -> "bootstrapped") but never a name that already
    carries its own capitals ("VC", "AI-native", "SaaS")."""
    first = name.split()[0] if name.split() else name
    if len(first) > 1 and first[1:] != first[1:].lower():
        return name
    return name[:1].lower() + name[1:]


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


def _std_den(r: dict) -> str:
    return str((r.get("std") or {}).get("denominator") or "")


def den_compatible(r: dict, lead: dict) -> tuple[bool, str]:
    """(compatible, note). Two rows measure the same thing when their STANDARD denominators match (std.denominator); a row
    whose standard denominator is blank is compatible with any group (#836), and the line says so for that report. Only when
    BOTH are unmapped do the printed denominators decide (the formatting-and-synonym group). Round 8, C1: the printed text
    is never compared when a standard value exists, since each report words the same base differently."""
    a, b = _std_den(r), _std_den(lead)
    if a and b:
        return a == b, ""
    if a or b:
        if a:
            return True, ""
        printed = str(r.get("denominator") or "").strip()
        return True, "definition not printed" if (not printed or fg.denominator_group(printed)[1] == "own") else "definition not stated"
    return fg.denominator_group(str(r.get("denominator") or ""))[0] == fg.denominator_group(str(lead.get("denominator") or ""))[0], ""


def cells_from_rows(rows: list[dict], groups: list, kind: str, lead: dict) -> list[dict]:
    """One cell per (report, period, statistic, band): {slug, name, period, band, band_basis, vals {group index: float},
    rows {group index: row}}, only for cells printing two or more groups, the lead's statistic, unit and denominator group.
    kind "pop": groups are (dimension, value) pairs read from `asked_pop`; kind "ai": group 0 is AI-native, group 1 the other."""
    lead_stat = fg.stat_of(lead)
    lead_unit = cr.unit_suffix(fg.unit_of(lead))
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
        compat = [den_compatible(r, lead) for r in rs]
        first = rs[0]
        # Round 9 (D7): a SAME-SIZE cell is read inside its own report (both groups share the report's own denominator), so another
        # report's different wording of the base ("percent change in revenue" vs "percent of prior-year revenue") never drops it.
        # Only the all-sizes counts, which pool reports, need one basis. Turn 226's SaaS Capital 2025 bands vanished this way.
        if not all(ok for ok, _ in compat) and is_all_band(first.get("band")):
            continue
        notes = [n for _, n in compat if n]
        out.append({"slug": key[0], "name": report_name(first), "period": key[1], "band": str(first.get("band") or ""),
                    "band_basis": _basis_word(first), "year": fg._year_num(first.get("report_year")),
                    "vals": {gi: cr._num(r) for gi, r in per.items()}, "rows": dict(per), "row": first,
                    "cited_source": str(first.get("cited_source") or ""), "den_note": notes[0] if notes else ""})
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
    """The report's name, then its data period once: "(older data, 2023)" when it is outside the normal window, else the
    period as printed ("(2025A)")."""
    y = fg.period_year(c["period"])
    if _older(c["period"], anchor):
        return f"{c['name']} (older data, {y})"
    per = str(c.get("period") or "").strip()
    return f"{c['name']} ({per})" if per else c["name"]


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


def _order_phrase(ni: str, nj: str, k: dict, noun: str, signed: list | None = None, unit="", lead: bool = False, reports: bool = False) -> str:
    """"X above Y in 4 of 5 ARR bands (by -6 to 21 points)" or "X vs Y split 2 to 2". Round 9 (D9): two reports that point opposite
    ways read "Reports disagree: A puts X higher, B puts Y higher" (`reports=True`, the all-size comparison across reports); each
    report's basis note, when it has one, follows its name in brackets."""
    n = k["n"]
    if reports and k["i_above"] == k["j_above"] == 1 and not k["ties"]:
        by = {True: None, False: None}
        for d, c in k["gaps"]:
            by[d > 0] = c
        if by[True] is not None and by[False] is not None:
            def nm(c):
                return c["name"] + (f" ({c['den_note']})" if c.get("den_note") else "")
            return f"Reports disagree: {nm(by[True])} puts {ni} higher, {nm(by[False])} puts {nj} higher"
    if k["i_above"] == k["j_above"]:
        tail = f", {k['ties']} level" if k["ties"] else ""
        return f"{ni} vs {nj} split {k['i_above']} to {k['j_above']}{tail}"
    top, bot, cnt = (ni, nj, k["i_above"]) if k["i_above"] > k["j_above"] else (nj, ni, k["j_above"])
    s = f"{top} above {bot} in {cnt} of {n}{(' ' + noun) if noun else ''}"
    if k["ties"]:
        s += f" ({k['ties']} level)"
    return s


def _reversal_range(diffs: list[float], cells: list[dict], flipped: bool, unit) -> str:
    """Round 10 (E5): a gap range whose low end is negative ("by -6 to 21 points") reads oddly. When some bands go the other way the
    range is "by up to 21 points (6 points the other way in <band>)", naming each band that reverses (largest first, three at most).
    "" when no band reverses (the plain "by A to B" stays)."""
    pairs = list(zip(diffs, cells))
    pos = [d for d in diffs if d > 1e-9]
    neg = sorted(((d, c) for d, c in pairs if d < -1e-9), key=lambda x: x[0])
    if not pos or not neg:
        return ""
    def amt(x: float) -> str:
        return cr.fmt(x) + (" points" if is_pct(unit) else (" " + _unit_word(unit) if _unit_word(unit) else ""))
    parts = []
    for d, c in neg[:3]:
        band = str(c.get("band") or "").strip() or "one band"
        parts.append((amt(abs(d)) + " the other way in " + band) if not parts else (cr.fmt(abs(d)) + f" in {band}"))
    return f"by up to {amt(max(pos))} ({'; '.join(parts)})"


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
            rng = _reversal_range(diffs, [c for _, c in k["gaps"]], k["j_above"] > k["i_above"], unit) or rng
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
        txt = _order_phrase(ni, nj, k, "", reports=True)
        if lead_pair and (i, j) == tuple(lead_pair) and k["i_above"] != k["j_above"]:
            hi_first = k["i_above"] > k["j_above"]
            diffs = [(g if hi_first else -g, c) for g, c in k["gaps"] if (g > 0) == hi_first and g != 0]
            if diffs:
                lo = min(diffs, key=lambda x: x[0])
                hi = max(diffs, key=lambda x: x[0])
                if abs(lo[0] - hi[0]) < 1e-9:
                    who = " and ".join(dict.fromkeys(_label(c_, anchor) for d_, c_ in diffs if abs(d_ - lo[0]) < 1e-9))
                    txt += f" (gap of {diff_text(lo[0], unit)}, {who})"
                else:
                    txt += (f" (gap from {diff_text(lo[0], unit)}, {_label(lo[1], anchor)}, to {diff_text(hi[0], unit)}, "
                            f"{_label(hi[1], anchor)})")
        pair_txt.append(txt)
        pair_rec.append({"pair": [names[i], names[j]], "i_above": k["i_above"], "j_above": k["j_above"], "ties": k["ties"],
                         "n": k["n"], "text": txt})
    parts = []
    if sized_parts:
        parts.append("At the same size, " + "; ".join(sized_parts) + ".")
    # Round 8, C2: one report is no pattern. A count of "1 of 1" and a gap "from X to X" are noise, so with a single report
    # the all-size counts stay in the record (the order lints read them) and out of the line.
    if pair_txt and len({c["slug"] for c in all_cells}) > 1:
        parts.append(f"Across {len(all_cells)} report{'s' if len(all_cells) != 1 else ''}, mixing company sizes: " + "; ".join(pair_txt) + ".")
    noted_inline = " ".join(pair_txt)
    unmapped = list(dict.fromkeys((c["den_note"], c["name"]) for c in all_cells + [x for d_ in per.values() for x in d_["sized"]]
                                  if c.get("den_note") and f"{c['name']} ({c['den_note']})" not in noted_inline))
    notes = ""
    if parts and unmapped:
        by_note: dict = {}
        for note_, name_ in unmapped:
            by_note.setdefault(note_, []).append(name_)
        notes = " ".join(f"({n_}: {', '.join(dict.fromkeys(v_))})" for n_, v_ in by_note.items())
    core = " ".join(parts)
    if core and metric_label:
        core = f"{metric_label}: " + core
    line = (core + (" " + notes if notes else "")).strip()
    return {"line": line, "core": core, "notes": notes, "pairs": pair_rec, "sized": sized_rec, "all_n": len(all_cells), "per": per}


# --- the check itself ---------------------------------------------------------------------------------------------

def _lead_cells_pop(chart: dict, groups: list, rows: list[dict]) -> list[dict]:
    """The lead report cells exactly as drawn on a `pop` chart."""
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
    rec["line"] = pat["core"]
    rec["_notes"] = pat["notes"]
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
    rec["lead_slug"] = lcell.get("slug") or ""
    rec["agree"] = agree
    rec["verdict"] = "nothing_to_check" if others == 0 else ("seen" if agree else "in_none")
    if forced:
        extra = ""
        rec["verdict"] = "seen"                  # nothing fired: no claim is held back
    elif rec["verdict"] == "nothing_to_check":
        extra = _no_other_split(lead_row, names[:n_asked])
    elif rec["verdict"] == "in_none":
        # Round 10 (E5): with one other report the line already says "Reports disagree: ..."; no dangling second sentence.
        extra = ("" if others == 1 else f"None of the {others} other reports on file shows this order.")
    else:
        extra = ""
    rec["line"] = " ".join(x for x in (rec["line"], extra, rec.pop("_notes", "")) if x).strip()
    figs = []
    if rec["verdict"] != "seen" and not forced:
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


def _no_other_split(lead_row: dict, names: list[str]) -> str:
    """Round 21: the line says WHICH split no other report prints: the metric and the groups the pattern compares, by their printed
    labels ("No other report on file prints revenue growth for bootstrapped and equity-backed companies.")."""
    from . import figure_tokens as ft
    metric = ft.prose_name(lead_row.get("canonical_metric") or lead_row.get("metric") or "")
    groups = [_lc(n) for n in names if n and n.lower() != "all companies"]
    who = (", ".join(groups[:-1]) + " and " + groups[-1]) if len(groups) > 1 else (groups[0] if groups else "")
    if not metric or not who:
        return "No other report on file prints this split."
    return f"No other report on file prints {metric} for {who} companies."


def stat_key(r: dict) -> tuple:
    """Round 9 (D1): what a statistic MEANS, so two figures are compared like with like across reports. A quartile or decile is
    matched by its pulse level (`std.level`, direction-aware: on a lower-is-better metric a positional p25 is the good end and a
    printed "bottom quartile" is the bad end), never by its token. The median and the mean match only themselves."""
    return _key(fg.shift_level(r), fg.stat_of(r))


def _key(lv, st) -> tuple:
    return ("level", lv) if lv in ("elite", "strong", "weak", "lagging") else ("stat", st or "")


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

VERDICT_IN_LINE = "in_line"
VERDICT_BREAKS = "breaks_from"
VERDICT_NONE = "in_none"            # "not seen elsewhere": neither endpoint is in line with any other report
VERDICT_NOTHING = "nothing_to_check"


def _val_text(v, unit) -> str:
    t = str(v or "").strip()
    if not t:
        return ""
    if is_pct(unit):
        return t if t.endswith("%") else t + "%"
    w = _unit_word(unit)
    return f"{t} {w}".strip() if w and w not in t else t


def comparable_rows(lib, sh: dict, text: str) -> list[dict]:
    """Round 8, C3: other reports' figures that measure what a computed move measures: the same metric, statistic, unit,
    population and band (an adjacent band is allowed and labelled; all-sizes and band-context rows never stand in for a size
    band; another population, another industry segment or the same series never do). Newest data period first, one per
    publisher. The move's own two reports and their publisher are never used."""
    ends = {sh["from"].get("report_slug"), sh["to"].get("report_slug")}
    own = {str(x or "").strip().lower() for x in (sh["from"].get("source"), sh["to"].get("source"), sh.get("series"))} - {""}
    canon = fg.name_key(sh.get("canonical") or sh.get("metric") or "")
    move_band = str(sh.get("band") or "").strip()
    move_pop = sh.get("pop_std") or {}
    unit_sfx = cr.unit_suffix(sh.get("unit"))
    move_stat = _key(sh.get("level"), sh.get("stat_std"))
    try:
        res = fg.find_figures(lib, sh.get("canonical") or sh["metric"], band=move_band or None, all_editions=True, limit=400,
                              population_text=text)
    except Exception:
        return []
    cands: list[dict] = []
    for r in res.get("rows") or []:
        if r.get("report_slug") in ends or str(r.get("source") or "").strip().lower() in own:
            continue
        if r.get("match") not in ("exact", "adjacent_band") or r.get("match") == "related_metric":
            continue
        if fg.name_key(r.get("canonical_metric") or r.get("metric") or "") != canon:
            continue
        if cr._is_plan(r) or cr._num(r) is None or stat_key(r) != move_stat or cr.unit_suffix(fg.unit_of(r)) != unit_sfx:
            continue
        std = r.get("std") or {}
        if any(str(std.get(d_, "") or "") != str(move_pop.get(d_, "") or "") for d_ in fg.SELECT_DIMS):
            continue                                              # another population
        if r.get("band_context") or r.get("pop_context"):
            continue
        rb = str(r.get("band") or "").strip()
        if move_band and not is_all_band(move_band):
            if is_all_band(rb):
                continue                                          # all sizes never stands in for a size band
        elif not is_all_band(rb):
            continue                                              # an all-sizes move compares with all-sizes figures
        sg = str(r.get("segment") or "").strip()
        msg = str(sh.get("segment") or "").strip()
        if (sg and not fg.segment_is_all(sg) and sg.lower() not in cr._ALL_COMPANY_SEGMENTS and sg.lower() != msg.lower()
                and not any(std.get(d_) for d_ in fg.SELECT_DIMS) and not std.get("cohort")):
            continue                                              # an industry or other cut the move is not about
        cands.append(r)
    # Polish PR, item 7: the same window and older-edition rule as every other figure the answer shows. This lookup asks for
    # every edition (all_editions=True) and used to bound only by WINDOW_YEARS before the move's own newer period, so a 2023
    # figure from a 2024 edition reached "other reports print different figures" beside "Older data (before 2025) left out".
    # Now: a report's NEWEST edition counts while its period ends within the grace of the move's newer period; an older edition
    # counts only as the immediately prior edition, with an exact band, when the newest edition prints no exact figure
    # (fg.older_edition_exact_rows, the E7 rule), and is marked older_edition so the line says "(older edition)".
    ed = fg.report_editions(cands)
    newest: dict = {}
    for r in cands:
        f = fg._family(r)
        e = ed[r.get("report_slug") or r.get("report")]
        if f not in newest or e > newest[f]:
            newest[f] = e
    newest_rows = [r for r in cands if ed[r.get("report_slug") or r.get("report")] == newest[fg._family(r)]]
    anchor_m = fg.period_end_month(sh["to"].get("period"))
    if anchor_m is not None:
        recent = []
        for r in newest_rows:
            m = fg.period_end_month(r.get("data_period"))
            if m is None or anchor_m - m <= fg.NEWEST_EDITION_GRACE_MONTHS:
                recent.append(r)
        newest_rows = recent
    older = fg.older_edition_exact_rows(cands, newest_rows, ed, newest, move_band if move_band and not is_all_band(move_band) else "",
                                        list(lib.list_benchmark_reports()))
    out, seen_src = [], set()
    for r in sorted(newest_rows + older, key=lambda r: (-fg.period_year(r.get("data_period")), -fg._year_num(r.get("report_year")))):
        pub = str(r.get("source") or "")
        if pub in seen_src:
            continue
        seen_src.add(pub)
        out.append(r)
    return out


def _other_text(r: dict) -> str:
    b = tr._cell(r.get("band"))
    bd = tr.band_display(b) if b and not is_all_band(b) else "all sizes"
    adj = (", nearest printed band" if r.get("match") == "adjacent_band" else "") + (", older edition" if r.get("older_edition") else "")
    u = cr.unit_suffix(fg.unit_of(r)) or ""
    per = tr._cell(r.get("data_period"))
    return f"{report_name(r)} ({', '.join(x for x in (per, bd + adj, cr.fmt(cr._num(r)) + u) if x)})".replace("  ", " ")


def check_moves(lib, shifts: list[dict], text: str) -> dict | None:
    """A computed shift flagged as a large move is checked against other reports' figures for the same metric, statistic,
    population and band (round 8, C3). The move's NEWER value decides:
      in line (within the gap threshold of at least one other report)          -> "in_line"
      the older value is in line and the newer is not                            -> "breaks_from"
      neither is in line with any other report                                   -> "in_none" (not seen elsewhere)
      no other report prints this band                                           -> "nothing_to_check"
    The line names the move first. Only a "not seen elsewhere" move puts a figure on the recheck list, and only its newer figure."""
    big = [s for s in shifts if s.get("large_move")][:MAX_MOVES]
    if not big:
        return None
    pct = gap_threshold(lib)
    out_lines, figures, recs, cite_rows = [], [], [], []
    for sh in big:
        unit = sh.get("unit") or ""
        newer, older = fg.parse_value_num(sh["to"].get("value")), fg.parse_value_num(sh["from"].get("value"))
        others = comparable_rows(lib, sh, text)
        if newer is None or older is None:
            others = []
        near = [r for r in others if not fires(newer, cr._num(r), unit, pct)]
        near_old = [r for r in others if not fires(older, cr._num(r), unit, pct)]
        who = sh.get("series") or sh["from"].get("source") or ""
        bd = tr.band_display(sh["band"]) if str(sh.get("band") or "").strip() else "all sizes"
        stat = fg.level_words(sh.get("stat_std") or sh.get("statistic"), sh.get("level") or "",
                              fg.metric_direction(str(sh.get("canonical") or sh.get("metric") or ""))).lower()
        head = (f"{who}{chr(39) if who.endswith('s') else chr(39) + 's'} {bd} {stat} {'rose' if (sh.get('delta') or 0) > 0 else 'fell'} from {_val_text(sh['from'].get('value'), unit)} to "
                f"{_val_text(sh['to'].get('value'), unit)} ({sh['from'].get('period')} to {sh['to'].get('period')})").replace("  ", " ")
        if not others:
            verdict = VERDICT_NOTHING
            line = head + "; no other report on file prints this band."
            shown: list[dict] = []
        elif near:
            verdict, shown = VERDICT_IN_LINE, near[:2]
            line = head + "; the newer figure is in line with " + "; ".join(_other_text(r) for r in shown) + "."
        elif near_old:
            verdict, shown = VERDICT_BREAKS, others[:2]
            line = head + "; other reports print different figures: " + "; ".join(_other_text(r) for r in shown) + "."
        else:
            verdict, shown = VERDICT_NONE, others[:2]
            line = head + "; the newer figure is not seen elsewhere (" + "; ".join(_other_text(r) for r in shown) + ")."
        mv_cites = list(shown)
        for end in ("from", "to"):
            e = sh[end]
            if e.get("report_slug"):
                mv_cites.append({"report_slug": e["report_slug"], "source": e.get("source", ""), "report": e.get("report", ""),
                                  "report_year": e.get("year", ""), "report_named": bool(e.get("report_named"))})
        cite_rows.extend(mv_cites)
        recs.append({"metric": sh["metric"], "band": sh["band"], "verdict": verdict, "line": line, "cite_rows": mv_cites})
        out_lines.append(line)
        if verdict == VERDICT_NONE:
            e = sh["to"]
            if e.get("figure_key"):
                figures.append({"report_slug": e.get("report_slug", ""), "figure_key": str(e["figure_key"]), "value": str(e.get("value", "")),
                                "page": str(e.get("page", "")), "metric": sh["metric"], "band": sh["band"], "segment": sh.get("segment", ""),
                                "report": f"{e.get('source', '')} {e.get('year', '')}".strip(), "trigger": "move", "check_line": line})
    flagged = [r for r in recs if r["verdict"] != VERDICT_IN_LINE]
    return {"trigger": "move", "moves": recs, "line": " ".join(dict.fromkeys(out_lines)), "figures": figures, "cite_rows": cite_rows,
            "verdict": "seen" if not flagged else flagged[0]["verdict"]}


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
        lines.append("A computed change is a large move. " + rec["line"])
        held = [m for m in rec.get("moves") or [] if m.get("verdict") in (VERDICT_NONE, VERDICT_BREAKS)]
        if held:
            lines.append("Do not present a move that is not seen elsewhere, or that breaks from other reports, as a finding: give the figures, "
                         "the periods and the report, and say it is not seen elsewhere or that the newer figure breaks from the others.")
    return " ".join(lines)


def render_line(rec: dict, cite, rows: list[dict], only: set | None = None, skip: set | None = None) -> str:
    """The code-built, cited line that goes under the chart (a gap's pattern line) or under the shift chart (a move). `cite(row)`
    gives a report's [n]; a report it cannot cite adds no marker. A move record prints one short sentence per move (at most
    MAX_MOVES), each with the markers of the reports it names, on its own line."""
    if not rec or not rec.get("line"):
        return ""
    from . import page_tags as _pt
    if rec.get("trigger") == "move" and rec.get("moves"):
        out = []
        for mv in rec["moves"][:MAX_MOVES]:
            if (only is not None and mv.get("verdict") not in only) or (skip and mv.get("verdict") in skip):
                continue
            use, set_text = _pt.line_scope(cite)
            marks = []
            for r in mv.get("cite_rows") or []:
                n = use(r) if cite else None
                if n and f"[{n}]" not in marks:
                    marks.append(f"[{n}]")
            line_ = mv["line"] + ((" " + " ".join(marks)) if marks else "")
            set_text(line_)
            out.append(line_)
        return "\n\n".join(out)
    use, set_text = _pt.line_scope(cite)
    marks = []
    for r in list(rec.get("cited_rows") or []) + list(rec.get("cite_rows") or []):
        n = use(r) if cite else None
        if n and f"[{n}]" not in marks:
            marks.append(f"[{n}]")
    line_ = rec["line"] + ((" " + " ".join(marks)) if marks else "")
    set_text(line_)
    return line_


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
    def _clean(d: dict) -> dict:
        o = {k: v for k, v in d.items() if k not in skip and k != "move"}
        if o.get("moves"):
            o["moves"] = [{k: v for k, v in m.items() if k not in skip} for m in o["moves"]]
        return o
    out = _clean(rec)
    if rec.get("move"):
        out["move"] = _clean(rec["move"])
    return out


# --- lints (A3): flag-only here, repair triggers in answer_repair ---------------------------------------------------

PHRASE_FINDING = "gap or move stated as a finding without its pattern line"
PHRASE_FINDING_BACKED = "gap stated as a finding; the pattern line's counts back it"     # flag only, never a repair trigger
PHRASE_ORDER = "order claimed that the pairwise counts do not support"
_ALIASES = {
    "VC": r"vc(?:-backed)?|venture(?:[- ]backed)?",
    "PE": r"pe(?:-backed)?|pe\s*/\s*control|private equity(?:[- ]backed)?",
    "Bootstrapped": r"bootstrapped|independent",
    "Equity-backed": r"equity[- ]backed|investor[- ]backed",
    "Public": r"public(?: companies)?",
    "AI-native": r"ai[- ]native",
    "Other SaaS": r"other (?:b2b\s+)?saas|non-ai|other compan(?:y|ies)",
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


_UNIVERSAL = re.compile(r"\b(?:in\s+)?(?:every|each|all|always)\b|\bwithout exception\b|\bacross the board\b", re.I)


def authoritative_full(rec: dict, a: str, b: str) -> tuple[int, int, int] | None:
    """(a_above, b_above, ties) from the same counts authoritative_counts reads."""
    def collect(items):
        ai = bi = ti = 0
        found = False
        for p in items:
            x, y = p["pair"]
            if {x, y} != {a, b}:
                continue
            found = True
            ti += p.get("ties", 0)
            if x == a:
                ai, bi = ai + p["i_above"], bi + p["j_above"]
            else:
                ai, bi = ai + p["j_above"], bi + p["i_above"]
        return (ai, bi, ti) if found else None
    return collect(rec.get("sized") or []) or collect(rec.get("pairs") or [])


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
            (_, g1), (_, g2) = pos[0], pos[1]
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
                # Round 8, C6: "in every size band", "always", "all" over a count below n of n is not what the counts show.
                full = authoritative_full(rec, claim[0], claim[1])
                if full is not None and _UNIVERSAL.search(sent) and (full[1] > 0 or full[2] > 0):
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
    # Round 10 (E1): the flag is a repair trigger only when nothing else backs the gap. When the code-built pattern line's own counts
    # show the lead order holding in more than one comparison, that line (printed under the chart) already carries the evidence, so the
    # sentence is flag-only (a different phrase, not in answer_repair.TRIGGER_PHRASES) and no repair or retry is spent on it.
    ai = bi = ti = 0
    for p_ in rec.get("sized") or []:                       # other reports' same-size counts only: the lead report never backs itself
        if p_.get("slug") == rec.get("lead_slug") or {p_["pair"][0], p_["pair"][1]} != {a, b}:
            continue
        x_above, y_above = (p_["i_above"], p_["j_above"]) if p_["pair"][0] == a else (p_["j_above"], p_["i_above"])
        ai, bi, ti = ai + x_above, bi + y_above, ti + p_.get("ties", 0)
    backed = ai > bi and (ai + bi + ti) >= 2
    phrase = PHRASE_FINDING_BACKED if backed else PHRASE_FINDING
    out = []
    for n, sent in enumerate(_prose_sents(text)):
        if n > 2:
            break
        if ra.search(sent) and rb.search(sent) and (_UP.search(sent) or _DOWN.search(sent) or re.search(r"\bgap\b|\bthan\b", sent, re.I)) \
                and not _HEDGE.search(sent):
            out.append({"phrase": phrase, "snippet": sent[:200], "pattern": rec.get("line", "")})
    return out


# --- one-time cleanup of recheck rows the old rules made (round 8, C5) --------------------------------------------------------

CLEANUP_FLAG = "recheck_cleanup_done"
CLEANUP_LOG = "recheck_cleanup_json"
CLEANUP9_FLAG = "recheck_cleanup_r9_done"     # round 9 (D10): the same cleanup again, after the like-for-like statistic fix (D1)
CLEANUP9_LOG = "recheck_cleanup_r9_json"


def _figure_row(lib, slug: str, row_no: int, metric: str, band: str) -> dict | None:
    b = lib.conn.execute("SELECT id FROM benchmark_figures WHERE report_slug = ? AND row_no = ?", (slug, row_no)).fetchone()
    if not b:
        return None
    try:
        res = fg.find_figures(lib, metric, band=band or None, all_editions=True, limit=800)
    except Exception:
        return None
    return next((r for r in res.get("rows") or [] if str(r.get("figure_key")) == str(b["id"]) or str(r.get("figure_key")) == str(b[0])), None)


def _move_reason(lib, rc: dict, turn_text: str) -> str:
    """Why a "move" recheck row no longer qualifies under C3 and C4, or "" when it still does (or cannot be told)."""
    f = _figure_row(lib, rc["report_slug"], rc["row_no"], rc["metric"], rc["band"])
    if f is None:
        return ""
    std = f.get("std") or {}
    sg = str(f.get("segment") or "").strip()
    if (sg and not fg.segment_is_all(sg) and sg.lower() not in cr._ALL_COMPANY_SEGMENTS and not any(std.get(d_) for d_ in fg.SELECT_DIMS)
            and not std.get("cohort") and turn_text and not fg._segment_named(f, turn_text)):
        return "a segment the question did not ask about (it never reached the answer)"
    synth = {"canonical": f.get("canonical_metric") or (std.get("metric") or ""), "metric": f.get("metric"), "band": f.get("band") or "",
             "segment": f.get("segment") or "", "stat_std": fg.stat_of(f), "level": fg.shift_level(f), "unit": fg.unit_of(f),
             "pop_std": {d_: std.get(d_, "") for d_ in fg.SELECT_DIMS}, "series": f.get("series") or f.get("source"),
             "from": {"report_slug": None, "source": f.get("source")}, "to": {"report_slug": f.get("report_slug"), "source": f.get("source"),
                                                                              "period": f.get("data_period")}}
    # a newer figure of the same series, band and statistic exists: this row is an older endpoint, never the newer figure
    try:
        res = fg.find_figures(lib, synth["canonical"] or synth["metric"], band=(f.get("band") or None), all_editions=True, limit=800)
    except Exception:
        return ""
    mine = fg.period_year(f.get("data_period"))
    for r in res.get("rows") or []:
        if (str(r.get("source") or "").lower() == str(f.get("source") or "").lower() and r.get("report_slug") != f.get("report_slug")
                and fg.stat_of(r) == fg.stat_of(f) and str(r.get("band") or "") == str(f.get("band") or "")
                and str(r.get("segment") or "") == str(f.get("segment") or "") and fg.period_year(r.get("data_period")) > mine >= 0):
            return "the older endpoint of its move; only the newer figure is rechecked"
    try:
        others = comparable_rows(lib, synth, turn_text)
    except Exception:
        return ""
    v = cr._num(f)
    if v is None:
        return ""
    pct = gap_threshold(lib)
    if not others:
        return "no other report prints this band, so there was nothing to check"
    if any(not fires(v, cr._num(r), fg.unit_of(f), pct) for r in others):
        return "the newer figure is in line with another report"
    return ""


def _gap_reason(lib, rc: dict, turn_text: str, replan) -> str:
    """A "gap" row: the turn is planned again under the current rules; the row goes only when that plan ran the same kind of
    check and no longer lists this figure."""
    if not turn_text:
        return ""
    try:
        ps = replan(lib, turn_text)
    except Exception:
        return ""
    rec = getattr(ps, "corroboration", None) or {}
    if rec.get("trigger") not in ("gap", "context") and not rec.get("figures"):
        return ""
    if rec.get("trigger") != "gap":
        return ""
    b = lib.conn.execute("SELECT id FROM benchmark_figures WHERE report_slug = ? AND row_no = ?", (rc["report_slug"], rc["row_no"])).fetchone()
    keys = {str(x.get("figure_key")) for x in rec.get("figures") or []}
    if b and str(b["id"]) not in keys:
        return "the gap is now seen in other reports" if rec.get("verdict") == "seen" else "the check no longer lists this figure"
    return ""


def _default_replan(lib, question: str):
    from . import agent, benchmark_prestep as bp

    def _nosplit():
        raise RuntimeError("no model call during the recheck cleanup")
    st = agent.EFFORT_SETTINGS["standard"]
    return bp.plan_turn(lib, question, tier="standard", settings=st, model=st["model"], remaining_usd=None, client_factory=_nosplit)


def cleanup_rechecks(lib, replan=None, force: bool = False, flag: str = CLEANUP_FLAG, log: str = CLEANUP_LOG) -> dict:
    """Run ONCE (behind the `recheck_cleanup_done` setting): re-evaluate every unchecked "Figures to recheck" row under the
    round 8 rules (C3: like with like, the newer figure only; C4: only what reaches the answer) and remove the ones that no
    longer qualify. A checked row is never touched. Each removal is recorded (figure, reason, date) in `recheck_cleanup_json`;
    nothing changes quietly. A row the code cannot judge (a gap row whose turn cannot be planned again) is kept."""
    from datetime import datetime, timezone
    import json
    if not force and lib.get_setting(flag):
        return {"ran": False, "removed": [], "kept": 0}
    replan = replan or _default_replan
    removed, kept = [], 0
    for rc in lib.list_figure_rechecks():
        if rc["checked_at"] or rc["gone"]:
            continue
        qs = [lib.conn.execute("SELECT question FROM ask_questions WHERE id = ?", (t,)).fetchone() for t in (rc["turn_ids"] or [])[-1:]]
        text = (qs[0]["question"] if qs and qs[0] else "") or ""
        trig = [t for t in str(rc["triggers"] or "").split(",") if t]
        reasons = []
        for t in trig:
            reasons.append(_move_reason(lib, rc, text) if t == "move" else _gap_reason(lib, rc, text, replan) if t == "gap" else "")
        if trig and all(reasons):
            if lib.delete_figure_recheck(rc["id"]):
                removed.append({"id": rc["id"], "report_slug": rc["report_slug"], "row_no": rc["row_no"], "metric": rc["metric"], "band": rc["band"],
                                "segment": rc["segment"], "value": rc["value"], "triggers": rc["triggers"], "reason": "; ".join(dict.fromkeys(reasons)),
                                "date": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        else:
            kept += 1
    lib.set_setting(log, json.dumps(removed))
    lib.set_setting(flag, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return {"ran": True, "removed": removed, "kept": kept}
