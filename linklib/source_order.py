"""Number an answer's sources in the order the answer cites them.

The Citations API and the figure layer number sources by when they were first sent or retrieved, so the first marker a
reader meets is often [10] or [4], not [1]. Once the final text is settled (after `page_tags.finalize`), this renumbers:
cited sources by first appearance, reading top to bottom (the lead, charts, "See the numbers", "About these reports"),
then sources the answer never cites, in their current relative order.

One pass, one place. It rewrites the `[n]` markers in the text (a `:::chart` block's JSON line only inside its string
values, so a number in `ops` is never touched) and the `n` of every entry in the citations list, which carries each entry's
`pages` and `label` with it. Nothing upstream changes, and nothing stored earlier is migrated: an old stored answer keeps its
old numbers and its old `citations_json`, and they still match each other."""
from __future__ import annotations

import json
import re

MARK = re.compile(r"\[(\d{1,3})\]")
_CHART_OPEN = ":::chart"


def _walk_strings(obj, fn):
    """Apply `fn` to every string value in a parsed chart spec, in document order. Returns (new object, whether any changed)."""
    if isinstance(obj, str):
        new = fn(obj)
        return new, new != obj
    if isinstance(obj, list):
        out, hit = [], False
        for v in obj:
            nv, h = _walk_strings(v, fn)
            out.append(nv)
            hit = hit or h
        return out, hit
    if isinstance(obj, dict):
        out, hit = {}, False
        for k, v in obj.items():
            nv, h = _walk_strings(v, fn)
            out[k] = nv
            hit = hit or h
        return out, hit
    return obj, False


def _lines(text: str):
    """Yield (line, is_chart_json). The one line after ":::chart" is the block's JSON; everything else is prose."""
    prev_open = False
    for line in (text or "").split("\n"):
        s = line.strip()
        yield line, (prev_open and s.startswith("{"))
        prev_open = (s == _CHART_OPEN) or (prev_open and not s)  # a blank line between the fence and the JSON is tolerated


def _markers_in(line: str, chart: bool) -> list[int]:
    if not chart:
        return [int(m.group(1)) for m in MARK.finditer(line)]
    try:
        spec = json.loads(line)
    except Exception:
        return [int(m.group(1)) for m in MARK.finditer(line)]
    seen: list[int] = []

    def grab(s: str) -> str:
        seen.extend(int(m.group(1)) for m in MARK.finditer(s))
        return s
    _walk_strings(spec, grab)
    return seen


def first_appearance(text: str, valid: set[int]) -> list[int]:
    """The source numbers `valid` names, in the order a reader first meets them."""
    order: list[int] = []
    for line, chart in _lines(text):
        for n in _markers_in(line, chart):
            if n in valid and n not in order:
                order.append(n)
    return order


def renumber(text: str, citations: list) -> tuple[str, list, dict]:
    """Return (text, citations, mapping old -> new). A no-op (identical objects, empty mapping) when the numbers already
    follow the text, so an answer that is already in order is never re-serialised."""
    cites = [c for c in (citations or []) if isinstance(c, dict) and c.get("n") is not None]
    if not cites:
        return text, citations, {}
    have = [int(c["n"]) for c in cites]
    cited = first_appearance(text, set(have))
    uncited = [n for n in have if n not in cited]
    mapping = {old: i + 1 for i, old in enumerate(cited + uncited)}
    if all(old == new for old, new in mapping.items()):
        return text, citations, {}

    def swap(s: str) -> str:
        return MARK.sub(lambda m: f"[{mapping[int(m.group(1))]}]" if int(m.group(1)) in mapping else m.group(0), s)

    out: list[str] = []
    for line, chart in _lines(text):
        if not chart:
            out.append(swap(line))
            continue
        try:
            spec = json.loads(line)
        except Exception:
            out.append(swap(line))
            continue
        new, hit = _walk_strings(spec, swap)
        out.append(json.dumps(new, separators=(",", ":"), ensure_ascii=False) if hit else line)
    by_old = {int(c["n"]): c for c in cites}
    renumbered = [dict(by_old[old], n=new) for old, new in sorted(mapping.items(), key=lambda kv: kv[1])]
    rest = [c for c in (citations or []) if not (isinstance(c, dict) and c.get("n") is not None)]
    return "\n".join(out), renumbered + rest, mapping
