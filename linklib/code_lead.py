"""Round 15: code writes every sentence that carries a figure.

With the admin setting `buddy_code_lead` on, a benchmark answer's bottom line is composed here from stored rows (no model call), and
the model's remaining prose is cut down to at most two short context sentences that pass a filter. Pure functions: rows in, text out.
`apply` is the one entry the answer path calls; everything else is exposed for tests.

Sentence rules (Brian, 2026-12-19): full sentences with a unit on every number, no colon or semicolon shorthand, levels named in
words that follow the metric's direction. Tiers of band: the printed band equals the asked band, then a band that contains it, then
an adjacent band (labelled "the nearest printed band"). Never a range across reports in the lead."""
from __future__ import annotations

import re

from . import figures as fg
from . import figure_tokens as ft
from . import table_render as tr

SETTING_KEY = "buddy_code_lead"
FIT_MIN = 0.40                      # share of a sentence's content words the cited source's text must carry
MAX_CONTEXT = 2


def mode_for(lib, user_id=None) -> bool:
    """The setting alone decides: every caller gets the same answer (2026-12-29). `user_id` is accepted and ignored."""
    try:
        return str(lib.get_setting(SETTING_KEY) or "0").strip().lower() in ("1", "on", "true", "yes")
    except Exception:
        return False


# --- words a reader never sees -----------------------------------------------------------------------------------------------------------
# The site's plumbing vocabulary. "on file" is Brian's own wording and is allowed in the code-written lines.
INTERNAL_WORDS = (
    "window", "lookup", "instructions", "excluded", "left out", "adjacent band", "adjacent bands", "rows", "figures layer",
    "pre-step", "basis not classified", "mixed", "all sizes mixed", "stored", "segment-level", "all-segment", "cited source",
    "no source", "no cited source", "the archive", "in the archive", "computed", "derived from stored reports", "system",
    "context point", "pulled", "retrieved",
)
_INTERNAL_RX = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(w) for w in sorted(INTERNAL_WORDS, key=len, reverse=True)) + r")(?![\w-])", re.I)

_CAUSAL_RX = re.compile(
    r"\b(?:because|due to|drives?|driven by|driving|leads? to|led to|results? in|resulted in|so that|which means|attributes?|attributed|"
    r"caused?|causing|reflects?|explains?|thanks to|owing to|as a result|as a consequence|because of|since|consequently)\b", re.I)

# Populations and groups a context sentence may not name unless the question did.
_POP_WORDS = (
    "ai-native", "ai native", "ai-enabled", "ai adopters", "ai-first", "bootstrapped", "vc-backed", "vc backed", "pe-backed",
    "pe backed", "equity-backed", "public companies", "public company", "ipo", "pacesetters", "top performers", "top-performing",
    "hybrid", "product-led", "plg", "sales-led", "slg", "self-serve", "usage-based", "usage based", "per-seat", "enterprise",
    "smb", "mid-market", "midmarket", "seed", "series a", "early-stage", "growth-stage", "late-stage", "scale-up",
    "life insurance", "print media", "b2c", "consumer",
)
_POP_RX = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(w) for w in sorted(_POP_WORDS, key=len, reverse=True)) + r")(?![\w-])", re.I)
_BAND_RX = re.compile(r"(?:\$\d[\d.,]*\s?[MKB]?\s?(?:-|\u2013|\u2014|to)\s?\$?\d[\d.,]*\s?[MKB]\b)|(?:(?:above|under|over|below)\s+\$\d[\d.,]*\s?[MKB]\b)", re.I)
_NUM_RX = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*")
_MARKER_RX = re.compile(r"\[(\d{1,2})\]")
_STOP = frozenset("""about above after again also among and are because been before being between both but can could did does doing
down during each for from had has have having her here his how into its just may might more most much must not off once only other our
out over own same she should some such than that the their them then there these they this those through too under until upon very was
were what when where which while who whom why will with would you your""".split())


def _stem(w: str) -> str:
    """A light plural fold so "ratios" meets "ratio" and "investments" meets "investment" (the fit check compares a paraphrase to its source)."""
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def _word_parts(text: str) -> list[str]:
    """Lower-case words of 3+ letters, a hyphenated word split into its parts ("double-digit" is "double" and "digit"), plurals folded."""
    out = []
    for w in re.findall(r"[a-z][a-z'-]{2,}", text):
        for part in w.split("-"):
            if len(part) >= 3:
                out.append(_stem(part))
    return out


def _content_words(text: str) -> list[str]:
    t = _MARKER_RX.sub(" ", text or "").lower()
    return [w for w in _word_parts(t) if w not in _STOP]


def _norm_num(s: str) -> str:
    return s.replace(",", "").rstrip("0").rstrip(".") if "." in s else s.replace(",", "")


def fit_score(sentence: str, source_text: str) -> float:
    """The share of the sentence's content words (3+ letters) that appear in the cited source's text."""
    words = _content_words(sentence)
    if not words:
        return 0.0
    hay = set(_word_parts((source_text or "").lower()))
    return sum(1 for w in words if w in hay) / len(words)


def numbers_in_source(sentence: str, source_text: str) -> list[str]:
    """Numbers in the sentence (markers and years excluded) that the source text does not carry."""
    s = _MARKER_RX.sub(" ", sentence or "")
    s = re.sub(r"\b(?:19|20)\d{2}\b", " ", s)
    have = {_norm_num(n) for n in _NUM_RX.findall(source_text or "")}
    return [n for n in _NUM_RX.findall(s) if _norm_num(n) not in have]


def split_sentences(text: str) -> list[str]:
    from .sentences import SPLITTER as _SP
    _split = _SP.split
    try:
        return [s for s in _split(text) if s.strip()]
    except Exception:
        return [s for s in re.split(r"(?<=[.!?])(?:\[\d{1,2}\])*\s+", text or "") if s.strip()]


# Metric families a context sentence can name. A sentence about a metric other than the asked one (or its shown related measure) is dropped.
_METRIC_TERMS = (
    ("ndr", re.compile(r"\b(?:ndr|nrr|net (?:dollar|revenue) retention)\b", re.I)),
    ("grr", re.compile(r"\b(?:grr|gdr|gross (?:dollar|revenue) retention)\b", re.I)),
    ("cac_payback", re.compile(r"\bcac payback\b", re.I)),
    ("cac_ratio", re.compile(r"\bcac ratio\b", re.I)),
    ("ltv_cac", re.compile(r"\bltv(?:\s+to\s+|\s*[:/]\s*)cac\b", re.I)),
    ("burn", re.compile(r"\bburn multiple\b", re.I)),
    ("magic", re.compile(r"\bmagic number\b", re.I)),
    ("arr_growth", re.compile(r"\barr growth\b", re.I)),
    ("rule40", re.compile(r"\brule of 40\b", re.I)),
    ("pipeline", re.compile(r"\bpipeline coverage\b", re.I)),
)


