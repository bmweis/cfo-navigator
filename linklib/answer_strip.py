"""High-precision strip of unsourced causes, forecasts and characterization (2026-10).

The answer rules (linklib.answer_rules) forbid them, and the model still writes them.
After the answer is produced, a sentence that matches a PATTERN below and has no [n]
citation marker is removed, and the removal is recorded (ask_questions.stripped_json,
shown on the admin report). Nothing changes quietly.

Narrow on purpose: a cited sentence is never stripped (it is flagged by the broader
lint instead); table rows and headings are never touched; and if stripping would leave
fewer than MIN_WORDS_LEFT words, nothing is stripped and the record says so.
"""
from __future__ import annotations

import re

MIN_WORDS_LEFT = 40

# (name, regex). Every pattern is a whole word or phrase; see tests/test_answer_strip.py
# for the false positives each one has on invented text.
PATTERNS = (
    ("causal", re.compile(r"\b(?:driven by|due to|because of|as a result of|reflects|reflecting)\b", re.I)),
    ("forecast or advice", re.compile(
        r"\b(?:expect|you should|would likely|will likely|likely to|confirm whether)\b"
        # "will sit/be/run/see", with up to two adverbs between ("will almost certainly sit", "will typically be").
        r"|\bwill(?:\s+(?:\w+ly|almost|just|still|also|generally)){0,2}\s+(?:sit|be|run|see)\b", re.I)),
    ("characterization", re.compile(
        r"\b(?:striking|dramatic|dramatically|remarkable|notably|is the floor for|attractive to investors)\b", re.I)),
)
# A flagged uncited sentence that carries a figure and a "because of" / "due to": a cause stated
# with numbers and no source. Still removed (or cut back to its figure clause), recorded under this
# name so the admin report shows how often it happens.
UNCITED_CLAIM = "uncited claim with figures"
_CAUSE_WITH_FIGURE = re.compile(r"\b(?:because of|due to)\b", re.I)
_DIGIT = re.compile(r"\d")
# Where a sentence can be cut back to an earlier clause: an em dash, a semicolon or a comma.
_SEP = re.compile(r"—|;|,(?=\s)")

_MARKER = re.compile(r"\[\d{1,2}\]")
_SENT_RX = re.compile(r"(?<=[.!?\]])\s+(?=[A-Z\"'(\[$0-9])")
_SENT_END = re.compile(r"""[.!?]["'\u201d\u2019)]*(?:\[\d{1,3}\])*$""")


from .sentences import ABBREV as _ABBREV  # noqa: E402  (one definition, round 13 B1)


class _SafeSent:
    """Round 9 (D4): the strips' sentence splitter. The bare regex ends a sentence at "]" plus "(" or a capital, so a marker in the
    MIDDLE of a sentence ("fell from 20 months[2] (Q2 2025) to 11 months[1] (Q2 2026)") read as a boundary, a strip removed the
    front half and left "(Q2 2025) to 11 months[1]..." (turn 229). A piece that does not itself end a sentence (. ! ? plus any
    quote, bracket or markers) is joined to the next one, so a strip removes a whole sentence or none of it."""

    def split(self, text: str) -> list[str]:
        out: list[str] = []
        for seg in _SENT_RX.split(text or ""):
            if out and (not _SENT_END.search(out[-1].rstrip()) or _ABBREV.search(out[-1])):
                out[-1] = out[-1] + " " + seg
            else:
                out.append(seg)
        return out


_SENT = _SafeSent()
_BULLET = re.compile(r"^(\s*(?:[-*]|\d+[.)])\s+)")


def _first_pattern(sentence: str) -> str:
    for name, rx in PATTERNS:
        if rx.search(sentence):
            return name
    return ""


def _first_hit(sentence: str) -> int:
    """Start of the earliest pattern match in the sentence, or -1."""
    starts = [m.start() for _, rx in PATTERNS if (m := rx.search(sentence))]
    return min(starts) if starts else -1


def split_clause(sentence: str) -> tuple[str, str] | None:
    """(kept, removed_clause) when the flagged words sit in a later clause and an earlier clause
    carries a figure: the sentence is cut back to that clause and closed with a period. None when
    there is no such clause (the whole sentence then goes, as before). The removed clause runs from
    the separator before the flagged words to the end of the sentence."""
    pos = _first_hit(sentence)
    if pos < 0:
        return None
    seps = [m for m in _SEP.finditer(sentence) if m.start() < pos]
    if not seps:
        return None
    cut = seps[-1].start()
    prefix = sentence[:cut].rstrip()
    clause = sentence[cut:].lstrip("—;, ").strip()
    if (not clause or not _DIGIT.search(prefix) or len(prefix.split()) < 4 or _first_pattern(prefix)
            or _MARKER.search(prefix)):
        return None
    return (prefix if prefix[-1] in ".!?" else prefix + "."), clause


