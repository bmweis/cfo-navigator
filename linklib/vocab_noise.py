"""Noise rules for the question vocabulary page (2026-12, PR 2 of the Admin Buddy regroup).

A leftover phrase is text no detector used. Most of it is noise: a report's own name, a URL fragment, "growth companies"
beside a population the detectors already read, a phrase that is only part of a longer one. These rules run twice, with
the same code: at capture (so the stored list is clean from now on) and at read time in
Library.leftover_phrase_report (so old turns clean up without rewriting any stored data). Each rule returns a short
name; the page lists every ignored phrase with the rule that dropped it. No model call, no database write.
"""
from __future__ import annotations

import re

from . import figures as fg

RULES = {
    "skipped": "Skipped turn with no size band or statistic cue",
    "report_name": "A loaded report's own name",
    "url": "URL or slug fragment",
    "population_noun": "Generic company noun beside a population",
    "substring": "Part of a longer phrase from the same question",
    "consumed": "Words an expense-line rule already read",
    "cue": "A word detection already reads as a cue",
}

_COMPANY_NOUNS = frozenset({"company", "companies", "startup", "startups", "saas", "business", "businesses", "firm", "firms",
                            "org", "orgs", "organization", "organizations"})
# A dimension word that, next to a company noun, only restates a population ("growth companies", "pricing companies").
_DIM_WORDS = frozenset({"growth", "pricing", "stage", "size", "segment", "cohort", "sales-led", "product-led", "plg", "slg",
                        "hybrid", "usage-based", "bootstrapped", "vc-backed", "pe-backed", "public", "private", "early",
                        "late", "enterprise", "smb", "b2b", "b2c", "ai-native", "high", "fast", "slow"})
_URL = re.compile(r"(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|io|ai|net|co|app|dev|test|xyz|info|edu|gov|us|uk)(?:/[^\s]*)?", re.I)
_WORD = re.compile(r"[a-z][a-z0-9'&-]*")
# What detect_expense_families reads in a question, as words: the function names, expense words and the denominator.
_CONSUMED = frozenset({"s&m", "sm", "r&d", "rd", "g&a", "ga", "cs", "opex", "sales", "marketing", "spend", "spending", "expense",
                       "expenses", "cost", "costs", "operating", "percent", "pct", "revenue", "arr", "customer", "success",
                       "support", "research", "development", "general", "administrative", "headcount", "function", "functions",
                       "department", "departments", "total", "line", "lines"})


def _norm(s: str) -> str:
    return " ".join(str(s or "").lower().split())


def url_fragments(question: str) -> set[str]:
    """Every word piece of a URL in the question (host labels and path slugs), lower-case."""
    out: set[str] = set()
    for m in _URL.finditer(str(question or "")):
        out |= set(re.findall(r"[a-z0-9']+", m.group(0).lower()))
    return out


def report_terms(rows) -> list[str]:
    """Names to blank: each loaded report's source, publisher, series and display name, lower-case, 3+ characters.
    `rows` are dicts or sqlite rows with any of source, source_override, series_override, report_override, report."""
    out: set[str] = set()
    for r in rows or ():
        for k in ("source", "source_override", "series_override", "report_override", "report"):
            try:
                v = _norm(r[k])
            except (KeyError, IndexError):
                continue
            if len(v) >= 3:
                out.add(v)
    return sorted(out, key=len, reverse=True)


def blank_spans(text: str, terms) -> str:
    """The text with each name replaced by a break, so no phrase can run across it."""
    low = " " + _norm(text) + " "
    for t in terms:
        low = re.sub(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", " | ", low)
    return low


def has_size_or_cue(question: str) -> bool:
    """A size band, a statistic cue, or a benchmark word: the signs that a skipped turn was a real benchmark ask."""
    from . import benchmark_prestep as bp
    q = str(question or "")
    return bool(bp._BAND_RE.search(q) or fg.statistic_cue(q) or bp._BENCH_CUE.search(q)
                or re.search(r"\b(?:percent|ratio|%|median|average|benchmark)\b", q, re.I))


def _population_span_words(question: str) -> set[str]:
    t = _norm(question)
    out: set[str] = set()
    for rx, _pairs in fg._ASK_POPULATION:
        for m in rx.finditer(t):
            out |= set(_WORD.findall(m.group(0)))
    return out


def is_cue_text(text: str) -> bool:
    """True when detection already reads some word of `text` as a cue (typical, median, elite, top quartile, over time, a size
    or denominator context, a population cue ...): the benchmark_prestep cue patterns, the same list the capture blanks."""
    from . import benchmark_prestep as bp
    t = " " + _norm(text) + " "
    return any(rx.search(t) for rx in bp._cue_patterns())


def noise_reason(phrase: str, question: str, *, outcome: str = "", report_names=(), siblings=()) -> str:
    """The rule name that makes `phrase` noise for this question, or "" when it is worth a decision.
    `outcome` is the stored pre-step outcome ("skipped: ..." for a turn no metric matched); `siblings` are the other phrases
    captured from the same question."""
    ph = _norm(phrase)
    words = ph.split()
    if is_cue_text(ph):
        return "cue"
    if outcome.startswith("skipped") and not has_size_or_cue(question):
        return "skipped"
    for t in report_names:
        if re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", ph) or ph in t:
            return "report_name"
    if _URL.search(str(question or "")) and any(w in url_fragments(question) for w in re.findall(r"[a-z0-9']+", ph)):
        return "url"
    if len(words) <= 2 and any(w in _COMPANY_NOUNS for w in words):
        other = [w for w in words if w not in _COMPANY_NOUNS]
        if len(other) <= 1 and (not other or other[0] in _DIM_WORDS or other[0] in _population_span_words(question)
                                or _population_span_words(question)):
            return "population_noun"
    if fg.detect_expense_families(question) and words and all(w in _CONSUMED for w in words):
        return "consumed"
    for o in siblings:
        o = _norm(o)
        if o != ph and len(o.split()) > len(words) and re.search(r"(?<![a-z0-9])" + re.escape(ph) + r"(?![a-z0-9])", o):
            return "substring"
    return ""


def split_noise(phrases, question: str, **kw) -> tuple[list[str], list[dict]]:
    """(kept, ignored[{phrase, rule}]) for the phrases captured from one question."""
    keep, ignored = [], []
    allp = list(phrases)
    for p in allp:
        why = noise_reason(p, question, siblings=allp, **kw)
        (ignored.append({"phrase": p, "rule": why}) if why else keep.append(p))
    return keep, ignored
