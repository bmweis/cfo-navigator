"""Repair a flagged Buddy answer sentence by sentence, not by re-running the whole answer (2026-12-12).

Order, cheapest first (Brian's call, 2026-12-11):

  1. Code fixes, no model call, each recorded: a quartile written as a "quarter" gets the row's own statistic name; a
     sentence that states a change a computed shift line carries is replaced by that line's own wording. (Citations are
     fixed by linklib.citation_check, heuristics by the table renderer.)
  2. Sentence repair: ONE small request holding only the flagged sentences (one sentence either side), the rule each broke,
     the sent rows and computed lines, and the voice guide. The reply replaces or drops each sentence; the caller splices
     the results in place and re-runs citations, the strip and the lint. Never a loop.
  3. A full retry only for a structural failure repair could not fix (no figure in the first sentence, a lead that opens on
     a report name), at most once per turn, with the same guards.

The switch "Retry flagged answers" on /admin/system/ai covers steps 2 and 3; step 1 always runs. Everything done is recorded in
prestep_json["retry"]; nothing changes quietly.
"""
from __future__ import annotations

import json
import re

ENABLED_KEY = "buddy_retry_enabled"
MODEL_KEY = "buddy_repair_model"
TIME_LIMIT_S = 45.0          # a first call slower than this skips repair and retry
REPAIR_MAX_TOKENS = 900

# Lint phrases that name a factual, citation or structural error: these trigger a repair. The voice and wording group
# (characterization, trend, pipeline vocabulary, "consistent with" ...) never does.
TRIGGER_PHRASES = frozenset({
    "arithmetic across reports",
    "change written by the model with no computed line",
    "percent change written by the model",
    "shift claim without a computed line",
    "number in what shifted with no computed line",
    "no change exists claim with computed shifts",
    "figure in the prose that no sent row carries",
    "bottom line number matches no sent figure",
    "quotes a figure whose statistic is not printed",
    "lead quotes a plan or estimate figure",
    "heuristic mixed with measured figures",
    "heuristic attributed to another segment",
    "quarter used for a quartile",
    "vague range instead of figures",
    "article claim about public companies, not asked",
    "article claim on a metric the question did not ask about",
    "pair chart report not named in the prose",
    "citation ambiguous",
    "first sentence has no figure",
    "lead opens on a report name",
})
# A repair cannot fix these by sentence alone: the lead itself is wrong. A failed repair falls back to one full retry.
STRUCTURAL = frozenset({"first sentence has no figure", "lead opens on a report name"})

RULE_TEXT = {
    "arithmetic across reports": "Do not subtract or compare two reports' figures. Name each figure and its report; a difference is only a computed line.",
    "change written by the model with no computed line": "A change over time comes only from a computed line, in its own units and periods. Replace it with the computed line, or state the two figures with their periods and no change.",
    "percent change written by the model": "Never work out a percent change. Use a computed line, or state the figures.",
    "shift claim without a computed line": "A change of N points must equal a computed line. Use the computed line or drop the claim.",
    "number in what shifted with no computed line": "Only computed lines may appear as changes.",
    "no change exists claim with computed shifts": "Computed lines exist for this turn. Do not say no change data exists.",
    "figure in the prose that no sent row carries": "Every figure must be one a sent row or a cited article states. Use the row's value or drop the sentence.",
    "bottom line number matches no sent figure": "The lead's numbers must match sent figures.",
    "quotes a figure whose statistic is not printed": "Say 'statistic not printed' for that figure; never call it a median, mean or percentile.",
    "lead quotes a plan or estimate figure": "A plan or estimate is not the lead. Lead with actuals.",
    "heuristic mixed with measured figures": "A planning heuristic is never in a range or sentence with measured figures. Give it alone, with its report and segment.",
    "heuristic attributed to another segment": "Give a heuristic only for the segment the report prints beside it.",
    "quarter used for a quartile": "p25 and p75 are the bottom and top quartile; never 'quarter'.",
    "vague range instead of figures": "No 'high 60s' or 'mid-teens'. A range is only between two named, cited figures.",
    "article claim about public companies, not asked": "The user did not ask about public companies. Drop the sentence.",
    "article claim on a metric the question did not ask about": "Stay on the asked metric. Drop the sentence.",
    "pair chart report not named in the prose": "Name each report the chart draws, with its figure.",
    "citation ambiguous": "Two sources carry that figure. Name the report in the sentence and cite the one you mean.",
    "first sentence has no figure": "The first sentence is a bottom line with at least one figure from the sent rows.",
    "lead opens on a report name": "The first sentence is a bottom line with numbers, not a report's details. Name reports after the figures.",
}


