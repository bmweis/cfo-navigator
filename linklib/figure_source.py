"""Figure-to-source check, with code repair (round 11, 2026-12-17; turns 235 to 238).

`citation_check` confirms a marker exists and that a source carries SOME figure of its sentence. It never asks whether the marker's
report is the report the sentence names, or whether a named report carries a marker at all. Turns 236 to 238 shipped five markers
on the wrong report ("KeyBanc's 24%" under Mostly Metrics, ChartMogul's 84.0% under Emergence, Emergence 2024's 20 months under a
High Alpha digest, Benchmarkit's ACV figures under High Alpha) and one named clause with none.

For every model-written sentence (code-written lines are not in the draft yet, and the admin-written "how they differ" text is
skipped) this module:

  1. finds each metric value (a %, an x, months; a range "28-37 months" or "21 to 37 months" is two values) and skips years,
     periods, bands, counts, n values and derived differences ("18 points", "down 45 percent", "9 mo shorter");
  2. finds each report the sentence names, by provider, provider plus year, or display name. A year resolves an edition only when
     exactly one source edition matches it by report year or data year;
  3. decides which source HOLDS each figure (the stored rows of that report carry the value, same unit, within 0.05; articles and
     digests hold nothing for this check);
  4. repairs only when unambiguous: swap a marker that is not the named report's for the one that holds the figure, add the marker
     of a named report that carries none, add the marker of the unique source that holds a figure the sentence cites nowhere, and
     remove a stray marker only when another marker already covers its figures. Every change is returned so the turn's record
     shows it;
  5. flags what it could not resolve ("figure not in its cited report", a repair trigger), and two flag-only cases: "range mixes
     bands" (a range whose ends come from two bands of one report) and "population word not on the row" ("equity-backed" on a
     figure whose row carries another ownership or none).

A $ amount is not checked: a stored row carries no dollar family and its scale varies ($K, $M), so a $ figure could produce a false
repair. Nothing here calls a model.
"""
from __future__ import annotations

import re

from .citation_check import _MARK, _SENT_END, fam_of, row_carry

_ABBREV = re.compile(r"\b(?:vs|e\.g|i\.e|approx|incl|est)\.(?:\[\d{1,3}\])*\s*$", re.I)

_NUM = r"\d+(?:\.\d+)?"
_UNIT = r"(%|percent\b|x\b|[- ]?months?\b|\s?mo\b)"
_RANGE = re.compile(rf"(?<![\w.$\[])({_NUM})\s*(?:\u2013|-|\bto\b|\band\b)\s*({_NUM})\s?{_UNIT}", re.I)
_ONE = re.compile(rf"(?<![\w.$\[])({_NUM})\s?{_UNIT}", re.I)
_SPLIT = re.compile(r"(?<=[.!?\]])(\s+)(?=[A-Z0-9$\"'(])")
_BOUNDARY = re.compile(r";|\u2014|\s\u2013\s|,\s+(?:while|where|though|but|whereas)\s|\s+versus\s", re.I)
_YEAR = re.compile(r"\b(20\d\d)\b")
_CONTRAST = re.compile(r"(?:unlike|than|versus|vs\.?|against|compared (?:with|to)|rather than|instead of)\s+(?:the\s+)?$", re.I)
_DERIVED_BEFORE = re.compile(r"\b(?:down|up|within|dropped|fell|declined|increased|decreased|rose|improved|worsened|gap of|difference of)\s+(?:about\s+|roughly\s+|nearly\s+)?$", re.I)
_DERIVED_AFTER = re.compile(
    r"^\s*(?:percent\s+)?(?:drop|decline|decrease|increase|jump|rise|reduction|improvement|gain|fall|shorter|longer|faster|slower|"
    r"higher|lower|better|worse|difference|gap|more|less)\b", re.I)
