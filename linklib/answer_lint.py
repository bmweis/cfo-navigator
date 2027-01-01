"""Flag-only lint for an answer's claims (retest fixes, Part C3, 2026-10).

The answer rules (linklib.answer_rules) say: no cause unless a cited source states it,
no advice, no "practical read". They are instructions, so a breach is possible; this
finds the likely ones afterwards. It flags and never rewrites: the flags are stored in
ask_questions.lint_flags and shown on the admin report row.

A flag is a trigger phrase ("driven by", "reflects", "likely", "almost certainly",
"good threshold", "should") within about 12 words of a number, in a sentence that
carries no [n] citation marker. "practical read" is flagged wherever it appears (the
rules ban it outright). Known false positives are listed in tests/test_answer_lint.py.
"""
from __future__ import annotations

import re

from . import drivers as _drv
from . import prose_lint as _prose
from . import ai_spread as _ais
from . import corroborate as _corr

WINDOW_WORDS = 12
TRIGGERS = ("driven by", "reflects", "reflecting", "likely", "almost certainly", "good threshold", "should")
ALWAYS = ("practical read",)
# An inference bolted on after a figure, flagged even in a sentence that carries an [n]: the
# citation covers the number, not the conclusion drawn from it. Flag only, never stripped.
INFERENCE = (
    ("meaning", re.compile(r"(?:—|,)\s*meaning\b", re.I)),
    ("which means", re.compile(r"\bwhich means\b", re.I)),
    ("attractive to investors", re.compile(r"\battractive to investors\b", re.I)),
    ("is the floor for", re.compile(r"\bis the floor for\b", re.I)),
    # A prediction about what stored medians cover or what a kind of company spends, after a figure.
    ("will understate", re.compile(r"\bwill (?:understate|overstate)\b", re.I)),
    ("typically spends", re.compile(r"\btypically spends?\b", re.I)),
    # Characterization the rules ban. Any sentence, cited or not; "material" also matches the noun
    # ("source material"), a known false positive.
    ("meaningful", re.compile(r"\bmeaningful\b", re.I)),
    ("material", re.compile(r"\bmaterial\b", re.I)),
    ("significant", re.compile(r"\bsignificant\b", re.I)),
    ("sharp", re.compile(r"\bsharp\b", re.I)),
    ("steep", re.compile(r"\bsteep\b", re.I)),
)
# Characterization that still gets past the strip. Flag only, any sentence, cited or not; never stripped.
# Known false positives: "stable" in "a stable value", "toward the" in a spatial or procedural sentence,
# "healthy" in a quoted metric name ("healthy ARR growth" a report prints), "attractive" in a report title.
CHARACTERIZATION = (
    ("high end of", re.compile(r"\bhigh end of\b", re.I)),
    ("low end of", re.compile(r"\blow end of\b", re.I)),
    ("relatively stable", re.compile(r"\brelatively stable\b", re.I)),
    ("stable", re.compile(r"\bstable\b(?<!relatively stable)", re.I)),
    ("structurally", re.compile(r"\bstructurally\b", re.I)),
    ("toward the", re.compile(r"\btoward the\b", re.I)),
    ("healthy", re.compile(r"\bhealthy\b", re.I)),
    ("attractive", re.compile(r"\battractive\b(?! to investors)", re.I)),
    ("rule of thumb", re.compile(r"\brule[- ]of[- ]thumb\b", re.I)),
    # An inference stated as agreement ("consistent with the headcount contraction"). Known false positive:
    # "consistent with the report's definition" and other plain statements of fit.
    ("consistent with", re.compile(r"\bconsistent with\b", re.I)),
    # Same inference with an adverb ("directionally consistent"). Same known false positive as above.
    ("directionally consistent", re.compile(r"\bdirectionally consistent\b", re.I)),
)
# A trend claim in a sentence with no figure: nothing shown supports it. Flag only. Stripping is not
# safe here (the same words open true sentences with a number in the next clause), so the admin row shows it.
TREND = (
    ("broad-based", re.compile(r"\bbroad-based\b", re.I)),
    ("across all", re.compile(r"\bacross all\b", re.I)),
    ("compression is", re.compile(r"\bcompression is\b", re.I)),
)
# A change worked out in the answer ("a drop of 61", "down 5 points", "12% higher") with no
# "derived, not in report" in the sentence. A change a report states, with a citation, is flagged
# too (known false positive): the lint cannot tell who computed it.
DERIVED_CHANGE = re.compile(
    r"\b(?:a\s+)?(?:drop|decline|fall|decrease|increase|rise|gain)\s+of\s+\$?\d"
    r"|\b(?:down|up)\s+\$?\d[\d.,]*\s*(?:%|points?|pts|pp|percentage points)?"
    r"|\b\d[\d.,]*%\s+(?:(?:higher|lower|more|less)\b|(?:above|below)\b(?!\s*(?:\$|\d|the\s+\$"
    r"|(?:it|that|this|them|those|these|(?:the\s+)?(?:median|threshold|line|band))\b)))", re.I)
DERIVED_LABEL = "derived, not in report"
# A computed shift line is labelled this way instead (figures.compute_shifts).
DERIVED_LABELS = (DERIVED_LABEL, "derived from stored reports")

from .sentences import SPLITTER as _SENTENCE  # noqa: E402  (splits after a citation marker too)

# A change the sentence states is a computed one when its magnitude AND unit match a computed shift line
# (points against percent). Magnitude and unit only: it does not check which metric the sentence names, so a
# right number on the wrong metric clears the label flag (known residual risk; reopen if a production answer shows it).
_CHANGE_NUM = re.compile(r"\d[\d.,]*")
_CHANGE_UNIT = re.compile(r"\s*(%|percent\b|percentage\s+points?|points?\b|pts\b|pp\b)", re.I)


def _change_matches_computed(sent: str, shifts: list | None) -> bool:
    """True when `sent` has at least one DERIVED_CHANGE match and every match carries a magnitude and a unit that
    equal a computed shift's size and kind (points for "points/pts/pp", relative for "%") within 0.1."""
    if not shifts:
        return False
    found = False
    for m in DERIVED_CHANGE.finditer(sent):
        found = True
        n = _CHANGE_NUM.search(m.group(0))
        if not n:
            return False
        try:
            mag = float(n.group(0).replace(",", "").rstrip("."))
        except ValueError:
            return False
        u = _CHANGE_UNIT.match(sent, m.start() + n.end())
        if not u:
            return False
        kind = "relative" if u.group(1).lower() in ("%", "percent") else "points"
        if not any(x.get("kind") == kind and abs(mag - float(x.get("size", -1))) < 0.1 for x in shifts):
            return False
    return found
_MARKER = re.compile(r"\[\d+\]")
_NUMBER = re.compile(r"\$?\d[\d,]*(?:\.\d+)?%?|\d+x")
_WORD = re.compile(r"\S+")


def _numbers_near(words: list[str], start: int, end: int) -> bool:
    lo, hi = max(0, start - WINDOW_WORDS), min(len(words), end + WINDOW_WORDS)
    return any(_NUMBER.search(w) for w in words[lo:start] + words[end:hi])


# "up 6 points" / "down 3.5 pp": a claimed change that must match a computed shift line.
_SHIFT_CLAIM = re.compile(r"\b(?:up|down|rose|fell|increased|decreased|gained|dropped)\s+(?:by\s+)?(\d+(?:\.\d+)?)\s*(?:percentage\s+points?|points?|pts|pp)\b", re.I)
# Two numbers in one table cell ("33% + 40%").
_TWO_VALUES_CELL = re.compile(r"\d[\d.,]*\s*%?\s*\+\s*\d[\d.,]*\s*%?|\d[\d.,]*\s*%\s*/\s*\d[\d.,]*\s*%?")

# A number that names a group or a period, not a figure: "top-10", "top 10", "Q2", "10-company".
_LABEL_NUMBERS = re.compile(r"\btop[- ]\d+\b|\bQ\d\b|\b\d+-company\b|\b[A-Za-z]+-\d+\b", re.I)

_ROW_MARKER_AFTER_PIPE = re.compile(r"^\s*\|.*\|\s*(?:\[\d{1,2}\]\s*)+$")


_WHAT_SHIFTED = re.compile(r"^\s*(?:#{1,6}\s*|\*\*)?what shifted\b", re.I)
_LEFT_OUT = re.compile(r"^\s*(?:\*\*|_)?left out\b", re.I)
_HEADING = re.compile(r"^\s*(?:#{1,6}\s+\S|\*\*[^*]+\*\*\s*$)")


_BAND_TEXT = re.compile(r"[<>]?\$\d[\d.,]*\s*[MKBmkb]?\s*(?:-|\u2013|to)\s*\$?\d[\d.,]*\s*[MKBmkb]?(?:\s*(?:ARR|revenue))?|\$\d[\d.,]*\s*[MKBmkb]\+?(?:\s*(?:ARR|revenue))?", re.I)
_SCOPE_SENTENCE = re.compile(r"\b(?:no|not|none|without|neither|nor|never|cannot|does not|do not|has no|have no|is no)\b", re.I)
_INFERENCE = re.compile(r"\b(?:may|might|could|likely|probably|would)\b[^.\n]{0,50}?\b(?:run|be|sit|come in|land)?\s*(?:somewhat |slightly |a bit |much )?(?:higher|lower|above|below)\b", re.I)


