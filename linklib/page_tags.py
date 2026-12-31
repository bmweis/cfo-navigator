"""Page tags on report citations (2026-12, Option A).

Every stored benchmark figure has the page it was read from. A Sources entry for a report lists the pages of the rows THIS answer
used, so a reader can find each number in the report: "Mostly Metrics Benchmarking Club, May 2026, p. 16".

What counts as used (never a sample note, never a row's `note`, only the `page` column):
  - a row printed in a "See the numbers" table, a plans line, a driver table, a related-measure block;
  - the endpoint rows of a computed shift line and the rows a pattern or population line names;
  - a row behind a prose sentence: the sentence carries that report's [n] and writes the row's value.

Tables and computed lines record their rows as they print them (`cite.use`, see benchmark_prestep.table_cite). Prose is matched
here, once, on the final text, so a draft that was thrown away leaves no page behind. `finalize` turns the scratch lists into each
entry's `pages` (ascending, deduplicated) and removes the scratch key. Old answers have no `pages` and render as before.
"""
from __future__ import annotations

import re

from . import figures as fg
from .sentences import SPLITTER

_BLOCK = re.compile(r"^:::.*?^:::[ \t]*$", re.M | re.S)
_MARK = re.compile(r"\[(\d{1,3})\]")
_UNIT_AFTER = {
    "%": r"\s*(?:%|percent)",
    "months": r"\s*(?:months?|mo\b)",
    "x": r"\s*(?:x\b|\u00d7|times)",
}


class Line:
    """A code-built line that records the rows it prints (pages) before it is known to survive. `text` is set once the line is
    built; `finalize` keeps its pages only when that text is in the final answer (2026-12-28: a line the code lead dropped used to
    leave its pages on the Sources entry)."""
    __slots__ = ("text",)

    def __init__(self):
        self.text = ""


def line_scope(cite):
    """(use, set_text) for one code-built line. `use(row)` is cite.use(row) tied to this line, `set_text(line)` names the line once
    built. A plain cite (no page tags) behaves as before."""
    use = getattr(cite, "use", None)
    if use is None:
        return (lambda r: cite(r) if cite else None), (lambda t: None)
    ln = Line()

    def _set(t):
        ln.text = t or ""
    return (lambda r: use(r, ln)), _set


def _num_ok(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _walk(o, nums: set, names: list) -> None:
    """The numbers and the label strings of ONE chart row, nested dots, segments and a/b ends included."""
    if isinstance(o, dict):
        for k, v in o.items():
            if _num_ok(v):
                nums.add(round(float(v), 2))
            elif isinstance(v, str) and k in ("label", "name", "base", "sec", "segment", "group", "metric"):
                names.append(v)
            elif isinstance(v, (dict, list)):
                _walk(v, nums, names)
    elif isinstance(o, list):
        for v in o:
            _walk(v, nums, names)


_BAND_LIKE = re.compile(r"\$\s*[\d.]+\s*[kmb]?\b|all sizes|<\s*\$|>\s*\$", re.I)


def _label_verdict(r: dict, text: str) -> int:
    """How a stored row sits against ONE chart row's own label: 1 its band or group appears as printed, -1 the label prints a band
    and this row's is a different one, 0 the label says nothing about it."""
    from . import table_render as tr
    t = text.lower()
    band = tr._cell(r.get("band"))
    seg = tr._cell(r.get("segment")).lower()
    if band and band.lower() not in ("all", "all sizes"):
        forms = {band.lower(), tr.band_display(band).lower()}
    else:
        forms = {"all sizes"}
    tn = _band_norm(t)
    hit = any(f in t for f in forms) or any(re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d.])", tn) for n in map(_band_norm, forms) if n)
    if hit or (seg and seg in t):
        return 1
    return -1 if _BAND_LIKE.search(t) else 0


def _band_norm(s: str) -> str:
    """"$5M-$25M" and "$5-25M" both read "5-25"; a label's band is compared on its digits and range, not its spelling."""
    s = re.sub(r"(?i)\b(?:arr|revenue)\b|[\s$]", "", s or "")
    s = re.sub(r"(?i)(?<=\d)[kmb](?![a-z])", "", s)
    return s.replace("\u2013", "-").replace("\u2014", "-")


def chart_rows(spec: dict, pool: list[dict]) -> list[dict]:
    """The stored rows a chart draws, matched PER CHART ROW on report, value and the chart row's own label (the band or group as
    printed). Report and value alone is the value-only match #888 removed from prose. A chart row two stored rows still tie on
    records nothing, rather than guess. (Chart specs carry labels and values, not figure keys; the drawing does not change.)"""
    slugs = {s for s in (spec.get("slugs") or []) if s}
    out, seen = [], set()
    for cr in spec.get("rows") or []:
        nums, names = set(), []
        _walk(cr, nums, names)
        if not nums:
            continue
        text = " ".join(names)
        cands = []
        for r in pool or []:
            v = r.get("value_num")
            if r.get("report_slug") not in slugs or v is None:
                continue
            try:
                if round(float(v), 2) not in nums:
                    continue
            except (TypeError, ValueError):
                continue
            cands.append((r, _label_verdict(r, text)))
        cands = [(r, d) for r, d in cands if d >= 0]
        if any(d > 0 for _, d in cands):
            cands = [(r, d) for r, d in cands if d > 0]
        keys = {(r.get("report_slug"), r.get("figure_key")) for r, _ in cands}
        if len(keys) != 1:
            continue                                         # none, or a tie the label cannot break: no page from this chart row
        r = cands[0][0]
        k = (r.get("report_slug"), r.get("figure_key"))
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def record_chart(cite, spec: dict, block_text: str, pool: list[dict]) -> None:
    """Record, through cite.use tied to the chart block, the pages of the rows the chart draws. A chart that does not make the
    final answer leaves no page (finalize checks the block text, the way it checks a line)."""
    if not cite or not spec:
        return
    use, set_text = line_scope(cite)
    set_text(block_text)
    for r in chart_rows(spec, pool):
        use(r)