_CORP = frozenset({"capital", "ventures", "partners", "markets", "group", "research", "labs", "co", "inc", "advisors", "equity"})
_GENERIC = frozenset({"report", "survey", "benchmarks", "benchmark", "the", "state", "saas", "global", "annual", "enterprise", "private", "public"})
_POP = re.compile(r"\b(equity[- ]backed|vc[- ]backed|venture[- ]backed|pe[- ]backed|private[- ]equity[- ]backed|bootstrapped)\b", re.I)
_NEG = re.compile(r"(?:\bnot|n't|\bno|rather than|instead of|isn't|aren't)\s+(?:\w+\s+){0,2}$", re.I)
FLAG_FIG = "figure not in its cited report"
FLAG_RANGE = "range mixes bands"
FLAG_POP = "population word not on the row"
FLAG_DIFF = "figure differs from the report's row"                      # round 12, G1d
FLAG_COMP = "companion figure stated as the asked metric"                  # round 12, G2
_BAND_RX = re.compile(r"(?:(?:above|over|under|below|more than|less than|greater than)\s+|[<>]\s?)?\$\d[\d.,]*\s?[KMB]?"
                      r"(?:\s?(?:to|-|\u2013)\s?\$?\d[\d.,]*\s?[KMB]?)?", re.I)


def _row_differs(f: dict, S: set, sources: dict, ctx, clean: str) -> str:
    """The stored value when the named report holds exactly one row of the sentence's metric for the stated band (and period, when the
    sentence names one) and that row's value is not the figure; else ''. Code never rewrites the number; a repair is given this value."""
    from . import figures as fg
    bands = [pb for pb in (fg.parse_band(m.group(0)) for m in _BAND_RX.finditer(clean)) if pb]
    if not bands or not ctx or not ctx.get("ids"):
        return ""
    low = clean.lower()
    for n in S:
        s = sources.get(n)
        if not s or not s["figure"]:
            continue
        rows = [r for r in s["rows"] if row_ident(r) in ctx["ids"] and row_carry(r) and row_carry(r)[1] in (f["fam"], "*")]
        rows = [r for r in rows if (lambda pb: pb and any(pb["lo"] == b["lo"] and pb["hi"] == b["hi"] for b in bands))(fg.parse_band(r.get("band")))]
        per = [r for r in rows if str(r.get("data_period") or "").strip() and str(r.get("data_period")).lower() in low]
        rows = per or rows
        vals = {row_carry(r)[0] for r in rows}
        if len(rows) >= 1 and len(vals) == 1 and abs(next(iter(vals)) - f["v"]) > 0.05:
            v = next(iter(vals))
            return f"{v:g}"
    return ""
_ACV = re.compile(r"\bACV\b")
_LINE_TERMS = {"sm": ("s&m", "sales and marketing", "sales & marketing"), "rd": ("r&d", "research and development"),
               "ga": ("g&a", "general and administrative"), "cs": ("customer success",), "opex": ("opex", "operating expenses")}


# --- round 12, G1a: a figure is held only by a row of the metric the sentence is about ---------------------------------------

def row_ident(r: dict) -> str:
    """A stable key for the metric a stored row is about: an expense line ("line:sm") or the canonical metric name."""
    from . import figures as fg
    try:
        line = fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or "")
    except Exception:
        line = ""
    if line:
        return "line:" + line
    m = (r.get("std") or {}).get("metric") or r.get("metric") or ""
    return "m:" + " ".join(sorted(fg.name_key(m))) if m else ""


def ident_terms(r: dict) -> list[str]:
    """Words a sentence may use for the row's metric (lowercase): the line labels, the canonical name, its parenthetical
    alternatives ("NRR / NDR"), the raw stored name."""
    ident = row_ident(r)
    if ident.startswith("line:"):
        return list(_LINE_TERMS.get(ident[5:], ()))
    out: list[str] = []
    for nm in ((r.get("std") or {}).get("metric"), r.get("metric")):
        nm = " ".join(str(nm or "").split())
        if not nm:
            continue
        base = re.sub(r"\s*\(.*?\)", "", nm).strip()
        out.append(re.sub(r"\s*-\s*total$", "", base, flags=re.I).lower())
        for par in re.findall(r"\(([^)]*)\)", nm):
            out += [x.strip().lower() for x in par.split("/")]
    return [t for t in dict.fromkeys(out) if len(t) >= 3]


def ident_for_name(lib, name: str) -> str:
    """The row_ident an asked metric name resolves to ("" when it does not)."""
    from . import figures as fg
    try:
        line = fg.expense_line_of(name or "", "percent of revenue", "percent")      # a name has no denominator: read it as the percent form
        if line:
            return "line:" + line
        res = fg.resolve_metric(lib, name)
        if len(res) == 1:
            return "m:" + " ".join(sorted(fg.name_key(res[0]["canonical"])))
    except Exception:
        pass
    return ""


