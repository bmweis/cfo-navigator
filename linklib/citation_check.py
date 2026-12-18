"""Citation check by code (2026-12-12, turn 184).

The model never types a [n]: the API attaches each marker to the span it cited, so a sentence can carry the marker of the
wrong document (KeyBanc's figures under Emergence's [1]) or none. This module compares each prose sentence's figures with
what each sent source carries (a report's stored rows, an article's text) and fixes the marker:

  - the sentence's markers do not carry a figure and exactly one other source does: renumber to that source
  - the sentence has no marker and exactly one source carries its figure: add the citation
  - more than one source carries it: leave it and report "citation ambiguous" (a retry-triggering flag)

A figure no source carries is not this check's concern (the "figure in the prose" lint covers it). Every change is
returned so the turn's record shows it; nothing changes quietly.
"""
from __future__ import annotations

import re

_MARK = re.compile(r"\[(\d{1,3})\]")
_FIG = re.compile(r"(?<![\w.$\[])(\d+(?:\.\d+)?)\s?(%|percent\b|x\b|[- ]months?\b|\s?mo\b)", re.I)
# A sentence ends at . ! ? (markers may follow) before a capital, digit, quote or bracket.
_SPLIT_RX = re.compile(r"(?<=[.!?\]])\s+(?=[A-Z0-9$\"'(])")
_SENT_END = re.compile(r"""[.!?]["'\u201d\u2019)]*(?:\[\d{1,3}\])*$""")
from .sentences import ABBREV as _ABBREV  # noqa: E402  (round 13, B1)


class _SafeSplit:
    """Round 9 (D4): a piece that does not itself end a sentence is joined to the next, so a marker in the middle of a sentence
    ("from 20 months[2] (Q2 2025) to 11 months") is never read as a boundary."""

    def split(self, text: str) -> list[str]:
        out: list[str] = []
        for seg in _SPLIT_RX.split(text or ""):
            if out and (not _SENT_END.search(out[-1].rstrip()) or _ABBREV.search(out[-1])):
                out[-1] = out[-1] + " " + seg
            else:
                out.append(seg)
        return out


_SPLIT = _SafeSplit()
_FAM = {"%": "%", "percent": "%", "x": "x"}


def fam_of(unit: str) -> str:
    u = (unit or "").strip().lower().lstrip("- ")
    if u in _FAM:
        return _FAM[u]
    return "mo" if u.startswith(("month", "mo")) else ""


def _round(x):
    try:
        return round(float(x), 1)
    except (TypeError, ValueError):
        return None


def row_carry(row: dict):
    """(value, family) a stored row carries, or None."""
    v = _round(row.get("value_num") if row.get("value_num") is not None else re.sub(r"[^\d.]", "", str(row.get("value") or "")) or None)
    if v is None:
        return None
    unit = str(row.get("unit") or "").lower()
    val = str(row.get("value") or "")
    if "%" in val or unit in ("%", "percent", "pct"):
        fam = "%"
    elif unit == "x" or val.strip().lower().endswith("x"):
        fam = "x"
    elif "month" in unit:
        fam = "mo"
    else:
        fam = "*"
    return (v, fam)


def text_carry(text: str) -> set:
    """Every number in an article passage, with no unit (matches a figure of any unit)."""
    out = set()
    for m in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?)", (text or "").replace(",", "")):
        v = _round(m.group(1))
        if v is not None:
            out.add((v, "*"))
    return out


def _carries(carrier: set, fig: tuple) -> bool:
    return fig in carrier or (fig[0], "*") in carrier or any(v == fig[0] and f == "*" for v, f in carrier)


def _spans(sent: str):
    """[(figure, family, end offset in the marker-free sentence)] for every figure the sentence states."""
    clean = _MARK.sub("", sent)
    out = []
    for m in _FIG.finditer(clean):
        f = (_round(m.group(1)), fam_of(m.group(2)))
        if f[0] is not None and f[1]:
            out.append((f, m.end()))
    return out, clean


