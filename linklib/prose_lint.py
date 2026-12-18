"""Prose lints added with the answer retry (2026-12-12, after production turns 182 to 186).

Each function is flag-only and returns [{phrase, snippet}]. They are called from answer_lint.lint_answer and are in the
RETRY_PHRASES set (linklib.answer_retry), so a flagged benchmark answer gets one corrected draft. Fixtures only in the
tests: no third-party report text is committed.
"""
from __future__ import annotations

import re

from .sentences import SPLITTER as _SENT
_MARK = re.compile(r"\[(\d{1,3})\]")

# C1: a quartile is not a quarter ("the best quarter recovering in 8 months").
_QUARTER = re.compile(r"\b(?:best|worst|slowest|fastest|top|bottom|highest|lowest)\s+quarter\b", re.I)
_QUARTILE_STATS = ("p25", "p75", "top_quartile", "bottom_quartile", "upper_quartile", "lower_quartile", "quartile")

# C2: a percent change the model worked out ("a 45 percent drop in one year").
_PCT_CHANGE = re.compile(
    r"\b\d[\d.,]*\s?(?:%|percent)\s+(?:drop|decline|decrease|increase|jump|rise|reduction|improvement|gain|fall|swing)\b"
    r"|\b(?:drop|decline|decrease|increase|jump|rise|reduction|improvement|gain|fall)\s+of\s+(?:about\s+|roughly\s+)?\d[\d.,]*\s?(?:%|percent)\b", re.I)

# C3: a vague range ("high 60s to high 70s", "mid-teens", "low 70s").
_VAGUE = re.compile(r"\b(?:low|mid|high|upper)[-\s]?(?:\d0s|teens|twenties|thirties|forties|fifties|sixties|seventies|eighties|nineties"
                    r"|single[-\s]digits?|double[-\s]digits?)\b", re.I)

# C5: an article sentence about a metric or population the question did not ask about.
_PUBLIC = re.compile(r"\bpublic(?:ly)?[-\s](?:b2b[-\s])?(?:saas\s+)?(?:compan|traded)|\bpublic\s+b2b\b|\bIPO\b|\bpublic\s+comps?\b", re.I)
_Q_PUBLIC = re.compile(r"\bpublic|\bipo\b", re.I)
METRIC_GROUPS = (
    ("growth", re.compile(r"\b(?:arr\s+)?growth\b", re.I)),
    ("gross margin", re.compile(r"\bgross\s+margins?\b", re.I)),
    ("retention", re.compile(r"\b(?:nrr|grr|ndr|net\s+(?:dollar\s+|revenue\s+)?retention|gross\s+(?:dollar\s+|revenue\s+)?retention)\b", re.I)),
    ("churn", re.compile(r"\bchurn\b", re.I)),
    ("cac payback", re.compile(r"\bcac\s+payback\b|\bpayback\s+period\b", re.I)),
    ("cac ratio", re.compile(r"\bcac\s+ratio\b", re.I)),
    ("magic number", re.compile(r"\bmagic\s+number\b", re.I)),
    ("burn", re.compile(r"\bburn\s+multiple\b|\bburn\s+rate\b", re.I)),
    ("headcount", re.compile(r"\bheadcount\b|\bfte\b", re.I)),
    ("rule of 40", re.compile(r"\brule\s+of\s+40\b", re.I)),
    ("pipeline", re.compile(r"\bpipeline\b|\bcoverage\b", re.I)),
    ("spend", re.compile(r"\bs&m\b|\br&d\b|\bg&a\b|\bopex\b|\bsales\s+and\s+marketing\b", re.I)),
)


def _prose_sentences(text: str):
    for line in (text or "").split("\n"):
        s = line.strip()
        if not s or s.startswith(("|", "#", "{{", ":::")):
            continue
        for sent in _SENT.split(line):
            if sent.strip():
                yield sent.strip()


def _num(x):
    try:
        return round(float(x), 1)
    except (TypeError, ValueError):
        return None