# --- sources ---------------------------------------------------------------------------------------------------------------

def _years(rows: list[dict], report_year) -> set[int]:
    out: set[int] = set()
    for y in [report_year] + [r.get("report_year") for r in rows]:
        try:
            if y:
                out.add(int(str(y)[:4]))
        except ValueError:
            pass
    for r in rows:
        dp = str(r.get("data_period") or "")
        out.update(int(m) for m in _YEAR.findall(dp))
        for m in re.findall(r"\b(?:CY|FY)[- ]?(\d\d)\b", dp, re.I):
            out.add(2000 + int(m))
    return out


def _aliases(spec: dict) -> list[str]:
    rows = spec.get("rows") or []
    r0 = rows[0] if rows else {}
    names = [spec.get("title") or "", r0.get("report") if r0.get("report_named") else "", r0.get("short_name") or "", r0.get("source") or ""]
    out: list[str] = []
    for nm in names:
        nm = re.sub(r"\s*\(\d{4}\)\s*$", "", " ".join(str(nm or "").split())).strip()
        if len(nm) >= 4 and nm.lower() not in _GENERIC and nm not in out:
            out.append(nm)
    src = " ".join(str(r0.get("source") or "").split())
    parts = src.split()
    if len(parts) >= 2:
        first = parts[0]
        # "KeyBanc Capital Markets" is called "KeyBanc"; "Mostly Metrics" is never called "Mostly" (an ordinary word)
        distinctive = bool(re.search(r"[a-z][A-Z]", first)) or (first.isupper() and len(first) >= 4) or parts[1].lower() in _CORP
        if len(first) >= 5 and first.lower() not in _GENERIC and distinctive and first not in out:
            out.append(first)
    return out


def make_sources(specs: list[dict]) -> dict[int, dict]:
    """{n: source}. A spec is {n, figure, rows, title?, text_nums?}. A figure source holds the carries of its stored rows; any
    other source (an article, a digest) holds nothing here, only `text_nums` for the "is it cited at all" test."""
    out: dict[int, dict] = {}
    for sp in specs or []:
        n = int(sp["n"])
        rows = list(sp.get("rows") or []) if sp.get("figure") else []
        carry = {c for c in (row_carry(r) for r in rows) if c}
        out[n] = {"n": n, "figure": bool(sp.get("figure")), "rows": rows, "carry": carry,
                  "aliases": _aliases(sp) if sp.get("figure") else [], "years": _years(rows, sp.get("report_year")) if rows else set(),
                  "text_nums": set(sp.get("text_nums") or ())}
    return out


def _holds(src: dict, fig: dict, ctx: dict | None = None) -> bool:
    """The source's stored rows carry the figure. With a context (round 12, G1a) only rows of the metric the sentence is about count, and
    an ACV-banded sentence is held only by an ACV-banded row."""
    if not ctx:
        return any((f == fig["fam"] or f == "*") and abs(v - fig["v"]) <= 0.05 + 1e-9 for v, f in src["carry"])
    for r in src["rows"]:
        c = row_carry(r)
        if not c or not ((c[1] == fig["fam"] or c[1] == "*") and abs(c[0] - fig["v"]) <= 0.05 + 1e-9):
            continue
        if ctx.get("ids") and row_ident(r) not in ctx["ids"]:
            continue
        if ctx.get("acv") and not ("acv" in str(r.get("band_basis") or "").lower() or (r.get("std") or {}).get("deal_size")):
            continue
        return True
    return False


def _text_has(src: dict, fig: dict) -> bool:
    return any(abs(v - fig["v"]) <= 0.05 + 1e-9 for v, _ in src["text_nums"])


# --- sentence parsing --------------------------------------------------------------------------------------------------------

def _split_marks(sent: str) -> tuple[str, list[list]]:
    clean, marks, last = [], [], 0
    pos = 0
    for m in _MARK.finditer(sent):
        clean.append(sent[last:m.start()])
        pos += m.start() - last
        marks.append([pos, int(m.group(1)), len(marks)])
        last = m.end()
    clean.append(sent[last:])
    return "".join(clean), marks


def _render(clean: str, marks: list[list]) -> str:
    out, last = [], 0
    for pos, n, _o in sorted(marks, key=lambda m: (m[0], m[2])):
        out.append(clean[last:pos] + f"[{n}]")
        last = pos
    out.append(clean[last:])
    return "".join(out)