def check_citations(text: str, carriers: dict[int, set], weak: dict[int, set] | None = None,
                    pinned: list | None = None) -> tuple[str, list[dict], list[dict]]:
    """(text, changes, ambiguous). `carriers` maps a Sources number to the (value, family) figures its stored report rows carry.
    `weak` is the looser evidence (a driver split's rows, an article's text, where any number matches any unit). A figure is
    resolved by the first tier that has a carrier, so a digest that happens to print "68" no longer makes a report's 68%
    ambiguous (turn 188). A figure is ambiguous only when more than one source in that tier carries it and none of them is
    already cited in the sentence.

    A sentence whose figures resolve to more than one source cites each at its own figure ("68%[2] to 79%[1]"); one source is
    cited at the end of the sentence as before.

    `pinned` (round 8, C8): [(compiled regex, {source numbers})]. A sentence that matches the regex (a related measure's own
    name) and already carries one of those numbers is left exactly as written: the citation fix may not move a companion
    sentence's marker to another report that happens to print the same figure (turn 222: KeyBanc [4] became Mostly Metrics [2])."""
    weak = weak or {}
    if not carriers and not weak:
        return text, [], []
    both = {n: set(carriers.get(n, ())) | set(weak.get(n, ())) for n in set(carriers) | set(weak)}
    changes: list[dict] = []
    ambiguous: list[dict] = []
    lines = (text or "").split("\n")
    for li, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith(("|", "#", "{{", ":::")):
            continue
        sents = _SPLIT.split(line)
        new_sents = []
        for sent in sents:
            spans, clean = _spans(sent)
            if not spans:
                new_sents.append(sent)
                continue
            marks = {int(m) for m in _MARK.findall(sent)}
            if pinned and any(rx.search(clean) and (marks & nums) for rx, nums in pinned):
                new_sents.append(sent)
                continue
            if pinned and not marks:
                # Round 9 (D6): a related measure's own sentence always ends with its report's marker. The Citations API hangs the
                # marker on the NEXT sentence (the admin-written "how they differ" text, which fix_difference_markers then takes
                # off), and a figure two reports print ("24%") was left "citation ambiguous", so the sentence stayed bare (turn 227).
                # The pinned reports are the only candidates: the one whose rows carry a figure the sentence states is cited.
                hit = sorted({n for rx, nums in pinned if rx.search(clean) for n in nums
                              if any(_carries(both.get(n, set()), fig) for fig, _ in spans)})
                if hit:
                    changes.append({"from": [], "to": hit, "snippet": clean.strip()[:200], "pinned": True})
                    new_sents.append(clean.rstrip() + "".join(f"[{n}]" for n in hit))
                    continue
            per_fig: list[tuple[int, int]] = []          # (end offset, source) for a figure resolved to one source
            keep: set[int] = set()
            amb = False
            for fig, end in spans:
                tier = next((n_set for n_set in ({n for n, c in carriers.items() if _carries(c, fig)},
                                                 {n for n, c in both.items() if _carries(c, fig)}) if n_set), set())
                if not tier:
                    continue
                if marks & tier:
                    keep |= marks & tier
                elif len(tier) == 1:
                    per_fig.append((end, next(iter(tier))))
                else:
                    amb = True
            targets = {n for _, n in per_fig}
            if amb and not (targets or keep):
                ambiguous.append({"phrase": "citation ambiguous", "snippet": sent.strip()[:200]})
                new_sents.append(sent)
                continue
            if not targets or sorted(keep | targets) == sorted(marks):
                new_sents.append(sent)
                continue
            if len(targets | keep) > 1 and not marks:
                # one marker after each figure, in reading order, each source once
                seen: set[int] = set()
                pieces, last = [], 0
                for end, n in sorted(per_fig):
                    if n in seen:
                        continue
                    seen.add(n)
                    pieces.append(clean[last:end] + f"[{n}]")
                    last = end
                fixed = "".join(pieces) + clean[last:]
                new_marks = sorted(seen)
            else:
                new_marks = sorted(keep | targets)
                fixed = clean.rstrip() + "".join(f"[{n}]" for n in new_marks)
            changes.append({"from": sorted(marks), "to": new_marks, "snippet": clean.strip()[:200]})
            new_sents.append(fixed)
        lines[li] = " ".join(new_sents) if len(new_sents) > 1 else new_sents[0]
    return "\n".join(lines), changes, ambiguous


def report_citation_numbers(citations: list | None) -> set[int]:
    """Sources numbers whose entry is a report: a loaded benchmark report or a benchmark DIGEST of one (its citation label
    kind is "report"). A digest is a report source, never an article, for the article rules (turn 194: a KeyBanc digest
    sentence was deleted as "an article claim about public companies")."""
    out: set[int] = set()
    for c in citations or []:
        if (c.get("label") or {}).get("kind") == "report" and c.get("n") is not None:
            out.add(int(c["n"]))
    return out