def _words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def strip_answer(text: str) -> tuple[str, list[dict]]:
    """(clean text, record). Each record item: {sentence, pattern, action}, action
    "removed", "clause_removed" (only the flagged clause went; the figure clause before it
    stays, also in `kept`) or "kept_short" (answer too short to strip; text returned unchanged)."""
    if not text:
        return text or "", []
    out_lines: list[str] = []
    record: list[dict] = []
    for line in text.split("\n"):
        s = line.strip()
        if not s or s.startswith("|") or s.startswith("#") or s.startswith("---"):
            out_lines.append(line)
            continue
        m = _BULLET.match(line)
        prefix = m.group(1) if m else ""
        body = line[len(prefix):]
        kept: list[str] = []
        for sent in _SENT.split(body):
            pat = _first_pattern(sent)
            if pat and not _MARKER.search(sent):
                if pat == "causal" and _DIGIT.search(sent) and _CAUSE_WITH_FIGURE.search(sent):
                    pat = UNCITED_CLAIM
                cut = split_clause(sent)
                if cut:
                    record.append({"sentence": cut[1], "pattern": pat, "action": "clause_removed", "kept": cut[0]})
                    kept.append(cut[0])
                else:
                    record.append({"sentence": sent.strip(), "pattern": pat, "action": "removed"})
            else:
                kept.append(sent)
        if kept:
            out_lines.append(prefix + " ".join(k.strip() for k in kept))
        # all sentences removed: drop the line (a paragraph or bullet never left empty)
    if not record:
        return text, []
    clean = re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)).strip()
    if _words(clean) < MIN_WORDS_LEFT:
        return text, [dict(r, action="kept_short") for r in record]
    return clean, record


_LEFT_OUT_LINE = re.compile(r"^\s*(?:\*\*|_)?Left out \(not sent\)", re.I)


def drop_left_out_without_table(text: str) -> tuple[str, list[dict]]:
    """The closing "Left out (not sent): ..." line names rows that would have been in a figures table. An answer
    with no table of figures (a definition, a how-to) has nothing the line could refer to, so the line is removed
    and the removal is recorded like any other strip. (clean text, record)."""
    if not text or any(l.lstrip().startswith("|") or l.lstrip().startswith("{{table:") for l in text.split("\n")):
        return text or "", []
    lines = text.split("\n")
    gone = [l for l in lines if _LEFT_OUT_LINE.match(l)]
    if not gone:
        return text, []
    clean = re.sub(r"\n{3,}", "\n\n", "\n".join(l for l in lines if not _LEFT_OUT_LINE.match(l))).strip()
    return clean, [{"sentence": g.strip()[:200], "pattern": "left-out line with no figures table", "action": "removed"} for g in gone]


def strip_model_tables(text: str) -> tuple[str, list[dict]]:
    """Remove every markdown table the model wrote. The caller runs it only when code renders the tables for the turn
    ({{table:...}} placeholders or appended tables), so a table the model drew would duplicate them and could mix plan
    rows into actuals. A table is a run of two or more consecutive lines that start with "|". Recorded like every other
    strip. (clean text, record)."""
    if not text:
        return text or "", []
    lines = text.split("\n")
    out: list[str] = []
    record: list[dict] = []
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|"):
            j = i
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                j += 1
            if j - i >= 2:
                record.append({"sentence": lines[i].strip()[:200], "pattern": "table written by the model",
                               "action": "removed", "rows": j - i})
                i = j
                continue
        out.append(lines[i])
        i += 1
    if not record:
        return text, []
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip(), record


def normalize_spaced_em_dashes(text: str) -> tuple[str, list[dict]]:
    """A spaced em dash in answer text ("[2] \u2014 a wide spread") becomes an unspaced one, the same fix the voice layer
    applies when text is written to the database. Table rows are left alone (a "\u2014" cell is a real value). Recorded like
    the other strips, action "normalized", so a change is never quiet. (clean text, record)."""
    from .voice_mechanics import fix_spaced_em_dashes
    out: list[str] = []
    record: list[dict] = []
    for line in (text or "").split("\n"):
        if line.lstrip().startswith("|"):
            out.append(line)
            continue
        fixed = fix_spaced_em_dashes(line)
        if fixed != line:
            record.append({"sentence": line.strip()[:200], "pattern": "spaced em dash", "action": "normalized"})
        out.append(fixed)
    return "\n".join(out), record


# A sentence saying that no source gives a cause ("No source states a cause for the shift."). It is an empty statement
# the rules ban; the sentence after it should state the change itself. Removed whatever the answer's length, cited or not.
_NO_CAUSE = re.compile(r"\b(?:no|none of the)\s+(?:source|report|survey|data|figure)s?\s+(?:\w+\s+){0,3}?"
                       r"(?:states?|gives?|provides?|offers?|explains?|names?|identif(?:y|ies)|say|says)\b[^.]*?\b(?:cause|reason|explanation|why)\b"
                       # the same statement turned round: "do not carry a stated cause", "does not give a reason", "carry no stated cause",
                       # "without a stated cause" (2026-12-11, turn 175)
                       r"|\b(?:do(?:es)?\s+not|don't|doesn't|did\s+not|cannot|can't)\s+(?:\w+\s+)?(?:carry|state|give|provide|offer|explain|name|identify|include|have|show|say)\s+"
                       r"(?:\w+\s+){0,3}?(?:cause|reason|explanation)s?\b"
                       r"|\b(?:carr(?:y|ies)|has|have|with)\s+no\s+(?:\w+\s+)?(?:cause|reason|explanation)s?\b"
                       r"|\bwithout\s+(?:a|an|any)\s+(?:\w+\s+)?(?:cause|reason|explanation)s?\b", re.I)
NO_CAUSE = "no-cause statement"


def strip_no_cause(text: str) -> tuple[str, list[dict]]:
    """(clean text, record) with each "no source states a cause" sentence removed. Table rows and headings are left alone."""
    if not text:
        return text or "", []
    out_lines: list[str] = []
    record: list[dict] = []
    for line in text.split("\n"):
        s = line.strip()
        if not s or s.startswith("|") or s.startswith("#") or not _NO_CAUSE.search(s):
            out_lines.append(line)
            continue
        m = _BULLET.match(line)
        prefix = m.group(1) if m else ""
        kept = []
        for sent in _SENT.split(line[len(prefix):]):
            if _NO_CAUSE.search(sent):
                record.append({"sentence": sent.strip(), "pattern": NO_CAUSE, "action": "removed"})
            else:
                kept.append(sent)
        if kept:
            out_lines.append(prefix + " ".join(k.strip() for k in kept))
    if not record:
        return text, []
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)).strip(), record