def _figures(clean: str) -> list[dict]:
    figs: list[dict] = []
    taken: list[tuple[int, int]] = []
    for rx, ranged in ((_RANGE, True), (_ONE, False)):
        for m in rx.finditer(clean):
            if any(m.start() < b and a < m.end() for a, b in taken):
                continue
            before, after = clean[max(0, m.start() - 24):m.start()], clean[m.end():m.end() + 24]
            if _DERIVED_BEFORE.search(before) or _DERIVED_AFTER.search(after):
                continue
            unit = m.group(m.lastindex)
            fam = fam_of(unit)
            if not fam:
                continue
            taken.append((m.start(), m.end()))
            vals = [m.group(1), m.group(2)] if ranged else [m.group(1)]
            for i, v in enumerate(vals):
                figs.append({"v": round(float(v), 1), "fam": fam, "start": m.start(), "end": m.end(), "range": ranged,
                             "label": f"{v}{'%' if fam == '%' else ' ' + unit.strip()}", "rid": (m.start() if ranged else None)})
    figs.sort(key=lambda f: (f["start"], f["v"]))
    return figs


def _segments(clean: str) -> list[tuple[int, int]]:
    out, a = [], 0
    for m in _BOUNDARY.finditer(clean):
        out.append((a, m.start()))
        a = m.end()
    out.append((a, len(clean)))
    return out


def _seg_of(segs: list[tuple[int, int]], pos: int) -> int:
    for i, (a, b) in enumerate(segs):
        if a <= pos <= b:
            return i
    return len(segs) - 1


def _mentions(clean: str, sources: dict[int, dict]) -> list[dict]:
    cands: list[dict] = []
    by_alias: dict[str, set] = {}
    for s in sources.values():
        for al in s["aliases"]:
            by_alias.setdefault(al, set()).add(s["n"])
    for al, ns in by_alias.items():
        rx = re.compile(r"(?<![\w])" + re.escape(al).replace(r"\ ", r"\s+") + r"(?![\w])", re.I)
        for m in rx.finditer(clean):
            cands.append({"start": m.start(), "end": m.end(), "S": set(ns), "alias": al})
    cands.sort(key=lambda c: (-(c["end"] - c["start"]), c["start"]))
    kept: list[dict] = []
    for c in cands:
        dup = next((k for k in kept if k["start"] == c["start"] and k["end"] == c["end"]), None)
        if dup:
            dup["S"] |= c["S"]
        elif not any(c["start"] < k["end"] and k["start"] < c["end"] for k in kept):
            kept.append(c)
    kept.sort(key=lambda c: c["start"])
    for c in kept:
        if len(c["S"]) > 1:
            tail = clean[c["end"]:c["end"] + 30]
            cut = re.search(r";|\.\s", tail)
            tail = tail[:cut.start()] if cut else tail
            y = _YEAR.search(tail) or re.search(r"\b(20\d\d)\s+$", clean[max(0, c["start"] - 8):c["start"]])
            if y:
                yr = int(y.group(1))
                narrowed = {n for n in c["S"] if yr in sources[n]["years"]}
                if narrowed:
                    c["S"] = narrowed
    return kept


def _owner(fig: dict, ments: list[dict], segs: list[tuple[int, int]]):
    sg = _seg_of(segs, fig["start"])
    here = [m for m in ments if _seg_of(segs, m["start"]) == sg]
    pool = here or ments
    before = [m for m in pool if m["end"] <= fig["start"]]
    if before:
        return max(before, key=lambda m: m["end"])
    if here:
        after = [m for m in here if m["start"] >= fig["end"]]
        if after:
            return min(after, key=lambda m: m["start"])
    return None


def _norm_band(b) -> str:
    return re.sub(r"[\s$]", "", str(b or "")).lower().replace("million", "m").replace("-", "\u2013")


# --- the check ---------------------------------------------------------------------------------------------------------------