def enabled(lib) -> bool:
    return str(lib.get_setting(ENABLED_KEY) or "1").strip().lower() not in ("0", "off", "false", "no")


def repair_model(lib, default: str) -> str:
    """The model that repairs sentences: the stored choice when it is allowed and priced, else the answer model."""
    chosen = (lib.get_setting(MODEL_KEY) or "").strip()
    if chosen and not lib.model_enable_problems(chosen):
        return chosen
    return default


def cheapest_model(lib) -> tuple[str, float] | None:
    """(model id, input + output USD per million) of the cheapest available, fully priced model, for the page note.
    Display only: nothing switches to it."""
    best = None
    for r in lib.list_model_pricing():
        mid = r["model_id"]
        if lib.get_model_status(mid) in ("not_using", "deactivated") or lib.model_enable_problems(mid):
            continue
        try:
            rate = float(r["input"]) + float(r["output"])
        except (KeyError, TypeError, ValueError):
            continue
        if best is None or rate < best[1]:
            best = (mid, rate)
    return best


def triggering(flags: list[dict]) -> list[dict]:
    return [f for f in flags or [] if f.get("phrase") in TRIGGER_PHRASES]


def structural(flags: list[dict]) -> list[dict]:
    return [f for f in flags or [] if f.get("phrase") in STRUCTURAL]


# --- step 1: code fixes ---------------------------------------------------------------------------------------

_SPLIT = re.compile(r"(?<=[.!?\]])\s+(?=[A-Z0-9$\"'(])")
_QUARTER_FIX = re.compile(r"\b(the\s+)?(best|worst|slowest|fastest|top|bottom|highest|lowest)\s+quarter\b", re.I)
_TOP_WORDS = ("best", "top", "fastest", "highest")
_CHANGE_PHRASES = frozenset({"change written by the model with no computed line", "percent change written by the model",
                             "shift claim without a computed line"})


def _num(x):
    try:
        return round(float(x), 1)
    except (TypeError, ValueError):
        return None


def _quartile_label(row: dict) -> str:
    """The row's own statistic in the words the prose uses: p75 is the top quartile, p25 the bottom quartile."""
    from . import figures as fg
    st = str(fg.stat_of(row) or row.get("statistic") or "").lower()
    return "top quartile" if st in ("p75", "top_quartile", "upper_quartile") else "bottom quartile"


def fix_quarters(text: str, rows: list | None) -> tuple[str, list[dict]]:
    """A "quarter" written for a quartile becomes the row's own statistic name ("bottom quartile")."""
    quart = {}
    for r in rows or []:
        st = str(r.get("statistic") or "").lower()
        std = str((r.get("std") or {}).get("statistic") or "").lower()
        if st in ("p25", "p75", "top_quartile", "bottom_quartile") or std in ("top_quartile", "bottom_quartile", "p25", "p75"):
            v = _num(r.get("value_num"))
            if v is not None:
                quart.setdefault(v, r)
    fixes: list[dict] = []

    def one(line: str) -> str:
        def sub(m: re.Match) -> str:
            after = line[m.end():]
            nums = [_num(n) for n in re.findall(r"\d+(?:\.\d+)?", after.split(".")[0].replace(",", ""))[:2]]
            label = ""
            for n in nums:
                if n in quart:
                    label = _quartile_label(quart[n])
                    break
            if not label:
                if rows and not quart:
                    return m.group(0)
                label = "top quartile" if m.group(2).lower() in _TOP_WORDS else "bottom quartile"
            new = (m.group(1) or "") + label
            fixes.append({"kind": "quarter", "before": m.group(0), "after": new})
            return new
        return _QUARTER_FIX.sub(sub, line)

    out = []
    for line in (text or "").split("\n"):
        out.append(line if line.strip().startswith(("|", ":::", "{{", "#")) else one(line))
    return "\n".join(out), fixes