def metric_groups(*texts: str) -> set:
    t = " ".join(x or "" for x in texts)
    return {k for k, rx in _METRIC_TERMS if rx.search(t)}


_THRESHOLD_NUM_RX = re.compile(r"(?<![\w.])\d+(?:\.\d+)?\s?(?:x\b|%|:\s?1\b|times\b|months?\b)", re.I)
_THRESHOLD_WORD_RX = re.compile(
    r"\b(?:above|over|under|below|at least|at most|minimum|maximum|floor|ceiling|target|threshold|benchmark|rule|good|great|healthy|strong|"
    r"weak|poor|aim|should|need|needs|destroys?)\b", re.I)


def threshold_score(sentence: str) -> int:
    """Round 17, item 6: 0 unless the sentence gives a threshold or target (a number with a unit beside a word like "under", "minimum" or
    "good"); then the count of those numbers and words, so the sentence that states the most thresholds ranks first."""
    s = _MARKER_RX.sub(" ", sentence or "")
    nums, words = _THRESHOLD_NUM_RX.findall(s), _THRESHOLD_WORD_RX.findall(s)
    return len(nums) + len(words) if nums and words else 0


def states_threshold(sentence: str) -> bool:
    return threshold_score(sentence) > 0


NO_ROWS_MAX_CONTEXT = 3     # round 17, item 6: with no figure rows for the asked metric the answer rests on these sentences

# Round 18, item 2: a context sentence that opens by pointing back at the sentence before it ("That last point matters: ...") reads
# wrong once that sentence is gone. It is dropped unless the sentence just before it was also kept; a bare "{that} matters:" lead-in is
# cut instead when what is left stands alone.
_BACKREF_RX = re.compile(r"^(?:(?:that|this|these|those)\b|as (?:noted|mentioned|stated|above)\b)", re.I)
_BACKREF_CLAUSE_RX = re.compile(
    r"^(?:that|this|these|those)(?:\s+(?:last|final|previous|first|second|other))?(?:\s+(?:points?|ones?|findings?|results?|figures?|numbers?|caveats?))?"
    r"\s+(?:matters?|(?:is|are)\s+(?:important|key|worth noting))\s*[:\u2014,-]\s*", re.I)
_DANGLING_START_RX = re.compile(r"^(?:it|its|they|their|that|this|these|those|such|both|here|he|she|there)\b", re.I)


def is_backref(sentence: str) -> bool:
    return bool(_BACKREF_RX.match((sentence or "").strip()))


def cut_backref_clause(sentence: str) -> str:
    """The sentence without a leading "That last point matters:" clause, when what is left stands alone (a subject of its own, no
    pointer back, at least six words); else "" (nothing is cut)."""
    s = (sentence or "").strip()
    m = _BACKREF_CLAUSE_RX.match(s)
    if not m:
        return ""
    rest = s[m.end():].strip()
    if len(rest.split()) < 6 or _DANGLING_START_RX.match(rest):
        return ""
    return keep_name_case(rest[:1].upper() + rest[1:])


def sentences_with_inherited_markers(text: str) -> list[tuple[str, int | None]]:
    """Round 19, item 1a. (sentence, inherited marker) per sentence, in order. A sentence with no marker takes the marker of the next
    marked sentence in the same paragraph, when that sentence carries exactly one distinct marker (the model often cites a paragraph once,
    at its last sentence). A sentence with no marked sentence after it in its paragraph, or one whose next marked sentence cites more
    than one source, keeps no marker (and is dropped later for needing exactly one)."""
    out: list[tuple[str, int | None]] = []
    for para in re.split(r"\n\s*\n", text or ""):
        sents = [x for x in split_sentences(para) if x.strip()]
        res: list[tuple[str, int | None]] = []
        nxt = None
        for x in reversed(sents):
            ms = set(_MARKER_RX.findall(x))
            if ms:
                nxt = int(next(iter(ms))) if len(ms) == 1 else None
                res.append((x, None))
            else:
                res.append((x, nxt))
        out.extend(reversed(res))
    return out


# Round 21: names whose own casing survives a capital at a sentence start ("a16z also cautions", never "A16z"). One list, here; applied to
# kept model sentences only (never to code-written text or titles). Add a real one when it turns up.
KEEP_NAME_CASE = ("a16z",)


def keep_name_case(s: str) -> str:
    for name in KEEP_NAME_CASE:
        if re.match(re.escape(name) + r"\b", s, re.I):
            return name + s[len(name):]
    return s


def filter_context(text: str, *, question: str, asked_band: str, source_texts: dict, report_markers: set,
                   max_keep: int = MAX_CONTEXT, metric_name: str = "", related: tuple = (),
                   rank_thresholds: bool = False, full_texts: dict | None = None,
                   inherited_out: list | None = None) -> tuple[list[str], list[dict]]:
    """The model's context sentences: at most `max_keep` pass. `source_texts` maps a Sources number to the retrieved text held in memory
    (articles and web pages only; a report's figures belong in a code-written sentence). `report_markers` are the numbers of cited
    benchmark reports. Returns (kept sentences, one record per dropped sentence with its reason)."""
    kept: list[str] = []
    dropped: list[dict] = []
    passed: list[str] = []
    q = question or ""
    asked_bp = fg.parse_band(asked_band) if asked_band else None
    ok_metrics = metric_groups(q, metric_name, *list(related or ()))
    prev_kept = False
    linked: list[bool] = []         # parallel to `passed`: this sentence opens with a back-reference to the one before it
    for sent, inh in sentences_with_inherited_markers(text):
        s = sent.strip()
        why = ""
        cut_from = ""
        if inh is not None:
            s = f"{s}[{inh}]"       # round 19, item 1a: it takes the marker of the next marked sentence in its paragraph
        cut = cut_backref_clause(s)
        if cut:
            cut_from, s = s, cut
        marks = [int(m) for m in _MARKER_RX.findall(s)]
        if is_backref(s) and not prev_kept:
            why = "opens with a back-reference and the sentence before it was not kept"
        elif _INTERNAL_RX.search(s):
            why = "internal wording: " + _INTERNAL_RX.search(s).group(0).lower()
        elif _CAUSAL_RX.search(s):
            why = "causal claim: " + _CAUSAL_RX.search(s).group(0).lower()
        elif ok_metrics and (metric_groups(s) - ok_metrics):
            why = "other metric: " + sorted(metric_groups(s) - ok_metrics)[0]
        else:
            pops = {m.group(0).lower() for m in _POP_RX.finditer(s)} - {m.group(0).lower() for m in _POP_RX.finditer(q)}
            if pops:
                why = "names an unasked group: " + sorted(pops)[0]
        if not why:
            for m in _BAND_RX.finditer(s):
                bp_ = fg.parse_band(m.group(0))
                if bp_ and not (asked_bp and bp_.get("lo") == asked_bp.get("lo") and bp_.get("hi") == asked_bp.get("hi")):
                    why = "names a band other than the asked one: " + m.group(0)
                    break
        if not why:
            if len(set(marks)) != 1:
                why = "needs exactly one citation"
            elif marks[0] in report_markers:
                why = "a benchmark report's figures belong in a code-written sentence"
            else:
                src = source_texts.get(marks[0])
                if not src:
                    why = "no retrieved text to check against"
                else:
                    # round 19, item 1b: the number check reads the cited article's full stored text as well as the sent chunk
                    src = src + "\n" + str((full_texts or {}).get(marks[0]) or "")       # the fit score below reads the same text
                    miss = numbers_in_source(s, src)
                    if miss:
                        why = "number not in the cited source: " + miss[0]
                    else:
                        sc = fit_score(s, src)
                        if sc < FIT_MIN:
                            why = f"citation does not fit (score {sc:.2f})"
        if inh is not None and inherited_out is not None:
            inherited_out.append({"sentence": s[:240], "marker": inh, "outcome": "dropped: " + why if why else "kept"})
        if why:
            dropped.append({"sentence": s[:240], "reason": why, **({"inherited_marker": inh} if inh is not None else {})})
        else:
            passed.append(keep_name_case(s))
            linked.append(is_backref(s))
            if cut_from:
                dropped.append({"sentence": cut_from[:240], "reason": "leading back-reference clause cut; the rest kept"})
        prev_kept = not why
    if rank_thresholds:
        # every other filter has run; the sentences that state a threshold (their number is already checked against the cited text)
        # come first, the rest keep their order. A sentence that points back at the one before it stays right behind it (a group
        # ranks by its best sentence), so a back-reference never leads.
        groups: list[list[str]] = []
        for sent_, link_ in zip(passed, linked):
            if link_ and groups:
                groups[-1].append(sent_)
            else:
                groups.append([sent_])
        groups.sort(key=lambda g: -max(threshold_score(x) for x in g))      # stable: equal scores keep their order
        passed = [x for g in groups for x in g]
    for s in passed:
        if len(kept) < max_keep:
            kept.append(s)
        else:
            dropped.append({"sentence": s[:240], "reason": f"over the {'two' if max_keep == 2 else 'three' if max_keep == 3 else max_keep}-sentence limit"})
    return kept, dropped


