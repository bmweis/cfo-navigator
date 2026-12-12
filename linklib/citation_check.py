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
_SPLIT = re.compile(r"(?<=[.!?\]])\s+(?=[A-Z0-9$\"'(])")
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


def check_citations(text: str, carriers: dict[int, set]) -> tuple[str, list[dict], list[dict]]:
    """(text, changes, ambiguous). `carriers` maps a Sources number to the set of (value, family) it carries."""
    if not carriers:
        return text, [], []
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
            figs = [(_round(m.group(1)), fam_of(m.group(2))) for m in _FIG.finditer(_MARK.sub("", sent))]
            figs = [f for f in figs if f[0] is not None and f[1]]
            if not figs:
                new_sents.append(sent)
                continue
            marks = {int(m) for m in _MARK.findall(sent)}
            targets: set[int] = set()
            keep: set[int] = set()
            amb = False
            for fig in figs:
                carry_n = {n for n, c in carriers.items() if _carries(c, fig)}
                if not carry_n:
                    continue
                if marks & carry_n:
                    keep |= marks & carry_n
                elif len(carry_n) == 1:
                    targets |= carry_n
                else:
                    amb = True
            if amb and not (targets or keep):
                ambiguous.append({"phrase": "citation ambiguous", "snippet": sent.strip()[:200]})
                new_sents.append(sent)
                continue
            if not targets:
                new_sents.append(sent)
                continue
            new_marks = sorted(keep | targets)
            if new_marks == sorted(marks):
                new_sents.append(sent)
                continue
            base = _MARK.sub("", sent).rstrip()
            fixed = base + "".join(f"[{n}]" for n in new_marks)
            changes.append({"from": sorted(marks), "to": new_marks, "snippet": base.strip()[:200]})
            new_sents.append(fixed)
        lines[li] = " ".join(new_sents) if len(new_sents) > 1 else new_sents[0]
    return "\n".join(lines), changes, ambiguous
