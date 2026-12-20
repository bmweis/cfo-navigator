"""Figure tokens: Buddy never types a benchmark figure (2026-12-18, Phase 2 of the figure-token design).

With the setting `buddy_figure_tokens` on (and the caller an admin), every stored figure row is shown to the model as
`[F<key>]` and the model writes tokens instead of numbers:

    {{f:KEY}} value and unit     {{m:KEY}} metric name     {{band:KEY}} band, as prose     {{per:KEY}} data period
    {{stat:KEY}} statistic       {{rep:KEY}} report name   {{n:KEY}} sample size

Code renders each token from the stored row and attaches the citation marker itself (one per report per sentence). This module
holds the whole mechanism: the per-turn mode (a ContextVar, so a turn made by a thread-pool worker sees its own value), the
row prefix, the lead-eligible row list, and `render`, which turns a draft into text.

A sentence is dropped, and the drop recorded with its reason, when it has:
  - a token whose key is not a row shown this turn          ("unknown figure key")
  - a range of two figures that are not one metric, statistic, unit and basis, or that cross bands without naming them
  - a figure of another metric than the sentence's {{m}} token, or a related measure's figure with no {{m}} token
  - an expense-line word (S&M, R&D, G&A, customer success) beside a figure of another line
  - a number typed outside a token (years, period labels, n=, "top 10", numbers in the question, and a number an article the
    sentence cites carries, are allowed)
  - a count of reports or sources in words or digits ("three of five reports")
  - in the bottom-line paragraph, a figure from a row the lead may not use ("lead row not eligible")
Nothing is repaired by code: a sentence is kept as written or dropped.
"""
from __future__ import annotations

import contextvars
import re

SETTING_KEY = "buddy_figure_tokens"
# The key is the number, with or without the "F" the prompt shows (turn 266: the model wrote {{f:F46529}} and nothing parsed).
TOKEN_RE = re.compile(r"\{\{\s*(f|m|band|per|stat|rep|n)\s*:\s*[Ff]?(\d+)\s*\}\}")
_ANY_TOKEN = re.compile(r"\{\{[^{}]*\}\}")                  # anything shaped like a token, parsed or not
_STRAY = re.compile(r"\{\{|\}\}")
_PLACEHOLDER = re.compile(r"^\s*\{\{\s*(?:table\s*:\s*\w+|shifts)\s*\}\}\s*$")
_MARKER = re.compile(r"\[\d{1,3}\]")

_ON: contextvars.ContextVar = contextvars.ContextVar("figure_tokens_on", default=False)
_SHOWN: contextvars.ContextVar = contextvars.ContextVar("figure_tokens_shown", default=None)


# --- the per-turn mode --------------------------------------------------------------------------------------------------------------

def begin(on: bool) -> None:
    """Called at the top of every answer: sets this turn's mode and a fresh set of shown keys (never carries over)."""
    _ON.set(bool(on))
    _SHOWN.set(set() if on else None)


def is_on() -> bool:
    return bool(_ON.get())


def note_shown(key) -> None:
    s = _SHOWN.get()
    if s is not None:
        try:
            s.add(int(key))
        except (TypeError, ValueError):
            pass


def shown() -> set:
    return set(_SHOWN.get() or ())


def prefix(row: dict) -> str:
    """The `[F123] ` start of a row line (empty when the mode is off). Records the key as shown to the model."""
    if not is_on() or row.get("figure_key") is None:
        return ""
    note_shown(row["figure_key"])
    return f"[F{int(row['figure_key'])}] "


def mode_for(lib, user_id) -> bool:
    """The setting is on AND the caller is an admin. Read per turn by the shared orchestrator, so a web turn and an MCP
    `ask_fpa_buddy` turn by an admin behave the same."""
    try:
        if str(lib.get_setting(SETTING_KEY) or "0").strip().lower() not in ("1", "on", "true", "yes"):
            return False
        if user_id is None:
            return False
        u = lib.get_user_by_id(int(user_id))
        return bool(u and u.get("role") == "admin" and u.get("active", 1))
    except Exception:
        return False


# --- rendering one token -------------------------------------------------------------------------------------------------------------

def _money(x: float) -> str:
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if x >= div:
            n = x / div
            return (str(int(n)) if float(n).is_integer() else f"{n:g}") + suf
    return str(int(x))


_ABOVE = re.compile(r"^\s*(?:>|(?:greater than|more than|over|above)\b)", re.I)
_UNDER = re.compile(r"^\s*(?:<|(?:less than|under|below)\b)", re.I)


def band_prose(band: str) -> str:
    """">$50M" reads "above $50M", "<$5M" reads "under $5M", "$5-20M" reads "$5M\u2013$20M"; "$50M+" reads "$50M and above".
    A band that is not a plain money band is shown as printed. Empty reads "all sizes"."""
    from . import figures as fg
    t = str(band or "").strip()
    if not t:
        return "all sizes"
    p = fg.parse_band(t)
    if not p or p.get("kind") != "money":
        return t
    lo, hi = p["lo"], p["hi"]
    if _ABOVE.match(t):
        return f"above ${_money(lo)}"
    if _UNDER.match(t):
        return f"under ${_money(hi)}"
    if hi == float("inf"):
        return f"${_money(lo)} and above"
    if lo == 0:
        return f"under ${_money(hi)}"
    return f"${_money(lo)}\u2013${_money(hi)}"