# --- a dimension the question asks for and no report prints -------------------------------------------------------------------------------
DIMENSIONS = (
    ("stage", "company stage", re.compile(r"\b(?:seed|series\s+[a-d]|early[- ]stage|growth[- ]stage|late[- ]stage|scale[- ]?up|pre[- ]?seed)\b", re.I)),
    ("pricing", "pricing model", re.compile(r"\b(?:usage|consumption|seat|per[- ]seat|subscription|hybrid|outcome)[- ]based\s+pricing\b|\busage[- ]based\b", re.I)),
    ("motion", "sales motion", re.compile(r"\b(?:product[- ]led|plg|sales[- ]led|slg|self[- ]serve|field sales|inside sales)\b", re.I)),
)


def asked_dimension(question: str):
    """(dimension key, plain label) for a stage, pricing or motion phrase in the question (built in, or a phrase approved on
    the vocabulary page), else None."""
    taught = {v.split(":", 1)[0] for k, v in fg.approved_hits(question) if k == "dimension"}
    for key, label, rx in DIMENSIONS:
        if key in taught or rx.search(question or ""):
            return key, label
    return None


def dimension_printed(rows: list, key: str) -> bool:
    """True when any asked-metric row carries a value for the dimension (so a split exists)."""
    return any((r.get("std") or {}).get(key) for r in rows)


# --- choosing and writing -------------------------------------------------------------------------------------------------------------------
def _band(b: str) -> str:
    return tr.band_display(b) or str(b or '')


def _poss(name: str) -> str:
    n = (name or "").strip()
    return n + ("'" if n.endswith("s") else "'s")


def report_name(r: dict) -> str:
    """The report's name in a lead sentence: the same name its chart row carries (`chart_render._short`), so the lead, the charts and
    the comparison sentences never name one report two ways ("KeyBanc Capital Markets" beside "KeyBanc AI x Software Benchmark", run 16)."""
    from . import chart_render as cr
    return cr._short(r)


OPEN_END_FACTOR = 2.0     # an open-ended band ("$50M+") is read as running to twice its lower edge; ("<$100M" already has an upper edge)


def _span(b: dict) -> tuple[float, float]:
    lo, hi = b["lo"], b["hi"]
    if hi == float("inf"):
        hi = lo * OPEN_END_FACTOR if lo > 0 else lo + 1.0
    return lo, hi


def band_overlap(rb: dict, ab: dict) -> float:
    """Overlap divided by union of two printed bands (1.0 identical, 0.0 apart). Open ends are capped at OPEN_END_FACTOR x the lower edge."""
    (rl, rh), (al, ah) = _span(rb), _span(ab)
    if al == ah:                                   # a single asked size: 1.0 inside the band, else 0
        return 1.0 if rl <= al <= rh else 0.0
    inter = max(0.0, min(rh, ah) - max(rl, al))
    union = max(rh, ah) - min(rl, al)
    return inter / union if union > 0 else 0.0


def size_row_ok(r: dict, asked_band: str) -> bool:
    """A question about company size never takes a row banded on ACV, ARPA, a price tier, employees or customers."""
    if not asked_band:
        return True
    return fg.size_basis_comparable(r.get("band_basis") or (r.get("std") or {}).get("band_basis"))


def _iou(r: dict, asked_band: str) -> float:
    ab = fg.parse_band(asked_band) if asked_band else None
    rb = fg.parse_band(r.get("band") or "") if (r.get("band") or "").strip() else None
    return band_overlap(rb, ab) if ab and rb else 0.0


def _tier(r: dict, asked_band: str) -> int:
    ab = fg.parse_band(asked_band) if asked_band else None
    rb = fg.parse_band(r.get("band") or "") if (r.get("band") or "").strip() else None
    if not ab:
        return 1 if rb is None or not (r.get("band") or "").strip() else 5
    if not rb:
        return 4
    if rb["lo"] == ab["lo"] and rb["hi"] == ab["hi"]:
        return 1
    if rb["lo"] <= ab["lo"] and rb["hi"] >= ab["hi"]:
        return 2
    return 3


def _central_rank(r: dict) -> int:
    s = str(fg.stat_of(r) or "").lower()
    return {"median": 0, "mean": 1}.get(s, 2 if s in ("value", "reported", "single_value", "") else 9)


def _group_key(r: dict):
    return (r.get("report_slug"), (r.get("band") or "").strip(), (r.get("segment") or "").strip(), str(r.get("data_period") or ""),
            (r.get("std") or {}).get("metric") or r.get("canonical_metric") or r.get("metric"))