# A sentence that gives a cause and denies one in the same breath ("KeyBanc attributes the decline to multi-year compression; no specific
# cause is stated in the report", turn 198). Removed whole and recorded, as the no-cause sentence is (round 3, A8).
CAUSE_DENIAL = "causal claim that denies itself"
_CAUSAL_VERB = re.compile(r"\b(?:attribut(?:es|ed|ing)|due to|driven by|because of|caused by|results? from|stems? from|owing to)\b", re.I)
_CAUSE_DENIED = re.compile(r"\bno\s+(?:\w+\s+){0,2}?(?:cause|reason|explanation)s?\s+(?:is|are|was|were)\s+(?:\w+\s+)?(?:stated|given|named|provided|offered|identified)\b"
                           r"|\b(?:cause|reason|explanation)s?\s+(?:is|are|was|were)\s+(?:not|n't)\s+(?:\w+\s+)?(?:stated|given|named|provided|offered|identified)\b"
                           r"|\b(?:does|do|did)\s+not\s+(?:state|give|name|provide|offer|identify)\s+(?:a\s+|any\s+)?(?:\w+\s+)?(?:cause|reason|explanation)", re.I)


def strip_causal_denial(text: str) -> tuple[str, list[dict]]:
    """(clean text, record) with each sentence that uses a causal verb and also says no cause is stated removed."""
    if not text:
        return text or "", []
    out_lines: list[str] = []
    record: list[dict] = []
    for line in text.split("\n"):
        s_ = line.strip()
        if not s_ or s_.startswith(("|", "#", ":::", "{{")) or not (_CAUSAL_VERB.search(s_) and _CAUSE_DENIED.search(s_)):
            out_lines.append(line)
            continue
        m = _BULLET.match(line)
        prefix = m.group(1) if m else ""
        kept = []
        for sent in _SENT.split(line[len(prefix):]):
            if _CAUSAL_VERB.search(sent) and _CAUSE_DENIED.search(sent):
                record.append({"sentence": sent.strip(), "pattern": CAUSE_DENIAL, "action": "removed"})
            else:
                kept.append(sent)
        if kept:
            out_lines.append(prefix + " ".join(k.strip() for k in kept))
    if not record:
        return text, []
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)).strip(), record


# Prose has no headings (round 3, A5: turn 201 printed "## Headcount" inside the prose). A heading line the model wrote is removed and
# recorded; the sections the system itself reads ("What shifted", "Left out") stay. A heading inside a table or a block is not touched.
PROSE_HEADING = "heading in prose"
_PROSE_HEAD = re.compile(r"^\s{0,3}#{1,6}\s+\S")
_KEPT_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*(?:what shifted|left out)\b", re.I)


def strip_prose_headings(text: str) -> tuple[str, list[dict]]:
    """(clean text, record) with each markdown heading line of the model's prose removed."""
    if not text or "#" not in text:
        return text or "", []
    out, record, depth = [], [], 0
    for line in text.split("\n"):
        if line.strip().startswith(":::"):
            depth = 0 if depth else 1
            out.append(line)
            continue
        if depth == 0 and _PROSE_HEAD.match(line) and not _KEPT_HEADING.match(line):
            record.append({"sentence": line.strip(), "pattern": PROSE_HEADING, "action": "removed"})
            continue
        out.append(line)
    if not record:
        return text, []
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip(), record


# Pipeline vocabulary the reader should never see ("No source on file attributes ...", "the archive has no ..."): a sentence
# that reports what the site's own store lacks, in the site's own words. Removed and recorded, like the no-cause sentence.
# Also the site's own derived-figures vocabulary (turns 187 and 189): "No computed shifts across editions are available",
# "no computed line covers ...". The reader sees code-built change lines; whether one exists is never the answer's news.
_PIPELINE_ABSENCE = re.compile(
    r"\b(?:no|none of the|not any)\b[^.\n]{0,60}\bcomputed\s+(?:shifts?|lines?)\b"
    r"|\bcomputed\s+(?:shifts?|lines?)\b[^.\n]{0,60}\b(?:are|is)\s+(?:not\s+)?available\b"
    r"|\b(?:no|none of the|not any)\b[^.\n]{0,60}\b(?:on file|in (?:the|our) (?:archive|library|database)|in the (?:pre-step|digests?))\b"
    r"|\b(?:the|our)\s+(?:archive|library|database)\s+(?:has|contains|holds)\s+no\b"
    r"|\bnot\s+on\s+file\b"
    r"|\bno\s+computed\s+(?:change|shift)\s+exists\b", re.I)
PIPELINE_VOCAB = "pipeline vocabulary"
# "(derived from stored reports)" inside a prose sentence: the label belongs to the code-built change lines, not the prose.
_DERIVED_PAREN = re.compile(r"\s*\(\s*derived(?: from stored reports|,\s*not in report\b[^)]*)\s*\)", re.I)
# "X is the only line with a computed upward shift: <the figure sentence>": the lead-in names the pipeline, the figure stays.
_COMPUTED_LEADIN = re.compile(r"^([^:\n]{0,90}\bcomputed\s+(?:upward\s+|downward\s+)?(?:shifts?|changes?|lines?)\b[^:\n]{0,40}):\s+(?=\S)", re.I)
_WHAT_SHIFTED_HEAD = re.compile(r"^\s*(?:#{1,6}\s*|\*\*)?what shifted\b", re.I)


