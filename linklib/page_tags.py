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
    for sent in SPLITTER.split(prose(text)):
        marks = {int(m) for m in _MARK.findall(sent)}
        if not marks:
            continue
        for n, pat, r in cands:
            if n in marks and pat.search(sent):
                use(r)
                noted += 1
    return noted


def finalize(citations: list, text: str, rows: list[dict], cite) -> None:
    """Match the prose, then turn each entry's scratch pages into `pages` (ascending, deduplicated). Always removes `_pg`."""
    try:
        used_pages(text, rows, cite)
    finally:
        for c in citations or []:
            pg = c.pop("_pg", None)
            if pg:
                lst = fg.pages_list(pg)
                if lst:
                    c["pages"] = lst


def pdf_page_url(url: str, pages) -> str:
    """The link for a source entry: a landing URL that is a PDF gets `#page=N` when the entry lists exactly one page and that
    page is a plain number; any other link is unchanged."""
    u = str(url or "")
    ps = fg.pages_list(pages)
    if len(ps) != 1 or not ps[0].isdigit():
        return u
    path = u.split("#", 1)[0].split("?", 1)[0]
    if not path.lower().endswith(".pdf") or "#" in u:
        return u
    return f"{u}#page={ps[0]}"