def _groups(rows: list[dict]) -> list[dict]:
    """Rows of one report, band, segment and period together: the central row and the good and weak ends it prints."""
    by: dict = {}
    for r in rows:
        by.setdefault(_group_key(r), []).append(r)
    out = []
    for k, rs in by.items():
        centrals = sorted((r for r in rs if _central_rank(r) < 9), key=_central_rank)
        if not centrals:
            continue
        good = next((r for r in rs if (r.get("std") or {}).get("level") in ("strong", "elite")), None)
        weak = next((r for r in rs if (r.get("std") or {}).get("level") in ("weak", "lagging")), None)
        out.append({"key": k, "central": centrals[0], "good": good, "weak": weak})
    return out


def _band_phrase(r: dict, tier: int, asked_band: str) -> str:
    b = (r.get("band") or "").strip()
    if not b:
        return ""
    if tier == 1 or not asked_band:
        return f"at {_band(b)}"
    if tier == 2:
        return f"for {_band(b)} companies, a wider band that includes {_band(asked_band)},"
    return f"for {_band(b)} companies, the nearest printed band,"


def period_text(per: str) -> str:
    """A printed period with no nested parentheses: "2026 (through Q2)" reads "2026, through Q2"."""
    t = str(per or "").strip()
    return re.sub(r"\s*\(([^()]*)\)", r", \1", t).strip(" ,")


# Round 18, item 6: "in" goes only before a plain calendar period: a year, a quarter, a half, a calendar year (CY) or a fiscal year (FY).
# Any other period ("LTM through May 2026", "12 months ending Mar 2023", a range) goes in parentheses after the figure, as the
# definition sentences already put it.
_PLAIN_PERIOD_RX = re.compile(
    r"^(?:(?:19|20)\d{2}[AEFP]?"                                           # 2025, 2025A, 2026E
    r"|(?:CY|FY)[\s-]?(?:\d{2}|(?:19|20)\d{2})[AEFP]?"                      # CY-24, CY25, FY2024
    r"|Q[1-4][\s-]?(?:(?:CY|FY)[\s-]?)?(?:\d{2}|(?:19|20)\d{2})[AEFP]?"    # Q2 2026, Q4 2025, Q1 FY26
    r"|(?:(?:19|20)\d{2}|(?:CY|FY)[\s-]?\d{2,4})[\s-]?(?:Q[1-4]|H[12]|[12]H)"  # 2026 Q2, 2025 H1
    r"|(?:H[12]|[12]H)[\s-]?(?:(?:CY|FY)[\s-]?)?(?:\d{2}|(?:19|20)\d{2})[AEFP]?)$", re.I)


def is_plain_period(per: str) -> bool:
    return bool(_PLAIN_PERIOD_RX.match(period_text(per).strip()))


def period_clause(per: str) -> str:
    """The period as it follows a figure: " in Q2 2026" for a plain calendar period, " (LTM through May 2026)" for any other, "" for none."""
    t = period_text(per)
    if not t:
        return ""
    return f" in {t}" if is_plain_period(t) else f" ({t})"


# Tone pass (#870): what a lead sentence prints for a period code. Only these forms are translated; anything else prints as stored.
_YEAR_ACTUAL_RX = re.compile(r"^((?:19|20)\d{2})A$")
_CY_FY_RX = re.compile(r"^(CY|FY)[\s-]?(\d{2}|(?:19|20)\d{2})$")


def lead_period(per: str) -> str:
    """The period in plain words for a lead sentence: "2025A" reads "2025", "CY-24" reads "2024", "FY-25" reads "fiscal 2025"."""
    t = period_text(per)
    m = _YEAR_ACTUAL_RX.match(t)
    if m:
        return m.group(1)
    m = _CY_FY_RX.match(t)
    if not m:
        return t
    year = m.group(2) if len(m.group(2)) == 4 else "20" + m.group(2)
    return year if m.group(1) == "CY" else "fiscal " + year


def _lead_when(per: str) -> str:
    """The period as it follows a figure in a lead sentence: " in 2024", " in fiscal 2025", " (LTM through May 2026)"."""
    t = lead_period(per)
    if not t:
        return ""
    return f" in {t}" if t.startswith("fiscal ") or is_plain_period(t) else f" ({t})"


# A printed group label keeps its own text. "companies" follows only a label that reads as an adjective.
_ADJECTIVE_LABEL_RX = re.compile(r"(?:-led|-backed|-native|-enabled|^bootstrapped|^hybrid)$", re.I)


_ALL_LABELS = ("overall", "all", "all companies", "total population")


def _is_acronym(w: str) -> bool:
    return sum(c.isupper() for c in w) >= 2


def label_text(label: str) -> str:
    """A printed group label inside a sentence, by one rule (run 16): its first word is lowercased piece by piece ("Sales-led" reads
    "sales-led", "Non-AI" reads "non-AI", "Mid-Market" reads "mid-market"), an acronym keeps its capitals ("VC", "PE / Control", "SMB",
    "AI-native"), and the rest of the label stays as printed. "Overall" and "All companies" read "all companies"."""
    t = str(label or "").strip()
    if t.lower() in _ALL_LABELS:
        return "all companies"
    first, sep, rest = t.partition(" ")
    pieces = re.split(r"([-/])", first)
    first = "".join(p if p in ("-", "/") or _is_acronym(p) else p.lower() for p in pieces)
    return first + sep + rest


def _group_words(label: str) -> str:
    """"Bootstrapped" reads "bootstrapped companies"; "Hybrid (product-led and sales-led)" reads "hybrid (...) companies"; any other
    label ("SMB", "High AI adopters (AI fully embedded in GTM)") prints in `label_text`'s casing with no noun."""
    text = label_text(label)
    head = re.sub(r"\s*\([^()]*\)$", "", text).strip()
    return f"{text} companies" if _ADJECTIVE_LABEL_RX.search(head) else text


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _lower_the(s: str) -> str:
    return "the" + s[3:] if s.startswith("The ") else s


def _mark(n) -> str:
    return f"[{n}]" if n else ""


def _join_and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + (", and " if len(parts) > 2 else " and ") + parts[-1]


LEAD_WORD_LIMIT = 30


def _listed(lead: str, parts: list[str], tail: str, n) -> str:
    """"<lead> was A for X and B for Y<tail>." and, when that runs past LEAD_WORD_LIMIT words, one sentence per group, each with the
    report's marker: "<lead> was A for X<tail>.[n] It was B for Y.[n]"."""
    whole = f"{lead} was {_join_and(parts)}{tail}."
    if len(parts) < 2 or len(whole.split()) <= LEAD_WORD_LIMIT:
        return whole + _mark(n)
    return " ".join([f"{lead} was {parts[0]}{tail}." + _mark(n)] + [f"It was {p}." + _mark(n) for p in parts[1:]])


def _band_note(r: dict, tier: int, asked_band: str, n) -> str:
    """The band that is not the asked one, said once in its own sentence after the figures."""
    b = (r.get("band") or "").strip()
    if not b or tier == 1 or not asked_band:
        return ""
    tail = f"a wider band that includes {_band(asked_band)}" if tier == 2 else "the nearest printed band"
    return f"{_band(b)} is {tail}.{_mark(n)}"