def stat_prose(row: dict) -> str:
    """Median reads "median". The good-end quartile reads "top quartile" and the weak-end one "bottom quartile", following the
    metric's direction through the row's standard level (a shorter payback is better); never "best quartile"."""
    from . import figures as fg
    from . import table_render as tr
    stat = fg.stat_of(row)
    s = str(stat or "").strip().lower().replace("-", "_").replace(" ", "_")
    quart = s in ("p25", "p75", "top_quartile", "bottom_quartile", "upper_quartile", "lower_quartile", "quartile")
    dec = s in ("p10", "p90", "top_decile", "bottom_decile")
    level = (row.get("std") or {}).get("level") or ""
    if (quart or dec) and level in ("strong", "elite", "weak", "lagging"):
        noun = "quartile" if quart else "decile"
        return ("top " if level in ("strong", "elite") else "bottom ") + noun
    return tr.statistic_display(stat) or "statistic not printed"


# One written form for every expense line, checked against voice_review.AMPERSAND_ACRONYMS (S&M, R&D, G&A are all on it).
_LINE_ABBR = [(re.compile(r"\bsales\s*(?:&|&amp;|and)\s*marketing\b", re.I), "S&M"),
              (re.compile(r"\bresearch\s*(?:&|&amp;|and)\s*development\b", re.I), "R&D"),
              (re.compile(r"\bgeneral\s*(?:&|&amp;|and)\s*administrative\b", re.I), "G&A")]


# K11: the registry's canonical names in prose case. A name not listed here is lower-cased after its first word unless it carries a
# capital past the first letter (an acronym) or a digit.
PROSE_NAMES = {
    "gross dollar retention": "gross dollar retention (GRR)",
    "gross dollar retention (grr / gdr)": "gross dollar retention (GRR)",
    "net dollar retention": "net dollar retention (NRR)",
    "net dollar retention (nrr / ndr)": "net dollar retention (NRR)",
    "cac ratio": "CAC ratio",
    "cac payback": "CAC payback",
    "ltv/cac ratio": "LTV to CAC",
    "ltv to cac": "LTV to CAC",
    "arr growth": "ARR growth",
    "revenue growth": "revenue growth",
    "magic number": "magic number",
    "rule of 40": "Rule of 40",
}


_ACRONYM_WORDS = frozenset({"ltv", "cac", "arr", "mrr", "nrr", "ndr", "grr", "gdr", "acv", "arpa", "fte", "ebitda", "fcf"})


def prose_name(name: str) -> str:
    """One prose-case spelling for a registry canonical name ("gross Dollar Retention (GRR / GDR)" and "CAC Ratio" read as the map's
    forms; a name the map lacks keeps acronyms and lower-cases the rest)."""
    t = re.sub(r"\s+", " ", str(name or "")).strip()
    hit = PROSE_NAMES.get(t.lower())
    if hit:
        return hit
    out = []
    for w in t.split(" "):
        keep = any(c.isupper() for c in w[1:]) or any(c.isdigit() for c in w)
        bare = w.lower().strip(",.;:()")
        out.append(w.upper() if (bare in _ACRONYM_WORDS and w.lower() == bare) else (w if keep else w.lower()))
    return " ".join(out)


def metric_prose(row: dict) -> str:
    """The metric's name for prose. An expense line reads as its abbreviation (S&M, R&D, G&A, which the voice rules allow); any other
    bare ampersand reads "and"."""
    std = row.get("std") or {}
    name = str(std.get("metric") or row.get("canonical_metric") or row.get("metric") or "").strip()
    for rx, abbr in _LINE_ABBR:
        name = rx.sub(abbr, name)
    name = re.sub(r"\s&(?:amp;)?\s", " and ", name)
    return prose_name(name)


# "34% at above $50M" reads "34% above $50M": a band that renders as above or under takes no preceding at or in.
_AT_BAND = re.compile(r"\b(?:at|in)\s+(?=(?:above|under)\s+\$)", re.I)


def render_token(kind: str, row: dict) -> str | None:
    """The text of one token from its stored row, or None when the row cannot supply it (the sentence is then dropped)."""
    from . import figures as fg
    from . import table_render as tr
    if kind == "f":
        v = tr.value_text(row)
        return v or None
    if kind == "m":
        return metric_prose(row) or None
    if kind == "band":
        return band_prose(row.get("band") or "")
    if kind == "per":
        return str(row.get("data_period") or "").strip() or None
    if kind == "stat":
        return stat_prose(row)
    if kind == "rep":
        return fg.report_cite_name(row) or None
    if kind == "n":
        n = str(row.get("n") or "").strip()
        # K4: a printed n is "157", "20-28", "7-9" or "97 to 8": shown as printed
        return n if re.fullmatch(r"\d[\d,]*(?:\s*(?:-|\u2013|to)\s*\d[\d,]*)?", n) else None
    return None