def _locate(text: str, snippet: str):
    """(line index, segment index, segments) of the sentence a flag quotes, or None."""
    probe = re.sub(r"\s+", " ", (snippet or "").strip())[:80]
    if len(probe) < 12:
        return None
    for li, line in enumerate((text or "").split("\n")):
        if line.strip().startswith(("|", ":::", "{{")):
            continue
        segs = _SPLIT.split(line)
        for si, seg in enumerate(segs):
            if probe in re.sub(r"\s+", " ", seg):
                return li, si, segs
    return None


def _replace(text: str, snippet: str, new: str | None) -> str | None:
    hit = _locate(text, snippet)
    if hit is None:
        return None
    li, si, segs = hit
    lines = text.split("\n")
    if new is None:
        del segs[si]
    else:
        segs[si] = new
    lines[li] = " ".join(s for s in segs if s)
    if not lines[li].strip():
        del lines[li]
    return "\n".join(lines)


def fix_changes(text: str, flags: list[dict], shifts: list | None) -> tuple[str, list[dict]]:
    """A sentence that states a change a computed line carries is replaced by that line's own wording. Only when exactly one
    computed line names the sentence's metric; otherwise it is left for sentence repair."""
    fixes: list[dict] = []
    done: set[str] = set()
    shifts = [s for s in (shifts or []) if s.get("line")]
    for f in flags or []:
        if f.get("phrase") not in _CHANGE_PHRASES or f.get("snippet") in done:
            continue
        done.add(f.get("snippet"))
        sent_low = (f.get("snippet") or "").lower()
        cands = []
        for s in shifts:
            name = str(s.get("metric") or "").lower().strip()
            words = [w for w in re.findall(r"[a-z&]{3,}", name)]
            if name and (name in sent_low or (words and all(w in sent_low for w in words))):
                cands.append(s)
        if len(cands) != 1:
            continue
        line = str(cands[0]["line"]).strip()
        new = _replace(text, f.get("snippet") or "", line)
        if new is not None:
            fixes.append({"kind": "change", "before": f.get("snippet"), "after": line})
            text = new
    return text, fixes


def code_fixes(text: str, flags: list[dict], rows: list | None, shifts: list | None) -> tuple[str, list[dict]]:
    text, a = fix_quarters(text, rows)
    text, b = fix_changes(text, flags, shifts)
    return text, a + b


# --- step 2: sentence repair ----------------------------------------------------------------------------------

REPAIR_SYSTEM = (
    "You repair single sentences in an answer about SaaS benchmarks. You are given flagged sentences, the rule each broke, "
    "and the only facts you may use: stored figure rows and computed change lines. Use no other number. Cite with the [n] "
    "shown on the row you use. Keep each replacement short, plain and in the voice guide. If a sentence cannot be fixed "
    "from the rows given, drop it (null). For kind \"add\", write one new sentence to go after the lead. Reply with JSON "
    "only: {\"repairs\":[{\"id\":1,\"text\":\"...\"}]}, text null to drop.\n\nVOICE GUIDE\n")