def inference_problems(text: str) -> list[dict]:
    """Flag-only. A sentence with no figure that infers where the user's own company would land against the medians
    ("a sales-heavy company may run higher on S&M than these medians show"). Table rows and sentences with a
    figure are not judged. Known false positive: a hedge about a stored figure ("may be higher in the 2023 report")
    with no number in the sentence."""
    out: list[dict] = []
    for line in (text or "").split("\n"):
        if line.strip().startswith("|"):
            continue
        for sent in _SENTENCE.split(line):
            if _NUMBER.search(re.sub(r"\[\d+\]", "", sent)):
                continue
            if _INFERENCE.search(sent) and re.search(r"\b(?:your|yours|a|an|the)\b[^.]{0,40}\b(?:company|business|team|org|motion|model|firm)\b|\byou\b", sent, re.I):
                out.append({"phrase": "inference about the user's own situation with no source", "snippet": sent.strip()[:200]})
    return out


# A gap or trend claim with no figure (#857, 2027-01-01): turn 213's lead said "the gap widens when you look at
# top-quartile or AI-native cuts" with no number, so change_claim_problems (needs "from X to Y"), inference_problems
# and the answer strip all missed it. "narrow"/"wide" as adjectives ("a narrow range") are not verbs and don't match.
_GAP_TREND = re.compile(
    r"\b(?:widen(?:s|ed|ing)?|narrow(?:s|ed|ing))\b"
    r"|\b(?:gap|spread|difference|distance)\s+(?:is\s+|keeps\s+|has\s+been\s+)?"
    r"(?:grow(?:s|ing)?|shrink(?:s|ing)?|clos(?:es|ing)|grew|shrank|closed|larger|bigger|smaller)\b"
    r"|\btrend(?:s|ed|ing)?\s+(?:up|down|upward|downward|higher|lower)\b"
    r"|\b(?:accelerat|decelerat)(?:e|es|ed|ing)\b"
    r"|\bkeeps?\s+(?:rising|climbing|falling|growing|shrinking)\b", re.I)
_QUOTED = re.compile(r"\"[^\"\n]*\"|\u201c[^\u201d\n]*\u201d|\*\*[^*\n]+\*\*|_[^_\n]+_")


def gap_trend_problems(text: str) -> list[dict]:
    """Flag-only, whole answer. A sentence that says a gap or trend grows, narrows or speeds up, with no figure in
    the sentence ("the gap widens when you look at top-quartile or AI-native cuts"). Table rows and the "What
    shifted" section (its own check) are skipped, and so is anything in quotes, bold or italics, where a metric
    name or report title can hold "widens". A year, a quartile label or a citation marker is not a figure.
    Known false positive: a figure-free sentence that restates a computed change from the sentence before it."""
    out: list[dict] = []
    inside = False
    for line in (text or "").split("\n"):
        if _WHAT_SHIFTED.match(line):
            inside = True
            continue
        if inside and (_HEADING.match(line) or _LEFT_OUT.match(line)):
            inside = False
        if inside or line.strip().startswith("|"):
            continue
        for sent in _SENTENCE.split(line):
            bare = _QUOTED.sub(" ", sent)
            m = _GAP_TREND.search(bare)
            if not m:
                continue
            if _NUMBER.search(_YEAR.sub(" ", _LABEL_NUMBERS.sub(" ", re.sub(r"\[\d+\]", "", bare)))):
                continue
            out.append({"phrase": "gap or trend claim with no figure", "snippet": sent.strip()[:200],
                        "matched": m.group(0)[:80]})
    return out


def what_shifted_problems(text: str, shifts: list | None) -> list[dict]:
    """Flags for the "What shifted" section: it may hold only the computed lines. Any number in it that
    no computed line carries is flagged (recorded, never stripped); so is a section written when there
    were no computed lines at all. Known false positive: a computed figure the model rounds ("26.5" for 27)."""
    if shifts is None:
        return []
    allowed: set[str] = set()
    for x in shifts:
        allowed.update(n.strip("$,%").rstrip(".") for n in _NUMBER.findall(str(x.get("line", ""))))
        if "size" in x:
            allowed.add(f"{float(x['size']):g}")
    out: list[dict] = []
    inside = False
    for line in (text or "").split("\n"):
        if _WHAT_SHIFTED.match(line):
            inside = True
            if not shifts:
                out.append({"phrase": "what shifted without computed lines", "snippet": line.strip()[:200]})
            continue
        if inside and (_HEADING.match(line) or _LEFT_OUT.match(line)):
            inside = False
        if not inside or not line.strip() or not shifts:
            continue
        scope = _YEAR.sub(" ", _BAND_TEXT.sub(" ", _LABEL_NUMBERS.sub(" ", re.sub(r"\[\d+\]", "", line))))
        if _SCOPE_SENTENCE.search(scope) and not re.search(r"%|\bpoints?\b|\bpts\b", scope):
            continue        # "The archive has no mix data before 2022 and none split to $20-$30M ARR": a scope caveat, not a figure
        for n in _NUMBER.findall(scope):
            if n.strip("$,%").rstrip(".") not in allowed:
                out.append({"phrase": "number in what shifted with no computed line", "snippet": line.strip()[:200]})
                break
    return out


_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
# "down from 200 in Q2 2024", "fell from 78% to 73%", "increased from 20 to 30": a change the model worked out.
_CHANGE_FROM = re.compile(
    r"\b(?:down|up|fell|fall(?:s|en)?|rose|risen?|increased?|decreased?|declined?|dropped?|grew|grown|shr[ua]nk|gained|climbed|slipped|"
    r"moved|changed|shifted)\b[^.\n|]{0,60}?\bfrom\b"
    r"|\bfrom\s+\$?\d[\d.,]*\s*%?[^.\n|]{0,40}?\bto\s+\$?\d", re.I)


# "The range runs from 2.0x to 3.9x" is a spread across sources, not a change over time (2026-12-11, turn 173).
_RANGE_FROM = re.compile(r"\b(?:range[sd]?|runs?|spans?|stretch(?:es)?|extends?)\b[^.\n|]{0,40}?\bfrom\b", re.I)
_CHANGE_VERB = re.compile(
    r"\b(?:down|up|fell|fall(?:s|en)?|rose|risen?|increased?|decreased?|declined?|dropped?|grew|grown|shr[ua]nk|gained|climbed|slipped|"
    r"moved|changed|shifted)\b", re.I)


_LEVEL_WORDS = re.compile(r"\b(?:median|mean|average|typical|quartile|decile|percentile|top|bottom|p\d{2})\b", re.I)
_POINTS_CLAIM = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:percentage\s+)?(?:points?|pts)\b", re.I)


def change_claim_problems(text: str, shifts: list | None) -> list[dict]:
    """Flag-only, whole answer. A sentence that states a change over time between two figures ("down from
    200 in Q2 2024", "fell from 78% to 73%") when no computed shift line carries those two figures: the model
    never works a change out itself, only a computed line (derived from stored reports) is a change. Skipped:
    table rows, the "What shifted" section (its own check), a sentence that carries a derived label, and a
    sentence whose figures are both the ends of a computed shift. `shifts` None = not known, no check."""
    if shifts is None:
        return []
    pairs = [(str((x.get("from") or {}).get("value", "")).strip().rstrip("%").replace(",", ""),
              str((x.get("to") or {}).get("value", "")).strip().rstrip("%").replace(",", "")) for x in shifts]
    out: list[dict] = []
    inside = False
    for line in (text or "").split("\n"):
        if _WHAT_SHIFTED.match(line):
            inside = True
            continue
        if inside and (_HEADING.match(line) or _LEFT_OUT.match(line)):
            inside = False
        if inside or line.strip().startswith("|"):
            continue
        for sent in _SENTENCE.split(line):
            low = sent.lower()
            if not _CHANGE_FROM.search(sent) or any(lab in low for lab in DERIVED_LABELS):
                continue
            if _RANGE_FROM.search(sent) and not _CHANGE_VERB.search(sent):
                continue
            # A sentence that lists levels (median, quartiles, groups) states no change, whatever "from X to Y" it holds.
            if not _CHANGE_VERB.search(sent) and _LEVEL_WORDS.search(sent):
                continue
            # "rose 9 points" is the computed line's own size, said in the model's words: the shift-claim check owns that.
            mp = _POINTS_CLAIM.search(sent)
            if mp and any(abs(float(mp.group(1)) - float(x.get("size", -99))) < 0.1 for x in shifts):
                continue
            clean = _YEAR.sub(" ", _LABEL_NUMBERS.sub(" ", re.sub(r"\[\d+\]", "", sent)))
            nums = [n.strip("$,%").rstrip(".").replace(",", "") for n in _NUMBER.findall(clean)]
            if len(nums) < 2:
                continue
            if any(a in nums and b in nums for a, b in pairs):
                continue
            mm = _CHANGE_FROM.search(sent)
            out.append({"phrase": "change written by the model with no computed line", "snippet": sent.strip()[:200],
                        "matched": (mm.group(0) if mm else "")[:80]})
    return out


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


_LEFT_OUT_CELL = re.compile(r"^left out\b", re.I)


def left_out_cell_problems(text: str) -> list[dict]:
    """A table row with a cell that says "left out": the answer rules keep such a figure out of the table (the
    closing line names it). Flag only."""
    return [{"phrase": "left out in a table cell", "snippet": line.strip()[:200]}
            for line in (text or "").split("\n")
            if line.strip().startswith("|") and any(_LEFT_OUT_CELL.match(c) for c in _cells(line))]


def table_order_problems(text: str) -> list[dict]:
    """Flag-only. Inside one table, consecutive rows that carry a readable size band (and name the same line
    item, or have the band as their first cell) must run smallest band to largest. Rows with no band are not
    judged. Order is code's job where code writes the table; this catches the model's tables."""
    from linklib import figures as fg
    out: list[dict] = []
    prev = None
    for line in (text or "").split("\n") + [""]:
        if not line.strip().startswith("|"):
            prev = None
            continue
        cells = _cells(line)
        if not cells or set("".join(cells)) <= set("-: "):
            continue
        # A band is a money range ("$20-50M ARR", "<$100M ARR"); a bare number or a percent in another column
        # ("131", "26.9%") parses as one but is a value, and ordering rows by it is the false positive id 53 showed.
        band = next((c for c in cells if "$" in c and fg.parse_band(c) is not None), None)
        if band is None:
            continue
        key = fg.band_sort_key(band)
        label = cells[0].lower() if fg.parse_band(cells[0]) is None else ""
        if prev is not None and (label == prev[1]) and key < prev[0]:
            out.append({"phrase": "table rows out of size order", "snippet": line.strip()[:200]})
        prev = (key, label)
    return out