# --- which rows the bottom line may use -----------------------------------------------------------------------------------------------

def _year(v) -> int:
    m = re.match(r"\s*(\d{4})", str(v or ""))
    return int(m.group(1)) if m else 0


def lead_eligible(rows: list[dict], asked_idents: set, comp_idents: set, extra_idents: set, ident_of, pop_asked: bool) -> set:
    """Keys of the rows the bottom-line paragraph may use: the asked metric (never a companion, driver or heuristic), the asked band or
    a printed band that contains it (match "exact", not size context), the asked population or all companies when none was
    asked, an actual (never an estimate or plan), the newest data period of its report, and the newest edition of its series
    (or the older-edition stand-in the lookup chose)."""
    from . import figures as fg
    cands: list[dict] = []
    for r in rows:
        if r.get("figure_key") is None:
            continue
        ident = ident_of(r)
        if asked_idents and ident not in asked_idents:
            continue
        if ident in comp_idents or ident in extra_idents:
            continue
        if r.get("match") != "exact" or r.get("band_context") or r.get("other_basis"):
            continue
        if fg.is_estimate(r) or fg.is_rule_of_thumb(r):
            continue
        std = r.get("std") or {}
        if pop_asked:
            if not r.get("asked_pop"):
                continue
        else:
            seg = str(r.get("segment") or "").strip()
            if seg and not fg.segment_is_all(seg) and seg.lower() not in fg._PRIVATE_ALL_SEGMENTS:
                continue
            if std.get("cohort") not in (None, "", "all") or any(std.get(k) for k in ("ownership", "ownership_detail", "ai_role", "motion", "entity", "pricing")):
                continue
        cands.append(r)
    newest_period: dict = {}
    for r in cands:
        k = (r.get("report_slug"), ident_of(r), r.get("band"), r.get("segment"), fg.stat_of(r))
        newest_period[k] = max(newest_period.get(k, 0), fg.period_year(r.get("data_period")))
    out_rows = [r for r in cands
                if fg.period_year(r.get("data_period")) == newest_period[(r.get("report_slug"), ident_of(r), r.get("band"), r.get("segment"), fg.stat_of(r))]]
    newest_ed: dict = {}
    for r in out_rows:
        newest_ed[r.get("family_key")] = max(newest_ed.get(r.get("family_key"), 0), _year(r.get("report_year")))
    ok = {int(r["figure_key"]) for r in out_rows
          if r.get("older_edition") or _year(r.get("report_year")) == newest_ed[r.get("family_key")]}
    # K6: an earlier period of an eligible series (the same report, metric, band, population and statistic) is eligible too; the
    # bottom line may say "20% in 2025 and 23% in 2024".
    series_ok = {(r.get("report_slug"), ident_of(r), r.get("band"), r.get("segment"), fg.stat_of(r)) for r in out_rows if int(r["figure_key"]) in ok}
    for r in cands:
        if (r.get("report_slug"), ident_of(r), r.get("band"), r.get("segment"), fg.stat_of(r)) in series_ok:
            ok.add(int(r["figure_key"]))
    return ok


def eligible_note(keys: set) -> str:
    """The line telling the model which rows its bottom-line paragraph may use."""
    if not keys:
        return "LEAD ROWS: none. The bottom line may not state a figure."
    return ("LEAD ROWS (the first paragraph may use only these figure keys, and any other figure goes below it): "
            + ", ".join(f"F{k}" for k in sorted(keys)) + ".")


# --- the render step -------------------------------------------------------------------------------------------------------------------

_LINE_WORDS = (
    ("sm", re.compile(r"\bS&(?:amp;)?M\b|\bsales\s+(?:and|&)\s+marketing\b", re.I)),
    ("rd", re.compile(r"\bR&(?:amp;)?D\b|\bresearch\s+(?:and|&)\s+development\b", re.I)),
    ("ga", re.compile(r"\bG&(?:amp;)?A\b|\bgeneral\s+(?:and|&)\s+administrative\b", re.I)),
    ("cs", re.compile(r"\bcustomer\s+success\b", re.I)),
)
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*")
_ALLOWED_NUM = (
    re.compile(r"\b(?:19|20)\d{2}[AE]?\b"),
    re.compile(r"\b(?:Q[1-4]|H[12])\b", re.I),
    re.compile(r"\b(?:CY|FY)-?\d{2,4}\b", re.I),
    re.compile(r"\bn\s*=\s*\d[\d,]*", re.I),
    re.compile(r"\btop\s+\d+\b", re.I),
)
# A count of reports used as a figure: "three of five reports", "in 4 of 5", "2 reports". Plain prose such as "the two reports point in
# opposite directions" is not a figure and stays.
_NUMWORD = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d{1,2})"
_COUNT_WORDS = re.compile(
    rf"\b{_NUMWORD}\s+of\s+(?:the\s+)?(?:{_NUMWORD}\b|(?:\w+\s+){{0,2}}(?:reports?|sources?|surveys?|publishers?|studies|companies)\b)"
    r"|\b\d{1,2}\s+(?:reports?|sources?|surveys?|publishers?|studies)\b", re.I)