def build_items(text: str, flags: list[dict]) -> list[dict]:
    """One item per distinct flagged sentence: its id, the sentence, one sentence either side, and every rule it broke.
    A flag with no locatable sentence becomes an "add" item (a sentence to insert after the lead)."""
    items: list[dict] = []
    by_snip: dict[str, dict] = {}
    all_segs: list[str] = []
    for line in (text or "").split("\n"):
        if not line.strip().startswith(("|", ":::", "{{", "#")):
            all_segs.extend(s for s in _SPLIT.split(line) if s.strip())
    for f in flags:
        snip = f.get("snippet") or ""
        hit = _locate(text, snip)
        if hit is None:
            key = "ADD:" + f.get("phrase", "")
            if key not in by_snip:
                it = {"id": len(items) + 1, "kind": "add", "sentence": "", "rules": [f["phrase"]], "note": snip}
                by_snip[key] = it
                items.append(it)
            continue
        li, si, segs = hit
        seg = segs[si]
        if seg in by_snip:
            by_snip[seg]["rules"].append(f["phrase"])
            continue
        k = all_segs.index(seg) if seg in all_segs else -1
        it = {"id": len(items) + 1, "kind": "replace", "sentence": seg.strip(), "rules": [f["phrase"]], "snippet": snip,
              "before": all_segs[k - 1].strip() if k > 0 else "", "after": all_segs[k + 1].strip() if 0 <= k < len(all_segs) - 1 else ""}
        by_snip[seg] = it
        items.append(it)
    return items


def build_prompt(items: list[dict], row_lines: list[str], shift_lines: list[str]) -> str:
    out = ["FLAGGED SENTENCES"]
    for it in items:
        rules = "; ".join(dict.fromkeys(RULE_TEXT.get(r, r) for r in it["rules"]))
        if it["kind"] == "add":
            out.append(f"[{it['id']}] kind: add. Rule: {rules}\n  Note: {it.get('note', '')}")
        else:
            out.append(f"[{it['id']}] kind: replace. Rule: {rules}\n  Sentence before: {it['before']}\n"
                       f"  FLAGGED: {it['sentence']}\n  Sentence after: {it['after']}")
    out.append("\nSTORED ROWS you may use ([n] is the citation number)")
    out.extend(row_lines[:80] or ["(none)"])
    out.append("\nCOMPUTED CHANGE LINES")
    out.extend(shift_lines or ["(none)"])
    return "\n".join(out)


def parse_repairs(raw: str, items: list[dict]) -> dict[int, str | None]:
    """{id: replacement text, or None to drop}. Anything unparseable returns {} (nothing is changed)."""
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return {}
    ids = {it["id"] for it in items}
    out: dict[int, str | None] = {}
    for r in data.get("repairs") or []:
        try:
            i = int(r.get("id"))
        except (TypeError, ValueError):
            continue
        if i in ids:
            t = r.get("text")
            out[i] = t.strip() if isinstance(t, str) and t.strip() else None
    return out


def splice(text: str, items: list[dict], repl: dict[int, str | None]) -> tuple[str, list[dict]]:
    """Put each replacement where its sentence was. Returns (text, [{rule, before, after}])."""
    repairs: list[dict] = []
    for it in items:
        if it["id"] not in repl:
            continue
        new = repl[it["id"]]
        rule = "; ".join(dict.fromkeys(it["rules"]))
        if it["kind"] == "add":
            if not new:
                continue
            paras = (text or "").split("\n")
            for i, ln in enumerate(paras):
                if ln.strip() and not ln.strip().startswith(("|", "#", "{{", ":::")):
                    segs = _SPLIT.split(ln)
                    paras[i] = " ".join([segs[0], new] + segs[1:])
                    break
            else:
                continue
            text = "\n".join(paras)
            repairs.append({"rule": rule, "before": "", "after": new})
            continue
        out = _replace(text, it["snippet"], new)
        if out is not None:
            text = out
            repairs.append({"rule": rule, "before": it["sentence"], "after": new})
    return text, repairs


# --- step 3: the full retry's correction message ---------------------------------------------------------------

def retry_message(flags: list[dict]) -> str:
    lines = ["Your answer broke these rules. Write the whole answer again, corrected, with the same format. "
             "Use only the sources already given."]
    for f in flags[:8]:
        lines.append(f"- {RULE_TEXT.get(f.get('phrase'), f.get('phrase'))} Flagged: {(f.get('snippet') or '')[:200]}")
    return "\n".join(lines)