_ROW_NUM = re.compile(r"(?<![\w.])\$?\d[\d,]*(?:\.\d+)?%?")


def label_problems(text: str, rows: list[dict] | None) -> list[dict]:
    """Flag-only label check on table rows. A row that names a sent report's publisher and year and
    shows a figure that report does not print for that metric, but another sent edition of the same
    publisher does, has the wrong edition label ("High Alpha 2025 | 200" when 200 is the 2024 figure).
    Nothing is changed; the admin row shows it. Rows with no sent figure to compare are not judged."""
    if not rows:
        return []
    by_pub: dict[str, dict[str, set[str]]] = {}
    for r in rows:
        pub = str(r.get("source") or "").strip().lower()
        yr = str(r.get("report_year") or "").strip()
        if not pub or not yr:
            continue
        val = str(r.get("value") or "").strip().rstrip("%")
        by_pub.setdefault(pub, {}).setdefault(yr, set()).add(val)
        # A cell the same report is printed in elsewhere is that report's figure too, under either name:
        # "High Alpha 2025, also printed in Jurassic Capital 2026" is a right label for the one cell.
        for other in r.get("also_printed_in") or []:
            m = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)", str(other))
            name = str(other).split(",")[0].strip().lower()
            if name and m:
                by_pub.setdefault(name, {}).setdefault(m.group(1), set()).add(val)
        # A republisher's row that cites its original counts for the original's edition it names.
        cited = str(r.get("cited_source") or "")
        cm = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)", cited)
        series = str(r.get("series") or "").strip().lower()
        if cited and cm and series and series != pub:
            by_pub.setdefault(series, {}).setdefault(cm.group(1), set()).add(val)
    out: list[dict] = []
    for line in (text or "").split("\n"):
        if not line.strip().startswith("|"):
            continue
        low = line.lower()
        nums = {n.strip("$,%").replace(",", "") for n in _ROW_NUM.findall(re.sub(r"\[\d+\]", "", line))}
        for pub, years in by_pub.items():
            if pub not in low:
                continue
            named = [y for y in years if re.search(rf"(?<!\d){re.escape(y)}(?!\d)", line)]
            if not named:
                continue
            for y in named:
                other = set().union(*(v for yy, v in years.items() if yy != y)) if len(years) > 1 else set()
                mine = years[y]
                shown = nums & (mine | other)
                if shown and not (shown & mine) and (shown & other):
                    out.append({"phrase": "table label does not match the figure",
                                "snippet": line.strip()[:200]})
                    break
    return out


_PCT_CELL = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*%")


def function_share_problems(text: str, rows: list[dict] | None) -> list[dict]:
    """Flag-only label check on a headcount mix table row: the first cell names a function and a percent in the row
    is a share the sent figures print for a DIFFERENT function and for no row of this one ("CS and support | 20%" when 20%
    is Sales and CS and support is 13%). Compares only against the sent rows; a share that no sent row prints is not
    judged. Nothing is changed."""
    if not rows:
        return []
    from . import figures as fg
    shares: dict[str, set[float]] = {}
    for r in rows:
        if fg.row_table_kind(r) != "headcount_share" or r.get("value_num") is None:
            continue
        fn = fg.function_key(fg.share_function(r))
        if fn:
            shares.setdefault(fn, set()).add(round(float(r["value_num"]), 1))
    if len(shares) < 2:
        return []
    out: list[dict] = []
    for line in (text or "").split("\n"):
        if not line.strip().startswith("|"):
            continue
        cells = _cells(line)
        if not cells:
            continue
        fn = fg.function_key(re.sub(r"\[\d+\]|\*", "", cells[0]))
        if fn not in shares:
            continue
        for m in _PCT_CELL.finditer(re.sub(r"\[\d+\]", "", " ".join(cells[1:]))):
            v = round(float(m.group(1)), 1)
            if v in shares[fn]:
                continue
            others = [g for g, vals in shares.items() if g != fn and v in vals]
            if others:
                out.append({"phrase": "function label does not match its share",
                            "snippet": f"{cells[0]} shows {m.group(1)}%, which the sent figures print for {others[0]}, not {fn}: {line.strip()[:160]}"})
                break
    return out


_PCT_NEAR = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_FWORD = re.compile(r"[A-Za-z&][A-Za-z&/]*")
# A sentence about spend, expense or a percent of revenue or ARR is not a headcount mix claim ("sales at 38% of revenue").
_SPEND_BASIS = re.compile(r"\bof\s+(?:total\s+)?(?:revenue|arr)\b|\bspend\b|\bexpenses?\b|\bopex\b|\bcost of revenue\b", re.I)
_CANNOT_SHOW = re.compile(r"(?:mix )?table (?:cannot|can't|can not|does not|doesn't) show\b[^.\n]*", re.I)


def mix_prose_problems(text: str, rows: list[dict] | None, mix_rendered: bool = True) -> list[dict]:
    """Flag-only. When the system builds the headcount mix table, a sentence outside any table that pairs a function with
    a percent the sent figures do not print for THAT function ("20% sales" when Sales is 13 and 19 and CS is 20), and a
    sentence saying the table cannot show something it does (a Derived people column when a total is sent). Nothing
    is changed. A pair the sent rows print for the function is not flagged: repeating a row is another rule's job."""
    if not rows or not mix_rendered:
        return []
    from . import figures as fg
    shares: dict[str, set[float]] = {}
    for r in rows:
        if fg.row_table_kind(r) != "headcount_share" or r.get("value_num") is None or not fg.mix_function_ok(r):
            continue
        fk = fg.function_key(fg.share_function(r))
        if fk:
            shares.setdefault(fk, set()).add(round(float(r["value_num"]), 1))
    out: list[dict] = []
    for line in (text or "").split("\n"):
        if line.strip().startswith("|") or not line.strip():
            continue
        plain = re.sub(r"\[\d+\]|\*", "", line)
        spend_line = bool(_SPEND_BASIS.search(plain))
        for m in ([] if spend_line else _PCT_NEAR.finditer(plain)):
            v = round(float(m.group(1)), 1)
            after = _FWORD.findall(plain[m.end():m.end() + 60])[:4]
            before = _FWORD.findall(plain[max(m.start() - 60, 0):m.start()])[-4:]
            hit = None
            cands = [after[:k] for k in (3, 2, 1)] + [before[-k:] for k in (3, 2, 1)]
            for words in cands:
                fk = fg.function_key(" ".join(words)) if words else ""
                if fk in shares:
                    hit = (fk, " ".join(words))
                    break
            if hit and v not in shares[hit[0]]:
                out.append({"phrase": "function share in prose does not match the table",
                            "snippet": f"{m.group(1)}% next to {hit[1]}; the sent figures print {sorted(shares[hit[0]])} for it: {line.strip()[:160]}"})
                break
        if any(fg.is_total_fte_row(r) for r in rows) and _CANNOT_SHOW.search(plain) \
                and re.search(r"head ?count|people|count", plain, re.I):
            out.append({"phrase": "says the table cannot show what it shows", "snippet": line.strip()[:200]})
    return out


def mix_lead_problems(text: str, rows: list[dict] | None) -> list[dict]:
    """Flag-only (round 3, A5). On a turn that builds the headcount mix table, the bottom line (the first paragraph) must name
    a function share: a function next to a percent. Turn 201's lead gave the total headcount and no share at all. The check is
    for presence only; whether the share is the printed one is `mix_prose_problems`' job."""
    if not rows:
        return []
    from . import figures as fg
    from . import table_render as tr
    mix = tr.rows_for("mix", rows)
    if not mix:
        return []
    keys = {fg.function_key(fg.share_function(r)) for r in mix if fg.mix_function_ok(r)}
    keys.discard("")
    if not keys:
        return []
    lead = _first_paragraph(text)
    if not lead:
        return []
    plain = re.sub(r"\[\d+\]|\*", "", lead)
    for m in _PCT_NEAR.finditer(plain):
        # "Engineering is the largest function at 28%": the name can sit well before the percent, so look at both sides.
        words = _FWORD.findall(plain[max(m.start() - 90, 0):m.end() + 60])
        for n in (3, 2, 1):
            if any(fg.function_key(" ".join(words[i:i + n])) in keys for i in range(len(words) - n + 1)):
                return []
    return [{"phrase": "mix question, lead names no function share", "snippet": lead[:200]}]


def older_fallback_lead_problems(text: str, rows: list[dict] | None) -> list[dict]:
    """Flag-only (round 3, A9). A figure that only an older-data fallback row carries (no recent report prints the band) appears
    in the bottom line. Those rows are for one prose sentence and the table, never the lead or a range."""
    if not rows:
        return []
    fb = {round(float(r["value_num"]), 2) for r in rows if r.get("older_fallback") and r.get("value_num") is not None}
    live = {round(float(r["value_num"]), 2) for r in rows if not r.get("older_fallback") and r.get("value_num") is not None}
    only = fb - live
    if not only:
        return []
    lead = _first_paragraph(text)
    for m in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?)\s?(?:x|\u00d7|%)", re.sub(r"\[\d+\]", "", lead)):
        if round(float(m.group(1)), 2) in only:
            return [{"phrase": "older data in the bottom line", "snippet": lead[:200]}]
    return []