def _seg_label(r: dict) -> str:
    seg = (r.get("segment") or "").strip()
    if not seg or fg.segment_is_all(seg) or seg.lower() in fg._PRIVATE_ALL_SEGMENTS:
        return ""
    return seg


def _formula_words(t: str) -> str:
    t = re.sub(r"[\[\](){}]", " ", t)
    t = re.sub(r"\s[x\u00d7]\s", " times ", t)
    t = t.replace("+", " plus ").replace("\u2212", " - ").replace("/", " divided by ")
    t = re.sub(r"\s-\s", " minus ", t)
    t = re.sub(r"\s+", " ", t).strip()
    parts = t.split(" minus ")
    if len(parts) > 2:      # "beginning ARR minus churn minus downsell" reads "beginning ARR minus churn and downsell"
        t = parts[0] + " minus " + _join_and(parts[1:])
    return t


def basis_words(den: str) -> str:
    """A printed denominator in plain words, every term kept and the grouping said in words (run 16):
    "[(LTM S&M + COGS) / new ARR] x 12" reads "LTM S&M plus COGS, divided by new ARR, times 12", and
    "(beginning ARR - churn - downsell) / beginning ARR" reads "beginning ARR minus churn and downsell, divided by beginning ARR"."""
    t = re.sub(r"\s+", " ", str(den or "")).strip()
    times = ""
    m = re.match(r"^(.*\S)\s*[x\u00d7]\s*(\d+(?:\.\d+)?)$", t)
    if m and re.search(r"[/+\u2212]|\s-\s", m.group(1)):
        t, times = m.group(1).strip(), m.group(2)
        if t.startswith("[") and t.endswith("]"):
            t = t[1:-1].strip()
    m = re.match(r"^\((.*)\)\s*/\s*(.+)$", t)
    if m:
        out = f"{_formula_words(m.group(1))}, divided by {_formula_words(m.group(2))}"
    else:
        out = _formula_words(t)
    return out + (f", times {times}" if times else "")


_NO_STAT_WORDS = ("", "value", "reported", "single_value", "single value")


def stat_word(r: dict) -> str:
    """The statistic a lead sentence may name for a row: the one it prints, else "" (never a guessed "median" or "mean"). A blank,
    "value", "reported" or "single value" statistic, or a row the report does not label, names none."""
    st = str(fg.stat_of(r) or "").strip()
    if st.lower() in _NO_STAT_WORDS or fg.statistic_not_printed(r):
        return ""
    return tr.statistic_display(st)


def _percentile(r: dict) -> str:
    st = str(fg.stat_of(r) or r.get("statistic") or "").strip().lower().replace(" ", "_")
    raw = str(r.get("statistic") or "").strip().lower()
    for token, words in (("p25", "25th percentile"), ("p75", "75th percentile"), ("p10", "10th percentile"), ("p90", "90th percentile")):
        if raw == token:
            return words
    return {"top_quartile": "upper quartile", "bottom_quartile": "lower quartile"}.get(st, tr.statistic_display(fg.stat_of(r)) or "figure")


def _figure_sentence(r: dict, tier: int, asked_band: str) -> str:
    """"The median <metric> [for <group>] [at <band>] was <value> in <period>, per <report>." with no marker: the figure first."""
    stat = stat_word(r)
    seg = _seg_label(r)
    b = (r.get("band") or "").strip()
    head = f"The {stat} {ft.metric_prose(r)}" if stat else f"The {ft.metric_prose(r)}"
    old = bool(r.get("older_edition") and r.get("report_year"))
    if seg:
        head += f" for {_group_words(seg)}"
    if b and not old:
        if tier == 1 or not asked_band:
            head += f" at {_band(b)}"
        else:
            head += f" in the {_band(b)} band" if seg else f" for {_band(b)} companies"
    source = report_name(r)
    if old:
        # The newest edition does not print this band: say so, so the reader does not take an old figure for the latest.
        source = f"{_poss(source)} {r.get('report_year')} edition, the newest that prints {_band(b) if b else 'this figure'}"
    unprinted = "" if stat else f" ({fg.STAT_NOT_PRINTED_TEXT})"
    return f"{head} was {tr.value_text(r)}{_lead_when(r.get('data_period'))}, per {source}{unprinted}."


def group_sentence(g: dict, tier: int, asked_band: str, cite, *, prefix: str = "") -> str:
    r = g["central"]
    s = _figure_sentence(r, tier, asked_band)
    ends = []
    if fg.metric_direction(r) == "neutral":
        # A spend line has no good end: "top quartile" would read as praise. Its ends are the low and high percentiles, as stored.
        pair = sorted([x for x in (g.get("good"), g.get("weak")) if x], key=lambda x: fg.parse_value_num(x.get("value")) or 0)
        ends = [(_percentile(x), tr.value_text(x)) for x in pair]
    else:
        ends = [(ft.stat_prose(x), tr.value_text(x)) for x in (g.get("good"), g.get("weak")) if x]
    n = cite(r)
    if prefix:
        s = prefix + _lower_the(s)
    out = [s + _mark(n)]
    if ends:
        words = f"Its {ends[0][0]} was {ends[0][1]}" + "".join(f" and its {w} {v}" for w, v in ends[1:])
        out.append(words + "." + _mark(n))
    if not r.get("older_edition"):
        note = _band_note(r, tier, asked_band, n)
        if note:
            out.append(note)
    return " ".join(out)


_NO_BASIS_RX = re.compile(r"\b(?:not|never|un)\s*(?:stated|defined|specified|printed|given|clear|classified)\b|\bunclear\b|\bunknown\b|\bnot disclosed\b", re.I)


def states_basis(den: str) -> bool:
    """True when the printed denominator actually states what the figure is measured against ("not stated", "window not defined" and a
    blank state nothing)."""
    d = str(den or "").strip()
    return bool(d) and not _NO_BASIS_RX.search(d) and bool(basis_words(d))


def _different_definition(a: dict, b: dict) -> bool:
    """A definition clause is written only when BOTH rows state a basis and the two bases differ."""
    da, db_ = str(a.get("denominator") or ""), str(b.get("denominator") or "")
    if not (states_basis(da) and states_basis(db_)):
        return False
    ga, gb = fg.denominator_group(da)[0], fg.denominator_group(db_)[0]
    return bool(ga and gb and ga != gb)


def definition_sentence(g: dict, tier: int, asked_band: str, cite) -> str:
    r = g["central"]
    n = cite(r)
    old = bool(r.get("older_edition") and r.get("report_year"))
    out = [_figure_sentence(r, tier, asked_band) + _mark(n),
           f"It measures {ft.metric_prose(r)} as {basis_words(r.get('denominator'))}." + _mark(n)]
    if not old:
        note = _band_note(r, tier, asked_band, n)
        if note:
            out.append(note)
    return " ".join(out)