# Round 7, B6 (turn 219): "AI-native higher by 5 points on KeyBanc's basis, per the system's computed spread." The phrase goes, the sentence
# and its figures stay.
_NOUN = r"(?:spreads?|shifts?|lines?|changes?|gaps?|figures?|calculations?|computations?)"
_PIPE_PHRASES = (
    (re.compile(r"\s*[,;]?\s*(?:per|according to|as computed by|computed by|as calculated by|calculated by|from)\s+the\s+(?:system|pipeline|pre-step)"
                r"(?:['\u2019]s)?(?:\s+computed)?(?:\s+" + _NOUN + r")?", re.I), ""),
    (re.compile(r"\s*[,;]?\s*(?:per|according to)\s+the\s+computed\s+" + _NOUN, re.I), ""),
    (re.compile(r"\b(the|our)\s+(?:system|pipeline)['\u2019]s\s+(?:computed\s+)?", re.I), r"\1 "),
    # Round 13, B3 (turn 256): "holds in all five reports in the archive where both groups appear". The store's own name is
    # pipeline vocabulary; "on file" says the same to a reader.
    (re.compile(r"\bin\s+(?:the|our)\s+(?:archive|library|database)\b(?!\s+(?:feed|article))", re.I), "on file"),
)


def strip_pipeline_phrases(text: str) -> tuple[str, list[dict]]:
    """Remove the pipeline phrase, never the sentence ("per the system's computed spread"). Table rows, headings and the
    code-built change lines are left alone."""
    out_lines: list[str] = []
    record: list[dict] = []
    for line in (text or "").split("\n"):
        s = line.strip()
        if s and not s.startswith(("|", "#", ":::", "{{")) and "derived from stored reports" not in s:
            for rx, rep in _PIPE_PHRASES:
                for m in rx.finditer(line):
                    record.append({"sentence": m.group(0).strip(" ,;"), "pattern": PIPELINE_VOCAB, "action": "removed_phrase"})
                line = rx.sub(rep, line)
        out_lines.append(line)
    return ("\n".join(out_lines) if record else (text or "")), record


def strip_pipeline_vocab(text: str) -> tuple[str, list[dict]]:
    """(clean text, record) with each sentence that states an absence in pipeline words removed. Table rows and headings stay."""
    if not text:
        return text or "", []
    text, phrase_rec = strip_pipeline_phrases(text)
    out_lines: list[str] = []
    record: list[dict] = list(phrase_rec)
    in_shift = False
    for line in text.split("\n"):
        s = line.strip()
        if _WHAT_SHIFTED_HEAD.match(line):
            in_shift = True
        elif in_shift and s.startswith("#"):
            in_shift = False
        if _DERIVED_PAREN.search(line) and not s.startswith(("|", "#")) and not in_shift:
            for m in _DERIVED_PAREN.finditer(line):
                record.append({"sentence": m.group(0).strip(), "pattern": PIPELINE_VOCAB, "action": "removed_phrase"})
            line = _DERIVED_PAREN.sub("", line)
            s = line.strip()
        if s and not s.startswith(("|", "#")) and not in_shift:
            lm = _COMPUTED_LEADIN.match(s)
            if lm:
                rest = s[lm.end():]
                record.append({"sentence": lm.group(1).strip(), "pattern": PIPELINE_VOCAB, "action": "removed_phrase"})
                line = rest[:1].upper() + rest[1:]
                s = line.strip()
        if not s or s.startswith("|") or s.startswith("#") or not _PIPELINE_ABSENCE.search(s):
            out_lines.append(line)
            continue
        m = _BULLET.match(line)
        prefix = m.group(1) if m else ""
        kept = []
        for sent in _SENT.split(line[len(prefix):]):
            if _PIPELINE_ABSENCE.search(sent):
                record.append({"sentence": sent.strip(), "pattern": PIPELINE_VOCAB, "action": "removed"})
            else:
                kept.append(sent)
        if kept:
            out_lines.append(prefix + " ".join(k.strip() for k in kept))
    if not record:
        return text, []
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)).strip(), record


# --- a sentence that repeats an earlier one (round 2 addendum, item 18) -----------------------------------------------
REPEAT = "repeats an earlier sentence"
_FIG = re.compile(r"\d+(?:\.\d+)?")
_STOP = {"that", "this", "with", "from", "have", "were", "than", "their", "which", "about", "there", "these", "those", "also",
         "into", "more", "most", "over", "such", "only", "same", "when", "what", "while", "where", "would", "could", "other"}


def _content(sentence: str) -> set[str]:
    return {w for w in re.findall(r"[a-z&]{4,}", _MARKER.sub("", sentence).lower()) if w not in _STOP}


_YEAR_FIG = re.compile(r"^(?:19|20)\d\d$")
LEAD_OVERLAP = 0.4


def _core_figs(figs: set) -> set:
    """The figures of a sentence without its years ("2025" in "2025A data" is a label, not a figure the sentence states)."""
    return {f for f in figs if not _YEAR_FIG.match(f)}