# A range in the lead whose two ends are figures from reports at different size scopes (turn 202: "0.7x to 1.37x" paired Emergence's
# $20M-$100M median with Benchmarkit's all-sizes median) reads as one population. Flag-only (round 3, A6).
_RANGE_ENDS = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?(?:x|\u00d7|%)?(?:\s?\[\d+\])*\s*(?:to|\u2013|\u2014|-)\s*(\d+(?:\.\d+)?)\s?(?:x|\u00d7|%)", re.I)
_ALL_SIZES_TEXT = re.compile(r"\ball (?:company )?sizes\b|\ball companies\b|\bno band\b|\bacross all\b", re.I)


def _scope_of(r: dict) -> str:
    from . import figures as fg
    b = str(r.get("band") or "").strip()
    return "all" if (not b or b.lower() in ("all", "all sizes") or r.get("band_context")) else str(fg._band_key(b))


def scope_range_problems(text: str, rows: list[dict] | None) -> list[dict]:
    """Flag-only. A range ("0.7x to 1.37x") in the bottom line whose two ends are sent figures that belong to different size
    scopes (one report's $20M-$100M band, another's all sizes) and where the sentence names fewer than two scopes. A range
    whose ends each name their scope is fine. An end no sent row carries is skipped (another rule's job)."""
    if not rows:
        return []
    lead = _first_paragraph(text)
    out: list[dict] = []
    for sent in _SENTENCE.split(lead):
        plain = re.sub(r"\[\d+\]", "", sent)
        scopes_named = len(_BAND_TEXT.findall(plain)) + len(_ALL_SIZES_TEXT.findall(plain))
        for m in _RANGE_ENDS.finditer(sent):
            a, b = round(float(m.group(1)), 2), round(float(m.group(2)), 2)
            sa = {_scope_of(r) for r in rows if r.get("value_num") is not None and round(float(r["value_num"]), 2) == a}
            sb = {_scope_of(r) for r in rows if r.get("value_num") is not None and round(float(r["value_num"]), 2) == b}
            if sa and sb and not (sa & sb) and scopes_named < 2:
                out.append({"phrase": "range mixes size scopes", "snippet": sent.strip()[:200]})
                break
    return out


# Round 8, C9: a cause stated between two metrics or two groups ("which helps explain the growth gap between the two groups").
# No report states it, so the answer may not. Flag only here; the repair takes the causal clause out and keeps the figures.
# A sentence whose subject is a named source ("the report explains", "KeyBanc writes") is the allowed, attributed form.
_CAUSAL_LINK = re.compile(r"\b(?:helps?\s+explain|explains?|explaining|because|driven by|drives?|driving|leads?\s+to|results?\s+in|resulting\s+in"
                          r"|accounts?\s+for|is\s+why|causes?)\b", re.I)
_CAUSAL_SOURCE = re.compile(r"\baccording to\b|\b(?:the\s+)?(?:report|survey|study|author|article|authors|source|sources)\s+"
                            r"(?:states?|notes?|says?|explains?|attributes?|writes?)\b|\b[A-Z][A-Za-z&]+\s+(?:says|writes|argues|notes|states)\b")
PHRASE_CAUSAL = "causal claim linking metrics or groups"


def causal_claim_problems(text: str) -> list[dict]:
    out: list[dict] = []
    for line in (text or "").split("\n"):
        if line.lstrip().startswith(("|", "#", "{{", ":::")):
            continue
        for sent in _SENTENCE.split(line):
            if not re.search(r"\d", sent) and not re.search(r"\b(?:gap|groups?|metrics?|growth|retention|margin|spend|payback)\b", sent, re.I):
                continue
            m = _CAUSAL_LINK.search(sent)
            if m and not _CAUSAL_SOURCE.search(sent):
                out.append({"phrase": PHRASE_CAUSAL, "snippet": sent.strip()[:200], "matched": m.group(0).lower()})
    return out


# Round 8, C10: "a median falls between 11 and 20 months" where 20 is an older edition's figure the answer does not name as
# older. A range across reports uses only named, cited, CURRENT figures at both ends. An end that is only the older endpoint
# of a computed shift (and no sent row's current figure) is flagged. Flag only here; a repair trigger.
_RANGE_ANY = re.compile(r"\b(?:between|from)\s+(\d+(?:\.\d+)?)\s*(?:%|x|months?|mo|weeks?|points?)?\s+(?:and|to)\s+(\d+(?:\.\d+)?)\b"
                        r"|(?<![\w.])(\d+(?:\.\d+)?)\s?(?:%|x|months?|mo)?(?:\s?\[\d+\])*\s*(?:to|–|—|-)\s*(\d+(?:\.\d+)?)\s?(?:%|x|months?|mo)", re.I)
PHRASE_RANGE_END = "range end is not a current figure"


def _vals_of_shift(sh: dict, end: str):
    from . import figures as _fg
    return _fg.parse_value_num((sh.get(end) or {}).get("value"))


PHRASE_FRAGMENT = "sentence fragment"
_FRAG_PAREN = re.compile(r"^\(")
_FRAG_LOWER = re.compile(r"^[a-z]")
_FRAG_NUM_UNIT = re.compile(r"^\d[\d.,]*\s?(?:months?|weeks?|mo|points?|pts)\b", re.I)
_LIST_LINE = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s+")


def fragment_problems(text: str) -> list[dict]:
    """Round 9 (D4). A prose sentence that begins with "(", a lowercase word at the start of a paragraph, or a number and a unit
    ("11 months[1] ...") is the back half of a sentence something took the front of (turn 229: "(Q2 2025) to 11 months[1] (Q2 2026)
    \u2014a move not corroborated..."). A repair trigger: the repair writes the whole sentence from the stored rows, or drops it."""
    out: list[dict] = []
    for line in (text or "").split("\n"):
        body = _LIST_LINE.sub("", line.strip())
        if not body or body.startswith(("|", "#", ":::", "{{", "```", "**", "*", "_")):
            continue
        sents = [x.strip() for x in _SENTENCE.split(body) if x.strip()]
        for i, sent in enumerate(sents):
            if _FRAG_PAREN.match(sent) or _FRAG_NUM_UNIT.match(sent) or (i == 0 and _FRAG_LOWER.match(sent)):
                out.append({"phrase": PHRASE_FRAGMENT, "snippet": sent[:200]})
    return out


PHRASE_LEAD_RANGE = "range in the lead needs both ends named and current"


def range_end_problems(text: str, rows: list | None, shifts: list | None) -> list[dict]:
    """Round 8 (C10) and round 9 (D5). A range across reports uses only CURRENT figures at both ends.
    1. Any sentence: an end that is the older endpoint of a computed shift, or the value of an older-edition row, and is not also a
       current figure, is flagged. Round 9: a sent row of an OLDER edition (`older_edition`, `older_fallback`) is not a current
       figure, so it no longer clears the end (turn 229: the lead said "from 11 to 20 months [5]" and 20 was an older edition's
       figure that happened to be a sent row's value). The check also runs when no shift was computed.
    2. The lead (first two prose sentences): a "from X to Y" or "between X and Y" range whose two ends are figures of DIFFERENT
       reports (no one report prints both) needs both ends named and cited: two different markers in the sentence. A range that is a
       computed shift's own two ends is a change, not a range.
       Both flags are repair triggers; the second is structural (a repair that keeps the range is refused)."""
    old, cur, older_rows = set(), set(), set()
    shift_pairs = set()
    for sh in shifts or []:
        a, b = _vals_of_shift(sh, "from"), _vals_of_shift(sh, "to")
        if a is not None:
            old.add(round(float(a), 2))
        if b is not None:
            cur.add(round(float(b), 2))
        if a is not None and b is not None:
            shift_pairs.add((round(float(a), 2), round(float(b), 2)))
    for r in rows or []:
        if r.get("value_num") is None:
            continue
        v = round(float(r["value_num"]), 2)
        if r.get("older_fallback") or r.get("older_edition"):
            older_rows.add(v)
        else:
            cur.add(v)
    old |= older_rows
    by_val: dict = {}
    for r in rows or []:
        if r.get("value_num") is not None and r.get("report_slug") and not (r.get("older_fallback") or r.get("older_edition")):
            by_val.setdefault(round(float(r["value_num"]), 2), set()).add(r["report_slug"])
    out: list[dict] = []
    lead_seen = 0
    for line in (text or "").split("\n"):
        if line.lstrip().startswith(("|", "#", "{{", ":::")) or not line.strip():
            continue
        for sent in _SENTENCE.split(line):
            in_lead = lead_seen < 2
            lead_seen += 1
            flagged = False
            for m in _RANGE_ANY.finditer(sent):
                nums = [g for g in m.groups() if g is not None]
                for n in nums:
                    v = round(float(n), 2)
                    if v in old and v not in cur:
                        out.append({"phrase": PHRASE_RANGE_END, "snippet": sent.strip()[:200], "matched": n})
                        flagged = True
                        break
                if flagged:
                    break
            if flagged or not in_lead or len(set(re.findall(r"\[(\d+)\]", sent))) >= 2:
                continue
            for m in _RANGE_ANY.finditer(sent):
                nums = [g for g in m.groups() if g is not None]
                if len(nums) != 2:
                    continue
                va, vb = round(float(nums[0]), 2), round(float(nums[1]), 2)
                if (va, vb) in shift_pairs | {(b, a) for a, b in shift_pairs}:
                    continue
                sa, sb = by_val.get(va, set()), by_val.get(vb, set())
                if not sa or not sb or (sa & sb):
                    continue                    # an end no sent row carries, or one report prints both ends: not a cross-report range
                out.append({"phrase": PHRASE_LEAD_RANGE, "snippet": sent.strip()[:200], "matched": "-".join(nums)})
                break
    return out