def _check_sentence(sent: str, sources: dict[int, dict], pinned, asked_ids: set | None = None, comp_ids: set | None = None
                    ) -> tuple[str, list[dict], list[dict]]:
    clean, marks = _split_marks(sent)
    figs = _figures(clean)
    ments = _mentions(clean, sources)
    if not ments and not figs:
        return sent, [], []
    mark_nums = {m[1] for m in marks}
    if pinned and any(rx.search(clean) and (mark_nums & nums) for rx, nums in pinned):
        return sent, [], []
    segs = _segments(clean)
    tail_ok = lambda p: not re.search(r"[A-Za-z0-9%]", clean[p:])          # noqa: E731  only closing punctuation follows
    figsrc = [s for s in sources.values() if s["figure"]]
    changes: list[dict] = []
    # round 12, G1a: the metric the sentence is about decides which rows can hold its figures
    low_clean = clean.lower()
    named: set = set()
    for s_ in figsrc:
        for r_ in s_["rows"]:
            idn = row_ident(r_)
            if idn and idn not in named and any(re.search(r"(?<![\w&])" + re.escape(t) + r"(?![\w&])", low_clean) for t in ident_terms(r_)):
                named.add(idn)
    has_acv = any("acv" in str(r_.get("band_basis") or "").lower() or (r_.get("std") or {}).get("deal_size")
                  for s_ in figsrc for r_ in s_["rows"])               # fail open: no ACV-banded row sent, so the cue cannot be tested
    ctx = {"ids": named or (set(asked_ids) if asked_ids else None), "acv": bool(_ACV.search(clean)) and has_acv}
    if not ctx["ids"] and not ctx["acv"]:
        ctx = None
    holds = lambda src, fig: _holds(src, fig, ctx)                      # noqa: E731

    for f in figs:
        f["owner"] = _owner(f, ments, segs)
        f["seg"] = _seg_of(segs, f["start"])
        f["S"] = f["owner"]["S"] if f["owner"] else None
        f["holders_all"] = {s["n"] for s in figsrc if holds(s, f)}
        f["H"] = ({n for n in f["S"] if n in sources and holds(sources[n], f)} if f["S"] is not None else set(f["holders_all"]))

    def scope(mk) -> int | None:
        return None if tail_ok(mk[0]) else _seg_of(segs, max(mk[0] - 1, 0))      # None: an end marker, covers the sentence

    def in_scope(mk, f) -> bool:
        sc = scope(mk)
        return sc is None or sc == f["seg"]

    def covered(f, cur) -> bool:
        return any(in_scope(mk, f) and mk[1] in sources and holds(sources[mk[1]], f) and (f["S"] is None or mk[1] in f["S"]) for mk in cur)

    def stray(mk) -> bool:
        sc = scope(mk)
        scoped_f = [f for f in figs if sc is None or f["seg"] == sc]
        if sc is not None:
            # a marker in the middle of a sentence belongs to the figures just before it, back to the previous marker: a named report
            # elsewhere in the clause does not make it the right one (turn 238: "Emergence 2024's ... 20 months[5]")
            seg_a = segs[sc][0]
            prev = max([m[0] for m in cur if m is not mk and m[0] < mk[0] and m[0] >= seg_a] or [seg_a])
            local = [f for f in figs if f["seg"] == sc and prev <= f["start"] and f["end"] <= mk[0]]
            if local:
                s_ = sources.get(mk[1])
                if s_ and s_["figure"]:
                    return not any(holds(s_, f) and (f["S"] is None or mk[1] in f["S"]) for f in local)
                return not any(f["S"] is None and s_ and _text_has(s_, f) for f in local)
        named = set()
        for m in ments:
            if sc is None or _seg_of(segs, m["start"]) == sc:
                named |= m["S"]
        if mk[1] in named:
            return False
        s = sources.get(mk[1])
        if s and s["figure"] and any(holds(s, f) and (f["S"] is None or mk[1] in f["S"]) for f in scoped_f):
            return False
        if s and not s["figure"] and any(f["S"] is None and _text_has(s, f) for f in scoped_f):
            return False                # an article or digest that states a figure no report is named for stays cited
        return bool(figs or ments)

    cur = [list(m) for m in marks]
    # which figures still need a marker, and which source holds each
    need: list[dict] = []
    for f in figs:
        if covered(f, cur):
            continue
        if f["S"] is not None and len(f["H"]) == 1:
            need.append(dict(f, target=next(iter(f["H"]))))
        elif f["S"] is None and len(f["H"]) == 1:
            in_sc = [mk for mk in cur if in_scope(mk, f)]
            if not in_sc or all(stray(mk) for mk in in_sc):
                need.append(dict(f, target=next(iter(f["H"]))))
    strays = [mk for mk in cur if stray(mk)]

    def record(action, frm, to, why, fig=None, name=None):
        changes.append({"action": action, "from": sorted(frm), "to": sorted(to), "figure": fig or "", "name": name or "", "reason": why,
                        "snippet": clean.strip()[:200]})

    targets_by_seg: dict[int, list[dict]] = {}
    for nd in need:
        targets_by_seg.setdefault(nd["seg"], []).append(nd)
    used_strays: set[int] = set()
    added: list[list] = []
    next_order = len(marks)
    for sg in sorted(targets_by_seg):
        items = targets_by_seg[sg]
        uniq: list[int] = []
        for it in items:
            if it["target"] not in uniq:
                uniq.append(it["target"])
        local_strays = [mk for mk in strays if (scope(mk) in (None, sg)) and id(mk) not in used_strays]
        remaining = list(uniq)
        for t in list(remaining):
            if local_strays:
                fig_ = next(i for i in items if i["target"] == t)
                local_strays.sort(key=lambda m: abs(m[0] - fig_["end"]))
                mk = local_strays.pop(0)
                used_strays.add(id(mk))
                fig = next(i for i in items if i["target"] == t)
                record("swapped", [mk[1]], [t], "marker's report is not the one named or holding the figure", fig["label"],
                       (fig["owner"] or {}).get("alias"))
                mk[1] = t
                remaining.remove(t)
        if not remaining:
            continue
        a, b = segs[sg]
        if len(remaining) == 1:
            pos = len(clean.rstrip()) if b >= len(clean) else b
            while b < len(clean) and pos > a and clean[pos - 1].isspace():
                pos -= 1
            fig = next(i for i in items if i["target"] == remaining[0])
            if len([g for g in figs if g["seg"] == sg]) > len(items):
                pos = max(i["end"] for i in items if i["target"] == remaining[0])      # round 12: after the figure it belongs to
            added.append([pos, remaining[0], next_order])
            next_order += 1
            record("added", [], [remaining[0]], "figure's report carried no marker", fig["label"], (fig["owner"] or {}).get("alias"))
        else:
            for it in items:
                if it["target"] in remaining:
                    pos = it["end"]
                    added.append([pos, it["target"], next_order])
                    next_order += 1
                    record("added", [], [it["target"]], "figure's report carried no marker", it["label"], (it["owner"] or {}).get("alias"))
    cur2 = [mk for mk in cur] + added
    # a stray marker no target replaced goes only when its figures are already covered by another marker
    for mk in strays:
        if id(mk) in used_strays:
            continue
        sc = scope(mk)
        scoped_f = [f for f in figs if sc is None or f["seg"] == sc]
        rest = [x for x in cur2 if x is not mk]
        if scoped_f and all(covered(f, rest) for f in scoped_f if f["S"] is not None or f["holders_all"]) \
                and any(f["holders_all"] or f["S"] is not None for f in scoped_f):
            record("removed", [mk[1]], [], "marker's report is not named and its figures are covered by another marker",
                   next((f["label"] for f in scoped_f if sources.get(mk[1]) and holds(sources[mk[1]], f)), ""), "")
            cur2 = rest
    # a named report that resolves to one source and carries no marker
    for m in ments:
        if len(m["S"]) != 1:
            continue
        n = next(iter(m["S"]))
        sg = _seg_of(segs, m["start"])
        if _CONTRAST.search(clean[max(0, m["start"] - 24):m["start"]]):
            continue
        if any(x[1] == n and (scope(x) in (None, sg)) for x in cur2):
            continue
        a, b = segs[sg]
        pos = b
        if b >= len(clean):
            pos = len(clean.rstrip())
        else:
            while pos > a and clean[pos - 1].isspace():
                pos -= 1
        cur2.append([pos, n, next_order])
        next_order += 1
        record("added", [], [n], "named report carried no marker", "", m["alias"])
    # round 12, G1e: one marker per report in a sentence (the last one stays)
    last_of: dict[int, list] = {}
    for mk in sorted(cur2, key=lambda m: (m[0], m[2])):
        last_of[mk[1]] = mk
    if len(last_of) < len(cur2):
        def _dup_ok(mk, keep):           # same clause, or the earlier one sits in a clause with no figure (a bare name marker)
            sa, sb = _seg_of(segs, max(mk[0] - 1, 0)), _seg_of(segs, max(keep[0] - 1, 0))
            return sa == sb or not any(g["seg"] == sa for g in figs)
        for mk in list(cur2):
            if last_of[mk[1]] is not mk and _dup_ok(mk, last_of[mk[1]]):
                record("removed", [mk[1]], [], "the same report is cited again in this sentence", "", "")
                cur2.remove(mk)
    # flags, on the final markers
    flags: list[dict] = []
    finals = cur2
    snippet = clean.strip()[:200]
    derived_sentence = bool(re.search(r"\b(derived|computed|calculated)\b", clean, re.I))
    for f in figs:
        if covered(f, finals):
            continue
        sc_nums = {mk[1] for mk in finals if in_scope(mk, f)}
        if any(sources.get(n) and not sources[n]["figure"] and _text_has(sources[n], f) for n in sc_nums):
            continue
        bad = False
        if comp_ids and asked_ids and not any(_holds(s_, f, {"ids": set(ctx["ids"]) if ctx and ctx.get("ids") else set(asked_ids), "acv": False})
                                              for s_ in figsrc) \
                and any(_holds(s_, f, {"ids": set(comp_ids), "acv": False}) for s_ in figsrc) and not (named & set(comp_ids)):
            flags.append({"phrase": FLAG_COMP, "snippet": snippet + f" ({f['label']} is a related measure's figure)"})
            break
        if f["S"] is not None and not f["H"] and not (f["holders_all"] & sc_nums):
            d = _row_differs(f, f["S"], sources, ctx, clean)
            if d:
                flags.append({"phrase": FLAG_DIFF, "snippet": snippet + f" ({f['label']})", "stored": d})
                break
            bad = True
        elif f["S"] is None and not f["holders_all"] and finals and not derived_sentence:
            bad = True
        if bad:
            flags.append({"phrase": FLAG_FIG, "snippet": snippet + f" ({f['label']})"})
            break
    # F2: a range whose two ends are two bands of one report
    final_nums = {mk[1] for mk in finals}
    seen_r: set = set()
    for f in figs:
        if not f["range"] or f["rid"] in seen_r:
            continue
        seen_r.add(f["rid"])
        pair = sorted([g for g in figs if g["rid"] == f["rid"]], key=lambda g: g["v"])
        if len(pair) != 2:
            continue
        cand = set(final_nums) | set(f["S"] or ())
        for n in cand:
            s = sources.get(n)
            if not s or not s["figure"]:
                continue
            b1 = {_norm_band(r.get("band")) for r in s["rows"] if (lambda c: c and c[0] == pair[0]["v"])(row_carry(r)) and r.get("band")}
            b2 = {_norm_band(r.get("band")) for r in s["rows"] if (lambda c: c and c[0] == pair[1]["v"])(row_carry(r)) and r.get("band")}
            if b1 and b2 and not (b1 & b2):
                names = sorted({r.get("band") for r in s["rows"] if _norm_band(r.get("band")) in (b1 | b2)})
                flags.append({"phrase": FLAG_RANGE, "snippet": snippet + f" (range ends are in different bands: {' and '.join(map(str, names))})"})
                break
    # F3: a population word on a figure whose row carries another ownership, or none
    for pm in _POP.finditer(clean):
        if _NEG.search(clean[max(0, pm.start() - 24):pm.start()]):
            continue
        word = re.sub(r"[\s]+", "-", pm.group(1).lower())
        want = ("ownership", "equity_backed") if word in ("equity-backed",) else ("detail", "vc") if word in ("vc-backed", "venture-backed") \
            else ("detail", "pe") if word in ("pe-backed", "private-equity-backed") else ("ownership", "bootstrapped")
        sg = _seg_of(segs, pm.start())
        pool = [g for g in figs if g["seg"] == sg]
        if not pool:
            continue                        # no figure in the clause that carries the word: nothing to compare
        near = min(pool, key=lambda g: min(abs(g["start"] - pm.end()), abs(g["end"] - pm.start())))
        cand = set(final_nums) | set(near["S"] or ())
        rows = [r for n in cand if sources.get(n) and sources[n]["figure"] for r in sources[n]["rows"]
                if (lambda c: c and abs(c[0] - near["v"]) <= 0.05 and c[1] in (near["fam"], "*"))(row_carry(r))]
        if not rows:
            continue

        def ok(r, want=want):
            std = r.get("std") or {}
            if want[0] == "detail":
                return std.get("ownership_detail") == want[1]
            if want[1] == "equity_backed":
                return std.get("ownership") == "equity_backed" or std.get("ownership_detail") in ("vc", "pe")
            return std.get("ownership") == "bootstrapped"
        if not any(ok(r) for r in rows):
            flags.append({"phrase": FLAG_POP, "snippet": snippet + f" ('{pm.group(1)}' is not on the row for {near['label']})"})
            break
    if not changes:
        return sent, [], flags
    return _render(clean, finals), changes, flags


