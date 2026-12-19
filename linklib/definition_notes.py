"""Metrics stored under more than one definition (2026-12-12, Brian's call).

When a metric is stored under more than one definition and the question does not name one, the answer shows each definition as
its own benchmark section (the range chart already draws one section per definition), never in one range, one shift pair or one
table column, and adds a short "How these differ" note: what each counts and when a CFO would use it. When the question names
one, the answer leads with it and adds one line saying the other exists. Buddy answers in one turn, so there is no clarifying
question; the answer ends with a line suggesting the user ask about one definition.

The words come only from the approved rows of `metric_definition_notes` (written and approved by hand at
/admin/fpa-buddy/figures/definitions). A draft never renders. The model never writes them.

Pure functions over rows `find_figures` returns (each carries `std`) and the notes; no database access here.
"""
from __future__ import annotations

import re

# (metric, definition_key, label, how calculated, when to use). All draft: nothing renders until Brian edits and approves.
SEED = (
    ("Magic Number", "ratio_gross_new_arr", "Gross magic number", "New ARR in the period divided by S&M spend",
     "To judge sales and marketing productivity on its own, before churn"),
    ("Magic Number", "ratio_net_new_arr", "Net magic number", "Net new ARR (after churn and contraction) divided by S&M spend",
     "To judge whether growth spend grows the business; it runs lower than gross when churn is meaningful"),
    ("Rule of 40", "points_fcf", "Rule of 40 (free cash flow)", "Revenue or ARR growth % plus free cash flow margin %",
     "For cash efficiency and capital planning, especially for companies still burning cash"),
    ("Rule of 40", "points_ebitda", "Rule of 40 (EBITDA)", "Revenue or ARR growth % plus EBITDA margin %",
     "To compare with public comps or PE-style reporting; it ignores capex and working-capital timing"),
    ("CAC Ratio", "new_customer", "New-customer CAC ratio", "S&M per $1 of new-customer ARR",
     "For the efficiency of winning new logos"),
    ("CAC Ratio", "expansion", "Expansion CAC ratio", "S&M (Benchmarkit adds CS) per $1 of expansion ARR",
     "To cost an upsell or expansion motion"),
    ("CAC Ratio", "blended", "Blended CAC ratio", "S&M per $1 of all new ARR (new customers plus expansion)",
     "For overall go-to-market efficiency and board comparisons; strong expansion can flatter new-logo efficiency"),
    ("CAC Payback", "months_gm_adjusted", "CAC payback, gross-margin adjusted",
     "Months of gross margin on new ARR needed to recover CAC",
     "For cash recovery time and comparisons across reports that adjust for margin"),
)

ASK_ONE_LINE = "Ask about one definition (for example \"{example}\") to see only that one."
_STOP = {"the", "of", "a", "an", "and", "for", "number", "ratio", "rule", "cac", "magic", "payback", "adjusted", "customer", "new", "arr"}


NOT_STATED = "Definition not stated"


def mark_unstated(notes: list[dict], rows: list[dict]) -> int:
    """Label every row of a metric these notes describe whose own definition is not mapped (a report that prints no
    definition, a raw denominator such as "x") "Definition not stated". They then draw in their own section, never inside
    the gross or net one. Returns how many rows were labelled."""
    metrics = {_metric_norm(n["metric"]) for n in notes}
    have = {n["definition_key"] for n in notes}
    n = 0
    for r in rows:
        m = _metric_norm((r.get("std") or {}).get("metric") or r.get("canonical_metric"))
        if m in metrics and not (set(row_keys(r)) & have):
            r["def_label"] = NOT_STATED
            n += 1
    return n


def row_keys(r: dict) -> list[str]:
    """The definition keys a row can carry: its standard denominator and its variant (CAC Ratio rows have both)."""
    s = r.get("std") or {}
    return [str(k) for k in (s.get("denominator"), s.get("variant")) if k]


def row_key(r: dict, notes: list[dict] | None = None) -> str:
    """The first key a row carries (the one a note matches when `notes` is given), or ''."""
    ks = row_keys(r)
    if notes is not None:
        have = {n["definition_key"] for n in notes}
        ks = [k for k in ks if k in have]
    return ks[0] if ks else ""