# Visible self-correction in the answer ("..., wait, actually $5M-$25M printed higher"). Flag only, never rewritten:
# the answer is shown as the model wrote it and the admin row says it leaked. A clause-start "wait" (then a comma,
# dash, full stop or "actually"), "hold on", "hmm" and "let me <verb>" count; a bare "actually" and "wait" inside a
# sentence ("wait for the next edition", "wait time") do not.
_CLAUSE_START = r"(?:^|[.!?;:,\u2014\u2013\-\(]\s*|\n\s*)"
_DRAFT_LEAK = re.compile(
    _CLAUSE_START + r"(?:wait\s*(?:[,.\u2014\u2013\-]|\.\.\.|actually\b)|hold on\s*[,.\u2014\u2013\-]|hmm+\b"
    r"|let me (?:re|check|correct|redo|fix|try|look|see|think|recompute|recalculate|rethink|double)\w*)", re.I | re.M)


def draft_leak_problems(text: str) -> list[dict]:
    """Flag-only: [{phrase: "draft leak", snippet}] for each visible self-correction in the prose. Nothing is changed."""
    out: list[dict] = []
    for m in _DRAFT_LEAK.finditer(text or ""):
        a = max(m.start() - 60, 0)
        out.append({"phrase": "draft leak", "snippet": (text[a:m.end() + 80]).replace("\n", " ").strip()})
    return out


# A sentence about what a source prints or states ("No report prints a growth rate for this band") is not a claim that no
# change exists; the verb exemption on the first alternative reverses part of the #795 wording. Known gap: a real claim
# worded only that way ("No source prints year-over-year change by line, so growth can't be compared") is not flagged.
# "no per-line change exists", "the archive has no time series", "cannot be answered directly": a claim that no change
# is on file, made when the turn was given computed shift lines. Also a line called flat, stable or unchanged.
_NO_CHANGE_EXISTS = re.compile(
    r"\bno\s+(?:source|report|publisher)\b(?![^.\n]{0,40}\b(?:prints?|printed|states?|stated|publish(?:es|ed)?)\b)"
    r"[^.\n]{0,80}\b(?:rate\s+of\s+change|year-over-year|change\s+by|growth\s+rate)\b"
    r"|\b(?:does|do)\s+not\s+contain\s+a\s+time[- ]series\b|\bno\s+time[- ]series\b"
    r"|\bno\s+(?:per-line|per\s+line|line-level)\s+(?:rate\s+of\s+)?change\b"
    r"|\bcannot\s+be\s+answered\s+directly\b|\bno\s+change\s+(?:exists|is\s+on\s+file)\b", re.I)
_CALLED_FLAT = re.compile(r"\b(?:flat|unchanged|did\s+not\s+change|stayed\s+(?:the\s+same|level))\b", re.I)


def no_change_claim_problems(text: str, shifts: list | None) -> list[dict]:
    """Flag-only. When the turn was given computed shift lines, a sentence saying no change or time series exists, or
    calling a line flat or unchanged, contradicts them. A sentence that says "no computed change" is the allowed form.
    Known false positive: "flat" or "unchanged" about something that is not a line (a fee, a definition)."""
    if not shifts:
        return []
    out: list[dict] = []
    for sent in _SENTENCE.split(text or ""):
        low = re.sub(r"no computed change", " ", sent, flags=re.I)
        if _NO_CHANGE_EXISTS.search(low):
            out.append({"phrase": "no change exists claim with computed shifts", "snippet": sent.strip()[:200]})
        elif _CALLED_FLAT.search(low) and not sent.strip().startswith("|"):
            out.append({"phrase": "line called flat or unchanged", "snippet": sent.strip()[:200]})
    return out


# Arithmetic the answer does itself across reports or rows ("diverge by 12 points, 113% minus 101%", "8 points higher"):
# the only differences a reader may see are figures a report prints and the COMPUTED SHIFTS lines the code worked out,
# each over one series. Flag only. A sentence whose number equals a computed shift's size is the allowed form. Known
# false positive: a report's own printed difference quoted as "12 points higher" (cite it and name the report).
_CROSS_ARITH = re.compile(
    r"\d[\d.,]*\s*%?\s+minus\s+\$?\d"
    r"|\bdiverg\w*\s+by\s+(?:about\s+|roughly\s+)?\d"
    r"|\bgap\s+of\s+(?:about\s+|roughly\s+)?\d"
    r"|\b\d[\d.,]*\s*(?:percentage\s+points?|points?|pts|pp)\s+(?:higher|lower|above|below|more|less|apart|wider|narrower|ahead|behind)\b"
    , re.I)
# "N% higher than X" is a derived change; DERIVED_CHANGE already flags it when unlabeled, so it is not double-flagged here
# unless the sentence also compares two reports by name ("than Example Capital's").
_CROSS_PCT = re.compile(r"\b\d[\d.,]*\s*%\s+(?:higher|lower|above|below|more|less)\s+than\s+(?!last\b|prior\b|the\s+(?:prior|previous)\b|a\s+year\b)", re.I)


def cross_arithmetic_problems(text: str, shifts: list | None) -> list[dict]:
    out: list[dict] = []
    for sent in _SENTENCE.split(text or ""):
        if sent.lstrip().startswith("|"):
            continue
        for m in list(_CROSS_ARITH.finditer(sent)) + ([] if DERIVED_CHANGE.search(sent) else list(_CROSS_PCT.finditer(sent))):
            nums = [float(x.replace(",", "").rstrip(".")) for x in _CHANGE_NUM.findall(m.group(0)) if x.replace(",", "").rstrip(".")]
            if nums and any(abs(n - float(x.get("size", -1))) < 0.1 for n in nums for x in (shifts or [])):
                continue
            out.append({"phrase": "arithmetic across reports", "snippet": sent.strip()[:200]})
            break
    return out


# A cause or reading taken from an article and stated as the answer's own ("consistent with methodological variation",
# "suggests that"). A sentence that cites a source and says whose view it is ("X says", "according to") is the allowed form.
# Flag only. Known false positive: a figure sentence that cites a report and happens to say "consistent with" about two
# printed numbers.
_CAUSAL_HEDGE = re.compile(r"\b(?:consistent with|suggests? that|suggesting that|which suggests|may reflect|might reflect|could reflect"
                           r"|likely reflects?|attributable to|points? to|driven by|due to)\b", re.I)
_ATTRIBUTED = re.compile(r"\b(?:says|said|writes|wrote|argues|argued|states|stated|notes|noted|according to|reports? that|"
                         r"explains?|attributes?)\b", re.I)


def causal_article_problems(text: str) -> list[dict]:
    out: list[dict] = []
    for sent in _SENTENCE.split(text or ""):
        if sent.lstrip().startswith("|") or not _MARKER.search(sent):
            continue
        if _CAUSAL_HEDGE.search(sent) and not _ATTRIBUTED.search(sent):
            out.append({"phrase": "cause from an article without attribution", "snippet": sent.strip()[:200]})
    return out


# A hedged guess about WHO a report's companies are or WHAT its figures reflect ("almost certainly reflect enterprise
# AI-native companies"). No report states it, so the answer may not. Flag only, any sentence, cited or not. Known false
# positive: a sentence quoting a source that itself says "presumably"; "almost certainly" in a plain statement about a
# stored figure's definition.
_SPECULATIVE_POPULATION = re.compile(r"\b(?:almost certainly|presumably|probably reflects?|likely reflects?)\b", re.I)


def speculative_population_problems(text: str) -> list[dict]:
    out: list[dict] = []
    for line in (text or "").split("\n"):
        if line.lstrip().startswith("|"):
            continue
        for sent in _SENTENCE.split(line):
            m = _SPECULATIVE_POPULATION.search(sent)
            if m:
                out.append({"phrase": "speculative inference about a population (" + m.group(0).lower() + ")", "snippet": sent.strip()[:200]})
    return out


_LEAD_PCT = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?%")


def plan_in_lead_problems(text: str, rows: list | None) -> list[dict]:
    """Flag-only: the lead paragraph quotes a percent that matches a plan or estimate row (2026E, a CY-26 plan) and no
    actual row sent for the turn, so a plan is read as the newest result. Known false positive: a lead that quotes
    the plan on purpose and says so; a figure that happens to equal both a plan and an actual is not flagged."""
    if not rows:
        return []
    from . import figures as fg
    plan_vals: set[float] = set()
    actual_vals: set[float] = set()
    for r in rows:
        v = r.get("value_num")
        if v is None:
            try:
                v = float(re.sub(r"[^\d.]", "", str(r.get("value") or "")))
            except ValueError:
                continue
        # A figure whose report does not print its statistic is an actual with an unknown statistic, never a plan: it
        # is not labelled "a plan or estimate" even when a word in its note trips the estimate detector (E, 2026-12).
        is_plan = fg.is_estimate(r) and not fg.statistic_not_printed(r)
        (plan_vals if is_plan else actual_vals).add(v)
    lead = next((l.strip() for l in (text or "").split("\n")
                 if l.strip() and not l.lstrip().startswith(("|", "#", "{{"))), "")
    out: list[dict] = []
    for m in _LEAD_PCT.finditer(lead):
        v = float(m.group(1))
        if v in plan_vals and v not in actual_vals:
            out.append({"phrase": "lead quotes a plan or estimate figure", "snippet": lead[:200]})
            break
    return out


# A sentence that joins a measured claim and a heuristic claim with a semicolon, "while" or "whereas" is two claims: each is checked alone.
_CLAUSE = re.compile(r"\s*;\s+|\s+(?:while|whereas)\s+", re.I)
_HVALUE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:x|\u00d7|%|percent)\b|(?<![\w.])(\d+\.\d+)(?![\w.])", re.I)