def quarter_problems(text: str, rows: list | None) -> list[dict]:
    """C1. "best/worst/slowest/fastest/top/bottom quarter" for a quartile figure. With rows, only when a figure in the
    sentence equals a quartile row's value; without rows, any such phrase."""
    quart = set()
    for r in rows or []:
        st = str(r.get("statistic") or "").lower()
        std = str((r.get("std") or {}).get("statistic") or "").lower()
        if st in _QUARTILE_STATS or std in _QUARTILE_STATS:
            v = _num(r.get("value_num") if r.get("value_num") is not None else str(r.get("value") or "").replace("%", "").replace("x", ""))
            if v is not None:
                quart.add(v)
    out = []
    for sent in _prose_sentences(text):
        if not _QUARTER.search(sent):
            continue
        if rows is not None and rows:
            nums = {_num(n) for n in re.findall(r"\d+(?:\.\d+)?", sent.replace(",", ""))}
            if not (nums & quart):
                continue
        out.append({"phrase": "quarter used for a quartile", "snippet": sent[:200]})
    return out


def _metric_words(name: str) -> list[str]:
    return [w for w in re.findall(r"[a-z&]{3,}", str(name or "").lower()) if w not in ("the", "and", "total")]


def percent_change_carried(sent: str, mag: float | None, shifts: list | None) -> bool:
    """True when `mag` percent is the size of a RELATIVE computed shift whose metric the sentence names (round 7, B7: a size that
    only happens to equal some other metric's computed size is not carried: the model worked it out)."""
    if mag is None:
        return False
    low = sent.lower()
    for x in shifts or []:
        if x.get("kind") != "relative" or x.get("size") is None:
            continue
        try:
            if abs(mag - float(x["size"])) >= 0.1:
                continue
        except (TypeError, ValueError):
            continue
        words = _metric_words(x.get("metric"))
        if not words or all(w in low for w in words):          # a shift with no metric name (a bare size) keeps the older by-size match
            return True
    return False


def percent_change_problems(text: str, shifts: list | None) -> list[dict]:
    """C2. A percent change the model computed. Only a computed shift line (its own units) carries a change; a sentence whose
    percent equals the size of a relative computed shift of the metric it names is allowed."""
    out = []
    for sent in _prose_sentences(text):
        m = _PCT_CHANGE.search(sent)
        if not m:
            continue
        n = re.search(r"\d[\d.,]*", m.group(0))
        mag = float(n.group(0).replace(",", "").rstrip(".")) if n else None
        if percent_change_carried(sent, mag, shifts):
            continue
        out.append({"phrase": "percent change written by the model", "snippet": sent[:200]})
    return out


def vague_range_problems(text: str) -> list[dict]:
    """C3. "high 60s to high 70s": a range is only between two named, cited figures."""
    return [{"phrase": "vague range instead of figures", "snippet": s[:200]} for s in _prose_sentences(text) if _VAGUE.search(s)]


def lead_names_report_problems(text: str, rows: list | None) -> list[dict]:
    """C4. The first sentence is a bottom line with numbers, not "Emergence Beyond Benchmarks reports ...". Flags a first
    sentence that starts with a publisher or report name taken from the sent rows."""
    if not rows:
        return []
    first = ""
    for block in re.split(r"\n\s*\n", text or ""):
        b = block.strip()
        if b and not b.startswith(("|", "#", "{{", ":::")):
            first = _SENT.split(b)[0].strip()
            break
    if not first:
        return []
    low = re.sub(r"^(?:according to|per|in|the)\s+", "", first.lower())
    names = set()
    for r in rows:
        for k in ("source", "short_name", "report"):
            v = str(r.get(k) or "").strip().lower()
            if len(v) >= 3:
                names.add(v)
    for nm in names:
        if low.startswith(nm):
            return [{"phrase": "lead opens on a report name", "snippet": first[:200]}]
    return []


def article_scope_problems(text: str, question: str | None, report_numbers: set | None) -> list[dict]:
    """C5. When the figures layer ran (report_numbers known), a sentence cited ONLY to articles must stay on the asked metric
    and population: public companies need the user to have asked, and a metric group the question never names (without one it
    does name) is a different metric."""
    if not report_numbers or question is None:
        return []
    asked = {g for g, rx in METRIC_GROUPS if rx.search(question)}
    out = []
    for sent in _prose_sentences(text):
        marks = {int(m) for m in _MARK.findall(sent)}
        if not marks or marks & set(report_numbers):
            continue                    # no citation, or one a report speaks for
        if _PUBLIC.search(sent) and not _Q_PUBLIC.search(question):
            out.append({"phrase": "article claim about public companies, not asked", "snippet": sent[:200]})
            continue
        mentioned = {g for g, rx in METRIC_GROUPS if rx.search(sent)}
        if mentioned and not (mentioned & asked):
            out.append({"phrase": "article claim on a metric the question did not ask about", "snippet": sent[:200]})
    return out