def _group_rank(g: dict, asked_band: str) -> tuple:
    """Exact band first; every other candidate by closeness of its band to the asked one (overlap over union), whether it contains the
    asked band or only sits near it (round 17, item 1); recency only breaks ties."""
    r = g["central"]
    m = re.match(r"\d{4}", str(r.get("report_year") or ""))
    t = _tier(r, asked_band)
    grp = 0 if t == 1 else (1 if t in (2, 3) else 2)
    return (grp, -round(_iou(r, asked_band), 4) if grp == 1 else 0, -fg.period_year(r.get("data_period")), -(int(m.group(0)) if m else 0))


def near_pool(pool_all: list[dict], eligible: set, asked_band: str) -> list[dict]:
    """Round 17, items 1 and 8: rows the second bottom-line sentence may use that the eligible set leaves out because their band is not
    the asked one ("adjacent_band" match). All-company actuals of the asked metric on a size basis, the newest data period of each report
    and the newest edition of each series; the eligible rows keep their own place."""
    if not asked_band:
        return []
    cands = [r for r in relaxed_pool(pool_all, asked_band) if int(r["figure_key"]) not in eligible and (r.get("band") or "").strip()]
    if not cands:
        return []
    newest_p: dict = {}
    for r in cands:
        k = (r.get("report_slug"), (r.get("std") or {}).get("metric") or r.get("canonical_metric") or r.get("metric"))
        newest_p[k] = max(newest_p.get(k, 0), fg.period_year(r.get("data_period")))
    cands = [r for r in cands
             if fg.period_year(r.get("data_period")) == newest_p[(r.get("report_slug"), (r.get("std") or {}).get("metric") or r.get("canonical_metric") or r.get("metric"))]]
    def yr(r):
        m = re.match(r"\d{4}", str(r.get("report_year") or ""))
        return int(m.group(0)) if m else 0
    newest_ed: dict = {}
    for r in cands:
        newest_ed[r.get("family_key")] = max(newest_ed.get(r.get("family_key"), 0), yr(r))
    return [r for r in cands if r.get("older_edition") or yr(r) == newest_ed[r.get("family_key")]]


def pool_sentences(pool: list[dict], asked_band: str, cite, prefix: str = "", extra: list[dict] | None = None) -> tuple[list[str], list[int], list[str]]:
    """Up to two bottom-line sentences. The first comes from the eligible rows (best report first); the second is the next report, chosen
    from the eligible rows and from `extra` (a nearby band) by one ranking: exact band first, then closeness of band (round 17, item 1).
    A different definition says so."""
    groups = _groups(pool)
    if not groups:
        return [], [], []
    groups.sort(key=lambda g: _group_rank(g, asked_band))
    first = groups[0]
    seen = {first["key"][0]}
    rest = [g for g in groups[1:] if g["key"][0] not in seen]
    if extra:
        rest += [g for g in _groups(extra) if g["key"][0] not in seen]
    rest.sort(key=lambda g: _group_rank(g, asked_band))
    second = None
    for g in rest:
        if g["key"][0] not in seen:
            second = g
            break
    sents, ids, rules = [], [], []
    t1 = _tier(first["central"], asked_band)
    sents.append(group_sentence(first, t1, asked_band, cite, prefix=prefix))
    ids += [int(x["figure_key"]) for x in (first["central"], first.get("good"), first.get("weak")) if x and x.get("figure_key") is not None]
    rules.append(f"tier {t1}")
    if second is not None:
        t2 = _tier(second["central"], asked_band)
        if _different_definition(first["central"], second["central"]):
            sents.append(definition_sentence(second, t2, asked_band, cite))
            rules.append("different definition")
        else:
            sents.append(group_sentence(second, t2, asked_band, cite))
            rules.append(f"tier {t2}")
        ids += [int(x["figure_key"]) for x in (second["central"], second.get("good"), second.get("weak")) if x and x.get("figure_key") is not None]
        sents = _one_band_note(sents)
    return sents, ids, rules


_BAND_NOTE_RX = re.compile(r"\s*(\S+ is (?:a wider band that includes \S+|the nearest printed band))\.((?:\[\d+\])+)$")


def _one_band_note(sents: list[str]) -> list[str]:
    """Two figure sentences with the same band note say it once, after the second, with both markers:
    "$5-20M is a wider band that includes $10-20M.[1][2]" (run 16, turn 429)."""
    if len(sents) < 2:
        return sents
    a, b = _BAND_NOTE_RX.search(sents[0]), _BAND_NOTE_RX.search(sents[1])
    if not (a and b and a.group(1) == b.group(1)):
        return sents
    marks = a.group(2) + "".join(m for m in re.findall(r"\[\d+\]", b.group(2)) if m not in a.group(2))
    return [sents[0][:a.start()], sents[1][:b.start()] + f" {b.group(1)}.{marks}"] + sents[2:]


def _bounded_band(r: dict) -> bool:
    p = fg.parse_band(r.get("band") or "")
    return bool(p and p["lo"] > 0 and p["hi"] != float("inf"))


def size_range_sentence(rows: list[dict], cite) -> tuple[str, list[int]]:
    """Rule B: no all-size row. The newest report's central figures by bounded size band as a same-report range, each end with its band."""
    cands = [r for r in rows if _central_rank(r) == 0 and _bounded_band(r) and not _seg_label(r)]
    if not cands:
        return "", []
    newest = max(cands, key=lambda r: (fg.period_year(r.get("data_period")), str(r.get("report_year") or "")))
    same = [r for r in cands if r.get("report_slug") == newest.get("report_slug") and r.get("data_period") == newest.get("data_period")]
    if len({r.get("band") for r in same}) < 2:
        return "", []
    lo = min(same, key=lambda r: r["value_num"])
    hi = max(same, key=lambda r: r["value_num"])
    when = _lead_when(newest.get("data_period"))
    n = cite(newest)
    stat = stat_word(newest)
    head = f"the {stat} {ft.metric_prose(newest)}" if stat else f"the {ft.metric_prose(newest)}"
    s = (f"By size, {head} runs from {tr.value_text(lo)} at {_band(lo['band'])} "
         f"to {tr.value_text(hi)} at {_band(hi['band'])}{when}, per {report_name(newest)}." + _mark(n)
         + " It prints this figure only by size." + _mark(n))
    return s, [int(lo["figure_key"]), int(hi["figure_key"])]