def _norm_seg(s) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def heuristic_problems(text: str, rows: list | None) -> list[dict]:
    """Flag-only. A heuristic a report states (Mostly Metrics' pipeline coverage by segment) is never measured data. Two
    breaches, each judged per sentence against the rows that were sent: (1) a sentence puts a value that only a heuristic row
    carries beside a value that only a measured row carries (a range from a heuristic to a survey mean); (2) a sentence
    attributes a heuristic value to a segment the report does not print beside it (3.0x is the report's enterprise figure,
    written as mid-market). Skipped: table rows; a value that a measured row also carries; a heuristic row with no segment
    (it speaks for any). Known false positive: a sentence that states both on purpose and says which is which."""
    if not rows:
        return []
    from . import figures as fg
    heur = [r for r in rows if fg.is_rule_of_thumb(r)]
    if not heur:
        return []
    measured = {_row_value(r) for r in rows if not fg.is_rule_of_thumb(r) and not fg.is_estimate(r) and _row_value(r) is not None}
    by_val: dict = {}
    for r in heur:
        v = _row_value(r)
        if v is not None:
            by_val.setdefault(v, set()).add(_norm_seg(r.get("segment")))
    all_segs = {s for segs in by_val.values() for s in segs if s}
    out: list[dict] = []
    for line in (text or "").split("\n"):
        if line.strip().startswith(("|", "#")):
            continue
        for sent in (c for s_ in _SENTENCE.split(line) for c in _CLAUSE.split(s_)):
            plain = re.sub(r"\[\d+\]", "", sent)
            vals = {float(a or b) for a, b in _HVALUE.findall(plain)}
            hv = {v for v in vals if v in by_val and v not in measured}
            if not hv:
                continue
            if any(v in measured for v in vals if v not in by_val):
                out.append({"phrase": "heuristic mixed with measured figures", "snippet": sent.strip()[:200]})
                continue
            norm = _norm_seg(plain)
            mentioned = {s for s in all_segs if s in norm}
            if mentioned and any("" not in by_val[v] and not (mentioned & by_val[v]) for v in hv):
                out.append({"phrase": "heuristic attributed to another segment", "snippet": sent.strip()[:200]})
    return out


def _row_value(r: dict):
    v = r.get("value_num")
    if v is None:
        try:
            v = float(re.sub(r"[^\d.]", "", str(r.get("value") or "")))
        except ValueError:
            return None
    return v


def unprinted_statistic_problems(text: str, rows: list | None) -> list[dict]:
    """Flag-only: a sentence quotes the value of a row whose statistic is not printed (stored "other", or a note saying so)
    as a plain percent without "not printed" in the same sentence ("reports 104% for the <$50M band"). A value that also
    belongs to a row with a printed statistic is not flagged. Known false positive: a different figure that happens to
    equal the unprinted one."""
    if not rows:
        return []
    from . import figures as fg
    unprinted: set[float] = set()
    printed: set[float] = set()
    for r in rows:
        v = _row_value(r)
        if v is None:
            continue
        (unprinted if fg.statistic_not_printed(r) else printed).add(v)
    unprinted -= printed
    if not unprinted:
        return []
    out: list[dict] = []
    for sent in _SENTENCE.split(text or ""):
        sent = sent.strip()
        if not sent or "not printed" in sent.lower():
            continue
        if any(float(m.group(1)) in unprinted for m in _LEAD_PCT.finditer(sent)):
            out.append({"phrase": "quotes a figure whose statistic is not printed", "snippet": sent[:200]})
    return out


_ANY_NUMBER = re.compile(r"(?<![\w.\-])(\d+(?:\.\d+)?)")


_AI_WORDING = re.compile(r"\bai\b|\bai[- ](?:native|enabled|first|led)|artificial intelligence|\bllm\b|\bgenai\b", re.I)


def spread_lead_problems(text: str, rows: list | None, question: str | None = None) -> list[dict]:
    """Flag-only: the AI spread is in this turn's rows (two or more rows in a same-report split or pair) and the first
    paragraph of the answer names none of its values. Known false positive: a lead that names the groups in words and
    puts every figure in the table."""
    if not rows:
        return []
    # Round 19 (turn 331): the question must be about AI. A driver lookup's AI-native/AI-enabled rows sit in the turn's rows on any
    # metric, so "What's typical ARR growth?" has an AI split in its rows and no AI spread in its answer.
    if question is not None and not _AI_WORDING.search(question):
        return []
    from . import ai_spread as sp
    try:
        shown = sp.spread_rows(rows)
    except Exception:
        return []
    values = {v for v in (_row_value(r) for r in shown) if v is not None}
    if len(shown) < 2 or not values:
        return []
    lead = next((l.strip() for l in (text or "").split("\n")
                 if l.strip() and not l.lstrip().startswith(("|", "#", "{{", "**"))), "")
    if not lead or any(float(m.group(1)) in values for m in _ANY_NUMBER.finditer(lead)):
        return []
    return [{"phrase": "opens without the AI spread", "snippet": lead[:200]}]


def band_opener_problems(text: str, question: str | None) -> list[dict]:
    """Flag-only: the first sentence names a dollar size band and the question named none."""
    if question is None or re.search(r"\$\s?\d", question):
        return []
    first = next((x.strip() for x in _SENTENCE.split(text or "") if x.strip()), "")
    if first and not first.startswith("|") and _BAND_TEXT.search(first):
        return [{"phrase": "opens on a size band the question did not name", "snippet": first[:200]}]
    return []


_FIGURE_IN_LEAD = re.compile(r"\d[\d.,]*\s?(?:%|x\b|percent|percentage points?|points?|months?|FTEs?|employees|people)", re.I)


_NOT_A_FIGURE = re.compile(r"\b(?:19|20)\d{2}\b|\bq[1-4]\b|\bcy-?\d{2}\b|\bfy-?\d{2,4}\b|<?\$\s?\d[\d.,]*\s?[mkb]?(?:\s?[-\u2013\u2014]\s?\$?\s?\d[\d.,]*\s?[mkb]?)?\+?|\btop\s+\d+\b|\[\d+\]", re.I)
_LEVEL_NUMBER = re.compile(r"\b(?:median|mean|average|typical|quartile|decile|percentile|p\d{2})\b", re.I)
_BARE_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w.]*\d)")


_BASIS_ARR = re.compile(r"\b(?:percent|%|share)\s+of\s+(?:ending\s+|beginning\s+|total\s+)?ARR\b|\bof\s+ARR\b", re.I)
_BASIS_REV = re.compile(r"\b(?:percent|%|share)\s+of\s+(?:total\s+|GAAP\s+)?revenue\b|\bof\s+revenue\b", re.I)


def basis_word_problems(text: str, rows: list[dict] | None) -> list[dict]:
    """Flag-only (2026-12-13, turn 204: "High Alpha and Benchmarkit, both measured as a percent of ARR" when Benchmarkit's rows
    are percent of revenue). A prose sentence that names a sent report and states one basis ("percent of ARR" or "percent of
    revenue") is flagged when every sent row of a report it names carries the OTHER basis. A sentence that states both bases is
    left alone, and so is a report whose rows carry no readable basis."""
    if not rows:
        return []
    from . import figures as fg
    basis_of: dict[str, set] = {}
    for r in rows:
        g = r.get("basis_group") if r.get("basis_group") in ("revenue", "arr") else \
            fg.denominator_basis(str(r.get("denominator") or ""), str(r.get("metric") or ""))
        if not g:
            continue
        for name in {str(r.get("short_name") or "").strip().lower(), str(r.get("source") or "").strip().lower()}:
            if name:
                basis_of.setdefault(name, set()).add(g)
    out: list[dict] = []
    for line in (text or "").split("\n"):
        if line.strip().startswith(("|", ":::", "{{", "#")):
            continue
        for sent in _SENTENCE.split(line):
            arr, rev = bool(_BASIS_ARR.search(sent)), bool(_BASIS_REV.search(sent))
            if arr == rev:
                continue
            said = "arr" if arr else "revenue"
            low = sent.lower()
            for name, got in basis_of.items():
                if re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", low) and said not in got:
                    out.append({"phrase": "basis stated for a report whose rows carry the other basis", "snippet": sent.strip()[:200]})
                    break
    return out


_HELD_CLAIM = re.compile(r"\b(?:held|remained|stayed|stood|was|were)\s+(?:steady|flat|constant|unchanged|at\b)", re.I)
_TWO_PERIODS = re.compile(r"(?:\b(?:Q[1-4]\s*\d{4}|CY-?\d{2,4}|FY-?\d{2,4}|(?:19|20)\d{2})\b).{0,40}?\b(?:to|through|and|vs\.?|versus)\b.{0,40}?"
                          r"\b(?:Q[1-4]\s*\d{4}|CY-?\d{2,4}|FY-?\d{2,4}|(?:19|20)\d{2})\b", re.I)


def held_claim_problems(text: str, shifts: list | None) -> list[dict]:
    """Flag-only (round 4, turn 205: "G&A held at 15% from CY-22 to CY-25", written by a repair with no computed line behind
    it). A line that did not move has no computed line (lines print only above the threshold), so a sentence saying a figure
    "held", "stayed" or "remained" at a value between two periods is a change claim the system never computed. `shifts` None =
    not known, no check."""
    if shifts is None:
        return []
    out: list[dict] = []
    for line in (text or "").split("\n"):
        if line.strip().startswith(("|", ":::", "{{", "#")):
            continue
        for sent in _SENTENCE.split(line):
            if _HELD_CLAIM.search(sent) and _TWO_PERIODS.search(re.sub(r"\[\d+\]", "", sent)) \
                    and not any(lab in sent.lower() for lab in DERIVED_LABELS):
                out.append({"phrase": "line held flat with no computed line", "snippet": sent.strip()[:200]})
    return out