def pair_names_problems(text: str, groups: list[list[str]] | None) -> list[dict]:
    """C6. Each report drawn in the pair chart is named in the prose. `groups` is one list of acceptable names per report."""
    if not groups:
        return []
    low = (text or "").lower()
    miss = [g[0] for g in groups if g and not any(n and n.lower() in low for n in g)]
    return [{"phrase": "pair chart report not named in the prose", "snippet": "Not named: " + ", ".join(miss)}] if miss else []


# Item 8 (2026-12-12): a reason why figures differ, or why a pattern holds, that no cited source states. The model reaches for
# one in nearly every comparison ("so this runs slightly lower than a revenue-based figure", "which is the typical pattern
# since expanding an account skips ...", "largely definitional: ... mechanically extends payback"). The connectors below,
# in a sentence that also compares or carries a figure, are the tell. A sentence that says a report states or notes it is
# attributed and is not flagged. Fitted to turns 182 to 192; see the PR for hits and precision on those turns.
_EXPLAIN = re.compile(
    r"\bso (?:this|it|that)\b"
    r"|\bsince (?!\d|q[1-4]\b|the (?:\d|latest|first|last)|then\b)"
    r"|\bbecause\b"
    r"|\bwhich is the (?:typical|usual|common|normal) (?:pattern|case|reason)\b"
    r"|\blargely (?:definitional|explained|driven)\b"
    r"|\bmechanically\b"
    r"|\btends? to (?:produce|run|be|yield|extend|raise|lower)\b"
    r"|\ba reminder that\b"
    r"|\bthat(?:'s| is) why\b"
    r"|\bwhich explains\b", re.I)
_COMPARES = re.compile(r"\b(?:higher|lower|longer|shorter|slower|faster|more|less|than|gap|differ\w*|runs?|versus|vs\.?|wider|narrower)\b|\d", re.I)
_ATTRIBUTED = re.compile(r"\b(?:report|survey|study|author|source)s?\s+(?:state|note|say|explain|attribute|name)s?\b|\b(?:states|notes|explains|attributes it)\b", re.I)


# "Engineering is consistently the largest function across every report": a claim about all the reports with no citation.
_ALL_REPORTS = re.compile(r"\b(?:across|in|at|from)\s+(?:every|all|each|any)\s+(?:the\s+)?(?:report|source|survey|publisher|edition)s?\b"
                          r"|\bconsistently\s+the\s+(?:largest|smallest|highest|lowest|biggest)\b", re.I)


def unsourced_explanation_problems(text: str) -> list[dict]:
    out = []
    for sent in _prose_sentences(text):
        if _ALL_REPORTS.search(sent) and not re.search(r"\[\d+\]", sent):
            out.append({"phrase": "unsourced explanation", "snippet": sent[:200], "matched": _ALL_REPORTS.search(sent).group(0)})
            continue
        if _EXPLAIN.search(sent) and _COMPARES.search(sent) and not _ATTRIBUTED.search(sent):
            out.append({"phrase": "unsourced explanation", "snippet": sent[:200], "matched": _EXPLAIN.search(sent).group(0)})
    return out


PROSE_BUDGET_WORDS = 150
BOTTOM_LINE_WORDS = 60            # round 12: the bottom-line paragraph alone, flag-only
BOTTOM_LINE_SENTENCES = 2


def prose_budget_problems(text: str) -> list[dict]:
    """Flag-only (never a repair trigger): the bottom line is longer than two sentences, or the prose before the first chart
    or table is over about 150 words."""
    lines = []
    for line in (text or "").split("\n"):
        if line.strip().startswith((":::", "|", "{{")):
            break
        lines.append(line)
    prose = [l for l in lines if l.strip() and not l.strip().startswith("#")]
    out = []
    if prose:
        first_par = []
        for l in lines:
            if not l.strip():
                if first_par:
                    break
                continue
            if not l.strip().startswith("#"):
                first_par.append(l)
        bl_words = len(re.sub(r"\[\d+\]", "", " ".join(first_par)).split())
        if bl_words > BOTTOM_LINE_WORDS:
            out.append({"phrase": "bottom line over the word budget", "snippet": f"{bl_words} words in the bottom-line paragraph"})
        n = len(list(_prose_sentences("\n".join(first_par))))
        if n > BOTTOM_LINE_SENTENCES:
            out.append({"phrase": "bottom line over two sentences", "snippet": " ".join(first_par)[:200]})
    words = len(re.sub(r"\[\d+\]", "", " ".join(prose)).split())
    if words > PROSE_BUDGET_WORDS:
        out.append({"phrase": "prose over the word budget", "snippet": f"{words} words before the first chart or table"})
    return out