def strip_repeats(text: str) -> tuple[str, list[dict]]:
    """Drop a later prose sentence that says what an earlier one already said: every figure it states is one an earlier
    sentence states, and at least 60% (75% when it states no figure) of its content words are the earlier sentence's. The first sentence is never dropped,
    nor a table row, heading, chart block or anything after the first block. Each drop is recorded."""
    if not text:
        return text or "", []
    out_lines: list[str] = []
    seen: list[tuple[set, set]] = []
    ufigs: set = set()                 # round 3, A6: figures and content words across ALL earlier prose sentences
    uwords: set = set()
    record: list[dict] = []
    first = True
    lead_core: set = set()             # round 5 (R3): the lead's own figures (years left out) and words; a later sentence that restates them goes
    lead_words: set = set()
    in_lead = True                     # only the prose before the first block
    for line in text.split("\n"):
        st = line.strip()
        if st.startswith(":::") or st.startswith("{{"):
            in_lead = False
            out_lines.append(line)
            seen = []
            ufigs, uwords = set(), set()
            first = False
            continue
        if not st or st.startswith(("|", "#", "-", "*")) or _BULLET.match(line):
            out_lines.append(line)
            continue
        kept = []
        for sent in _SENT.split(line):
            figs, words = set(_FIG.findall(_MARKER.sub("", sent))), _content(sent)
            dup = False
            if not first and len(words) >= 4:
                for ofigs, owords in seen:
                    if figs <= ofigs and len(words & owords) >= (0.6 if figs else 0.75) * len(words):
                        dup = True
                        break
                # A sentence that only recombines what two or three earlier sentences said (turn 202's closing band caveat: the
                # Emergence band from one, the Benchmarkit scope from another, "not $20M-$50M" from a third) is a restatement
                # too. Stricter than the one-sentence test: it needs figures, six content words and 75% of them already said.
                if not dup and figs and len(words) >= 6 and figs <= ufigs and len(words & uwords) >= 0.75 * len(words):
                    dup = True
                # A body sentence that states every figure of the lead (years aside) and mostly the lead's own words restates the
                # lead, even when it adds a count or a derived delta (212: "...107%... 102%... AI-native higher by 5 points";
                # 211: the same three medians with their sample sizes). The lead stays.
                if (not dup and in_lead and len(lead_core) >= 2 and lead_core <= _core_figs(figs)
                        and len(words & lead_words) >= LEAD_OVERLAP * len(words)):
                    dup = True
            if dup:
                record.append({"sentence": sent.strip(), "pattern": REPEAT, "action": "removed"})
                continue
            kept.append(sent)
            if first and in_lead:
                lead_core, lead_words = _core_figs(figs), set(words)
            seen.append((figs, words))
            ufigs |= figs
            uwords |= words
            first = False
        if kept:
            out_lines.append(" ".join(k.strip() for k in kept))
    if not record:
        return text, []
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)).strip(), record


# --- the lead is at most two sentences (round 6, B1) -----------------------------------------------------------------
LEAD_MAX_SENTENCES = 2
LEAD_MOVED = "lead trimmed: sentence moved to the body"
LEAD_RESTATED = "lead trimmed: sentence restates the body"
_BLOCK_START = ("|", "{{", ":::")


def lead_span(lines: list[str]) -> tuple[int, int] | None:
    """(first line, line after the last) of the lead paragraph: the first run of prose lines before a blank line or a block.
    Headings are skipped, and a list is not a lead. None when the text opens on a block or a list."""
    i = 0
    n = len(lines)
    while i < n and (not lines[i].strip() or lines[i].strip().startswith("#")):
        i += 1
    if i >= n:
        return None
    st = lines[i].strip()
    if st.startswith(_BLOCK_START) or _BULLET.match(lines[i]):
        return None
    j = i
    while j < n and lines[j].strip() and not lines[j].strip().startswith(_BLOCK_START + ("#",)):
        j += 1
    return i, j


def lead_stats(text: str) -> tuple[int, int]:
    """(sentences, words) of the lead paragraph; (0, 0) when there is none."""
    from .sentences import SPLITTER
    lines = (text or "").split("\n")
    span = lead_span(lines)
    if not span:
        return 0, 0
    par = " ".join(l.strip() for l in lines[span[0]:span[1]])
    sents = [s for s in SPLITTER.split(par) if s.strip()]
    return len(sents), len(_MARKER.sub("", par).split())


def trim_lead(text: str) -> tuple[str, list[dict]]:
    """Any lead sentence after the second moves to the body, as its own paragraph right under the lead; one that restates a
    later body sentence (the same test strip_repeats uses) is dropped instead. Never touches a table, a block or a list, and
    never the first two sentences. Each move and drop is recorded."""
    from .sentences import SPLITTER
    if not text:
        return text or "", []
    lines = text.split("\n")
    span = lead_span(lines)
    if not span:
        return text, []
    a, b = span
    sents = [s.strip() for s in SPLITTER.split(" ".join(l.strip() for l in lines[a:b])) if s.strip()]
    if len(sents) <= LEAD_MAX_SENTENCES:
        return text, []
    keep, extra = sents[:LEAD_MAX_SENTENCES], sents[LEAD_MAX_SENTENCES:]
    # the body: the prose after the lead (a placeholder line is skipped, a ::: block ends it)
    body: list[tuple[set, set]] = []
    for ln in lines[b:]:
        st = ln.strip()
        if st.startswith(":::"):
            break
        if not st or st.startswith(("|", "#", "{{")):
            continue
        for sent in SPLITTER.split(ln):
            if sent.strip():
                body.append((set(_FIG.findall(_MARKER.sub("", sent))), _content(sent)))
    moved: list[str] = []
    record: list[dict] = []
    for e in extra:
        figs, words = set(_FIG.findall(_MARKER.sub("", e))), _content(e)
        dup = len(words) >= 4 and any(
            figs <= ofigs and len(words & owords) >= (0.6 if figs else 0.75) * len(words) for ofigs, owords in body)
        if dup:
            record.append({"sentence": e, "pattern": LEAD_RESTATED, "action": "removed"})
        else:
            moved.append(e)
            record.append({"sentence": e, "pattern": LEAD_MOVED, "action": "moved"})
    new = lines[:a] + [" ".join(keep)] + ([""] + [" ".join(moved)] if moved else []) + lines[b:]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(new)).strip(), record