_MALFORMED = re.compile(r"\{\{\s*(f|m|band|per|stat|rep|n)\s*:\s*((?:[Ff]?\d+\s*:\s*)+[Ff]?\d+)\s*\}\}")
_QUART_PAIR = re.compile(r"\b(top|bottom|upper|lower)\s+quartile\s*(?:\w+\s+){0,2}\{\{\s*f\s*:\s*[Ff]?(\d+)\s*\}\}", re.I)
_SHIFT_TYPED = re.compile(r"\b(?:from|fell|rose|dropped|climbed|up|down)\b[^.;]*?\d", re.I)
_RANGE = re.compile(r"\{\{\s*f\s*:\s*[Ff]?(\d+)\s*\}\}\s*(?:to|through|[\u2013\u2014-])\s*\{\{\s*f\s*:\s*[Ff]?(\d+)\s*\}\}")

FALLBACK_CHART = "The figures that answer this are in the chart below."
FALLBACK_VISUAL = "The figures that answer this are in the table below."
FALLBACK_NONE = "The reports on file don't cover this question."


def _num_value(s: str) -> float | None:
    try:
        return round(float(s.replace(",", "")), 1)
    except ValueError:
        return None


def _untokened(sentence: str, qnums: set, article_ok: set | None) -> list[str]:
    """Numbers typed outside a token that nothing allows."""
    s = _ANY_TOKEN.sub(" ", sentence)
    s = _MARKER.sub(" ", s)
    for rx in _ALLOWED_NUM:
        s = rx.sub(" ", s)
    bad = []
    for m in _NUMBER.finditer(s):
        raw = m.group(0)
        v = _num_value(raw)
        if v is None:
            continue
        if raw in qnums or (v is not None and v in {_num_value(q) for q in qnums}):
            continue
        if article_ok is not None and v in article_ok:
            continue
        bad.append(raw)
    return bad


def _lines_named(sentence: str) -> set:
    s = _ANY_TOKEN.sub(" ", sentence)
    return {k for k, rx in _LINE_WORDS if rx.search(s)}


# --- K1: a typed number is verified, never dropped on sight ------------------------------------------------------------------------------

_BAND_EXPR = re.compile(
    r"(?:(?:under|below|less than|over|above|greater than|more than)[-\s]*|[<>]\s*)\$\d[\d.,]*\s*[MBK]?\+?"
    r"|\$\d[\d.,]*\s*[MBK]?\s*(?:[\u2013\u2014-]|to)\s*\$?\d[\d.,]*\s*[MBK]?\+?"
    r"|\$\d[\d.,]*\s*[MBK]\+", re.I)
_PERIOD_TOK = re.compile(r"\b(?:CY|FY)-?\d{2,4}\b|\b[QH][1-4]?\s*\d{4}\b|\b(?:19|20)\d{2}[AE]?\b|\bLTM\b", re.I)
_SUFFIX = re.compile(r"\s*(%|x\b|\u00d7|months?\b|days?\b|weeks?\b)", re.I)
_POP_WORDS = (("bootstrapped", "bootstrapped"), ("vc-backed", "vc"), ("pe-backed", "pe"), ("public companies", "public"))


def _unit_class(text: str) -> str:
    t = (text or "").strip().lower().replace(" ", "")
    if t.endswith("%"):
        return "%"
    if t.endswith(("x", "\u00d7")):
        return "x"
    for w, c in (("month", "months"), ("day", "days"), ("week", "weeks")):
        if t.endswith(w) or t.endswith(w + "s"):
            return c
    return ""


def _stat_classes(sentence_lower: str) -> set:
    out = set()
    if "median" in sentence_lower:
        out.add("median")
    if "mean" in sentence_lower or "average" in sentence_lower:
        out.add("mean")
    if re.search(r"bottom quartile|lower quartile|25th percentile|first quartile|\bp25\b", sentence_lower):
        out.add("bq")
    if re.search(r"top quartile|upper quartile|75th percentile|third quartile|\bp75\b", sentence_lower):
        out.add("tq")
    return out


def _row_stat_class(row: dict) -> str:
    """The statistic as a sentence must word it. A quartile follows the metric's direction through the row's standard level (K10): on a
    lower-is-better metric the p25 is the good end and reads "top quartile", the p75 reads "bottom quartile"."""
    from . import figures as fg
    s = str(fg.stat_of(row) or "").strip().lower().replace("-", "_").replace(" ", "_")
    if s in ("p25", "bottom_quartile", "lower_quartile", "p75", "top_quartile", "upper_quartile"):
        return "tq" if stat_prose(row).startswith("top") else "bq"
    if s == "median":
        return "median"
    if s in ("mean", "average"):
        return "mean"
    return s or ""