def segmented_sentence(rows: list[dict], cite) -> tuple[str, list[int]]:
    """Rule C: only segmented rows. Up to three printed groups of one report with their printed labels; code never picks one."""
    cands = [r for r in rows if _central_rank(r) < 9 and _seg_label(r) and not fg.is_rule_of_thumb(r) and not fg.is_estimate(r)
             and not (r.get("band") or "").strip()]
    if not cands:
        return "", []
    newest = max(cands, key=lambda r: (str(r.get("report_year") or ""), fg.period_year(r.get("data_period"))))
    same = [r for r in cands if r.get("report_slug") == newest.get("report_slug") and r.get("data_period") == newest.get("data_period")][:3]
    words = [stat_word(r) for r in same]
    if words[0] and len(set(words)) == 1:
        head, tail = f"The {words[0]} {ft.metric_prose(same[0])}", ""
        parts = [f"{tr.value_text(r)} for {_group_words(_seg_label(r))}" for r in same]
    elif not any(words):
        head, tail = f"The {ft.metric_prose(same[0])}", f" ({fg.STAT_NOT_PRINTED_TEXT})"
        parts = [f"{tr.value_text(r)} for {_group_words(_seg_label(r))}" for r in same]
    else:   # mixed: each figure carries its own statistic
        head, tail = f"The {ft.metric_prose(same[0])}", ""
        parts = [f"{tr.value_text(r)} ({w or fg.STAT_NOT_PRINTED_TEXT}) for {_group_words(_seg_label(r))}" for r, w in zip(same, words)]
    n = cite(same[0])
    s = _listed(head, parts, f", per {report_name(same[0])}{tail}", n)
    return s, [int(r["figure_key"]) for r in same]


def heuristic_sentence(rows: list[dict], cite) -> tuple[str, list[int]]:
    hs = [r for r in rows if fg.is_rule_of_thumb(r) and _seg_label(r)]
    if not hs:
        return "", []
    hs = [r for r in hs if r.get("report_slug") == hs[0].get("report_slug")][:3]
    parts = [f"{tr.value_text(r)} for {_group_words(_seg_label(r))}" for r in hs]
    n = cite(hs[0])
    whole = f"A planning heuristic is {_join_and(parts)}, per {report_name(hs[0])}." + _mark(n)
    if len(parts) > 1 and len(whole.split()) > LEAD_WORD_LIMIT:
        whole = " ".join([f"A planning heuristic is {parts[0]}, per {report_name(hs[0])}." + _mark(n)]
                         + [f"Another is {p}." + _mark(n) for p in parts[1:]])
    return whole, [int(r["figure_key"]) for r in hs]


def comparison_sentences(spec: dict, metric: str, cite_slug) -> list[str]:
    """Two or more groups asked: one sentence per report (up to two, newest first), each listing the groups that report prints, read from
    the group chart's own rows so the sentence and the chart cannot disagree."""
    unit = spec.get("unit") or ""
    out = []
    slugs_ = list(spec.get("slugs") or [])
    for i_, row in enumerate((spec.get("rows") or [])[:2]):
        label = str(row.get("label") or "")
        rep, _, per = label.partition(" \u00b7 ")
        items = [(d.get("base") or d.get("name"), d.get("v")) for d in (row.get("dots") or [])]
        if not items and row.get("a"):
            items = [(row["a"].get("name"), row["a"].get("v")), (row["b"].get("name"), row["b"].get("v"))]
        items = [(n_, v_) for n_, v_ in items if v_ is not None]
        if len(items) < 2:
            continue
        def fmt(v):
            t = f"{v:g}"
            return f"{t}%" if unit.strip() == "%" else (f"{t}{unit}" if unit.strip() in ("x",) else f"{t} {unit.strip()}".strip())
        if spec.get("kind") == "pair":
            parts = [f"{fmt(v)} for {label_text(n_)} companies" for n_, v in items]
        else:
            parts = [f"{fmt(v)} for {label_text(n_)}" for n_, v in items]     # a list of groups takes no noun
        # Round 17, item 3: each sentence carries the marker of ITS OWN report (the spec's slugs run parallel to its rows)
        n = cite_slug(row.get("slug") or (slugs_[i_] if i_ < len(slugs_) else None))
        if spec.get("kind") == "pair":
            # Round 16, item 6: the AI spread, "<Metric> was 107% for AI-native companies and 102% for ... in <period> at <band> ARR, per <report>."
            per_, _, band_ = per.partition(" \u00b7 ")
            when = _lead_when(per_) + (f" at {band_} ARR" if band_ else "")
        else:
            when = _lead_when(per)
        out.append(_listed(_cap(metric), parts, f"{when}, per {rep}", n))
    return out


def relaxed_pool(rows: list[dict], asked_band: str) -> list[dict]:
    """The all-company rows a bottom line may fall back on when no row is eligible (a population was asked and no report splits it, or
    the newest-edition rule left nothing): actuals of the asked metric with no population tag. With an asked band any size band is a
    candidate (ranked by closeness); with none only the all-size rows are, so a size range is never preferred over an all-size figure."""
    out = []
    for r in rows:
        if r.get("figure_key") is None or r.get("band_context") or r.get("other_basis") or r.get("match") not in (None, "exact", "adjacent_band"):
            continue
        if fg.is_estimate(r) or fg.is_rule_of_thumb(r) or _seg_label(r) or not size_row_ok(r, asked_band):
            continue
        std = r.get("std") or {}
        if std.get("cohort") not in (None, "", "all") or any(std.get(k) for k in ("ownership", "ownership_detail", "ai_role", "motion", "entity", "pricing")):
            continue
        has_band = bool((r.get("band") or "").strip())
        if has_band and not asked_band:
            continue
        out.append(r)
    return out


def compose(rows: list[dict], eligible: set, *, asked_band: str, question: str, metric_name: str, cite,
            group_spec: dict | None = None, cite_slug=None) -> dict:
    """The code-written bottom line. Returns {"sentences", "after_chart", "ids", "rules"}."""
    rec = {"sentences": [], "after_chart": [], "ids": [], "rules": []}
    metric_name = ft.prose_name(metric_name)          # round 17, item 5: every metric name a code sentence prints is in prose case
    asked = asked_dimension(question)
    prefix = ""
    pool_all = [r for r in rows if r.get("figure_key") is not None]
    if group_spec and cite_slug and len(group_spec.get("rows") or []) and (len(group_spec.get("groups") or []) >= 2 or group_spec.get("kind") == "pair"):
        sents = comparison_sentences(group_spec, metric_name, cite_slug)
        if sents:
            rec["sentences"] = sents
            rec["rules"].append("comparison")
            return rec
    if asked and not dimension_printed([r for r in pool_all if not fg.is_rule_of_thumb(r)], asked[0]):
        rec["sentences"].append(f"No report on file splits {metric_name} by {asked[1]}.")
        rec["rules"].append("no split")
        prefix = "For all companies, "
    pool = [r for r in pool_all if int(r["figure_key"]) in eligible and not fg.is_rule_of_thumb(r) and size_row_ok(r, asked_band)]
    sents, ids, rules = pool_sentences(pool, asked_band, cite, prefix=prefix, extra=near_pool(pool_all, eligible, asked_band))
    if not sents:
        sents, ids, rules = pool_sentences(relaxed_pool(pool_all, asked_band), asked_band, cite, prefix=prefix)
        if sents:
            rules = [r_ + " (all companies)" for r_ in rules]
    if not sents:
        s, ids = size_range_sentence([r for r in pool_all if size_row_ok(r, asked_band)], cite)
        rule = "size range"
        if not s:
            s, ids = segmented_sentence(pool_all, cite)
            rule = "segmented groups"
        if s:
            sents, rules = [s], [rule]
    if not sents and not rec["sentences"]:
        rec["sentences"].append(f"No report on file prints {metric_name} figures.")
        rec["rules"].append("no rows")
    rec["sentences"] += sents
    rec["rules"] += rules
    rec["ids"] = ids
    h, hids = heuristic_sentence(pool_all, cite)
    if h:
        rec["after_chart"].append(h)
        rec["ids"] += hids
    return rec