# --- round 13, B1: a marker is never left directly after an abbreviation ----------------------------------------------------------

_ABBREV_MARK = re.compile(r"\b(vs|e\.g|i\.e|approx|incl|est)\.((?:\s?\[\d{1,3}\])+)", re.I)


def fix_abbrev_markers(text: str) -> tuple[str, list[dict]]:
    """The API attaches a marker to the span it quoted, and a span can end at "vs." ("84.0% vs.[1] 53.7% for 2025)[1]", turn 253). A marker
    straight after vs., e.g., i.e., approx., incl. or est. is taken off it. When the rest of the clause (up to its closing bracket, comma,
    semicolon or the sentence end) already carries the same number, that is all; otherwise it moves to the end of that clause. Recorded."""
    rec: list[dict] = []
    out_lines = []
    for line in (text or "").split("\n"):
        if line.strip().startswith(("|", ":::", "{{", "#")):
            out_lines.append(line)
            continue
        while True:
            m = _ABBREV_MARK.search(line)
            if not m:
                break
            marks = re.findall(r"\[\d{1,3}\]", m.group(2))
            head, tail = line[:m.start()] + m.group(1) + ".", line[m.end():]
            end = re.search(r"\)|,\s|;|\.(?:\s|$)", tail)
            cut = end.end() if end else len(tail)
            if end and end.group(0) == ")":
                nxt = re.match(r"(?:\[\d{1,3}\])*", tail[cut:])
                cut += nxt.end()
            elif end and end.group(0).startswith("."):
                cut = end.start() + 1
                cut += re.match(r"(?:\[\d{1,3}\])*", tail[cut:]).end()
            clause = tail[:cut]
            have = set(re.findall(r"\[\d{1,3}\]", clause))
            add = "".join(k for k in marks if k not in have)
            if add:
                if end and end.group(0) == ")":
                    close = tail.index(")") + 1
                    clause = tail[:close] + add + tail[close:cut]
                else:
                    clause = tail[:cut] + add
            line = head + clause + tail[cut:]
            rec.append({"sentence": (m.group(0))[:60], "pattern": "marker after an abbreviation", "action": "moved" if add else "removed"})
        out_lines.append(line)
    return ("\n".join(out_lines) if rec else (text or "")), rec


# --- round 7, B4: no citation marker on the admin-written "how they differ" text ----------------------------------------------

_MARKS = r"(?:\s*\[\d{1,3}\])+"


def _names_companion(sentence: str, anchor: dict | None) -> bool:
    """Round 10 (E4): does this sentence name the related measure's report or one of its figures? `anchor` is
    {"names": [report or publisher names], "values": [figures]} from the companion's own rows."""
    if not anchor or not sentence:
        return False
    low = sentence.lower()
    if any(n and n.lower() in low for n in anchor.get("names") or []):
        return True
    for v in anchor.get("values") or []:
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        txt = ("%g" % f)
        if re.search(r"(?<![\d.])" + re.escape(txt) + r"(?:\.0+)?\s?(?:%|percent|points?|months?|x)?(?![\d])", sentence, re.I):
            return True
    return False


def _marker_to_sentence_end(sentence: str, marks: str) -> str:
    """The sentence with `marks` ("[2]" or "[2] [3]") at its end, after the full stop, and the same numbers taken off mid-sentence."""
    s = sentence.rstrip()
    for n in re.findall(r"\[\d{1,3}\]", marks):
        s = s.replace(n, "")
    s = re.sub(r"\s+([,.;:!?])", r"\1", s)
    s = re.sub(r"[ ]{2,}", " ", s)
    return s + marks.replace(" ", "")


def fix_difference_markers(text: str, differences: list[str], companions: list[dict] | None = None) -> tuple[str, list[dict]]:
    """The "how they differ" text of a related measure is written by the admin and cites no report. The model ends a sentence with
    it and the citation step then hangs a marker on the end ("...over the period.[2]", turn 216). A marker straight after that
    text is taken off; when nothing earlier in its sentence carries one, it moves to just before the text, where the figure it
    belongs to is. Returns (text, [{pattern, sentence, action}])."""
    out = text or ""
    rec: list[dict] = []
    for d in {x.strip() for x in differences or [] if x and x.strip()}:
        rx = re.compile(re.escape(d) + r"(" + _MARKS + r")")
        while True:
            m = rx.search(out)
            if not m:
                break
            marks = " ".join(re.findall(r"\[\d{1,3}\]", m.group(1)))
            start = out.rfind("\n", 0, m.start()) + 1
            head = out[start:m.start()]
            # Round 10 (E4): a marker after the full stop ("...revenue growth.[1] KeyBanc's ...") ends its sentence too; the plain
            # full-stop split left that [1] on the next sentence and the companion sentence looked cited (turn 231).
            segs = [x for x in _SENT_RX.split(head) if x.strip()]
            sent_head = segs[-1] if segs else ""
            # Round 8, C8: the admin-written text is always its own sentence after the cited companion sentence, never joined to
            # it by a dash, comma or colon ("...rather than revenue growth— [2] ARR growth tracks..."). A marker the head lacks
            # goes on the head, before its full stop.
            before = re.sub(r"[\s\u2014\u2013,;:\-]+$", "", out[:m.start()])
            anchor = next((c for c in companions or [] if str(c.get("difference") or "").strip() == d), None)
            if re.search(r"\[\d{1,3}\]", sent_head):
                head = before
                act = "removed"
                # Round 10 (E4): the preceding sentence names the related measure's report or figure but its marker sits mid-sentence
                # (the API cites the span it quoted) or nowhere at its end: the removed marker goes to the sentence's end, not out.
                if marks and _names_companion(sent_head, anchor) and not re.search(r"\[\d{1,3}\]\s*$", before):
                    i0 = before.rfind(sent_head.strip()[:60]) if sent_head.strip() else -1
                    tail = before[i0:] if i0 >= 0 else sent_head
                    head = before[:len(before) - len(tail)] + _marker_to_sentence_end(tail, marks)
                    act = "moved to the end of the preceding sentence"
            else:
                act = "moved before the text"
                if before and before[-1] in ".!?":
                    head = before + marks.replace(" ", "")                    # the head is a whole sentence: the marker follows it
                else:
                    head = before + marks.replace(" ", "")                    # a dash or comma join: the marker, then a full stop
            if head and head[-1] not in ".!?" and not re.search(r"[.!?]\s*\[\d{1,3}\]$", head):
                head += "."
            out = (head + " " + d if head else d) + out[m.end():]
            rec.append({"pattern": "marker on admin-written text", "sentence": d[:120] + " " + marks, "action": act})
    return out, rec