# --- B5 (round 6): figures from two reports side by side must say so --------------------------------------------------
_ACROSS_SAID = re.compile(r"\bacross (?:the )?(?:two |different )?(?:reports|surveys)\b|\bdifferent (?:surveys|reports|samples)\b"
                          r"|\bseparate (?:surveys|reports)\b|\btwo (?:surveys|reports)\b|\bdirectional\b", re.I)
_PLAIN_NUM = re.compile(r"\d+(?:\.\d+)?\s?%|\$\d|\b\d+(?:\.\d+)?\s?(?:x|months?|points?)\b")
_NOT_NAMES = {"VC", "PE", "AI", "NRR", "NDR", "GRR", "ARR", "MRR", "CAC", "LTV", "US", "UK", "SaaS", "B2B", "CY", "FY", "Q1", "Q2", "Q3", "Q4",
              "The", "A", "An", "In", "At", "On", "For", "Both", "Each", "By", "Of", "And", "But"}


def cross_report_problems(text: str, report_numbers: set | None) -> list[dict]:
    """Flag-only. A sentence that carries figures from two different reports (two report citation numbers, two or more figures)
    must say so: "across reports", "different surveys", or name both reports. The across-reports bars of a group comparison are
    different surveys, periods and samples, so a sentence setting them side by side without that is a reading the data does not
    support. No difference or ratio is ever computed across reports (the answer rules say so)."""
    if not report_numbers:
        return []
    out = []
    for sent in _prose_sentences(text):
        marks = {int(n) for n in _MARK.findall(sent)} & set(report_numbers)
        if len(marks) < 2 or len(_PLAIN_NUM.findall(_MARK.sub("", sent))) < 2 or _ACROSS_SAID.search(sent):
            continue
        words = {w for w in re.findall(r"\b[A-Z][A-Za-z&]{2,}\b", _MARK.sub("", sent)) if w not in _NOT_NAMES}
        first = re.match(r"\s*([A-Z][A-Za-z&]{2,})", sent)
        if first:
            words.discard(first.group(1)) if first.group(1) in _NOT_NAMES else None
        if len(words) >= 2:
            continue                       # it names both reports
        out.append({"phrase": "figures from two reports without saying so", "snippet": sent[:200]})
    return out


# --- companion metrics (round 6): a related measure is never the asked metric ---------------------------------------------
_RANGE_CUE = re.compile(r"\b\d[\d.,]*\s?%?\s*(?:to|and|-|–)\s*\d|\b(?:range|ranges|ranging|between|from|gap|difference|higher than|lower than|"
                        r"up from|down from|rose|fell|grew|dropped|widen\w*|narrow\w*)\b", re.I)
_NUM_TOKEN = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?(?:%|percent)?")


def companion_problems(text: str, companions: list[dict] | None) -> list[dict]:
    """Flag-only. For each related measure (companion) of the turn: a sentence that gives a figure only the companion carries
    (not one the asked metric also prints) must name the companion ("revenue growth"), never present it as the asked metric,
    and never put it in a range or change with an asked figure. `companions`: [{asked, metric, values, asked_values}]."""
    out = []
    for c in companions or []:
        comp_only = {round(float(v), 1) for v in c.get("values") or []} - {round(float(v), 1) for v in c.get("asked_values") or []}
        if not comp_only:
            continue
        asked_name, comp_name = str(c.get("asked") or "").lower(), str(c.get("metric") or "").lower()
        for sent in _prose_sentences(text):
            body = _MARK.sub("", sent)
            nums = {round(float(m.group(1)), 1) for m in _NUM_TOKEN.finditer(body)}
            if not (nums & comp_only):
                continue
            low = body.lower()
            if asked_name and asked_name in low and comp_name not in low:
                out.append({"phrase": "companion figure stated as the asked metric", "snippet": sent[:200]})
            elif (nums - comp_only) and _RANGE_CUE.search(body):
                out.append({"phrase": "companion figure inside a range or change", "snippet": sent[:200]})
    return out