def ranking_lead_problems(text: str, ranking: dict | None) -> list[dict]:
    """Flag-only (round 4, turn 205). A question that asks which line moves most is answered by ranking the computed changes: the
    bottom line (first sentence) names the largest one's line and its size. `ranking` is the turn's {"shifts": [...ranked...]}."""
    shifts = (ranking or {}).get("shifts") or []
    if not shifts:
        return []
    from . import figures as fg, table_render as tr
    top = shifts[0]
    lead_par = _first_paragraph(text)
    sents = [x for x in _SENTENCE.split(lead_par) if x.strip()]
    lead = sents[0] if sents else lead_par
    size = fg._num(abs(float(top.get("size") or 0)))
    low = lead.lower()
    has_size = bool(re.search(rf"(?<![\d.]){re.escape(size)}(?![\d]|\.\d)", lead))
    has_name = any(n in low for n in tr.ranking_names(top))
    if has_size and has_name:
        return []
    return [{"phrase": "ranking question lead does not open on the largest computed change", "snippet": lead.strip()[:200]}]


def has_figure(sent: str) -> bool:
    """A figure is a number with a unit (a percent, a ratio, months, people), or a plain number once years, quarter and
    period labels, size bands, "top 10" and citation markers are taken out: "the median total headcount is 99, with the bottom
    quartile at 53" has figures (turn 197) and "figures for the $5M-$20M band cover Q2 2026" has none."""
    if _FIGURE_IN_LEAD.search(sent):
        return True
    rest = _NOT_A_FIGURE.sub(" ", sent)
    return bool(_BARE_NUMBER.search(rest))


def lead_without_figure_problems(text: str) -> list[dict]:
    """Flag-only: the first sentence of the answer has no figure (a percent, a ratio, a count of people or months).
    "Figures for the $5M-$20M band cover Q2 2026 as the newest actual period" names a band and a year and says nothing.
    Skipped when the answer has no prose (a table placeholder first). Known false positive: a lead that frames the
    question in words on purpose and puts the figure in the next sentence."""
    first = next((l.strip() for l in (text or "").split("\n")
                  if l.strip() and not l.lstrip().startswith(("|", "#", "{{", ":::", "-", "*", ">"))), "")
    if not first:
        return []
    sent = _SENTENCE.split(first)[0]
    if has_figure(sent):
        return []
    return [{"phrase": "first sentence has no figure", "snippet": sent[:200]}]


def _first_paragraph(text: str) -> str:
    for block in re.split(r"\n\s*\n", text or ""):
        b = block.strip()
        if b and not b.startswith(("|", "#", "{{", ":::")):
            return b
    return ""


def bottom_line_problems(text: str, rows: list | None, shifts: list | None = None) -> list[dict]:
    """Flag-only: a percent in the bottom line (the answer's first paragraph) that matches no figure sent for the turn and no
    computed shift (its size or either endpoint). A range across reports passes when both ends are sent figures; a number the
    model worked out does not. Skipped when no lookup ran. Known false positive: a percent quoted from a retrieved article
    rather than a stored figure."""
    if not rows:
        return []
    known: set[float] = set()
    for r in rows:
        v = _row_value(r)
        if v is not None:
            known.add(round(v, 2))
    for sh in shifts or []:
        for key in ("size",):
            try:
                known.add(round(float(sh.get(key)), 2))
            except (TypeError, ValueError):
                pass
        for end in ("from", "to"):
            e = sh.get(end) or {}
            try:
                known.add(round(float(re.sub(r"[^\d.]", "", str(e.get("value", "")))), 2))
            except ValueError:
                pass
    lead = _first_paragraph(text)
    out: list[dict] = []
    for m in _LEAD_PCT.finditer(lead):
        v = round(float(m.group(1)), 2)
        if not any(abs(v - k) < 0.051 for k in known):
            out.append({"phrase": "bottom line number matches no sent figure", "snippet": lead[:200]})
            break
    return out


_STAT_SHORTHAND = re.compile(r"\bp(?:10|25|75|90)\b", re.I)


def statistic_shorthand_problems(text: str) -> list[dict]:
    """Prose says "bottom quartile" or "weak", never "p25". Table rows and the "statistic not printed" lines are left alone."""
    out = []
    for line in (text or "").split("\n"):
        if line.strip().startswith("|"):
            continue
        for sent in _SENTENCE.split(line):
            if _STAT_SHORTHAND.search(sent):
                out.append({"phrase": "statistic shorthand", "snippet": sent.strip()[:200]})
    return out


def article_lead_problems(text: str, report_numbers: set | None) -> list[dict]:
    """A benchmark answer opens with the reports. Flags a first cited sentence in the first paragraph whose citations are all
    sources that are not one of the reports (an article). Flag only."""
    if not report_numbers:
        return []
    for sent in _SENTENCE.split(_first_paragraph(text)):
        nums = [int(n) for n in re.findall(r"\[(\d{1,3})\]", sent)]
        if nums:
            return [] if any(n in report_numbers for n in nums) else [{"phrase": "article leads", "snippet": sent.strip()[:200]}]
    return []


# E7 (2026-12): a figure in the prose that no sent row carries. The 2026-12-09 gross margin answer cited 79% from an older
# edition's digest while the chart drew a different band's row; this catches the number, whatever article it came from. Only
# percent, month and multiple figures are read (not years, counts, sample sizes or points). Flag only. Known false
# positives: a figure from a cited article that is not a benchmark report, a figure computed in the answer's own words.
_PROSE_FIGURE = re.compile(r"(?<![\w.$])(\d+(?:\.\d+)?)\s?(%|percent\b|[- ]months?\b|\s?mo\b|x\b)", re.I)


_ANY_NUMBER = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)")


def numbers_in(text: str) -> set[float]:
    """Every number in a passage, rounded to one decimal (the form prose_figure_problems compares)."""
    out: set[float] = set()
    for m in _ANY_NUMBER.finditer((text or "").replace(",", "")):
        try:
            out.add(round(float(m.group(1)), 1))
        except ValueError:
            pass
    return out


def prose_figure_problems(text: str, rows: list | None, shifts: list | None = None, source_numbers: set | None = None) -> list[dict]:
    """A number the answer prints that no sent row, computed shift or SENT SOURCE PASSAGE carries (an article's own figure,
    quoted with its marker, is carried by that article's text). Spacing is not part of a figure ("3.6x" is "3.6 x")."""
    if not rows:
        return []
    known: set[float] = set(source_numbers or ())
    for r in rows:
        v = _row_value(r)
        if v is not None:
            known.add(round(float(v), 1))
    for sh in shifts or []:
        for k in ("from", "to"):
            try:
                known.add(round(float(re.sub(r"[^\d.]", "", str((sh.get(k) or {}).get("value") or ""))), 1))
            except ValueError:
                pass
        try:
            known.add(round(float(sh.get("size")), 1))
        except (TypeError, ValueError):
            pass
    out: list[dict] = []
    for sent in _SENTENCE.split(text or ""):
        sent = sent.strip()
        if not sent or sent.startswith("|") or sent.startswith(":::"):
            continue
        for m in _PROSE_FIGURE.finditer(sent):
            tail = sent[m.end():m.end() + 12].lower()
            if tail.lstrip().startswith(("of companies", "of respondents")) or re.match(r"\s*(?:of )?(?:the )?companies", tail):
                continue
            v = round(float(m.group(1)), 1)
            if v in known or any(abs(v - k) < 0.05 for k in known):
                continue
            out.append({"phrase": "figure in the prose that no sent row carries", "snippet": sent[:200]})
            break
    return out


# --- round 12, G3: the lead matches the question and the chart ------------------------------------------------------------
_BAND_QUALIFIER = re.compile(r"adjacent|neighbou?r|wider|nearest|closest|older|broader|includes? smaller|surrounding", re.I)
_SUBGROUP_STD = ("ai_role", "motion", "ownership", "ownership_detail", "business_type", "stage", "pricing", "employees", "deal_size")
_ALLISH_SEG = re.compile(r"^\s*(?:all(?:\s+\w+)?|private|overall|total|n/?a|-)?\s*$", re.I)


def question_with_prior(question: str | None, prior_band: str | None) -> str | None:
    """A follow-up's question for the band opener checks: the band an earlier turn of the conversation named counts as named (G4)."""
    if question is None:
        return None
    return (question + " " + prior_band) if prior_band else question


def lead_band_problems(text: str, question: str | None) -> list[dict]:
    """Flag-only phrase, repair trigger: the lead names a size band that is not the one the question asked and does not say it is a
    neighbouring or wider band (turn 240: asked $20M-$50M, lead "for $20M-$100M ARR SaaS companies")."""
    if not question:
        return []
    from . import figures as fg
    asked = [pb for pb in (fg.parse_band(m.group(0)) for m in _BAND_TEXT.finditer(question)) if pb]
    if not asked:
        return []
    lead = _first_paragraph(text)
    for sent in _SENTENCE.split(lead):
        plain = re.sub(r"\[\d+\]", "", sent)
        for m in _BAND_TEXT.finditer(plain):
            pb = fg.parse_band(m.group(0))
            if not pb or any(pb["lo"] == a["lo"] and pb["hi"] == a["hi"] for a in asked):
                continue
            if _BAND_QUALIFIER.search(plain[max(0, m.start() - 70):m.end() + 70]):
                continue
            return [{"phrase": "lead names a band other than the one asked", "snippet": sent.strip()[:200]}]
    return []