def _band_key(text: str):
    from . import figures as fg
    p = fg.parse_band(str(text or "").replace("\u2013", "-").replace("\u2014", "-"))
    if not p:
        return None
    hi = p["hi"]
    return (p.get("kind"), round(float(p["lo"]), 3), hi if hi == float("inf") else round(float(hi), 3))


def _report_in_sentence(row: dict, sent_lower: str, markers: set, cite, sentence: str = "") -> bool:
    """The sentence names the row's report (its name with or without the year, or the publisher's brand word as written) or cites it."""
    from . import figures as fg
    src = str(row.get("source") or "").strip().lower()
    rep = str(row.get("report") or "").strip().lower()
    names = {src, rep, re.sub(r"[\s,(]*(?:19|20)\d{2}\)?$", "", rep), fg.report_cite_name(row).strip().lower()} - {""}
    if any(n in sent_lower for n in names):
        return True
    first = str(row.get("source") or "").split(" ")[0]
    if len(first) >= 6 and sentence and re.search(r"\b" + re.escape(first) + r"\b", sentence):
        return True
    n = cite(row)
    return bool(n and n in markers)


def _verify_typed(sent: str, bad: list, rows_by_key: dict, *, question_nums: set, asked_idents: set, ident_of, cite, lead: bool,
                  eligible: set) -> tuple[list, str]:
    """K1. (rows, why): the stored rows every typed figure of `sent` matched, or ([], reason) when anything cannot be verified.
    A figure is kept only when exactly one stored row of this turn has its value and unit, the metric the sentence names (or the
    asked one), the report the sentence names or cites, and the band, period, statistic and population words the sentence gives.
    Code never changes a number: the answer is keep or drop."""
    from . import figures as fg
    from . import table_render as tr
    s0 = _ANY_TOKEN.sub(" ", sent)
    markers = {int(n) for n in re.findall(r"\[(\d{1,3})\]", s0)}
    sl = s0.lower()
    rows = list(rows_by_key.values())
    claims = []
    s1 = s0
    for m in _BAND_EXPR.finditer(s0):
        k = _band_key(m.group(0))
        nums = re.findall(r"\d+(?:\.\d+)?", m.group(0))
        exempt = all(n in question_nums for n in nums)
        claims.append((k, exempt, m.group(0)))
        s1 = s1.replace(m.group(0), " ")
    claim_keys = [k for k, _e, _t in claims if k]
    s2 = s1
    for r in rows:
        for nm in {str(r.get("source") or "").strip(), str(r.get("report") or "").strip(), fg.report_cite_name(r).strip()}:
            if nm:
                s2 = re.sub(re.escape(nm) + r"(?:\s+(?:19|20)\d{2})?", " ", s2, flags=re.I)
    periods = [m.group(0).lower().replace(" ", "") for m in _PERIOD_TOK.finditer(s2)]
    stat_cls = _stat_classes(sl)
    named_lines = _lines_named(sent)
    verified: list = []
    for raw in bad:
        v = _num_value(raw)
        mm = re.search(r"(?<![\w.])" + re.escape(raw) + r"(?![\w.])", s1)
        if mm is None:
            continue                      # the number sits inside a band the sentence gives; the band claim below covers it
        suf = _SUFFIX.match(s1[mm.end():])
        uc = _unit_class(suf.group(1)) if suf else ""
        if not uc:
            return [], f"{raw}: no unit beside the number"
        cands = []
        for r in rows:
            try:
                if round(float(r.get("value_num")), 1) != v:
                    continue
            except (TypeError, ValueError):
                continue
            if _unit_class(tr.value_text(r)) != uc:
                continue
            if named_lines:
                line = fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or "")
                if line not in named_lines:
                    continue
            elif asked_idents and ident_of(r) not in asked_idents:
                continue
            if not _report_in_sentence(r, sl, markers, cite, s0):
                continue
            if claim_keys and _band_key(r.get("band")) not in claim_keys:
                continue
            if periods:
                dp = str(r.get("data_period") or "").lower().replace(" ", "")
                if not dp or not any(p in dp or dp in p for p in periods):
                    continue
            if stat_cls and _row_stat_class(r) not in stat_cls:
                continue
            bad_pop = False
            for w, tag in _POP_WORDS:
                if w in sl:
                    blob = " ".join(str(x).lower() for x in ((r.get("segment") or ""), *(r.get("std") or {}).values()))
                    if tag not in blob:
                        bad_pop = True
            if bad_pop:
                continue
            cands.append(r)
        uniq = {(c.get("report_slug"), ident_of(c), c.get("band"), c.get("data_period"), _row_stat_class(c), c.get("value_num")): c for c in cands}
        if len(uniq) != 1:
            return [], f"{raw}: " + ("no stored row matches" if not uniq else "more than one stored row matches")
        row = next(iter(uniq.values()))
        if lead and int(row["figure_key"]) not in eligible:
            return [], f"{raw}: lead row not eligible (F{int(row['figure_key'])})"
        if row not in verified:
            verified.append(row)
    vb = {_band_key(r.get("band")) for r in verified}
    for k, exempt, txt in claims:
        if k and not exempt and k not in vb:
            return [], f"band {txt.strip()}: no verified figure carries it"
    return verified, ""