# --- round 7, B7: a percent change the model worked out is taken off the sentence ---------------------------------------------

_PCT_CLAUSE = re.compile(
    r"\s*[,;(]?\s*(?:(?:a|an|about|roughly|nearly|almost)\s+)?\d[\d.,]*\s?(?:%|percent)\s+"
    r"(?:drop|decline|decrease|increase|jump|rise|reduction|improvement|gain|fall|swing)"
    r"(?:\s+(?:in|over|within|from|since)\s+[^.,;)\[\n]{1,40}?(?=\s*(?:\[|[.,;)]|$)))?\)?"
    r"|\s*[,;(]?\s*(?:a\s+)?(?:drop|decline|decrease|increase|jump|rise|reduction|improvement|gain|fall)\s+of\s+(?:about\s+|roughly\s+)?"
    r"\d[\d.,]*\s?(?:%|percent)(?:\s+(?:in|over|within|from|since)\s+[^.,;)\[\n]{1,40}?(?=\s*(?:\[|[.,;)]|$)))?\)?", re.I)


def strip_model_percent_change(text: str, shifts: list | None) -> tuple[str, list[dict]]:
    """Remove "a 45 percent drop in one year" when no computed line carries that percent for the metric the sentence names. The
    clause goes, the sentence, its figures and the code's computed wording stay (turn 220). Prose only."""
    from .prose_lint import percent_change_carried
    out_lines, record = [], []
    for line in (text or "").split("\n"):
        s = line.strip()
        if not s or s.startswith(("|", "#", ":::", "{{")):
            out_lines.append(line)
            continue
        parts = []
        for sent in _SENT.split(line):
            new = sent
            for m in list(_PCT_CLAUSE.finditer(sent)):
                n = re.search(r"\d[\d.,]*", m.group(0))
                mag = float(n.group(0).replace(",", "").rstrip(".")) if n else None
                if percent_change_carried(sent, mag, shifts):
                    continue
                new = new.replace(m.group(0), "", 1)
                record.append({"sentence": m.group(0).strip(" ,;()"), "pattern": "percent change written by the model", "action": "removed_phrase"})
            parts.append(new)
        out_lines.append(" ".join(parts) if len(parts) > 1 else parts[0])
    return ("\n".join(out_lines) if record else (text or "")), record


# --- round 8, C10: punctuation a strip leaves behind -----------------------------------------------------------------------------

_DANGLING = (
    (re.compile(r"\s*[\u2014\u2013]\s*(?=[,.;:])"), ""),                  # "—," "—." -> the punctuation alone
    (re.compile(r"\s*,\s*(?=\.(?!\d))"), ""),                            # ",." -> "."
    (re.compile(r",(?:\s*,)+"), ","),                                      # ",," -> ","
    (re.compile(r"\s*[\u2014\u2013]\s*(?=\[\d{1,3}\])"), ""),            # "— [n]" -> the marker straight after the text
)


def collapse_dangling_punctuation(text: str) -> tuple[str, list[dict]]:
    """Take out a dash or comma a strip left hanging: "(Q2 2026)[1]—, not a confirmed move" -> "(Q2 2026)[1], not a confirmed move".
    Prose lines only (a table row, a heading and a chart block are never touched). Returns (text, record)."""
    record: list[dict] = []
    lines = []
    for line in (text or "").split("\n"):
        if not line.strip() or line.lstrip().startswith(("|", "#", ":::", "{{", "```")):
            lines.append(line)
            continue
        new = line
        for rx, rep in _DANGLING:
            new = rx.sub(rep, new)
        if new != line:
            record.append({"sentence": line.strip()[:200], "pattern": "dangling punctuation after a strip", "action": "collapsed"})
        lines.append(new)
    return "\n".join(lines), record


# --- round 10, E2: a replayed answer carries its prose, not the blocks code built --------------------------------------------------

_BLOCK_OPEN_LINE = re.compile(r"^:::(?:[A-Za-z][\w-]*|\s+\S.*)$")      # ":::chart", ":::srcline", "::: See the numbers"
CODE_BLOCKS_PLACEHOLDER = "(The chart and tables for this answer were shown to the user.)"


def strip_code_blocks(text: str) -> str:
    """A stored answer without the blocks code built: ":::chart" (one JSON line), "::: See the numbers" and "::: About these
    reports" (and any other `:::` block, closed by a line ":::"). Prose and its [n] markers stay. Sent to the model as earlier-turn
    history, those blocks cost thousands of tokens and carry nothing a follow-up needs that the prose does not (issue #853). A block
    with no closing line is ordinary text and stays, as the page renders it. An answer that was only blocks becomes one short line, so
    the question still has an answer beside it."""
    lines = (text or "").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        t = lines[i].strip()
        if _BLOCK_OPEN_LINE.match(t):
            k = i + 1
            while k < len(lines) and lines[k].strip() != ":::":
                k += 1
            if k < len(lines):
                i = k + 1
                continue
        out.append(lines[i])
        i += 1
    res = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    return res if res else (CODE_BLOCKS_PLACEHOLDER if (text or "").strip() else "")


