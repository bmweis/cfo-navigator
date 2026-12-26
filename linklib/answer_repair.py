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
    "basis stated for a report whose rows carry the other basis",
    "ranking question lead does not open on the largest computed change",
    "line held flat with no computed line",
    "unsourced explanation",
    "lead direction contradicts a report's own comparison",
    "first sentence has no figure",
    "lead opens on a report name",
    "gap or move stated as a finding without its pattern line",
    "figure quoted with a band its row does not carry",
    "order claimed that the pairwise counts do not support",
    "causal claim linking metrics or groups",
    "range end is not a current figure",
    "range in the lead needs both ends named and current",
    "sentence fragment",
    "figure not in its cited report",
    "figure differs from the report's row",
    "companion figure stated as the asked metric",
    "range mixes size scopes",
    "lead names a band other than the one asked",
    "lead range leaves out a chart figure",
    "range ends are subgroup figures",
})
# A repair cannot fix these by sentence alone: the lead itself is wrong. A failed repair falls back to one full retry.
# Round 4 (turn 204): a lead whose number matches no sent figure is structural too. Repair alone left "well above 100% of revenue"
# in place and added figures beside it, so the same flag shipped; a repair that keeps it is refused (lead_guard) and the full retry runs.
LEAD_NUMBER = "bottom line number matches no sent figure"
STRUCTURAL = frozenset({"first sentence has no figure", "lead opens on a report name", LEAD_NUMBER,
                        "ranking question lead does not open on the largest computed change",
                        "range in the lead needs both ends named and current"})