# --- putting it into an answer -------------------------------------------------------------------------------------------------------------
_BLOCK_START = (":::", "|", "#", "{{", "**", "- ", "* ")


def _paragraphs(text: str) -> list[str]:
    return re.split(r"\n\s*\n", text or "")


def model_paragraph_indexes(paras: list[str], code_paras=None) -> list[int]:
    """Indexes of the paragraphs the model wrote as plain prose. Every paragraph inside a `:::` block (a chart, "See the numbers",
    "About these reports", the related block, notes and difference text) is code-written and never filtered, even when a blank line
    splits the block into several paragraphs. A block runs from a paragraph starting `:::` until one whose last line is `:::`."""
    idx, depth = [], False
    for i, p in enumerate(paras):
        st = p.strip()
        if not st:
            continue
        lines = st.splitlines()
        if depth:
            if lines[-1].strip() == ":::":
                depth = False
            continue
        if st.startswith(":::"):
            if not (len(lines) > 1 and lines[-1].strip() == ":::"):
                depth = True
            continue
        if st.startswith(_BLOCK_START):
            continue
        if code_paras and st in code_paras:       # a line code wrote (a move sentence under the shift chart), never filtered
            continue
        idx.append(i)
    return idx


def apply(text: str, rec: dict, *, question: str, asked_band: str, source_texts: dict, report_markers: set,
          metric_name: str = "", related: tuple = (), full_texts: dict | None = None, code_paras=None) -> tuple[str, dict]:
    """Replace the first plain paragraph with the code-written bottom line; the model's other plain paragraphs are filtered to at most
    two context sentences placed after the first chart block (or after the bottom line when there is none). Blocks are untouched."""
    paras = _paragraphs(text)
    idx = model_paragraph_indexes(paras, {x.strip() for x in (code_paras or [])})
    out = {"composed": rec.get("sentences"), "ids": rec.get("ids"), "rules": rec.get("rules"), "context_kept": [], "context_dropped": []}
    if not rec.get("sentences"):
        out["skipped"] = "no sentences composed"
        return text, out
    lead_i = idx[0] if idx else None
    no_rows = "no rows" in (rec.get("rules") or [])
    # Round 18, item 1: with no figure row for the asked metric the code lead says so and nothing else, and the model's own first
    # paragraph is where it states what a good figure is (turn 326: "3x is the minimum, over 5x is good"). Its sentences join the
    # context candidates, ahead of the rest, and pass the same filters, the threshold ranking and the three-sentence cap.
    first_para = [paras[lead_i]] if (no_rows and lead_i is not None) else []
    context_src = "\n\n".join(first_para + [paras[i] for i in idx[1:]])
    inherited: list = []
    kept, dropped = filter_context(context_src, question=question, asked_band=asked_band, source_texts=source_texts,
                                   report_markers=report_markers, metric_name=metric_name, related=related,
                                   max_keep=NO_ROWS_MAX_CONTEXT if no_rows else MAX_CONTEXT, rank_thresholds=no_rows,
                                   full_texts=full_texts, inherited_out=inherited)
    out["context_kept"], out["context_dropped"] = kept, dropped
    if inherited:
        out["context_inherited"] = inherited
    out["context_scores"] = []
    for k in kept:
        m = _MARKER_RX.search(k)
        out["context_scores"].append(round(fit_score(k, (source_texts.get(int(m.group(1)), "") + "\n" + str((full_texts or {}).get(int(m.group(1))) or "")))
                                           if m else 0.0, 2))
    lead = " ".join(rec["sentences"])
    rest = [p for i, p in enumerate(paras) if i != lead_i and i not in idx[1:]]
    after = list(rec.get("after_chart") or []) + kept
    # the first chart block ends the visible lead area; context goes right after it
    new: list[str] = [lead]
    placed = not after
    for p in rest:
        new.append(p)
        if not placed and p.lstrip().startswith(":::chart") or (not placed and p.rstrip().endswith(":::") and ":::chart" in p):
            new.append(" ".join(after))
            placed = True
    if not placed:
        new.insert(1, " ".join(after))
    final = "\n\n".join(x for x in new if x.strip())
    # Round 21: the no-split sentence is printed once. When it opens the lead, a later copy (the stage line that "See the numbers"
    # carries) is removed; with no code lead the later copy is the only one and stays.
    for s_ in rec["sentences"]:
        if s_.startswith("No report on file splits ") and "no split" in (rec.get("rules") or []):
            first = final.find(s_)
            if first >= 0:
                head, tail = final[:first + len(s_)], final[first + len(s_):]
                tail = re.sub(r"[ \t]*" + re.escape(s_), "", tail)
                tail = re.sub(r"(?m)^[ \t]+$", "", tail)
                tail = re.sub(r"\n{3,}", "\n\n", tail)
                final = head + tail
                out["repeat_removed"] = s_
            break
    return final, out


def retrieved_texts(citations: list, sent_docs: list, doc_blocks: list) -> dict:
    """Sources number -> the text the model was shown for that source (doc_blocks[i] describes sent_docs[i]), held in memory for this
    turn's check only. Never stored."""
    by_title = {}
    for meta, blk in zip(sent_docs or [], doc_blocks or []):
        try:
            src = blk.get("source") or {}
            body = src.get("data") if isinstance(src, dict) else ""
            if (meta.get("title") or "") and body:
                by_title[meta["title"]] = str(body)
        except Exception:
            continue
    out = {}
    for c in citations or []:
        t = by_title.get(c.get("title") or "")
        if t and c.get("n") is not None:
            out[int(c["n"])] = t
    return out


def retrieved_full_texts(citations: list, sent_docs: list, get_content) -> dict:
    """Round 19, item 1b. Sources number -> the cited library article's full stored text (`get_content(article_id)`), for the number
    check only. The sent chunk is capped per source, so a number deeper in the article (a threshold in the middle of it) looked missing.
    Held in memory for this turn's check; never stored."""
    by_title = {}
    for meta in sent_docs or []:
        if meta.get("article_id") is not None and (meta.get("title") or ""):
            by_title[meta["title"]] = meta["article_id"]
    out = {}
    for c in citations or []:
        aid = c.get("article_id") if c.get("article_id") is not None else by_title.get(c.get("title") or "")
        if aid is None or c.get("n") is None:
            continue
        try:
            t = get_content(int(aid))
        except Exception:
            t = ""
        if t:
            out[int(c["n"])] = str(t)
    return out