# --- round 12 (2026-12-18), G5 ---------------------------------------------------------------------------------------------------------

_BECAUSE = re.compile(r",?\s+\bbecause\b(?!\s+of\b)[^.\n]*?(?=(?:\[\d{1,3}\])*[.!?]?\s*$)", re.I)


def strip_because_clause(text: str) -> tuple[str, list[dict]]:
    """G5b: a "because ..." clause hung on a cited figure is the model's own cause ("roughly 125% vs. 115%, because retention grows with
    data and usage"). The clause goes, the figure and the sentence's closing markers stay. Only a sentence with a figure before the
    word is cut. Recorded as "causal clause on a cited figure"."""
    out_lines, record = [], []
    for line in (text or "").split("\n"):
        s = line.strip()
        if not s or s.startswith(("|", "#", ":::", "{{")):
            out_lines.append(line)
            continue
        new_sents = []
        for sent in _SENT.split(line):
            m = re.search(r",?\s+\bbecause\b(?!\s+of\b)", sent, re.I)
            if m and re.search(r"\d", sent[:m.start()]):
                tail = re.search(r"((?:\[\d{1,3}\])+)\s*$", sent) or re.search(r"[.!?]((?:\[\d{1,3}\])+)\s*$", sent)
                marks = tail.group(1) if tail else ""
                kept = sent[:m.start()].rstrip()
                new_sents.append(kept + ("." if kept[-1:] not in ".!?" else "") + marks)
                record.append({"sentence": sent.strip(), "pattern": "causal clause on a cited figure", "action": "clause_removed", "kept": new_sents[-1]})
            else:
                new_sents.append(sent)
        out_lines.append(" ".join(x.strip() for x in new_sents) if new_sents else line)
    return "\n".join(out_lines), record


_STAGE_ASKED = re.compile(r"\b(?:growth|early|late)[\s-]stage\b|\bseries\s+[a-e]\b|\bpre[\s-]ipo\b", re.I)
_STAGE_RECAST = re.compile(r"\b(?:no|not|none|neither)\b[^.\n]*\b(?:segment\w*|split|broken (?:out|down)|cut)\b[^.\n]*\bby\s+(?:company\s+)?growth(?:\s+rate)?\b", re.I)


def strip_stage_recast(text: str, question: str | None) -> tuple[str, list[dict]]:
    """G5a: the question asked for a company stage and the model recasts it as "growth rate" ("no report prints burn multiple segmented
    by growth rate"). That sentence goes (recorded); the code line about stage replaces it."""
    if not question or not _STAGE_ASKED.search(question):
        return text, []
    out_lines, record = [], []
    for line in (text or "").split("\n"):
        if not line.strip() or line.strip().startswith(("|", "#", ":::", "{{")):
            out_lines.append(line)
            continue
        kept = []
        for sent in _SENT.split(line):
            if _STAGE_RECAST.search(sent):
                record.append({"sentence": sent.strip(), "pattern": "stage ask recast as growth rate", "action": "removed"})
            else:
                kept.append(sent)
        if kept:
            out_lines.append(" ".join(k.strip() for k in kept))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)), record


_HELD_BACK = re.compile(r"\b(?:were|are)\s+held back\b|\bavailable on request\b|\bheld back from this lookup\b", re.I)
_REPORT_WORD = re.compile(r"\b(?:Benchmarking|Benchmarks?|Report|Survey|SaaS|State|Index|Retention|Performance|Beyond|AI x)\b")


def strip_held_back(text: str) -> tuple[str, list[dict]]:
    """G5d: "GRR figures for A, B and C were held back from this lookup and are available on request" is pipeline talk. The sentence is
    replaced, in place, by one plain line: "A, B and C also print GRR; ask for them by name." Names come from the sentence itself."""
    out_lines, record = [], []
    for line in (text or "").split("\n"):
        if not line.strip() or line.strip().startswith(("|", "#", ":::", "{{")) or not _HELD_BACK.search(line):
            out_lines.append(line)
            continue
        kept = []
        for sent in _SENT.split(line):
            if not _HELD_BACK.search(sent):
                kept.append(sent)
                continue
            m = re.match(r"\s*(?:The\s+)?(.+?)\s+(?:figures?|numbers?|data)\s+for\s+(.+?)\s+(?:were|are)\s+held back", re.sub(r"\[\d{1,3}\]", "", sent), re.I)
            repl = ""
            if m:
                names = []
                for part in re.split(r",\s*(?:and\s+)?|\s+and\s+", re.sub(r"\([^)]*\)", "", m.group(2))):
                    part = part.strip()
                    cut = _REPORT_WORD.search(part)
                    nm = (part[:cut.start()] if cut and cut.start() > 0 else part).strip(" ,")
                    if nm and nm not in names:
                        names.append(nm)
                if names:
                    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
                    repl = f"{joined} also {'prints' if len(names) == 1 else 'print'} {m.group(1).strip()}; ask for {'it' if len(names) == 1 else 'them'} by name."
            record.append({"sentence": sent.strip(), "pattern": "pipeline wording: held back", "action": "replaced" if repl else "removed",
                           **({"kept": repl} if repl else {})})
            if repl:
                kept.append(repl)
        if kept:
            out_lines.append(" ".join(k.strip() for k in kept))
    return "\n".join(out_lines), record