def _sentences(line: str) -> list[tuple[str, str]]:
    """[(sentence, separator that followed it)], joining a piece that does not end a sentence to the next."""
    parts = _SPLIT.split(line)
    pieces = parts[0::2]
    seps = parts[1::2] + [""]
    out: list[list] = []
    for p, sp in zip(pieces, seps):
        if out and (not _SENT_END.search(out[-1][0].rstrip()) or _ABBREV.search(out[-1][0])):
            out[-1] = [out[-1][0] + out[-1][1] + p, sp]
        else:
            out.append([p, sp])
    return [(a, b) for a, b in out]


def check_figure_sources(text: str, sources: dict[int, dict], pinned: list | None = None, skip_text: list[str] | None = None,
                         asked_ids: set | None = None, comp_ids: set | None = None) -> tuple[str, list[dict], list[dict]]:
    """(text, changes, flags). `sources` is make_sources' dict. `skip_text` lists admin-written sentences to leave alone; `pinned` is
    citation_check's [(regex, {numbers})] companion pin."""
    if not sources or not any(s["figure"] for s in sources.values()):
        return text, [], []
    skips = [" ".join(t.split()) for t in (skip_text or []) if t and t.strip()]
    changes: list[dict] = []
    flags: list[dict] = []
    lines = (text or "").split("\n")
    for li, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith(("|", "#", "{{", ":::")):
            continue
        out = []
        for sent, sep in _sentences(line):
            norm = " ".join(_MARK.sub("", sent).split())
            if any(t and t in norm for t in skips):
                out.append(sent + sep)
                continue
            new, ch, fl = _check_sentence(sent, sources, pinned, asked_ids, comp_ids)
            changes += ch
            flags += fl
            out.append(new + sep)
        lines[li] = "".join(out)
    return "\n".join(lines), changes, flags