_DEBRIS = re.compile(r"^[\s.,;:\u2014\u2013-]*(?:\[\d{1,3}\][\s.,;:]*)+")


def clean_debris(text: str) -> str:
    """K8: a paragraph never opens on a bare marker or punctuation ("[3]. ARR growth tracks..." reads "ARR growth tracks...")."""
    out = []
    for p in re.split(r"(\n\s*\n)", text or ""):
        st = p.lstrip()
        if not p.strip() or st.startswith((":::", "|", "#")):
            out.append(p)
            continue
        q = _DEBRIS.sub("", p, count=1)
        q = re.sub(r"^[\s.,;:\u2014\u2013-]+(?=\S)", "", q)
        if q != p and q[:1].islower():
            q = q[0].upper() + q[1:]
        out.append(q)
    return "".join(out)


def render(text: str, rows_by_key: dict, *, question: str, eligible: set, asked_idents: set, ident_of, cite,
           article_ns: set, article_nums: set, visual_follows: bool, chart_follows: bool = False, history_text: str = "",
           companion_texts: list | None = None) -> tuple[str, list[dict], dict]:
    """(rendered text, dropped sentences, counts). `rows_by_key`: {figure_key: row} for rows shown this turn. `cite(row)` gives the
    Sources number of the row's report. `article_ns`: Sources numbers that are articles or feed items; `article_nums`: numbers
    those passages carry (rounded to one decimal). Block lines (tables, chart blocks, placeholders) pass through untouched."""
    from . import figures as fg
    from .sentences import SPLITTER
    # K7: numbers the user gave anywhere in the conversation (a follow-up's band was asked in an earlier turn) are not typed figures
    qnums = set(re.findall(r"\d+(?:[.,]\d+)?", (question or "") + " " + (history_text or "")))
    dropped: list[dict] = []
    counts = {"tokens": 0, "sentences_rendered": 0, "sentences_kept_plain": 0, "sentences_verified": 0, "lead_figures": 0}
    comp_norm = [re.sub(r"\W+", " ", str(t)).strip().lower() for t in (companion_texts or []) if str(t or "").strip()]
    prev_dropped = {"v": False}

    # K5: {{rep:F6:F47290}} (two keys in one token) renders with the one key that is a row of this turn; otherwise it stays unparsed.
    def _fix_malformed(m):
        ks = [int(x) for x in re.findall(r"\d+", m.group(2))]
        good = [k for k in ks if k in rows_by_key]
        if len(good) == 1:
            dropped.append({"pattern": "malformed token repaired", "sentence": m.group(0), "action": f"rendered with F{good[0]}"})
            return "{{" + m.group(1) + ":" + str(good[0]) + "}}"
        return m.group(0)
    text = _MALFORMED.sub(_fix_malformed, text or "")

    def drop(sent: str, reason: str, detail: str = "") -> None:
        dropped.append({"pattern": reason, "sentence": sent.strip()[:300], "action": "removed", **({"detail": detail} if detail else {})})

    def one(sent: str, lead: bool) -> str | None:
        left = _STRAY.search(TOKEN_RE.sub(" ", sent))
        if left:
            drop(sent, "unparsed token", _ANY_TOKEN.search(TOKEN_RE.sub(" ", sent)).group(0)[:40] if _ANY_TOKEN.search(TOKEN_RE.sub(" ", sent)) else "stray braces")
            return None
        toks = TOKEN_RE.findall(sent)
        keys = []
        for kind, k in toks:
            keys.append((kind, int(k)))
        for kind, k in keys:
            if k not in rows_by_key:
                drop(sent, "unknown figure key", f"F{k}")
                return None
        article_cited = {int(n) for n in re.findall(r"\[(\d{1,3})\]", sent)} & article_ns
        if _COUNT_WORDS.search(_ANY_TOKEN.sub(" ", sent)):
            drop(sent, "untokened count")
            return None
        bad = _untokened(sent, qnums, article_nums if article_cited else None)
        verified_rows: list = []
        if bad:
            # a token sentence that retypes a computed shift's old value ("fell from 20 months (Q2 2025) to {{f:...}}"): the shift line already
            # says it
            typed = keys and _SHIFT_TYPED.search(_ANY_TOKEN.sub(" ", sent))
            if typed:
                drop(sent, "shift value typed", ", ".join(bad[:4]))
                return None
            # K1: a typed number that is exactly one stored row (value, unit, metric, report, band, period, statistic) is kept
            verified_rows, why = _verify_typed(sent, bad, rows_by_key, question_nums=qnums, asked_idents=asked_idents, ident_of=ident_of,
                                               cite=cite, lead=lead, eligible=eligible)
            if not verified_rows:
                drop(sent, "untokened number", (", ".join(bad[:4]) + (" | " + why if why else "")))
                return None
            dropped.append({"pattern": "typed number verified", "sentence": sent.strip()[:300], "action": "kept",
                            "detail": ", ".join(f"F{int(r['figure_key'])}" for r in verified_rows)})
            counts["sentences_verified"] += 1
        # K8: the admin-written "how they differ" text follows its companion sentence only: when that sentence was dropped, it goes too
        if comp_norm and prev_dropped["v"] and re.sub(r"\W+", " ", _MARKER.sub("", sent)).strip().lower() in comp_norm:
            drop(sent, "companion text without its companion sentence")
            return None
        if not keys and not verified_rows:
            counts["sentences_kept_plain"] += 1
            return sent
        frows = [(k, rows_by_key[k]) for kind, k in keys if kind == "f"]
        mrows = [rows_by_key[k] for kind, k in keys if kind == "m"]
        # a range is two figures of one metric, statistic and unit. Two figures that differ in band or period are not one range: they
        # are written as two labelled figures ("34% (above $50M) and 41% ($20M-$100M)"). Another metric, statistic, unit or basis
        # is dropped.
        for m in list(_RANGE.finditer(sent)):
            a, b = rows_by_key[int(m.group(1))], rows_by_key[int(m.group(2))]
            same = (ident_of(a) == ident_of(b) and fg.stat_of(a) == fg.stat_of(b) and (a.get("unit") or "") == (b.get("unit") or "")
                    and (a.get("basis_group") or "") == (b.get("basis_group") or ""))
            if not same:
                drop(sent, "range of mismatched figures", f"F{m.group(1)} to F{m.group(2)}")
                return None
            bands = (a.get("band") or "") != (b.get("band") or "")
            pers = (a.get("data_period") or "") != (b.get("data_period") or "")
            if bands or pers:
                ka, kb = m.group(1), m.group(2)

                def lab(k):
                    parts = ([f"{{{{band:{k}}}}}"] if bands else []) + ([f"{{{{per:{k}}}}}"] if pers else [])
                    return " (" + ", ".join(parts) + ")"
                split = f"{{{{f:{ka}}}}}{lab(ka)} and {{{{f:{kb}}}}}{lab(kb)}"
                sent = sent.replace(m.group(0), split, 1)
                dropped.append({"pattern": "range split by label", "sentence": sent.strip()[:300],
                                "action": "rendered as two labelled figures", "detail": f"F{ka} and F{kb}"})
        keys = [(kind, int(k)) for kind, k in TOKEN_RE.findall(sent)]
        frows = [(k, rows_by_key[k]) for kind, k in keys if kind == "f"]
        mrows = [rows_by_key[k] for kind, k in keys if kind == "m"]
        # K10: "the top quartile at {{f:K}}" names the good end; a quartile word in front of a figure of the other end is dropped
        for qm in _QUART_PAIR.finditer(sent):
            qk = int(qm.group(2))
            if qk in rows_by_key and _row_stat_class(rows_by_key[qk]) in ("tq", "bq"):
                typed_w = "tq" if qm.group(1).lower() in ("top", "upper") else "bq"
                if typed_w != _row_stat_class(rows_by_key[qk]):
                    drop(sent, "quartile word on the wrong end", f"F{qk} is the {stat_prose(rows_by_key[qk])}")
                    return None
        # the metric: the sentence's {{m}} tokens name it; a figure of another metric, or a related measure's figure without
        # its own metric name, is dropped
        if frows:
            midents = {ident_of(r) for r in mrows}
            for k, r in frows:
                ident = ident_of(r)
                if midents and ident not in midents:
                    drop(sent, "figure of another metric than the sentence names", f"F{k}")
                    return None
                if not midents and asked_idents and ident not in asked_idents:
                    drop(sent, "related measure's figure without its metric name", f"F{k}")
                    return None
            named = _lines_named(sent)
            if named:
                for k, r in frows:
                    line = fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or "")
                    mlines = {fg.expense_line_of(x.get("metric") or "", x.get("denominator") or "", x.get("unit") or "") for x in mrows}
                    if line and line not in named and line not in mlines:
                        drop(sent, "expense-line word beside another line's figure", f"F{k} is {line}")
                        return None
            if lead:
                for k, r in frows:
                    if k not in eligible:
                        drop(sent, "lead row not eligible", f"F{k}")
                        return None
        out = sent
        failed = False

        def sub(m):
            nonlocal failed
            t = render_token(m.group(1), rows_by_key[int(m.group(2))])
            if t is None:
                failed = True
                return ""
            counts["tokens"] += 1
            if m.start() == 0 and t and t[0].islower():
                t = t[0].upper() + t[1:]            # a token that opens its sentence ("median" -> "Median")
            elif m.group(1) == "m" and m.start() > 0 and t[:1].isupper():
                w = t.split(" ", 1)[0]
                if not any(c.isupper() for c in w[1:]) and not any(c.isdigit() for c in w):
                    t = t[0].lower() + t[1:]        # "Revenue growth" mid-sentence; "ARR growth" and "S&M expense" keep their capitals
            return t
        out = TOKEN_RE.sub(sub, out)
        out = _AT_BAND.sub("", out)
        if failed:
            drop(sent, "token the row cannot supply")
            return None
        # citations come from the tokens' rows, one per report, in order of first use; markers the API attached are replaced
        nums: list[int] = []
        for kind, k in keys:
            n = cite(rows_by_key[k])
            if n and n not in nums:
                nums.append(n)
        for r_ in verified_rows:
            n = cite(r_)
            if n and n not in nums:
                nums.append(n)
        out = _MARKER.sub("", out)
        out = re.sub(r"\s+([.,;:!?])", r"\1", out).rstrip()
        out = out + "".join(f"[{n}]" for n in nums)
        counts["sentences_rendered"] += 1
        if lead and (verified_rows or any(kind == "f" for kind, _k in keys)):
            counts["lead_figures"] += 1
        return out

    paras = re.split(r"(\n\s*\n)", text or "")
    lead_idx = next((i for i in range(0, len(paras), 2) if paras[i].strip() and not paras[i].lstrip().startswith((":::", "|", "#"))
                     and not _PLACEHOLDER.match(paras[i])), None)
    out_parts: list[str] = []
    lead_emptied = False
    for i, p in enumerate(paras):
        if i % 2 == 1:
            out_parts.append(p)
            continue
        lines_out = []
        any_input = False
        for line in p.split("\n"):
            if not line.strip() or line.lstrip().startswith((":::", "|", "#")) or _PLACEHOLDER.match(line):
                lines_out.append(line)
                continue
            any_input = True
            kept = []
            for s_ in (x for x in SPLITTER.split(line) if x.strip()):
                r_ = one(s_, i == lead_idx)
                prev_dropped["v"] = r_ is None and not re.fullmatch(r"\s*(?:\[\d{1,3}\]\s*)*", s_)
                if r_:
                    kept.append(r_)
            if kept:
                lines_out.append(" ".join(kept))
        body = "\n".join(lines_out)
        if i == lead_idx and any_input and not body.strip():
            lead_emptied = True
        out_parts.append(body)
    out = "".join(out_parts)
    if lead_emptied or (lead_idx is None and not out.strip()):
        fb = (FALLBACK_CHART if chart_follows else FALLBACK_VISUAL) if visual_follows else FALLBACK_NONE
        out = fb + ("\n\n" + out.lstrip() if out.strip() else "")
        dropped.append({"pattern": "bottom line emptied", "sentence": "", "action": "fallback sentence: " + (("chart below" if chart_follows else "table below") if visual_follows else "not covered")})
    out = clean_debris(re.sub(r"\n{3,}", "\n\n", out).strip("\n"))
    return out, dropped, counts