def lead_chart_range_problems(text: str, chart_vals: list | None) -> list[dict]:
    """Repair trigger: the lead gives a range of typical figures and the main chart shows a typical figure for the asked band (a
    navy row) that falls outside it (turn 242: "22%-26%" beside a navy 40)."""
    if not chart_vals:
        return []
    lead = _first_paragraph(text)
    for sent in _SENTENCE.split(lead):
        for m in _RANGE_ENDS.finditer(sent):
            lo, hi = sorted((float(m.group(1)), float(m.group(2))))
            out = [v for v in chart_vals if v < lo - 0.05 or v > hi + 0.05]
            if out:
                return [{"phrase": "lead range leaves out a chart figure", "snippet": sent.strip()[:200]}]
    return []


def lead_subgroup_range_problems(text: str, rows: list | None, question: str | None) -> list[dict]:
    """Repair trigger: an end of a lead range comes only from subgroup rows (an AI group, a motion, a stage) when the question named no
    group (turn 243: 3.2x is the product-led group, 3.9x the AI-fully-embedded group)."""
    if not rows:
        return []
    from . import figures as fg
    try:
        if fg.asked_populations(question or ""):
            return []
    except Exception:
        pass
    q = (question or "").lower()

    def sub(r):
        std = r.get("std") or {}
        tag = next((str(std[k]) for k in _SUBGROUP_STD if std.get(k)), "")
        seg = str(r.get("segment") or "")
        return bool(tag or (seg and not _ALLISH_SEG.match(seg))) and not any(x and x.lower() in q for x in (tag, seg))
    lead = _first_paragraph(text)
    for sent in _SENTENCE.split(lead):
        for m in _RANGE_ENDS.finditer(sent):
            for g in (m.group(1), m.group(2)):
                v = round(float(g), 2)
                hits = [r for r in rows if r.get("value_num") is not None and round(float(r["value_num"]), 2) == v]
                if hits and all(sub(r) for r in hits):
                    return [{"phrase": "range ends are subgroup figures", "snippet": sent.strip()[:200]}]
    return []


def lint_answer(text: str, shifts: list | None = None, rows: list | None = None, question: str | None = None,
                report_numbers: set | None = None, driver_dims: list | None = None, source_numbers: set | None = None,
                pair_groups: list | None = None, pair_dirs: list | None = None, ranking: dict | None = None,
                companions: list | None = None, corroboration: dict | None = None,
                chart_vals: list | None = None) -> list[dict]:
    """[{phrase, snippet}] for each likely breach; [] for a clean answer. `shifts` (the computed shift lines
    the turn was given; [] when none) turns on the check that a "up N points" claim matches one of them."""
    flags: list[dict] = (list(what_shifted_problems(text, shifts)) + change_claim_problems(text, shifts) + label_problems(text, rows)
                         + left_out_cell_problems(text) + table_order_problems(text) + function_share_problems(text, rows) + mix_prose_problems(text, rows) + inference_problems(text) + gap_trend_problems(text) + draft_leak_problems(text) + no_change_claim_problems(text, shifts)
                         + cross_arithmetic_problems(text, shifts) + causal_article_problems(text) + speculative_population_problems(text) + band_opener_problems(text, question) + plan_in_lead_problems(text, rows) + unprinted_statistic_problems(text, rows) + spread_lead_problems(text, rows, question)
                         + (lead_without_figure_problems(text) if rows else []) + mix_lead_problems(text, rows) + scope_range_problems(text, rows) + older_fallback_lead_problems(text, rows) + bottom_line_problems(text, rows, shifts)
                         + statistic_shorthand_problems(text) + article_lead_problems(text, report_numbers) + basis_word_problems(text, rows) + ranking_lead_problems(text, ranking) + held_claim_problems(text, shifts)
                         + _drv.driver_dimension_problems(text, driver_dims) + _drv.lower_quartile_problems(text, rows)
                         + prose_figure_problems(text, rows, shifts, source_numbers) + pipeline_vocab_problems(text) + heuristic_problems(text, rows)
                         + _prose.quarter_problems(text, rows) + _prose.percent_change_problems(text, shifts) + _prose.vague_range_problems(text)
                         + (_prose.lead_names_report_problems(text, rows) if rows else []) + _prose.article_scope_problems(text, question, report_numbers)
                         + _prose.pair_names_problems(text, pair_groups) + _ais.lead_direction_problems(text, pair_dirs)
                         + _prose.unsourced_explanation_problems(text) + _prose.prose_budget_problems(text)
                         + _prose.cross_report_problems(text, report_numbers) + _prose.companion_problems(text, companions)
                         + _corr.order_problems(text, corroboration) + _corr.finding_problems(text, corroboration)
                         + lead_band_problems(text, question) + lead_chart_range_problems(text, chart_vals) + lead_subgroup_range_problems(text, rows, question)
                         + band_label_problems(text, rows) + causal_claim_problems(text) + range_end_problems(text, rows, shifts) + fragment_problems(text))
    # A citation marker after a table row's closing pipe breaks the row in a renderer that does not repair it.
    for line in (text or "").split("\n"):
        if _ROW_MARKER_AFTER_PIPE.match(line):
            flags.append({"phrase": "marker after table row", "snippet": line.strip()[:200]})
    for line in (text or "").split("\n"):
        if line.strip().startswith("|") and _TWO_VALUES_CELL.search(line):
            flags.append({"phrase": "two values in one cell", "snippet": line.strip()[:200]})
    for sent in _SENTENCE.split(text or ""):
        sent = sent.strip()
        if not sent:
            continue
        if shifts is not None:
            for m in _SHIFT_CLAIM.finditer(sent):
                claimed = float(m.group(1))
                if not any(abs(claimed - float(x.get("size", -1))) < 0.1 for x in shifts):
                    flags.append({"phrase": "shift claim without a computed line", "snippet": sent[:200]})
                    break
        words = _WORD.findall(sent)
        low_words = [w.lower().strip(".,;:()\"'") for w in words]
        joined = " ".join(low_words)
        for phrase in ALWAYS:
            if phrase in joined:
                flags.append({"phrase": phrase, "snippet": sent[:200]})
        for phrase, rx in INFERENCE:
            if rx.search(sent):
                flags.append({"phrase": phrase, "snippet": sent[:200]})
        for phrase, rx in CHARACTERIZATION:
            if rx.search(sent) and not (phrase == "stable" and re.search(r"relatively stable", sent, re.I)):
                flags.append({"phrase": phrase, "snippet": sent[:200]})
        if not _NUMBER.search(sent):
            for phrase, rx in TREND:
                if rx.search(sent):
                    flags.append({"phrase": phrase, "snippet": sent[:200]})
        if DERIVED_CHANGE.search(sent) and not any(lab in sent.lower() for lab in DERIVED_LABELS) and not sent.lstrip().startswith("|") \
                and not _change_matches_computed(sent, shifts):
            flags.append({"phrase": "derived change without label", "snippet": sent[:200]})
        if _MARKER.search(sent):
            continue
        for phrase in TRIGGERS:
            n = len(phrase.split())
            for i in range(len(low_words) - n + 1):
                if low_words[i:i + n] == phrase.split() and _numbers_near(words, i, i + n):
                    flags.append({"phrase": phrase, "snippet": sent[:200]})
                    break
    return flags


# Words that belong to the site's plumbing, not to a reader's answer. Flag-only here; the strip removes the plain
# "no source on file" sentences, this catches the rest.
_PIPE_WORDS = re.compile(r"\b(?:pre-step|on file|the (?:archive|library|database)|digests?|computed (?:shifts?|lines?|spreads?)|(?:per|according to) the (?:system|computed)|the system['\u2019]s)\b", re.I)


def pipeline_vocab_problems(text: str) -> list[dict]:
    out = []
    for sent in _SENTENCE.split(text or ""):
        if not sent.strip().startswith("|") and _PIPE_WORDS.search(sent):
            out.append({"phrase": "pipeline vocabulary", "snippet": sent.strip()[:200]})
    return out


# --- round 7, B2: a figure quoted with a band its row does not carry ---------------------------------------------------------
_BAND_PHRASE = "figure quoted with a band its row does not carry"
_PCT_TOKEN = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?(?:%|percent\b|months?\b|mo\b|x\b)", re.I)


def band_label_problems(text: str, rows: list | None) -> list[dict]:
    """Each band named in a sentence is paired with the NEAREST figure; the figure's stored rows must carry that band (turn 218:
    "ARR growth medians of 51% at Less than $1 Million ARR and 40% at Less than $1 Million ARR", where the rows said $1-5M and
    $5-20M and "Less than $1 Million" was another report's band). A figure no sent row carries is left to the other lints."""
    from . import figures as fg
    from . import table_render as tr
    by_value: dict[float, list[dict]] = {}
    bands: dict[tuple, str] = {}
    for r in rows or []:
        v = r.get("value_num")
        b = str(r.get("band") or "").strip()
        if v is None or not b or b.lower() in ("all", "all sizes", "all companies"):
            continue
        by_value.setdefault(round(float(v), 1), []).append(r)
        bands.setdefault(fg._band_key(b), b)
    if not bands:
        return []
    out = []
    for sent in _SENTENCE.split(text or ""):
        sent = sent.strip()
        if not sent or sent.startswith("|"):
            continue
        figs = [(m.start(), round(float(m.group(1)), 1)) for m in _PCT_TOKEN.finditer(sent)]
        if not figs:
            continue
        low = sent.lower()
        for key, band in bands.items():
            for form in {band.lower(), tr.band_display(band).lower()}:
                if not form or form not in low:
                    continue
                pos = low.find(form)
                near = min(figs, key=lambda f: abs(f[0] - pos))
                carriers = by_value.get(near[1])
                if carriers and not any(fg._band_key(c.get("band")) == key for c in carriers):
                    out.append({"phrase": _BAND_PHRASE, "snippet": sent[:200]})
                break
            else:
                continue
            break
    return out