def strip_unasked_metric(text: str, rows: list[dict] | None, allowed_ids: set | None) -> tuple[str, list[dict]]:
    """Round 12, G5c: a model sentence whose figures ALL belong to a metric the question did not ask (and that is not a companion,
    driver or heuristic of it) is removed and recorded as "unasked metric" (turn 245: spend and breakeven figures on a revenue
    growth question). Only when every figure matches a sent row and every matching row is of an unallowed metric; a figure no row
    carries leaves the sentence alone (another rule's job). Table, heading and block lines are never touched."""
    if not text or not rows or not allowed_ids:
        return text, []
    by_val: dict[tuple, set] = {}
    for r in rows:
        c = row_carry(r)
        if c:
            by_val.setdefault((c[0], c[1]), set()).add(row_ident(r))
    out_lines, record = [], []
    for line in text.split("\n"):
        s = line.strip()
        if not s or s.startswith(("|", "#", "{{", ":::")):
            out_lines.append(line)
            continue
        kept = []
        for sent, sep in _sentences(line):
            clean, _m = _split_marks(sent)
            figs = _figures(clean)
            ok = bool(figs)
            for f in figs:
                ids = set()
                for (v, fam), idset in by_val.items():
                    if (fam == f["fam"] or fam == "*") and abs(v - f["v"]) <= 0.05 + 1e-9:
                        ids |= idset
                if not ids or "" in ids or (ids & allowed_ids):
                    ok = False
                    break
            if ok:
                record.append({"sentence": sent.strip(), "pattern": "unasked metric", "action": "removed"})
            else:
                kept.append(sent + sep)
        if kept:
            out_lines.append("".join(kept).rstrip())
    if not record:
        return text, []
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)), record