def guard_unrendered(text: str, *, visual_follows: bool, chart_follows: bool = False) -> tuple[str, list[dict]]:
    """The last check before an answer is stored or returned: nothing shaped like a token may reach the reader. Every sentence still
    holding "{{" or "}}" outside a ::: block is dropped and recorded as "unparsed token"; a bottom line that empties gets the fallback
    sentence."""
    from .sentences import SPLITTER
    dropped: list[dict] = []
    if not text or "{{" not in text and "}}" not in text:
        return text, dropped
    paras = re.split(r"(\n\s*\n)", text)
    out_parts: list[str] = []
    fenced = False
    lead_seen = False
    lead_emptied = False
    for i, p in enumerate(paras):
        if i % 2 == 1:
            out_parts.append(p)
            continue
        lines_out = []
        is_lead = False
        any_input = False
        for line in p.split("\n"):
            st = line.lstrip()
            if st.startswith(":::"):
                fenced = not fenced if st.rstrip() == ":::" else True
                lines_out.append(line)
                continue
            if fenced or not st or st.startswith(("|", "#")):
                lines_out.append(line)
                continue
            if not lead_seen:
                lead_seen, is_lead = True, True
            any_input = True
            if not _STRAY.search(line):
                lines_out.append(line)
                continue
            kept = []
            for sent in (x for x in SPLITTER.split(line) if x.strip()):
                if _STRAY.search(sent):
                    dropped.append({"pattern": "unparsed token", "sentence": sent.strip()[:300], "action": "removed",
                                    "detail": (_ANY_TOKEN.search(sent).group(0)[:40] if _ANY_TOKEN.search(sent) else "stray braces")})
                else:
                    kept.append(sent)
            if kept:
                lines_out.append(" ".join(kept))
        body = "\n".join(lines_out)
        if is_lead and any_input and not body.strip():
            lead_emptied = True
        out_parts.append(body)
    out = "".join(out_parts)
    if lead_emptied:
        fb = (FALLBACK_CHART if chart_follows else FALLBACK_VISUAL) if visual_follows else FALLBACK_NONE
        out = fb + ("\n\n" + out.lstrip() if out.strip() else "")
        dropped.append({"pattern": "bottom line emptied", "sentence": "", "action": "fallback sentence: " + (("chart below" if chart_follows else "table below") if visual_follows else "not covered")})
    return re.sub(r"\n{3,}", "\n\n", out).strip("\n"), dropped