RULE_TEXT = {
    "arithmetic across reports": "Do not subtract or compare two reports' figures. Name each figure and its report; a difference is only a computed line.",
    "change written by the model with no computed line": "A change over time comes only from a computed line, in its own units and periods. Replace it with the computed line, or state the two figures with their periods and no change.",
    "percent change written by the model": "Never work out a percent change. Use a computed line, or state the figures.",
    "shift claim without a computed line": "A change of N points must equal a computed line. Use the computed line or drop the claim.",
    "number in what shifted with no computed line": "Only computed lines may appear as changes.",
    "no change exists claim with computed shifts": "Computed lines exist for this turn. Do not say no change data exists.",
    "figure in the prose that no sent row carries": "Every figure must be one a sent row or a cited article states. Use the row's value or drop the sentence.",
    "bottom line number matches no sent figure": "Every number in the lead must be a figure a sent row prints or a computed line. A total, sum or ratio across reports or bases is not a figure: delete it, never rephrase it. State the largest figures instead, each with its report and basis.",
    "quotes a figure whose statistic is not printed": "Say 'statistic not printed' for that figure; never call it a median, mean or percentile.",
    "lead quotes a plan or estimate figure": "A plan or estimate is not the lead. Lead with actuals.",
    "heuristic mixed with measured figures": "A planning heuristic is never in a range or sentence with measured figures. Give it alone, with its report and segment.",
    "heuristic attributed to another segment": "Give a heuristic only for the segment the report prints beside it.",
    "quarter used for a quartile": "p25 and p75 are the bottom and top quartile; never 'quarter'.",
    "vague range instead of figures": "No 'high 60s' or 'mid-teens'. A range is only between two named, cited figures.",
    "article claim about public companies, not asked": "The user did not ask about public companies. Drop the sentence.",
    "article claim on a metric the question did not ask about": "Stay on the asked metric. Drop the sentence.",
    "pair chart report not named in the prose": "Name each report the chart draws, with its figure.",
    "causal claim linking metrics or groups": "Remove the clause that says one measure or group explains, drives or leads to another. Keep every figure and its citation. A cause stays only if a cited source states it, and then names that source. If nothing is left once the clause is gone, drop the sentence (null).",
    "range end is not a current figure": "A range across reports uses only named, cited, current figures at both ends. Replace the range with each current figure and its report, or name the older edition and its year.",
    "range in the lead needs both ends named and current": "A range in the first two sentences names both ends, each a current figure with its own report and marker. Replace it with the two current figures and their reports (see the stored rows below); an older edition's figure may appear only in the body, named as older with its year.",
    "sentence fragment": "This is the back half of a sentence whose start was removed. Write it as one whole sentence from the stored rows, with each figure, its period and its citation, or drop it (null).",
    "unsourced explanation": "Remove the clause that explains why the figures differ. Keep every figure and its citation. A reason stays only if a cited source states it, and then names that source. Never replace it with a comment about missing sources or unexplained differences; if nothing is left once the explanation is gone, drop the sentence (null).",
    "lead direction contradicts a report's own comparison": "The reports do not all point the same way. Say so in the first sentence and give each report's direction, using the DIRECTION lines only.",
    "basis stated for a report whose rows carry the other basis": "Say each report's own basis (percent of ARR or percent of revenue) from its row; never say two reports share a basis unless both rows say so.",
    "ranking question lead does not open on the largest computed change": "The first sentence ranks the computed changes, the line moving most first, each with its size, span, report and basis.",
    "line held flat with no computed line": "Do not say a line held, stayed or remained at a value over time: a line that did not move has no computed change. Say 'no computed change' for it, or state each report's figure for its own period.",
    "citation ambiguous": "Two sources carry that figure. Name the report in the sentence and cite the one you mean.",
    "first sentence has no figure": "The first sentence is a bottom line with at least one figure from the sent rows.",
    "gap or move stated as a finding without its pattern line": "The check found this gap or move in no other report (or no other report prints it). Do not present it as a finding: give the figure, the report and its n, and say it is not seen elsewhere, or that no other report prints it. Use the PATTERN LINE below only; invent no count.",
    "figure quoted with a band its row does not carry": "Each figure goes with the band its own row prints (the BAND column of the stored rows). Fix the band or drop the clause; never borrow another report's band.",
    "order claimed that the pairwise counts do not support": "The pattern line's counts do not show that order. Say only what the PATTERN LINE below shows: name a group above another only when its count is the larger one, and say 'split' for an even count. Invent no count.",
    "figure not in its cited report": "A figure must come from the report the sentence cites or names. Use the figure that report's stored row prints (see the rows below), or drop the figure; never borrow another report's number.",
    "figure differs from the report's row": "The report's own row for this metric and band prints a different value. Use the stored value given in the hint, or drop the figure; never keep a number the report does not print for that metric.",
    "companion figure stated as the asked metric": "This figure belongs to a related measure, not the asked metric. Name the related measure beside the figure (in its own sentence), or drop the figure. Never put it in the lead or in a range with the asked metric.",
    "range mixes size scopes": "A range uses figures for one size scope only. State each figure with its own band, or keep only the figures for the asked band.",
    "lead names a band other than the one asked": "The lead names the band the user asked about. A different band goes after it, marked as a neighbouring or wider band.",
    "lead range leaves out a chart figure": "The lead's range must include the typical figure for the asked band that the chart shows. Rewrite the range to cover it, or state the figures one by one.",
    "range ends are subgroup figures": "A range's ends are all-company figures. A subgroup's figure (a business model, an AI group, a stage) is stated separately with its group name.",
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


# Round 19, item 3. Flags that concern only the bottom-line paragraph. With the code-written lead on, code replaces that paragraph
# whatever the model wrote, so a repair call or a full second draft for one of these buys nothing (turns 330 and 331 paid $0.19 and $0.20
# against about $0.09 for similar turns). They stay recorded on the turn; they only stop triggering a repair or a retry.
LEAD_ONLY = frozenset({
    "first sentence has no figure", "opens without the AI spread", "lead opens on a report name", LEAD_NUMBER,
    "ranking question lead does not open on the largest computed change",
    "range in the lead needs both ends named and current",
    "lead names a band other than the one asked", "lead range leaves out a chart figure", "range ends are subgroup figures",
    "lead quotes a plan or estimate figure", "lead direction contradicts a report's own comparison",
})


def triggering(flags: list[dict], lead_replaced: bool = False) -> list[dict]:
    return [f for f in flags or [] if f.get("phrase") in TRIGGER_PHRASES and not (lead_replaced and f.get("phrase") in LEAD_ONLY)]


def structural(flags: list[dict], lead_replaced: bool = False) -> list[dict]:
    return [f for f in flags or [] if f.get("phrase") in STRUCTURAL and not (lead_replaced and f.get("phrase") in LEAD_ONLY)]


def lead_only_skipped(flags: list[dict]) -> list[str]:
    """The distinct lead-only flag phrases on a draft (recorded when the code lead makes them moot)."""
    return sorted({f.get("phrase") for f in flags or [] if f.get("phrase") in LEAD_ONLY})


# --- step 1: code fixes ---------------------------------------------------------------------------------------

_SPLIT_RX = re.compile(r"(?<=[.!?\]])\s+(?=[A-Z0-9$\"'(])")
_SENTENCE_END = re.compile(r"""[.!?]["'\u201d\u2019)]*(?:\[\d{1,3}\])*$""")
from .sentences import ABBREV as _ABBREV  # noqa: E402  (round 13, B1)


class _SafeSplit:
    """The sentence splitter the repairs use. The bare regex ends a sentence at "]" plus a capital letter, so a marker in the
    MIDDLE of a sentence ("...at 107%[1] NDR versus AI-enabled...") read as a boundary and a repair inserted a whole new
    sentence there (round 6, B3, turn 215). A segment that does not itself end a sentence is joined to the next one."""

    def split(self, text: str) -> list[str]:
        out: list[str] = []
        for seg in _SPLIT_RX.split(text or ""):
            if out and (not _SENTENCE_END.search(out[-1].rstrip()) or _ABBREV.search(out[-1])):
                out[-1] = out[-1] + " " + seg
            else:
                out.append(seg)
        return out


_SPLIT = _SafeSplit()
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


# Round 6, B2: statistic shorthand in prose ("p25", "p75") becomes the level word. The words follow the metric's direction: on a
# higher-is-better or neutral metric p75 is the top quartile and p25 the bottom one; on a lower-is-better metric (CAC payback,
# churn) p25 is the GOOD end, and the answer rules forbid "top/bottom quartile" there (they read backwards), so it is the best
# or worst quartile. Prose only: tables and "See the numbers" keep their own statistic columns.
_SHORTHAND = re.compile(r"\bp(10|25|75|90)\b", re.I)
_SHORTHAND_WORDS = {
    "higher": {"10": "bottom decile", "25": "bottom quartile", "75": "top quartile", "90": "top decile"},
    "lower": {"10": "best decile", "25": "best quartile", "75": "worst quartile", "90": "worst decile"},
}


def fix_statistic_shorthand(text: str, rows: list | None) -> tuple[str, list[dict]]:
    from . import figures as fg
    row_dirs = {fg.metric_direction(r) for r in (rows or [])}
    all_lower = bool(row_dirs) and row_dirs == {"lower"}
    fixes: list[dict] = []

    def one(line: str) -> str:
        out = []
        for sent in _SPLIT.split(line):
            if not _SHORTHAND.search(sent):
                out.append(sent)
                continue
            lower = all_lower or fg.metric_direction(sent) == "lower"
            words = _SHORTHAND_WORDS["lower" if lower else "higher"]

            def sub(m: re.Match) -> str:
                new = words[m.group(1)]
                fixes.append({"kind": "shorthand", "before": m.group(0), "after": new})
                return new
            out.append(_SHORTHAND.sub(sub, sent))
        return " ".join(out)

    lines = []
    for line in (text or "").split("\n"):
        lines.append(line if line.strip().startswith(("|", ":::", "{{", "#")) or not line.strip() else one(line))
    return "\n".join(lines), fixes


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


_STAT_WORD = re.compile(r"\b(median|mean|average|typical)\s+", re.I)
_STAT_NOUN = re.compile(r"\b(a|an|the)\s+(?:median|mean|average|typical)\s+(?=(?:of|at|is|was|stands|sits|comes)\b)", re.I)
_PCT_FIG = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?(?:%|percent\b)", re.I)


def fix_unprinted_statistic(text: str, rows: list | None) -> tuple[str, list[dict]]:
    """A sentence that puts "median", "mean", "average" or "typical" beside a figure whose row prints no statistic loses the
    word (turn 189: "Emergence puts AI-native median NRR at 132%" for a figure the report does not label). A value that a
    row with a printed statistic also carries is left alone, and so is a sentence that says "not printed"."""
    from . import figures as fg
    from .answer_lint import _row_value
    unprinted: set[float] = set()
    printed: set[float] = set()
    for r in rows or []:
        v = _row_value(r)
        if v is None:
            continue
        (unprinted if fg.statistic_not_printed(r) else printed).add(round(float(v), 1))
    unprinted -= printed
    if not unprinted:
        return text, []
    fixes: list[dict] = []
    out_lines = []
    for line in (text or "").split("\n"):
        if line.strip().startswith(("|", "#", "{{", ":::")):
            out_lines.append(line)
            continue
        segs = _SPLIT.split(line)
        for i, sent in enumerate(segs):
            if "not printed" in sent.lower() or not _STAT_WORD.search(sent):
                continue
            figs = [(m.start(), round(float(m.group(1)), 1)) for m in _PCT_FIG.finditer(sent)]

            def hits_unprinted(m):
                """True when the first figure after the word (within 60 characters) is an unprinted-statistic value."""
                nxt = next(((pos, v) for pos, v in figs if m.end() <= pos <= m.end() + 60), None)
                return bool(nxt) and nxt[1] in unprinted

            def noun(m):
                return m.group(1) + " figure " if hits_unprinted(m) else m.group(0)

            new = _STAT_NOUN.sub(noun, sent)
            figs = [(m.start(), round(float(m.group(1)), 1)) for m in _PCT_FIG.finditer(new)]       # offsets moved
            lead_cap = bool(re.match(r"\s*(?:median|mean|average|typical)\b", new, re.I)) and any(
                hits_unprinted(m) for m in _STAT_WORD.finditer(new[:40]))
            new = _STAT_WORD.sub(lambda m: "" if hits_unprinted(m) else m.group(0), new)
            if lead_cap:
                new = new[:1].upper() + new[1:]
            if new != sent:
                fixes.append({"kind": "unprinted_statistic", "before": sent.strip()[:200], "after": new.strip()[:200]})
                segs[i] = new
        out_lines.append(" ".join(segs))
    return "\n".join(out_lines), fixes


_MARK = re.compile(r"\[(\d{1,3})\]")
_BAND_MENTION = re.compile(r"\$\s?\d[\d.,]*\s?[MKB]?\s?[\u2013\u2014\-]\s?\$?\s?\d[\d.,]*\s?[MKB]\b")


def fix_bands(text: str, rows: list | None, cite) -> tuple[str, list[dict]]:
    """A sentence names a size band that the row it cites does not carry ("at $10M-$20M ARR ran 26%" under a $5-20M row,
    turn 190): the band is replaced with the row's own printed band. Only when the sentence cites a sent row whose figure it
    states, every such row carries one band, and no row carries the band the sentence names."""
    from . import figures as fg, table_render as tr
    if not rows or cite is None:
        return text, []
    from .answer_lint import _row_value
    fixes: list[dict] = []
    out_lines = []
    for line in (text or "").split("\n"):
        if line.strip().startswith(("|", "#", "{{", ":::")):
            out_lines.append(line)
            continue
        segs = _SPLIT.split(line)
        for i, sent in enumerate(segs):
            marks = {int(m) for m in _MARK.findall(sent)}
            mentions = list(_BAND_MENTION.finditer(sent))
            if not marks or not mentions:
                continue
            clean = _MARK.sub("", sent)
            nums = {round(float(m.group(1)), 1) for m in _PCT_FIG.finditer(clean)}
            cand = [r for r in rows if cite(r) in marks and _row_value(r) is not None and round(float(_row_value(r)), 1) in nums]
            bands = {fg._band_key(r.get("band")): r.get("band") for r in cand if str(r.get("band") or "").strip().lower() not in ("", "all", "all sizes")}
            if len(bands) != 1:
                continue
            (bkey, braw), = bands.items()
            new = sent
            for m in reversed(mentions):
                if fg._band_key(m.group(0)) == bkey:
                    continue
                new = new[:m.start()] + tr.band_display(str(braw)) + new[m.end():]
            if new != sent:
                fixes.append({"kind": "band", "before": sent.strip()[:200], "after": new.strip()[:200]})
                segs[i] = new
        out_lines.append(" ".join(segs))
    return "\n".join(out_lines), fixes


_PCT_LABEL = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*(?:of\s+(?:headcount|employees|people)\s+)?")
_LABEL_WORDS = re.compile(r"[A-Za-z&][A-Za-z&/]*")


def fix_function_labels(text: str, rows: list | None) -> tuple[str, list[dict]]:
    """A headcount share in prose whose function word is another function's label ("50% R&D" when the sent rows print 50
    for S&M and 41 for R&D). Fixed only when the figure is printed for exactly ONE function and for no row of the one named:
    the label is swapped to that function's printed name. Anything less certain is left to the lint."""
    if not rows:
        return text, []
    from . import figures as fg
    shares: dict[str, set] = {}
    shown: dict[str, str] = {}
    for r in rows:
        if fg.row_table_kind(r) != "headcount_share" or r.get("value_num") is None or not fg.mix_function_ok(r):
            continue
        name = fg.share_function(r)
        fk = fg.function_key(name)
        if fk:
            shares.setdefault(fk, set()).add(round(float(r["value_num"]), 1))
            shown.setdefault(fk, name.strip())
    if len(shares) < 2:
        return text, []
    fixes: list[dict] = []
    out_lines = []
    for line in (text or "").split("\n"):
        if line.strip().startswith(("|", "#", "{{", ":::")) or not line.strip():
            out_lines.append(line)
            continue
        plain_spend = re.search(r"\bof\s+(?:total\s+)?(?:revenue|arr)\b|\bspend\b|\bexpenses?\b|\bopex\b", line, re.I)
        edits = []
        for m in ([] if plain_spend else _PCT_LABEL.finditer(line)):
            v = round(float(m.group(1)), 1)
            after = line[m.end():m.end() + 40]
            w = _LABEL_WORDS.match(after)
            if not w:
                continue
            for k in (3, 2, 1):
                words = _LABEL_WORDS.findall(after)[:k]
                if len(words) < k:
                    continue
                span = re.match(r"\s*".join(re.escape(x) for x in words), after)
                fk = fg.function_key(" ".join(words))
                if fk in shares and span:
                    if v not in shares[fk]:
                        owners = [g for g, vals in shares.items() if g != fk and v in vals]
                        if len(owners) == 1:
                            a = m.end() + span.start()
                            edits.append((a, m.end() + span.end(), shown[owners[0]], " ".join(words)))
                    break
        for a, b, new, old in reversed(edits):
            line = line[:a] + new + line[b:]
            fixes.append({"kind": "function_label", "before": old, "after": new})
        out_lines.append(line)
    return "\n".join(out_lines), fixes


RANKING_FLAG = "ranking question lead does not open on the largest computed change"


def fix_ranking_lead(text: str, flags: list[dict], ranking: dict | None, cite=None) -> tuple[str, list[dict]]:
    """A ranking question whose lead does not rank the computed changes gets the code-built ranking sentence in place of that
    lead sentence (no model call, nothing worked out: every number is a computed line's own)."""
    f = next((x for x in flags or [] if x.get("phrase") == RANKING_FLAG), None)
    if f is None or not (ranking or {}).get("shifts"):
        return text, []
    from . import table_render as tr
    new = tr.ranking_sentence(ranking["shifts"], ranking.get("intent", ""), cite, ranking.get("none_lines") or [])
    if not new:
        return text, []
    out = _replace(text, f.get("snippet") or "", new)
    if out is None:
        return text, []
    return out, [{"kind": "ranking lead", "before": f.get("snippet"), "after": new}]


def code_fixes(text: str, flags: list[dict], rows: list | None, shifts: list | None, cite=None, ranking: dict | None = None) -> tuple[str, list[dict]]:
    text, a = fix_quarters(text, rows)
    text, b = fix_changes(text, flags, shifts)
    text, c = fix_unprinted_statistic(text, rows)
    text, d = fix_bands(text, rows, cite)
    text, e = fix_function_labels(text, rows)
    text, g = fix_ranking_lead(text, flags, ranking, cite)
    text, h = fix_statistic_shorthand(text, rows)
    return text, a + b + c + d + e + g + h


# --- step 2: sentence repair ----------------------------------------------------------------------------------

REPAIR_SYSTEM = (
    "You repair single sentences in an answer about SaaS benchmarks. You are given flagged sentences, the rule each broke, "
    "and the only facts you may use: stored figure rows and computed change lines. Use no other number. Cite with the [n] "
    "shown on the row you use. Never add a statistic word (median, mean, average, typical, quartile) the row's statistic does "
    "not state; a row marked 'statistic not printed' is quoted as a figure only. A flagged LEAD stays a bottom line with at least "
    "one figure from the rows and keeps the figures it already states. Never say that something is missing, unavailable or "
    "cannot be confirmed: the rows you see are not every row the answer shows (it also has charts and tables you cannot see). "
    "Fix only the flagged words; a sentence whose figures are all in the rows keeps them. Keep each replacement short, plain and in the voice guide. If a sentence cannot be fixed "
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
    lead = all_segs[0].strip() if all_segs else ""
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
            if f.get("stored") and not by_snip[seg].get("hint"):          # a second flag on the sentence may be the one that knows the stored value
                by_snip[seg]["hint"] = f"the report's stored value is {f['stored']}"
            continue
        k = all_segs.index(seg) if seg in all_segs else -1
        it = {"id": len(items) + 1, "kind": "replace", "sentence": seg.strip(), "rules": [f["phrase"]], "snippet": snip, "lead": seg.strip() == lead,
              "hint": (f"the report's stored value is {f['stored']}" if f.get("stored") else ""),
              "before": all_segs[k - 1].strip() if k > 0 else "", "after": all_segs[k + 1].strip() if 0 <= k < len(all_segs) - 1 else ""}
        by_snip[seg] = it
        items.append(it)
    return items


def row_line(n, r: dict) -> str:
    """One stored row for the repair prompt, with the statistic the report actually prints ("statistic not printed" when it
    prints none, so the model never adds one)."""
    from . import figures as fg
    stat = "statistic not printed" if fg.statistic_not_printed(r) else (r.get("statistic") or "")
    return (f"[{n or '-'}] {fg.report_cite_name(r)} | {r.get('metric')} | {r.get('band') or 'all'} | "
            f"{r.get('segment') or 'all'} | {r.get('data_period')} | {stat} | {r.get('value')} {r.get('unit') or ''}")


_MID_BREAK = re.compile(r"[^.!?\]\s\[](?:\s*\[\d{1,3}\])+\s+[A-Z]")


def mid_sentence_breaks(text: str) -> int:
    """How many places in the lead paragraph look like a sentence break inside a sentence: a citation marker after a word or
    figure (no full stop before it) and then a capital letter, which is where a sentence was spliced into another (turn 215)."""
    from .answer_strip import lead_span
    lines = (text or "").split("\n")
    span = lead_span(lines)
    if not span:
        return 0
    return len(_MID_BREAK.findall(" ".join(l.strip() for l in lines[span[0]:span[1]])))


def lead_guard(rows: list | None, shifts: list | None = None):
    """A splice guard: refuse a replacement that makes the first sentence break a lead rule the text did not already break,
    and one that still carries a lead number no sent figure (or computed line) carries when the text had that flag: a repair
    that keeps the number is no repair, and the full retry takes over (round 4, turn 204)."""
    from . import answer_lint as al, prose_lint as pl

    def phrases(t):
        found = {f["phrase"] for f in al.lead_without_figure_problems(t)}
        found |= {f["phrase"] for f in al.bottom_line_problems(t, rows or [], shifts)}
        found |= {f["phrase"] for f in pl.lead_names_report_problems(t, rows or [])}
        return found

    def guard(old: str, new: str) -> str:
        # Round 6, B1: a repair never lengthens the lead (turn 207's repair made a two-sentence lead three; turn 204's grew the
        # prose from 202 to 219 words). The lead keeps its sentence count; a full (two-sentence) lead does not gain words either.
        from .answer_strip import lead_stats
        (os_, ow), (ns_, nw) = lead_stats(old), lead_stats(new)
        if os_ and (ns_ > os_ or (os_ >= 2 and nw > ow)):
            return "would lengthen the lead"
        if mid_sentence_breaks(new) > mid_sentence_breaks(old):
            return "would put a sentence break inside a sentence"
        before, after = phrases(old), phrases(new)
        added = after - before
        if added:
            return "would break the lead rule: " + ", ".join(sorted(added))
        if LEAD_NUMBER in before and LEAD_NUMBER in after and old != new:
            return "the lead still carries a number no sent figure carries"
        return ""
    return guard


def build_prompt(items: list[dict], row_lines: list[str], shift_lines: list[str], pattern: str = "") -> str:
    out = ["FLAGGED SENTENCES"]
    for it in items:
        rules = "; ".join(dict.fromkeys(RULE_TEXT.get(r, r) for r in it["rules"]))
        if it["kind"] == "add":
            out.append(f"[{it['id']}] kind: add. Rule: {rules}\n  Note: {it.get('note', '')}")
        else:
            out.append(f"[{it['id']}] kind: replace. Rule: {rules}"
                       + ("\n  This is the LEAD: keep it a bottom line with figures, and keep every figure and the range it states." if it.get("lead") else "")
                       + (f"\n  Hint: {it['hint']}" if it.get("hint") else "")
                       + f"\n  Sentence before: {it['before']}\n"
                       f"  FLAGGED: {it['sentence']}\n  Sentence after: {it['after']}")
    out.append("\nSTORED ROWS you may use ([n] is the citation number)")
    out.extend(row_lines[:80] or ["(none)"])
    out.append("\nCOMPUTED CHANGE LINES")
    out.extend(shift_lines or ["(none)"])
    if pattern:
        out.append("\nPATTERN LINE (built by the system from stored reports; quote its counts, invent none)")
        out.append(pattern)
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


def _same(a: str, b: str) -> bool:
    return re.sub(r"\s+", " ", (a or "").strip()) == re.sub(r"\s+", " ", (b or "").strip())


_MISSING_CLAIM = re.compile(
    r"\bno\b[^.\n]{0,60}\b(?:appears?|appear|found|printed|stated|available|on file|in the (?:stored|sent) rows)\b"
    r"|\b(?:can(?:'|\u2019)?t|cannot|could not|unable to) be (?:confirmed|verified|checked|determined)\b"
    r"|\b(?:isn(?:'|\u2019)?t|is not|aren(?:'|\u2019)?t|are not) (?:available|in the (?:stored|sent) rows|printed|stated)\b"
    r"|\bnot (?:in|among) the (?:stored|sent) (?:rows|data|figures)\b", re.I)


def claims_missing(text: str | None) -> bool:
    """A repair may never tell the reader something is missing ("No ACV-band breakdown appears in the stored rows", turn 196):
    the repair cannot see what the answer's own charts and tables hold, and the claim was false."""
    return bool(text) and bool(_MISSING_CLAIM.search(text))


def _figs(sent: str):
    from . import citation_check as cc
    clean = cc._MARK.sub("", sent or "")
    return [(cc._round(m.group(1)), cc.fam_of(m.group(2))) for m in cc._FIG.finditer(clean)]


def protected(rows: list | None, shifts: list | None = None):
    """A function(sentence) -> bool: True when the sentence states at least one figure and EVERY figure traces to a row the
    answer renders (or an endpoint or size of a computed shift). Such a sentence is never dropped or rewritten by a repair,
    except to keep its figures (turn 196: a true sentence about the ACV split was replaced by a false one)."""
    from . import citation_check as cc
    carry: set = set()
    for r in rows or []:
        c = cc.row_carry(r)
        if c:
            carry.add(c)
    for x in shifts or []:
        for k in ("size",):
            try:
                carry.add((round(float(x.get(k)), 1), "*"))
            except (TypeError, ValueError):
                pass
        for end in ("from", "to"):
            try:
                carry.add((round(float(re.sub(r"[^\d.]", "", str((x.get(end) or {}).get("value", "")))), 1), "*"))
            except ValueError:
                pass

    def check(sent: str) -> bool:
        figs = [f for f in _figs(sent) if f[0] is not None and f[1]]
        return bool(figs) and all(cc._carries(carry, f) for f in figs)
    return check


def splice(text: str, items: list[dict], repl: dict[int, str | None], guard=None, discarded: list | None = None,
           keep=None) -> tuple[str, list[dict]]:
    """Put each replacement where its sentence was. Returns (text, [{rule, before, after}]).

    `guard(old_text, new_text) -> reason or ""` can refuse a replacement (the lead must stay a bottom line with figures): the
    original sentence is kept with its flag and the refusal goes to `discarded`. A reply that returns the sentence unchanged is
    not spliced and is recorded in `discarded` as "unchanged" (it was charged for and fixed nothing)."""
    repairs: list[dict] = []

    def drop(it, new, why):
        if discarded is not None:
            discarded.append({"rule": "; ".join(dict.fromkeys(it["rules"])), "before": it.get("sentence", ""), "after": new or "", "why": why})

    for it in items:
        if it["id"] not in repl:
            continue
        new = repl[it["id"]]
        rule = "; ".join(dict.fromkeys(it["rules"]))
        # Round 6: an unsourced explanation is removed, not swapped for commentary about missing sources (turn 215: "The figures
        # across reports vary without a single cited explanation."). A replacement that keeps no figure is that commentary: drop.
        if (it["kind"] != "add" and new and set(it["rules"]) <= {"unsourced explanation", "causal claim linking metrics or groups"} and not re.search(r"\d", new)):
            new = None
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
        if new is not None and _same(new, it["sentence"]):
            drop(it, new, "unchanged")
            continue
        if claims_missing(new):
            drop(it, new, "claims something is missing")
            continue
        if keep is not None and it["kind"] != "add" and keep(it["sentence"]):
            # Every figure of this sentence traces to a rendered row: it is dropped or rewritten only if the new text keeps
            # every one of its figures.
            old_f = {f for f in _figs(it["sentence"]) if f[0] is not None and f[1]}
            new_f = {f for f in _figs(new or "") if f[0] is not None and f[1]}
            if new is None or not old_f <= new_f:
                drop(it, new, "every figure traces to a rendered row")
                continue
        out = _replace(text, it["snippet"], new)
        if out is None:
            continue
        if guard is not None:
            why = guard(text, out)
            if why:
                drop(it, new, why)
                continue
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