def _metric_norm(m) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(m or "").lower()).strip()


def approved_for(notes: list[dict], rows: list[dict]) -> list[dict]:
    """The approved notes for the metric the rows are about whose definition keys at least TWO distinct row groups carry, in
    the order of how many rows carry each (most first). [] when fewer than two definitions are present or any note is a draft
    for a definition that is present (a half-described pair would read as one definition being the default)."""
    by_metric: dict[str, dict[str, dict]] = {}
    for n in notes:
        by_metric.setdefault(_metric_norm(n["metric"]), {})[n["definition_key"]] = n
    counts: dict[tuple, int] = {}
    for r in rows:
        m = _metric_norm((r.get("std") or {}).get("metric") or r.get("canonical_metric"))
        k = next((k for k in row_keys(r) if m in by_metric and k in by_metric[m]), "")
        if k:
            counts[(m, k)] = counts.get((m, k), 0) + 1
    out: list[dict] = []
    for m in {m for m, _ in counts}:
        present = [(k, c) for (mm, k), c in counts.items() if mm == m]
        if len(present) < 2:
            continue
        group = [by_metric[m][k] for k, _ in sorted(present, key=lambda x: -x[1])]
        if all(g.get("status") == "approved" for g in group):
            out.extend(group)
    return out


def _tokens(note: dict, group: list[dict]) -> set[str]:
    def toks(n):
        return {t for t in re.findall(r"[a-z0-9]+", (n["label"] + " " + n["definition_key"].replace("_", " ")).lower()) if t not in _STOP}
    mine = toks(note)
    common = set.intersection(*(toks(n) for n in group)) if group else set()
    return mine - common


def named(question: str, notes: list[dict]) -> dict | None:
    """The note whose definition the question names, or None when it names none or more than one."""
    q = " " + re.sub(r"[^a-z0-9]+", " ", (question or "").lower()) + " "
    hits = []
    for n in notes:
        lab = " " + re.sub(r"[^a-z0-9]+", " ", n["label"].lower()) + " "
        toks = _tokens(n, notes)
        if lab in q or (toks and all(f" {t} " in q for t in toks)):
            hits.append(n)
    return hits[0] if len(hits) == 1 else None


def _use(when: str) -> str:
    w = when.strip().rstrip(".")
    low = w[:1].lower() + w[1:]
    return "Use it " + (low if re.match(r"(?:to|for)\b", w, re.I) else "when " + low) + "."


def block(notes: list[dict], rows: list[dict], question: str) -> tuple[str, list[dict], dict]:
    """(markdown block, rows to keep, record). `notes` are the approved notes for this turn (approved_for). The block and the
    record are empty when there is nothing to say. Rows are filtered to the named definition when the question names one."""
    if len(notes) < 2:
        return "", rows, {}
    pick = named(question, notes)
    unstated = any(r.get("def_label") == NOT_STATED for r in rows)
    tail = (" Some reports do not state which definition they use; those figures sit under \"" + NOT_STATED +
            "\" and are not part of either one.") if unstated else ""
    if pick is None:
        lines = [f"- **{n['label']}**: {n['how_calculated'].rstrip('.')}. {_use(n['when_to_use'])}" for n in notes]
        ex = notes[0]["label"].lower()
        txt = "**How these differ**\n\n" + "\n".join(lines) + "\n\n" + ASK_ONE_LINE.format(example=ex) + tail
        return txt, rows, {"mode": "both", "keys": [n["definition_key"] for n in notes]}
    keys = {n["definition_key"] for n in notes}
    keep = [r for r in rows if row_key(r, notes) in ("", pick["definition_key"]) or not (set(row_keys(r)) & keys)]
    others = [n for n in notes if n is not pick]
    parts = [f"A {n['label'][:1].lower() + n['label'][1:]} also exists: {n['how_calculated'].rstrip('.')}. Ask about it to see it." for n in others]
    return " ".join(parts) + tail, keep, {"mode": "named", "key": pick["definition_key"], "also": [n["definition_key"] for n in others]}