def _flat(t: str) -> str:
    return re.sub(r"\s+", " ", _MARK.sub("", t or "")).strip()


_OWNER_RX = re.compile(r"(?<![\w-])(?:vc|pe|bootstrapped|control)(?![\w-])", re.I)


def prose(text: str) -> str:
    """The answer's own sentences: everything outside a ::: block (charts, See the numbers, About these reports)."""
    return _BLOCK.sub("", text or "")


def _value_pattern(row: dict):
    from . import table_render as tr
    v = tr.round_text(str(row.get("value") if row.get("value") is not None else "").strip().replace(",", ""))
    if not v or not re.fullmatch(r"-?\d+(?:\.\d+)?", v):
        return None
    base = re.sub(r"\.0+$", "", v)
    unit = tr._unit(row).strip().lower()
    after = _UNIT_AFTER.get(unit, "")
    return re.compile(r"(?<![\d.])" + re.escape(base) + r"(?:\.0+)?(?!\d)" + after, re.I)


_ENDS_RX = re.compile(r"\s*Its (?:top|bottom|upper|lower|\d+th) ")


def used_pages(text: str, rows: list[dict], cite) -> int:
    """Note (through cite.use) every row a prose sentence of `text` uses: the sentence carries the row's report [n] and states
    the row's value. Returns how many rows were noted. Never adds a Sources entry."""
    peek = getattr(cite, "peek", None)
    use = getattr(cite, "use", None)
    if not (peek and use):
        return 0
    seen: set = set()
    cands = []
    for r in rows or []:
        if not fg.page_clean(r.get("page")):
            continue
        k = r.get("figure_key") if r.get("figure_key") is not None else id(r)
        if k in seen:
            continue
        seen.add(k)
        pat = _value_pattern(r)
        n = peek(r)
        if pat is not None and n:
            cands.append((n, pat, r))
    if not cands:
        return 0
    noted = 0
    before = ""
    for sent in SPLITTER.split(prose(text)):
        # The code lead's quartile ends are their own sentence ("Its top quartile was ..."): they name no band or group of
        # their own, so the figure sentence before them says which row they belong to.
        named = f"{before} {sent}" if _ENDS_RX.match(sent) else sent
        before = named
        marks = {int(m) for m in _MARK.findall(sent)}
        if not marks:
            continue
        for n, pat, r in cands:
            if n in marks and pat.search(sent) and _names_row(named, r):
                use(r)
                noted += 1
    return noted


def _names_row(sent: str, row: dict) -> bool:
    """A prose sentence matches a row only when it names that row's group or band, not on the value alone. A sentence that names no
    group and no band keeps the old rule (the value). A sentence that names a group or band matches only a row that carries it:
    "24% for Bootstrapped" is the Bootstrapped row, never the all-companies row that also prints 24 (turn 370, p. 12)."""
    from . import code_lead as cl
    pops = {m.group(0).lower() for m in cl._POP_RX.finditer(sent)} | {m.group(0).lower() for m in _OWNER_RX.finditer(sent)}
    bands = [m.group(0) for m in cl._BAND_RX.finditer(sent)]
    if not pops and not bands:
        return True
    seg = str(row.get("segment") or "").lower()
    seg_words = set(re.findall(r"[a-z0-9]+", seg))
    ok = True
    if pops:
        pop_words = {w for p in pops for w in re.findall(r"[a-z0-9]+", p)}
        ok = (not fg.segment_is_all(seg)) and bool(seg) and bool(seg_words & pop_words)
    if ok and bands:
        rb = fg.parse_band(row.get("band") or "") if row.get("band") else None
        ok = False
        for b in bands:
            bp = fg.parse_band(b)
            if rb and bp and bp.get("lo") == rb.get("lo") and bp.get("hi") == rb.get("hi"):
                ok = True
    return ok


def finalize(citations: list, text: str, rows: list[dict], cite) -> None:
    """Match the prose, then turn each entry's scratch pages into `pages` (ascending, deduplicated). Always removes `_pg`."""
    try:
        used_pages(text, rows, cite)
    finally:
        final = _flat(text)
        for c in citations or []:
            pg = c.pop("_pg", None)
            if pg:
                # a page recorded by a line that is not in the final answer is not kept
                kept = [p if isinstance(p, str) else p[0] for p in pg
                        if isinstance(p, str) or (p[1].text and _flat(p[1].text) in final)]
                lst = fg.pages_list(kept)
                if lst:
                    c["pages"] = lst


def pdf_page_url(url: str, pages) -> str:
    """The link for a source entry: a landing URL that is a PDF gets `#page=N` when the entry lists exactly one page number (a
    section never gets an anchor); any other link is unchanged."""
    u = str(url or "")
    ps = [p for p in fg.pages_list(pages) if fg.is_page_number(p)]
    if len(ps) != 1 or not ps[0].isdigit():
        return u
    path = u.split("#", 1)[0].split("?", 1)[0]
    if not path.lower().endswith(".pdf") or "#" in u:
        return u
    return f"{u}#page={ps[0]}"
