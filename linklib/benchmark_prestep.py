"""FP&A Buddy's benchmark pre-step (issue #738, Phase B3).

Before the answer call, `plan_turn` notices benchmark and metric-definition
questions, looks the exact numbers up in the stored figures
(`linklib.figures`), and returns Citations-API document blocks to send ahead
of the retrieved articles, so a number reaches the model exactly as the report
printed it and is cited to its report. No tool loop, no agents.

Steps, in order:
1. RULES, no model call: `figures.detect_metrics` plus cheap signals (bands,
   change-over-time words, definition words, whether the question is mixed).
   Nothing detected means nothing here runs and the turn is unchanged.
2. SPLIT, only when the rules say the question names more than one metric or
   band, or mixes a benchmark ask with a broader one: one small model call
   (the `prestep` role in model_roles) returns up to MAX_SUBQUERIES
   sub-queries and a `rest_of_question`. Any failure (no key, a raised call,
   unusable JSON, a budget that cannot cover it) falls back to one rules-only
   lookup and is recorded in the turn log. Raw model output is never shown.
3. BUDGET: each extra sub-query adds a full retrieval and prompt, which is
   accepted. The estimate is checked against the user's remaining monthly
   budget BEFORE anything runs; a split that does not fit degrades to fewer
   sub-queries with a plain notice. A turn is never blocked by its own cost.
4. LOOKUP per sub-query: figures (own character budget), and for a definition
   the workbook metric card (own budget).

Pure with respect to the database: reads only. The agent runs the retrievals
(each sub-query gets the tier's full library cap and its own character
budget; nothing is divided) and sends the documents.
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
from dataclasses import dataclass, field

from . import figures as fg
from . import table_render
from . import chart_render
from . import corroborate as corroborate_mod
from . import drivers as drivers_mod
from .answer_rules import ANSWER_SHAPE, CHART_NOTE, shape_rules, table_placeholder_note

_log = logging.getLogger(__name__)

MAX_SUBQUERIES = 4
# The fourth retrieval is reserved for the part of the question that is not a benchmark
# lookup, so benchmark parts stop at three (a 4-of-4 split left the rest unsearched).
MAX_BENCHMARK_PARTS = MAX_SUBQUERIES - 1
SPLIT_MAX_TOKENS = 600
SPLIT_TIMEOUT_SECONDS = 10.0
SPLIT_ROLE = "prestep"
SPLIT_DEFAULT_MODEL = "claude-haiku-4-5-20251001"

# Character budgets for the figures documents and the metric cards of ONE
# sub-query, per Buddy tier. Separate from the tier's per-source and shared
# article budgets (EFFORT_SETTINGS), which they never draw on.
FIGURES_CHARS = {"quick": 4000, "standard": 9000, "deep": 20000}
CARD_CHARS = {"quick": 3000, "standard": 6000, "deep": 12000}
FIGURE_FETCH_LIMIT = 150
# The shift lookup sends nothing to the model, so it reads every matching row: a pair needs both editions, and the
# newest-first cut at 150 left the older edition out whenever the newest one printed many rows.
SHIFT_FETCH_LIMIT = 1000
# What one part sends, and what the whole turn sends (Part B, 2026-11). 150 rows per part cost about
# 15,000 input tokens; the rows beyond the cap are the oldest and least close, and the admin row says so.
PART_ROWS_CAP = 40
TURN_ROWS_CAP = 80
CLOSE_MATCHES = ("exact", "adjacent_band")
RELATED_CAP = 8
WINDOW_NOTE_PREFIX = "Older editions outside the recent window"
# When every row is only a related metric (a different metric from the one asked), send a few as
# pointers, not a table of them.
RELATED_METRIC_CAP = 3
CARD_SUFFIX = " (workbook definition)"
# First line of every figures document. The document title is "<Source>, <Report> (<year>)",
# so this line is what tells the model (and the tests) it is holding stored report figures.
FIGURES_HEADER = "Stored benchmark figures (exact numbers from the published report)."
# Rough size of the splitter call, for the pre-flight estimate only.
SPLIT_EST_TOKENS = (1100, 400)

_BAND_RE = re.compile(
    # A range first (the unit may sit on the second number only: "$20-$30M"), then a single size.
    r"(?:<|>|under |over |above |below )?\$\s?\d[\d,.]*\s?[kmb]?\s*(?:-|to|–)\s*\$?\s?\d[\d,.]*\s?[kmb]\b\+?"
    r"|(?:<|>|under |over |above |below )?\$\s?\d[\d,.]*\s?[kmb]\b\+?",
    re.I)
# Words that describe the asker's own company or a ratio's denominator, not the metric asked
# about: "$20-$30M in annual revenue", "as a percent of revenue".
_SIZE_CTX = re.compile(r"\s*(?:in|of|with|at)?\s*(?:(?:annual|recurring|total)\s+)*(?:revenue|arr)\b", re.I)
_DENOM_CTX = re.compile(
    r"\b(?:as\s+an?\s+)?(?:percent(?:age)?|%|share|ratio)\s+of\s+(?:(?:total|net|annual)\s+)*(?:revenue|arr)\b", re.I)
_BENCH_CUE = re.compile(
    r"\b(benchmark\w*|median|percentile|quartile|peers?|typical|average|compare[ds]?|comparison|"
    r"industry|norms?)\b", re.I)
_OVER_TIME = re.compile(
    r"\b(trends?|trending|trend line|over time|year[- ]over[- ]year|year[- ]on[- ]year|yoy|growing fastest|fastest[- ]growing|"
    r"in recent years|lately|historical|historically|history|has .{0,30} (changed|improved|declined)|"
    r"changed? (since|from)|compared (to|with) (last|prior|previous) year|evolv|over the (last|past) \w+ years|"
    r"since (?:fy ?)?(?:19|20)\d{2}|all editions|every edition)\b", re.I)
# How far back an over-time question goes. Default is a recent window; these widen it.
_SINCE = re.compile(r"\bsince\s+(?:fy\s?)?((?:19|20)\d{2})\b", re.I)
_FULL_HISTORY = re.compile(
    r"\b(historically|full history|entire history|all editions|every edition|all years|going back|as far back|"
    r"decades?|over the (?:last|past) (?:[6-9]|\d{2,}|ten|twelve|fifteen|twenty) years)\b", re.I)
# More ways to ask about the past; each turns the recency window off (the same flag as _OVER_TIME).
_HISTORY_MORE = re.compile(
    r"\b(last year|prior year|a year ago|years? ago|how (?:has|have)\b|used to(?! (?:calculate|measure|determine|compute|assess|evaluate))|"
    r"(?:compared (?:to|with)|vs\.?|versus|back in)\s+(?:19|20)\d{2})\b", re.I)
_IN_YEAR = re.compile(r"\bin\s+((?:19|20)\d{2})\b", re.I)


def asks_about_past(question: str) -> bool:
    """True when the question asks about the past, a shift or a comparison with an earlier time: the recency window
    is then off. "in <year>" counts only for a year before the current one."""
    q = question or ""
    if _OVER_TIME.search(q) or _HISTORY_MORE.search(q) or ("cue", "over_time") in fg.approved_hits(q):
        return True
    return any(int(m.group(1)) < datetime.date.today().year for m in _IN_YEAR.finditer(q))


_DEFINITION = re.compile(
    r"\b(define|definition|formula|calculate[ds]?|calculation|computed?|stand for|how is .{0,40} (measured|derived))\b", re.I)


def _lc_text(s) -> str:
    return " ".join(str(s or "").lower().split())


# Words that ask for a benchmark or only describe it; not a broader ask.
_NOT_BROADER = set("""the and for are was were what whats how does did can could should would will with that this these those
 our your their from into than then have has had its not but any per about over under between against among
 median mean average typical typically benchmark benchmarks benchmarking peer peers compare compared comparison comparing
 industry industries range ranges quartile percentile saas company companies startup startups stage business
 arr revenue many much good great normal look looks like level levels number numbers figure figures rate rates
 define definition formula calculate calculated calculation computed measure measured stand mean""".split())


# A question that asks what moves or drives a metric: the no-split note is sent only for these.
_ASKS_DRIVERS = re.compile(r"\b(?:drives?|driven|drivers?|moves?|moving|explains?|why is|what affects|what influences|depends? on|varies?|varies by)\b", re.I)


@dataclass
class Sub:
    intent: str = "benchmark"            # benchmark | definition | other
    text: str = ""                       # standalone retrieval question
    metrics: list[str] = field(default_factory=list)
    band: str = ""
    segment: str = ""
    year: str = ""                       # "" newest | "all" | "2024"
    docs: list[dict] = field(default_factory=list)     # [{"block", "sent"}]
    notes: list[str] = field(default_factory=list)
    rows: int = 0
    match_mix: dict = field(default_factory=dict)
    cards: int = 0
    library_hits: int = 0
    truncated_rows: int = 0
    illustrative_left_out: int = 0
    illustrative_ids: set = field(default_factory=set)
    hits_left_out: int = 0               # library articles the per-part allowance left out (after the cross-part dedupe)
    merged: int = 0                      # parts folded into this one because they were the same lookup
    segment_dropped: str = ""
    # Over-time lookups: "" = the recent window, "full" = every edition (historically, all editions),
    # a year = editions from that year on ("since 2015").
    history: str = ""
    window_left_out: int = 0             # figures the recency window left out (a plain lookup only)
    window_from: int = 0                 # the earliest year the window kept (lowest across this part's lookups)
    window_widened: bool = False
    window_grace: list = field(default_factory=list)     # reports shown from before window_from only as the newest edition of their series
    long_run_left_out: int = 0           # multi-year scorecard figures a default lookup left out
    asked_missing: list = field(default_factory=list)          # asked populations no report prints for the metric (A8)
    population_left_out: dict = field(default_factory=dict)   # {population label: rows} the default-population rule left out (SV3)
    std_duplicates: int = 0              # rows folded into another by the standard-view dedupe (SV3)
    shift_window: tuple | None = None    # (kept_from, anchor) of the window this part's table used; None when no window applied
    candidates: list = field(default_factory=list, repr=False)   # rows found, before the caps
    capped_rows: int = 0                 # candidates left out by the row cap (oldest, least close first)
    fetch_cut: int = 0                   # rows the per-metric fetch limit cut (oldest first)
    also_stored: list = field(default_factory=list, repr=False)  # stored rows gather() chose not to send (less close)
    documents: list = field(default_factory=list)                # [{"title", "rows"}] this part's rows in each merged document
    picked: list = field(default_factory=list, repr=False)       # rows chosen by the cap (before the documents are built)
    left_out_by_report: dict = field(default_factory=dict)       # {report title: stored rows not sent}
    distribution_rows: list = field(default_factory=list, repr=False)   # run 18: share-of-companies buckets find_figures set aside


@dataclass
class Prestep:
    active: bool = False
    subs: list[Sub] = field(default_factory=list)
    split_ran: bool = False
    rest_of_question: str = ""
    # '' | no_key | call_failed | invalid_json | over_cap
    split_fallback: str = ""
    split_model: str = ""
    detected: list[str] = field(default_factory=list)
    signals: dict = field(default_factory=dict)
    requested_subs: int = 0
    notice: str = ""                     # plain, shown to the user when a split was cut back
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    est_extra_usd: float = 0.0
    remaining_usd: float | None = None
    plan_text: str = ""                  # extra text block sent before the question
    pair_dirs: list = field(default_factory=list)   # AI-spread direction lines (code-built), for the lead lint
    definition_block: str = ""          # the "How these differ" note (approved text only), appended by code after the charts
    definition_rec: dict = field(default_factory=dict)
    system_rules: bool = False
    # What the pre-step did this turn, always recorded: "ran", "skipped: <reason>" or
    # "error: <class>". An empty record is not allowed.
    outcome: str = ""
    figure_documents: list = field(default_factory=list)     # merged documents: [{"title","rows","parts"}]
    left_out_detail: dict = field(default_factory=dict)      # {report title: stored rows not sent}, whole turn
    web_filtered: list = field(default_factory=list)         # web results folded into a loaded report's source or dropped as its reprint
    left_out_line: str = ""                                  # the same, as one sentence: record only, never shown to a reader
    table_rows_shaped: int = 0                               # rows the org/spend table shaping left out (shape_for_tables); named in the closing line
    shifts: list = field(default_factory=list)               # computed shift lines sent to the model (figures.compute_shifts)
    shifts_suppressed: int = 0                               # shifts below the threshold, left out silently
    shifts_skipped: list = field(default_factory=list)       # cells skipped: a report prints two values, or a chart total moved between editions
    shifts_unpaired: dict = field(default_factory=dict)      # candidates that gave no line, by short reason
    shifts_unpaired_groups: dict = field(default_factory=dict)   # reason -> up to 10 group names (publisher, metric, the two editions)
    shifts_outliers: list = field(default_factory=list)      # flag-only: a shift endpoint far from other publishers' values
    shift_guards: list = field(default_factory=list)         # round 16: a shift blocked because an edition between the endpoints holds the older value
    stat_wants: dict = field(default_factory=dict, repr=False)  # statistic intent of the question (figures.statistic_wants); the tables read it
    table_rows: list = field(default_factory=list, repr=False)   # rows really sent in the figures documents (the code-built tables read these)
    table_kinds: list = field(default_factory=list)          # which tables the code builds this turn: "spend", "margins"
    chart: dict | None = field(default=None, repr=False)     # the one chart for this turn (chart_render.build_chart), or None
    formulas: list = field(default_factory=list, repr=False)   # formula metrics named in the question (round 2, Part C)
    extra_charts: list = field(default_factory=list, repr=False)  # a formula turn's second input chart (at most two charts in all)
    distribution_chart: dict | None = field(default=None, repr=False)  # run 18: a share-of-companies distribution, its own chart
    distribution_rows: list = field(default_factory=list, repr=False)  # the buckets that chart draws (printed in "See the numbers")
    variant_pair: bool = False           # the question asked new customer against expansion: one pair chart, same report
    see_clauses: list = field(default_factory=list)          # lines "See the numbers" ends with when there is a chart: older data, population, left out
    only_line: str = ""                                       # round 12: the one expense line the question names ("sm"), else ""
    period_note: dict = field(default_factory=dict)          # the 2020 to 2022 site note: shown or not, the periods that triggered it (admin row)
    tables: dict = field(default_factory=dict)               # what the renderer did: rendered / fallback / selfcheck (admin row)
    digests_left_out: int = 0                                # digest articles left out of retrieval: their report edition is outside the window
    pair_skipped: str = ""                                     # A9: why a population comparison chart was not drawn
    companions: list = field(default_factory=list, repr=False)  # round 6: related-measure lookups ({asked, metric, difference, rows, ...})
    pop_notes: list = field(default_factory=list, repr=False)  # round 6, B4: group sizes and small groups under a comparison chart
    shifts_given: list | None = field(default=None, repr=False)  # round 8, C4: the computed lines that reach the answer (given to the model and drawn); None = all of ps.shifts
    corroboration: dict = field(default_factory=dict, repr=False)  # round 7: a big gap or move checked against other reports (linklib.corroborate)
    companion_patterns: list = field(default_factory=list, repr=False)  # round 7, A6.4: one pattern line per related measure, its own metric
    pop_groups: list = field(default_factory=list, repr=False)  # the asked groups of a comparison question, in asked order
    asked_groups: list = field(default_factory=list, repr=False)  # every population the question names (one or more), (dimension, value)
    digest_edition_drops: list = field(default_factory=list)  # round 4, B2: older-edition digests dropped for a newer same-topic one
    digests_unmapped: int = 0                                # retrieved digests that map to no report (kept, counted)
    drivers_record: dict = field(default_factory=dict, repr=False)  # the admin record of what drivers tried and why (never empty once a metric turn ran)
    drivers: dict = field(default_factory=dict, repr=False)  # "What moves it": the splits found for the turn's one metric (drivers.finalize), or {}
    driver_note: str = ""                                    # the text block telling the model what one sentence it may write
    question: str = ""                                       # the (rewritten) question this turn was planned for
    ranking: dict = field(default_factory=dict, repr=False)  # a which-line-moves-most question: {"intent", "shifts" (ranked), "none_lines"}

    def log(self) -> dict:
        if not self.active and not self.split_fallback:
            out = {"outcome": self.outcome or "skipped: no benchmark metric detected"}
            if self.signals:
                out["signals"] = self.signals
            return out
        mix: dict[str, int] = {}
        for s in self.subs:
            for k, v in s.match_mix.items():
                mix[k] = mix.get(k, 0) + v
        return {
            "outcome": self.outcome or "ran",
            "detected": self.detected, "signals": self.signals, "split_ran": self.split_ran,
            "split_fallback": self.split_fallback, "split_model": self.split_model,
            "requested_subs": self.requested_subs, "notice": self.notice,
            "rest_of_question": self.rest_of_question, "match_mix": mix,
            "subs": [{"intent": s.intent, "text": s.text[:200], "metrics": s.metrics, "band": s.band, "segment": s.segment,
                      "year": s.year, "merged": s.merged, "library_hits_left_out": s.hits_left_out, "figure_rows": s.rows, "cards": s.cards,
                      "library_hits": s.library_hits, "figure_rows_left_out": s.truncated_rows + s.capped_rows + s.fetch_cut,
                      "rows_capped": s.capped_rows + s.fetch_cut, "history": s.history,
                      "editions_left_out": next((n for n in s.notes if n.startswith(WINDOW_NOTE_PREFIX)), ""),
                      "window_left_out": s.window_left_out, "window_from": s.window_from, "window_widened": s.window_widened,
                      "window_grace": s.window_grace, "long_run_left_out": s.long_run_left_out,
                      "population_left_out": s.population_left_out, "std_duplicates": s.std_duplicates,
                      "illustrative_left_out": s.illustrative_left_out, "segment_dropped": s.segment_dropped,
                      "documents": s.documents,
                      "match_mix": s.match_mix} for s in self.subs],
            "documents": self.figure_documents,
            "shifts": [shift_log_entry(x) for x in self.shifts],
            **({"shift_guards": [{k: g[k] for k in ("series", "report_slug", "edition", "period", "value", "metric", "band", "earlier", "lo", "hi", "n", "line")}
                                 for g in self.shift_guards]} if self.shift_guards else {}),
            **({"ranking": {"intent": self.ranking.get("intent", ""),
                            "order": [fg.shift_line_label(x) for x in self.ranking.get("shifts", [])],
                            "none_lines": list(self.ranking.get("none_lines") or [])}} if self.ranking else {}),
            "shifts_suppressed": self.shifts_suppressed, "shifts_skipped": self.shifts_skipped,
            "shifts_unpaired": self.shifts_unpaired, "shifts_unpaired_groups": self.shifts_unpaired_groups, "shifts_outliers": self.shifts_outliers,
            "table_rows_shaped": self.table_rows_shaped, "tables": self.tables, "period_note": self.period_note,
            "digests_left_out": self.digests_left_out, "digests_unmapped": self.digests_unmapped,
            **({"pair_skipped": self.pair_skipped} if self.pair_skipped else {}),
            **({"corroboration": corroborate_mod.record_view(self.corroboration)} if self.corroboration else {}),
            **({"companion_patterns": [{"metric": c["metric"], "line": c["line"]} for c in self.companion_patterns]} if self.companion_patterns else {}),
            **({"pop_notes": [{"slug": n["slug"], "size": n["size"], "small": n["small"]} for n in self.pop_notes]} if self.pop_notes else {}),
            **({"companions": [{"asked": c["asked"], "metric": c["metric"], "reports": c["reports"], "reports_dropped": c["reports_dropped"],
                                "rows": len(c["rows"]), "rows_dropped": c["rows_dropped"], "none": c["none"],
                                "only_companion": c["only_companion"], "has_difference": bool(c["difference"]),
                                "figure_keys": [r.get("figure_key") for r in c["rows"]]} for c in self.companions]} if self.companions else {}),
            **({"digest_edition_drops": list(self.digest_edition_drops)} if self.digest_edition_drops else {}),
            **({"related": [{"pair": f"{c['asked']}|{c['metric']}", "reason": c.get("reason", "always"),
                             "rows": [r.get("figure_key") for r in c["rows"]]} for c in self.companions if not c["none"]]}
               if any(not c["none"] for c in self.companions) else {}),
            **({"distribution": {"slugs": list(self.distribution_chart.get("slugs") or []),
                                 "figure_keys": [r.get("figure_key") for r in self.distribution_rows]}} if self.distribution_chart else {}),
            "drivers": {**(self.drivers_record or {}),
                        **({"dims": self.drivers.get("dims"), "none": self.drivers.get("none"),
                            "drawn": [d["dim"] for d in self.drivers.get("drawn", []) if d.get("spec")]} if self.drivers else {})},
            "left_out_detail": dict(sorted(self.left_out_detail.items(), key=lambda kv: -kv[1])),
            "left_out_line": self.left_out_line,
            **({"web_filtered": list(self.web_filtered)} if self.web_filtered else {}),
            "extra_cost_usd": round(self.cost_usd, 6), "est_extra_usd": round(self.est_extra_usd, 6),
            "remaining_usd": None if self.remaining_usd is None else round(self.remaining_usd, 4),
        }


# --- step 1: rules ---------------------------------------------------------------

def _context_spans(question: str) -> list[tuple[int, int]]:
    """Character spans that describe the asker's size or a ratio's denominator
    (a band plus "in annual revenue", "as a percent of revenue"). A metric word
    that only occurs inside one of them is not a metric the user asked about."""
    return _size_spans(question) + [m.span() for m in _DENOM_CTX.finditer(question)]


def _size_spans(question: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for m in _BAND_RE.finditer(question):
        e = m.end()
        c = _SIZE_CTX.match(question, e)
        spans.append((m.start(), c.end() if c else e))
    return spans


def _only_in_context(question: str, term: str, spans: list[tuple[int, int]]) -> bool:
    """True when `term` (a short generic one, two words or fewer) occurs only inside a context span."""
    if len(term.split()) > 2:
        return False
    hits = [m.span() for m in re.finditer(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", question, re.I)]
    return bool(hits) and all(any(s <= a and b <= e for s, e in spans) for a, b in hits)


def _mask_spans(question: str, spans: list[tuple[int, int]]) -> str:
    out = list(question)
    for a, b in spans:
        for i in range(a, min(b, len(out))):
            out[i] = " "
    return "".join(out)


_name_key = fg.name_key


_TOTAL_HEADCOUNT_KEY = fg.name_key("Total employees")


def distinct_metric_count(found: list[dict], extra_names: list[str]) -> int:
    """How many different METRICS a question asks about, not how many names it used.
    Registry phrases that resolve to the same canonical metric are one (an ambiguous
    phrase that names several is still one ask). A stored name that is only a variant
    of one already counted ("Gross Margin %", "Gross Margin % (LTM)") is that metric."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    by_term: dict[str, set] = {}
    for d in found:
        by_term.setdefault(d["term"], set()).add(d["canonical"])
    for owners in by_term.values():
        owners = sorted(owners)
        for o in owners[1:]:
            parent[find(o)] = find(owners[0])
        find(owners[0])
    roots = {find(c) for owners in by_term.values() for c in owners}
    seen_keys = {_name_key(c) for c in parent} | {_name_key(t) for t in by_term}
    seen_keys.discard(frozenset())
    extra_keys: set = set()
    for n in extra_names:
        k = _name_key(n)
        if k and k not in seen_keys:
            extra_keys.add(k)
    return len(roots) + len(extra_keys)


def formula_note(fm: dict) -> str:
    """The lookup note for a formula metric: say the formula, never compute it, and offer to compute the user's own."""
    name = fm["canonical"]
    return (f"FORMULA METRIC: {name} = {fm['formula']}. No report prints a {name.lower()} figure, so none is computed here: never "
            "multiply inputs from different reports, or from different populations in one report, into one number. Answer in this "
            f"order: (1) the formula in one plain sentence that names ALL its inputs ({', '.join(fm['inputs'])}); (2) what the stored "
            "figures say for each input that has one (the charts follow); (3) one sentence offering to compute the user's own "
            f"{name.lower()} if they give their own numbers. A figure whose name only partly matches (for example a survey share "
            f"about benefits) is not a {name.lower()} figure and is never cited as one.")


def detect(lib, question: str, _idx: dict | None = None) -> dict:
    """Rules-only signals for a question; no model call. The approved question phrases ride in the same index load as the
    metric names (`idx["phrases"]`), so a turn pays no second query for them."""
    idx = _idx or fg._load_metric_index(lib)
    token = fg.set_approved_phrases(idx.get("phrases") or ())
    try:
        return _detect(lib, question, idx)
    finally:
        fg.reset_approved_phrases(token)


# "S&M spend" asked as new-customer against expansion is a CAC ratio question (the new and expansion CAC ratio pair).
_SM_SPEND = re.compile(
    r"\b(?:sales\s*(?:and|&|\+)\s*marketing|s\s*&\s*m|marketing)\s+(?:spend\w*|budget|expenses?|costs?|dollars|investment)\b|"
    r"\b(?:share|portion|percent\w*|split)\s+of\s+(?:sales\s*(?:and|&|\+)\s*marketing|s\s*&\s*m|marketing)\b", re.I)
_NEAR_MISS_WORDS = ("expense", "expenses", "spend", "spending", "headcount", "cost", "costs", "margin", "retention", "churn",
                    "growth", "payback", "efficiency", "productivity", "ratio")
_PHRASE_STOP = frozenset("""a an the and or but of to in on at for from by with without as is are was were be been being it its this
 that these those i we you they he she me my our your their us them what which who whom whose when where why how do does did
 should would could can will shall may might must have has had not no nor so than then too very just also there here about
 into over under between among per via vs versus if any some more most much many each other only own same such
 give show tell list please around roughly""".split())
_WORD = re.compile(r"[a-z][a-z'&-]*")


def leftover_phrases(question: str, matched: list[str], cue_rxs: list, limit: int = 12, *, blank=(), consumed=False) -> list[str]:
    """The text no detector used, as 2- and 3-word phrases (stopwords break a phrase; a run of 4 or more words gives
    its 3-word windows). A matched metric term, a band and every cue pattern are blanked first. No model call.
    `blank` are extra names to blank (a loaded report's source or title); URLs are always blanked; `consumed` blanks the
    words the expense-line rules read (S&M, spend, percent of revenue ...), since the matched label text alone ("Sales and
    marketing expense") never equals what the user typed ("S&M spend")."""
    from . import vocab_noise as vn
    low = " " + " ".join(str(question or "").lower().split()) + " "
    low = vn._URL.sub(" | ", low)
    if blank:
        low = vn.blank_spans(low, blank)
    if consumed:
        low = re.sub(r"(?<![a-z0-9&])(?:" + "|".join(re.escape(w) for w in sorted(vn._CONSUMED, key=len, reverse=True))
                     + r")(?![a-z0-9&])", " | ", low)
    for t in sorted({m.lower() for m in matched if m}, key=len, reverse=True):
        low = re.sub(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", " | ", low)
    low = _BAND_RE.sub(" | ", low)
    for rx in cue_rxs:
        low = rx.sub(" | ", low)
    out: list[str] = []
    for seg in re.split(r"[|,;:.?!()\"]+", low):
        run: list[str] = []
        for w in _WORD.findall(seg) + [""]:
            if w and w not in _PHRASE_STOP and len(w) > 1:
                run.append(w)
                continue
            if len(run) == 2:
                out.append(" ".join(run))
            elif len(run) == 3:
                out.append(" ".join(run))
            elif len(run) >= 4:
                out += [" ".join(run[i:i + 3]) for i in range(len(run) - 2)]
            run = []
    seen, uniq = set(), []
    for ph in out:
        if ph not in seen:
            seen.add(ph)
            uniq.append(ph)
    return uniq[:limit]


def _cue_patterns() -> list:
    """Every pattern a detector reads, so the leftover capture skips what the question already matched."""
    return [_OVER_TIME, _HISTORY_MORE, _BENCH_CUE, _DEFINITION, fg._TOP_PERFORMER_CUE, _SIZE_CTX, _DENOM_CTX,
            fg._NAMES_NON_SIZE_BASIS, fg._WANT_TYPICAL, fg._WANT_BEST, fg._WANT_RANGE, fg._WANT_EXTREME,
            *(rx for _v, rx in fg._VARIANT_PATTERNS), *(rx for rx, _p in fg._ASK_POPULATION),
            *(rx for _l, rx in fg._LEVEL_CUES)]


def _names_one_expense_line(text: str) -> bool:
    """True when the text names exactly one spend line (S&M, R&D, G&A, ...) and is not an "operating expenses by function" ask."""
    try:
        fk = set(fg._family_tokens(text)[0]) - {"opex"}
        return len(fk) == 1 and fg.detect_expense_families(text) != [fg.BY_FUNCTION_LABEL]
    except Exception:
        return False


def _detect(lib, question: str, idx: dict) -> dict:
    found = fg.detect_metrics(lib, question, _index=idx)
    ctx = _context_spans(question or "")
    if ctx:
        found = [d for d in found if not _only_in_context(question, d["term"], ctx)]
    # Round 13, B2 (turn 260): a question that names exactly one expense line ("S&M spend as a percent of revenue") also matched the
    # registry's family parent ("Expenses as a % of Revenue") through its spend and percent words, so it counted two metrics and
    # took the several-metrics path (no chart, R&D rows sent). The one named line decides; the family parent is dropped.
    if found and _names_one_expense_line(question or ""):
        found = [d for d in found if set(fg.expense_family_request(d["term"])) != set(fg.GENERIC_EXPENSE_KEYS)]
    # Only the size phrase is masked for the stored-name search: a stored name may itself
    # contain a denominator ("Expense as a percent of revenue").
    masked = _mask_spans(question or "", _size_spans(question or ""))
    # A formula metric (pipeline velocity) is looked up through its inputs (win rate, deal size, sales cycle): one term per
    # input the registry knows. An input it does not know (the user's own opportunity count) is named, never looked up.
    formulas = []
    for d in list(found):
        fi = fg.formula_for(lib, d["canonical"])
        if fi and not any(x["canonical"] == d["canonical"] for x in formulas):
            formulas.append({"canonical": d["canonical"], **fi})
            have = {x["canonical"] for x in found}
            for phrase in fi["inputs"]:
                got = fg.resolve_metric(lib, phrase)
                if len(got) == 1 and got[0]["canonical"] not in have:
                    found.append({"canonical": got[0]["canonical"], "term": phrase, "match": "formula_input"})
                    have.add(got[0]["canonical"])
    # New-customer acquisition against expansion/upsell, asked of S&M spend, is a CAC ratio question: the new and
    # expansion variants are looked up as a pair (the spend rows still come from the expense families).
    vs = fg.detect_variants(question or "")
    if "new_customer" in vs and "expansion" in vs and _SM_SPEND.search(question or ""):
        got = fg.resolve_metric(lib, "CAC Ratio", idx)
        if len(got) == 1 and not any(x["canonical"] == got[0]["canonical"] for x in found):
            found.append({"canonical": got[0]["canonical"], "term": "CAC Ratio", "match": "variant_pair"})
    canon = []
    for d in found:
        if d["canonical"] not in canon:
            canon.append(d["canonical"])
    terms = []
    for d in found:
        if d["term"] not in terms:
            terms.append(d["term"])
    bands = []
    for m in _BAND_RE.finditer(question or ""):
        t = m.group(0).strip()
        if t not in bands:
            bands.append(t)
    # Metric names stored in the figures but not in the registry (full-text
    # path). Needs benchmark context as well as the name words: a band, or a
    # benchmark-asking word. Names a registry metric already reaches are skipped.
    via_fts = False
    if bands or _BENCH_CUE.search(question or "") or any(k == "expense_line" for k, _v in fg.approved_hits(question)):
        covered: set[str] = set()
        for c in canon:
            covered |= fg._names_for(idx, c)
        known_keys = {k for k in (_name_key(x) for x in list(covered) + terms + canon) if k}
        extra = []
        # Expense families by rules ("S&M as a percent of revenue", "opex by function"): one
        # term per function, so every spelling stored for it (and both bases) is looked up.
        fam_terms = [t for t in fg.detect_expense_families(masked) if t not in terms]
        for n in fg.detect_stored_metric_names(lib, masked):
            if _lc_text(n) in covered or n in terms:
                continue
            # A stored name the family rule already reaches is covered by the family term.
            if fam_terms and fg.expense_line_of(n, "percent of revenue"):
                continue
            k = _name_key(n)
            # A variant of a metric already named ("Gross Margin %") is reached through that
            # metric's lookup, and two variants of one stored metric are one lookup.
            if k and k in known_keys:
                continue
            known_keys.add(k)
            extra.append(n)
        # Family terms go last so they never crowd out another stored metric (headcount) at the cap.
        # "expense as a percent of revenue" already reaches every spend function through its own
        # registry term or stored name; the generic family term would only repeat that lookup.
        if fg.GENERIC_EXPENSE_LABEL in fam_terms and any(
                set(fg.expense_family_request(t)) >= set(fg.GENERIC_EXPENSE_KEYS) for t in terms + extra):
            fam_terms.remove(fg.GENERIC_EXPENSE_LABEL)
        extra += fam_terms
        # "Org structure" and "spend profile" are defined shapes (total FTE and headcount by function;
        # operating expenses by function, cost of revenue and gross margin). One label each, headcount
        # first. A registry or stored name the label already reaches is dropped so it is not looked up twice.
        shape = fg.detect_shape_terms(masked)
        if shape:
            hc, gm = fg.HEADCOUNT_FAMILY_LABEL in shape, fg.COGS_FAMILY_LABEL in shape

            def _reached(t: str) -> bool:
                if hc and (fg.headcount_family_row(t) or fg.name_key(t) == _TOTAL_HEADCOUNT_KEY):
                    return True
                return bool(gm and fg.cogs_family_row(t, "percent of revenue", "percent"))
            terms = [t for t in terms if not _reached(t)]
            canon = [c for c in canon if not _reached(c)]
            extra = [t for t in extra if not _reached(t) and t not in shape]
            if hc and shape[0] == fg.HEADCOUNT_FAMILY_LABEL:
                terms, canon = [fg.HEADCOUNT_FAMILY_LABEL] + terms, [fg.HEADCOUNT_FAMILY_LABEL] + canon
                shape = shape[1:]
            extra = [t for t in shape if t not in terms] + [t for t in extra if t not in shape]
        room = MAX_SUBQUERIES - len(terms)
        extra = extra[:max(room, 0)]
        if extra:
            via_fts = True
            terms = terms + extra
            canon = canon + extra
    words = len((question or "").split())
    questions = (question or "").count("?")
    # What is left once the metric phrases, bands and benchmark-asking words are
    # taken out is the "broader ask" (hiring, structure, strategy).
    left = _lc_text(question)
    for t in terms:
        left = re.sub(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", " ", left)
    left = _BAND_RE.sub(" ", left)
    rest_words = [w for w in re.findall(r"[a-z]+", left) if len(w) > 2 and w not in _NOT_BROADER]
    mixed = (questions >= 2 or words > 40 or len(rest_words) >= 6
             or (len(rest_words) >= 3 and bool(re.search(r"\b(and|also|plus|then|as well as)\b", left))))
    over_time = asks_about_past(question)
    history = ""
    if over_time:
        since = _SINCE.search(question or "")
        history = since.group(1) if since else ("full" if _FULL_HISTORY.search(question or "") else "")
    definition = bool(_DEFINITION.search(question or ""))
    reasons = []
    registry_terms = {d["term"] for d in found}
    n_metrics = distinct_metric_count(found, [t for t in terms if t not in registry_terms])
    if n_metrics >= 2:        # distinct metrics, not names: "Gross Margin" and "Gross Margin %" are one
        reasons.append("more than one metric")
    if len(bands) >= 2:
        reasons.append("more than one band")
    if canon and mixed:
        reasons.append("a benchmark ask inside a broader question")
    return {"metrics": canon, "terms": terms, "via_fts": via_fts, "found": found, "bands": bands, "over_time": over_time,
            "history": history, "definition": definition, "mixed": mixed, "rest_words": len(rest_words), "split_reasons": reasons,
            "n_metrics": n_metrics, "formulas": formulas,
            "needs_split": bool(canon) and bool(reasons) and not formulas,
            **_vocabulary_signals(question, terms, canon, lib=lib, bands=bands)}


def _followup_leftover(lib, user_question: str, turn_question: str, turn_matched: bool, idx: dict) -> list[str]:
    """Leftover phrases from a follow-up's OWN words (detection ran on Buddy's rewrite, which drops them). Kept only when the
    turn as a whole was a benchmark ask; the other noise rules apply to the user's text. No model call."""
    from . import vocab_noise as vn
    if not (turn_matched or vn.has_size_or_cue(turn_question)):
        return []
    sig = detect(lib, user_question, _idx=idx)
    names = vn.report_terms(lib.report_name_rows()) if hasattr(lib, "report_name_rows") else []
    raw = leftover_phrases(user_question, list(sig["terms"]), _cue_patterns(), blank=names,
                           consumed=bool(fg.detect_expense_families(user_question)))
    return vn.split_noise(raw, user_question, report_names=names)[0]


def _vocabulary_signals(question: str, terms: list[str], canon: list[str], lib=None, bands=()) -> dict:
    """What the admin vocabulary page reads: the text no detector used, a metric-word near miss, the statistic cue that
    won, and which approved phrases fired. No model call."""
    known = " ".join(_lc_text(x) for x in list(terms) + list(canon))
    low = _lc_text(question)
    near = [w for w in _NEAR_MISS_WORDS if re.search(r"(?<![a-z0-9])" + w + r"(?![a-z0-9])", low) and w not in known]
    hits = sorted(f"{k}:{v}" for k, v in fg.approved_hits(question))
    from . import vocab_noise as vn
    names = vn.report_terms(lib.report_name_rows()) if lib is not None and hasattr(lib, "report_name_rows") else []
    families = bool(fg.detect_expense_families(question))
    # Noise rules (vocab_noise): the same rules the vocabulary page applies when it reads old turns. A skipped turn (no
    # metric matched) is captured only when it shows a size band or a statistic cue.
    skipped = not canon
    raw = leftover_phrases(question, list(terms), _cue_patterns(), blank=names, consumed=families)
    if skipped and not bands and not vn.has_size_or_cue(question):
        kept, ignored = [], [{"phrase": p, "rule": "skipped"} for p in raw]
    else:
        kept, ignored = vn.split_noise(raw, question, report_names=names)
    out = {"leftover": kept, "near_miss": near, "stat_cue": fg.statistic_cue(question), "approved_hits": hits}
    if ignored:
        out["ignored"] = ignored
    return out


# --- step 2: the split call ------------------------------------------------------

SPLIT_SYSTEM = (
    "You split one question from a finance leader into at most 4 independent parts so each can be "
    "looked up on its own. Output ONLY a JSON object, no prose, in this shape:\n"
    '{"subqueries":[{"intent":"benchmark|definition|other","metric":"","band":"","segment":"",'
    '"year":"","text":""}],"rest_of_question":""}\n'
    "- intent: benchmark = asks for a number or a peer comparison; definition = asks what a metric "
    "means or how it is calculated; other = anything else (hiring, strategy, process).\n"
    "- metric: pick from the metric list you are given when one fits; otherwise the metric's plain name; "
    "empty for an \"other\" part.\n"
    "- band: the company size or range as the user wrote it (for example \"$25M ARR\"); empty if none.\n"
    "- segment: a segment the user stated that narrows the peer group (for example \"Enterprise\" or \"Fintech\"); "
    "empty if none. Never \"SaaS\", \"B2B\", \"software\" or \"company\": every report is a SaaS report.\n"
    "- A metric the user named stays that metric. Never replace headcount, total employees or FTEs with a "
    "ratio such as \"ARR per Head\"; add a per-employee ratio only when the user asked for one or for productivity.\n"
    "- Never repeat a part: one part per metric, band and segment. A question about change over time is that "
    "same part with year \"all\", not a second part.\n"
    "- year: \"all\" only if the part asks about change over time; a four-digit year only if the user named one; otherwise empty.\n"
    "- text: that part restated as a standalone search question.\n"
    "- rest_of_question: whatever the parts do not cover, or empty.\n"
    "Never answer the question. Never add parts the user did not ask for."
)


@dataclass
class SplitResult:
    subs: list[Sub] = field(default_factory=list)
    rest: str = ""
    error: str = ""                      # '' | call_failed | invalid_json | no_key
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


def _clip(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


def parse_split(raw: str) -> tuple[list[Sub], str] | None:
    """Validate the splitter's JSON. None for anything unusable: not JSON, not
    an object, no usable sub-query. Unknown intents become "other". At most
    MAX_SUBQUERIES are kept."""
    s = (raw or "").strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.I).strip()
    try:
        data = json.loads(s)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("subqueries"), list):
        return None
    subs: list[Sub] = []
    for item in data["subqueries"]:
        if not isinstance(item, dict):
            continue
        intent = _clip(item.get("intent"), 20).lower()
        if intent not in ("benchmark", "definition", "other"):
            intent = "other"
        year = _clip(item.get("year"), 10).lower()
        if year != "all" and not re.fullmatch(r"(?:19|20)\d{2}", year):
            year = ""
        text = _clip(item.get("text"), 300)
        metric = _clip(item.get("metric"), 120)
        if not text and not metric:
            continue
        subs.append(Sub(intent=intent, text=text or metric, metrics=[metric] if metric else [],
                        band=_clip(item.get("band"), 60), segment=_clip(item.get("segment"), 60), year=year))
        if len(subs) == MAX_SUBQUERIES:
            break
    if not subs:
        return None
    rest = data.get("rest_of_question")
    return subs, _clip(rest, 600) if isinstance(rest, str) else ""


def run_split(question: str, canonical_names: list[str], model: str, client_factory=None) -> SplitResult:
    """One small model call. Any failure returns a SplitResult with `error`
    set and whatever real usage was spent; it never raises."""
    import importlib.util
    if importlib.util.find_spec("anthropic") is None or not os.environ.get("ANTHROPIC_API_KEY"):
        return SplitResult(error="no_key")
    try:
        if client_factory is None:
            from .agent import _get_client as client_factory
        resp = client_factory().messages.create(
            model=model, max_tokens=SPLIT_MAX_TOKENS, system=SPLIT_SYSTEM,
            messages=[{"role": "user", "content": (
                "Metric list: " + "; ".join(canonical_names) + "\n\nQuestion: " + question)}],
            timeout=SPLIT_TIMEOUT_SECONDS)
    except Exception:
        _log.exception("benchmark pre-step split call failed (model=%s)", model)
        return SplitResult(error="call_failed")
    from .pricing import compute_cost
    u = getattr(resp, "usage", None)
    in_tok = getattr(u, "input_tokens", 0) or 0
    out_tok = getattr(u, "output_tokens", 0) or 0
    cost = compute_cost(model, in_tok, out_tok)
    text = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
    parsed = parse_split(text)
    if parsed is None:
        _log.warning("benchmark pre-step split returned unusable output (model=%s)", model)
        return SplitResult(error="invalid_json", input_tokens=in_tok, output_tokens=out_tok, cost_usd=cost)
    return SplitResult(subs=parsed[0], rest=parsed[1], input_tokens=in_tok, output_tokens=out_tok, cost_usd=cost)


# --- step 3: budget --------------------------------------------------------------

def estimate_extra_usd(model: str, tier: str, settings: dict, n_subs: int, with_split: bool,
                       split_model: str = SPLIT_DEFAULT_MODEL) -> float:
    """What the pre-step adds to a turn, before it runs: the split call, plus
    for every sub-query after the first, a second retrieval's worth of prompt
    (full library cap at the per-source size, bounded by the shared budget)
    and its figures documents. Input tokens at the answer model's rate, 4
    characters a token. An estimate, used only to decide how many parts fit."""
    from .pricing import compute_cost
    extra = 0.0
    if with_split:
        extra += compute_cost(split_model, *SPLIT_EST_TOKENS)
    per_sub_chars = min(settings.get("global_chars", 16000),
                        settings.get("max_library", 8) * settings.get("source_chars", 1800))
    per_sub_chars += FIGURES_CHARS.get(tier, 9000)
    extra += max(0, n_subs - 1) * compute_cost(model, per_sub_chars // 4, 0)
    # The first sub-query still adds its figures documents to the base prompt.
    extra += compute_cost(model, FIGURES_CHARS.get(tier, 9000) // 4, 0)
    return extra


# --- step 4: lookup and formatting -----------------------------------------------

def _row_line(r: dict) -> str:
    stat = ("planning heuristic" if fg.is_rule_of_thumb(r) else
            fg.STAT_NOT_PRINTED_TEXT if fg.statistic_not_printed(r) else (r["statistic"] or "statistic not stated"))
    parts = [r["band"] or "no band", r["band_basis"] or "basis not stated", r["segment"] or "all segments", stat]
    if r["denominator"]:
        parts.append(f"per {r['denominator']}")
    parts.append(f"value {r['value']}{' ' + r['unit'] if r['unit'] else ''}")
    if r["n"]:
        parts.append(f"n={r['n']}")
    if r["page"]:
        parts.append(f"page {r['page']}")
    if r["data_period"]:
        parts.append(f"period {r['data_period']}")
    if r.get("also_printed_in"):
        parts.append("also printed in " + "; ".join(r["also_printed_in"]) + " (one source, not two)")
    if r.get("cited_source"):
        parts.append(f"republished: this report cites {r['cited_source']} as its source (count it with that source)")
    kind = fg.row_table_kind(r)
    if kind in ("headcount_count", "headcount_share", "margin"):  # spend rows (the bulk) carry no tag: keeps the character budget
        parts.insert(0, "table: " + fg.TABLE_KIND_LABELS[kind])
    tag = f"match: {r['match']}"
    if r.get("basis_group") in ("revenue", "arr"):
        parts.insert(0, "basis group: " + fg.BASIS_LABELS[r["basis_group"]] + (" (OTHER BASIS)" if r.get("other_basis") else ""))
    if r["gaps"]:
        tag += " (" + "; ".join(r["gaps"]) + ")"
    from . import figure_tokens as _ft
    return _ft.prefix(r) + " | ".join(parts) + " | " + tag


def _row_identity(r: dict) -> tuple:
    return (r["report_slug"], _norm(r["source"]), _norm(r["report"]), _norm(r["report_year"]))


def _doc_title(r: dict) -> str:
    """The report's display name alone when it has one, else "<Source>, <Report> (<year>)"; built only from the
    row's own fields (figures.report_cite_name)."""
    return fg.report_cite_name(r)


def _figure_docs(rows: list[dict], budget: int, reports: dict, included: set | None = None) -> tuple[list[dict], int]:
    """One Citations-API document per report, rows in match order, inside a
    character budget. Returns (docs, rows_left_out). Left-out rows are named in
    the last document, never dropped silently. `included` (if given) receives the
    figure_key of every row that made it into a document.

    A document's title comes only from its own rows: rows are grouped by report_slug AND the
    source, report and year each row prints. A file whose rows print a different publisher than
    the file's first row (the loader notes "source differs across rows") therefore gets a
    document of its own, titled by what those rows print, and no link (the link belongs to the
    report record, which is a different report): such rows are cited by name."""
    by_report: dict[tuple, list[dict]] = {}
    for r in rows:
        by_report.setdefault(_row_identity(r), []).append(r)
    docs: list[dict] = []
    used = 0
    left_out = 0
    for ident, grp in by_report.items():
        slug = ident[0]
        head = grp[0]
        lines = [FIGURES_HEADER, f"Metric: {', '.join(sorted({g['metric'] for g in grp}))}"]
        kept = 0
        kept_keys: list = []
        for g in grp:
            line = _row_line(g)
            if used + sum(len(x) for x in lines) + len(line) > budget and kept:
                break
            lines.append(line)
            kept_keys.append((g["report_slug"], g["figure_key"]))
            if included is not None:
                included.add((g["report_slug"], g["figure_key"]))
            kept += 1
        left_out += len(grp) - kept
        if len(grp) > kept:
            lines.append(f"({len(grp) - kept} more figures in this report matched and were left out for length.)")
        rep = reports.get(slug, {})
        # Titled "<Source>, <Report> (<year>)" so the model names the publisher in its own
        # sentences. The citation carries `figures` (the Go deeper line keys off it, not the title).
        title = _doc_title(head)
        link = head["link"]
        # The rows print a different publisher or report than the report record they are stored under.
        # The record's link would send the reader to the wrong report, so it is not used.
        if rep and (_norm(rep.get("source")) != ident[1] or _norm(rep.get("report")) != ident[2]):
            link = ""
            lines.insert(1, f"These rows print {title} but are stored with {rep.get('source', '')}, {rep.get('report', '')}. "
                            "Cite the publisher and report these rows print.")
        if not link:
            lines.insert(1, "No link on file for this report. Cite it by name.")
        body = "\n".join(lines)
        used += len(body)
        sent = {"title": title, "url": link, "type": "library", "figures": True, "identity": list(ident),
                "label": fg.report_cite_label(dict(head, link=link))}
        if rep.get("article_id") and link:
            sent["article_id"] = rep["article_id"]
        docs.append({"title": title, "body": body, "sent": sent, "rows": kept, "keys": kept_keys})
        if used >= budget:
            rest = [g for k2, g2 in list(by_report.items())[len(docs):] for g in g2]
            left_out += len(rest)
            break
    return docs, left_out


def _card_docs(lib, metrics: list[str], budget: int) -> list[dict]:
    out = []
    used = 0
    for m in metrics:
        d = fg.metric_definition(lib, m)
        for item in d.get("metrics", []):
            card = item.get("card")
            if not card or used >= budget:
                continue
            text = card["text"] or card["summary"]
            body = text[: max(0, budget - used)]
            if len(text) > len(body):
                body += "\n(The card continues; the rest was left out for length.)"
            used += len(body)
            title = f"{item['canonical_metric']}{CARD_SUFFIX}"
            # The registry's card URL is the card's own page; failing that, the
            # digest article's URL without its ?digest= parameter.
            url = (item.get("card_url") or "").strip() or fg.strip_digest_param(card["url"])
            sent = {"title": title, "url": url, "type": "library", "article_id": card["article_id"]}
            out.append({"title": title, "body": body, "sent": sent})
    return out


def _window_args(sub: Sub) -> dict:
    """find_figures arguments for an over-time lookup: the recent window by default, every
    edition for "historically" / "all editions", editions from a year for "since 2015"."""
    if sub.history == "full":
        return {}
    if sub.history.isdigit():
        return {"from_year": int(sub.history)}
    return {"recent_window": True}


# Rows kept for each basis group (revenue, ARR, basis not stated) before the cap fills the rest. A cap
# that binds on a part where revenue-basis rows outnumber ARR-basis rows ten to one used to leave one ARR row.
BASIS_RESERVE = 6


MIX_UNIT_MAX = 12      # function rows kept together for one report edition, band and period
MIX_UNITS_MAX = 3      # publishers whose mix is kept whole in one part


def _original_anchor(rows: list[dict], share: list[int], a: dict):
    """Index of an original publisher's share row that `a` (a republisher's row) reprints: no cited_source of its
    own, the same band and data period, and `a`'s cited_source names its source and year. None when
    `a` is not a reprint or the original's rows were not among the candidates."""
    cs = _norm(a.get("cited_source"))
    if not cs:
        return None
    for j in share:
        r = rows[j]
        if r.get("cited_source") or r["report_slug"] == a["report_slug"]:
            continue
        if (fg._band_key(r["band"]), fg.period_year(r["data_period"])) != (fg._band_key(a["band"]), fg.period_year(a["data_period"])):
            continue            # the statistic may differ: a reprint says "share" where the original says "mean"
        if _norm(r["source"]) and _norm(r["source"]) in cs and str(r.get("report_year") or "") in cs:
            return j
    return None


def mix_units(rows: list[dict]) -> list[list[int]]:
    """Index lists, one per publisher: the headcount-share rows (a function's percent of headcount, never a
    total or a sum row) of that publisher's newest edition, from the one report, band, data period and statistic
    its best-ranked share row sits in. Rows are best first, so the anchor is the closest match."""
    share = [i for i, r in enumerate(rows) if fg.row_table_kind(r) == "headcount_share"
             and not fg.is_total_fte_row(r) and fg.mix_function_ok(r)]
    newest: dict[str, int] = {}
    for i in share:
        pub, yr = fg._edition_key(rows[i])
        newest[pub] = max(newest.get(pub, -1), yr)
    units: list[list[int]] = []
    seen_pub: set = set()
    for i in share:
        pub, yr = fg._edition_key(rows[i])
        if pub in seen_pub or yr != newest[pub]:
            continue
        seen_pub.add(pub)
        a = rows[i]
        # A republisher's mix (cited_source set) gives way to the original's own rows for the same band and
        # period when the original is among the candidates: the original is cited, the reprint is not sent.
        orig = _original_anchor(rows, share, a)
        if orig is not None:
            a = rows[orig]
        key = (a["report_slug"], fg._band_key(a["band"]), fg.period_year(a["data_period"]), _norm(a["statistic"]))
        unit, funcs = [], set()
        for j in share:
            r = rows[j]
            if (r["report_slug"], fg._band_key(r["band"]), fg.period_year(r["data_period"]), _norm(r["statistic"])) != key:
                continue
            fk = fg.function_key(fg.share_function(r))
            if fk in funcs:
                continue
            funcs.add(fk)
            unit.append(j)
            if len(unit) >= MIX_UNIT_MAX:
                break
        if orig is not None:
            # A function only the reprint prints is kept too, so the table can say the original does not print it.
            rep = rows[i]
            for j in share:
                r = rows[j]
                if len(unit) >= MIX_UNIT_MAX:
                    break
                if r["report_slug"] != rep["report_slug"] or j in unit:
                    continue
                if (fg._band_key(r["band"]), fg.period_year(r["data_period"]), _norm(r["statistic"])) != \
                        (fg._band_key(rep["band"]), fg.period_year(rep["data_period"]), _norm(rep["statistic"])):
                    continue
                fk = fg.function_key(fg.share_function(r))
                if fk not in funcs:
                    funcs.add(fk)
                    unit.append(j)
        if not unit or unit in units:
            continue
        units.append(unit)
        if len(units) >= MIX_UNITS_MAX:
            break
    return units


LINE_FLOOR_MAX = 6      # rows the expense-line floor may add to one part, inside the part's own cap


def _band_fit(r: dict, ask: dict | None) -> tuple:
    """How close a row's printed band is to the asked size: (match rank, gap, minus overlap). Equal keys are a tie:
    an ask that straddles two printed bands ($20M-$30M between $10M-$25M and $25M-$50M) is as close to both."""
    rank = fg._MATCH_RANK.get(r.get("match"), 9)
    b = fg.parse_band(r.get("band")) if ask else None
    if not b or not ask or b["kind"] != ask["kind"]:
        return (rank, 0.0, 0.0)
    lo, hi = max(b["lo"], ask["lo"]), min(b["hi"], ask["hi"])
    return (rank, max(lo - hi, 0.0), -max(hi - lo, 0.0))


def _floor_fit(r: dict, ask: dict | None) -> tuple:
    """Floor ordering across publishers: (match rank, gap to the asked size, band width). Unlike `_band_fit` it does
    not prefer overlap, which ranks a very wide band that merely contains the ask ("<$100M") ahead of a narrow band
    that straddles it ($25M-$50M). Equal keys tie, as in `_band_fit`."""
    rank, gap, _ = _band_fit(r, ask)
    b = fg.parse_band(r.get("band")) if ask else None
    width = (b["hi"] - b["lo"]) if b and b["kind"] == ask["kind"] and b["hi"] != float("inf") else 1e18
    return (rank, gap, width)


def _line_floor(rows: list[dict], chosen: list[int], newest_ed: dict, band: str) -> list[int]:
    """Indexes to add so every publisher's newest edition shows each expense line it prints (S&M, R&D, G&A, sales,
    marketing...) at its closest band, not only the one row the publisher floor kept. The publisher floor
    alone kept KeyBanc/Sapphire 2025's G&A $10M-$25M row and cut its S&M $25M-$50M row. A line already shown for the
    publisher is left alone. Only rows of the one expense-line mapping the spend table uses (`expense_line_of`)."""
    ask = fg.parse_band(band) if band else None
    have: dict[tuple, list[int]] = {}
    left: dict[tuple, list[int]] = {}
    for i, r in enumerate(rows):
        try:
            line = fg.expense_line_of(r["metric"], r.get("denominator", ""), r.get("unit", ""))
        except KeyError:
            continue
        if not line or fg._year_num(r.get("report_year")) != newest_ed.get(_norm(r["source"])):
            continue
        (have if i in chosen else left).setdefault((_norm(r["source"]), line), []).append(i)
    add: list[int] = []
    for k, idx in left.items():
        mine = have.get(k, [])
        best = min(_band_fit(rows[i], ask) for i in idx + mine)
        if mine and min(_band_fit(rows[i], ask) for i in mine) == best and not ask:
            continue                                 # without an asked size there is no tie to keep
        room = 2 - len(mine)                         # at most two rows of one line for one publisher (a tie)
        if room <= 0:
            continue
        # A shown row at a worse band than a stored one is not "the closest": the closest is added beside it.
        add += [(bool(mine), i) for i in idx if _band_fit(rows[i], ask) == best][:room]
    # The slots go to the closest band to the asked size first, across publishers and lines; then a line the
    # publisher has no row for at all before a second, tied neighbour of a line it already shows; then newest edition.
    add.sort(key=lambda t: (_floor_fit(rows[t[1]], ask), t[0], -fg._year_num(rows[t[1]].get("report_year")), t[1]))
    return [i for _, i in add[:LINE_FLOOR_MAX]]


def _report_round_robin(rows: list[dict]) -> list[int]:
    """Indices of rows already sorted best first, taken by report in turns INSIDE each tier: a tier is a run of rows
    with the same basis rank, match and band context (the first three parts of the sort key, so a tier is always
    contiguous). Inside a tier the best row of each report goes first (reports in the order of their best row), then
    the next best of each, until the tier is listed; only then does the next tier start. So an exact-band row is never
    displaced by an adjacent or far-band row because its report has had a turn, and a one-report tier, or a one-report
    list, comes back in its own order."""
    out: list[int] = []
    start = 0
    n = len(rows)

    def tier(r: dict) -> tuple:
        return (r.get("basis_rank", 0), r.get("match"), bool(r.get("band_context", False)))

    while start < n:
        end = start + 1
        while end < n and tier(rows[end]) == tier(rows[start]):
            end += 1
        per: dict = {}
        for i in range(start, end):
            per.setdefault(rows[i].get("report_slug") or rows[i].get("report"), []).append(i)
        lists = list(per.values())
        for rnd in range(max(len(v) for v in lists)):
            out += [v[rnd] for v in lists if rnd < len(v)]
        start = end
    return out




def ai_spread_units(rows: list[dict]) -> list[list[int]]:
    """Indexes of each same-report AI split, grouped by report, metric, band and statistic: only a group that prints
    two or more AI roles (core, supporting, none) is a split. Its all-company row of the same cell rides with it.
    Newest report first, at most AI_SPREAD_MAX_REPORTS reports and AI_SPREAD_UNITS_PER_REPORT cells each."""
    from . import ai_spread as sp
    return sp.split_units(rows)       # AI_SPREAD_MAX_REPORTS reports, AI_SPREAD_UNITS_PER_REPORT cells each (ai_spread.py)


ASKED_MAX_REPORTS = 6


def asked_units(rows: list[dict]) -> list[list[int]]:
    """Indexes of the rows that are a group the question named (fg.mark_asked_population), as one unit per report, metric,
    period, statistic and band, newest report first, at most ASKED_MAX_REPORTS reports. Empty when nothing was asked."""
    units: dict[tuple, list[int]] = {}
    for i, r in enumerate(rows):
        if not r.get("asked_pop"):
            continue
        key = (r.get("report_slug"), (r.get("std") or {}).get("metric") or _norm(r.get("metric")), _norm(r.get("data_period")),
               fg.stat_of(r), _norm(r.get("band")))
        units.setdefault(key, []).append(i)
    ordered = sorted(units.items(), key=lambda kv: (-fg._year_num(rows[kv[1][0]].get("report_year")), kv[1][0]))
    reports: list = []
    out: list[list[int]] = []
    for key, idx in ordered:
        if key[0] not in reports:
            if len(reports) >= ASKED_MAX_REPORTS:
                continue
            reports.append(key[0])
        out.append(idx)
    return out


def pick_rows(rows: list[dict], cap: int, band: str = "") -> list[dict]:
    """At most `cap` rows from rows already sorted best first (basis group, match, band,
    sample, newest year). Before the rest is filled, the best row of every publisher and of
    every basis group is kept, then up to BASIS_RESERVE rows of each basis group, so a cap never
    drops a publisher or one basis. The result keeps the sorted order."""
    if len(rows) <= cap:
        return rows
    chosen: list[int] = []
    # Total headcount first: one row per publisher edition (newest first), the median-ranked, all-segments
    # row of it, so a part full of function-mix rows never crowds the total out. At most half the cap.
    best: dict[tuple, int] = {}
    for i, r in enumerate(rows):
        if fg.is_total_fte_row(r):
            ed = (_norm(r["source"]), _norm(r["report"]), _norm(r["report_year"]))
            if ed not in best or (_norm(r["segment"]) in ("all", "") and _norm(rows[best[ed]]["segment"]) not in ("all", "")):
                best[ed] = i
    reserved = sorted(best.values(), key=lambda i: (-fg._year_num(rows[i].get("report_year")), i))[:max(cap // 2, 1)]
    chosen += reserved
    # A headcount mix is one unit: every function row of the anchor report, edition, band and period is kept
    # together and counts against the cap once (a unit adds its extra rows to the cap, it does not compete for it).
    extra = 0
    for unit in mix_units(rows):
        new = [i for i in unit if i not in chosen]
        if not new:
            continue
        chosen += new
        extra += max(len(new) - 1, 0)
    cap = cap + extra
    # An AI split a report prints (AI-native next to adopted-AI or non-AI for one metric and band) is kept together,
    # like a mix: the spread is the answer, and a cap must never keep one side of it. Only reached when the question
    # named an AI group (apply_population leaves AI-role rows out otherwise).
    for unit in ai_spread_units(rows):
        new = [i for i in unit if i not in chosen]
        chosen += new
        cap += len(new)
    # A population the question named (VC-backed, bootstrapped, sales-led, per-seat ...): every row that is the group asked
    # about is kept, a report's groups for one metric, period, statistic and band together, so a comparison never loses one
    # side to the cap and all-company rows fill what is left. Newest reports first, at most ASKED_MAX_REPORTS reports.
    for unit in asked_units(rows):
        new = [i for i in unit if i not in chosen]
        chosen += new
        cap += len(new)
    # The publisher floor: the best-ranked row (rows are sorted best first, newest data period first) of each
    # publisher's NEWEST edition inside the rows given. Older editions of a publisher never take a floor slot.
    newest_ed: dict[str, int] = {}
    for r in rows:
        src = _norm(r["source"])
        newest_ed[src] = max(newest_ed.get(src, -1), fg._year_num(r.get("report_year")))
    floor: list[int] = []
    seen_src: set = set()
    seen_basis: set = set()
    for i, r in enumerate(rows):
        src, basis = _norm(r["source"]), r.get("basis_group") or ""
        if i in chosen:
            seen_src.add(src)
            continue
        if fg._year_num(r.get("report_year")) != newest_ed[src]:
            continue
        if src not in seen_src or (basis and basis not in seen_basis):
            seen_src.add(src)
            if basis:
                seen_basis.add(basis)
            floor.append(i)
    # If the floor alone would overfill the cap, newer editions keep their slot and older ones are cut first.
    floor.sort(key=lambda i: (-fg._year_num(rows[i].get("report_year")), i))
    chosen += floor[:max(cap - len(chosen), 0)]
    # The expense-line floor: inside the same cap, never past it. Newer editions and the closest band first.
    chosen += [i for i in _line_floor(rows, chosen, newest_ed, band) if i not in chosen][:max(cap - len(chosen), 0)]
    order = _report_round_robin(rows)
    per_basis: dict[str, int] = {}
    for i in chosen:
        b = rows[i].get("basis_group") or ""
        per_basis[b] = per_basis.get(b, 0) + 1
    for i in order:
        r = rows[i]
        b = r.get("basis_group") or ""
        if b and i not in chosen and per_basis.get(b, 0) < BASIS_RESERVE:
            chosen.append(i)
            per_basis[b] = per_basis.get(b, 0) + 1
    chosen = chosen[:cap]
    for i in order:
        if len(chosen) >= cap:
            break
        if i not in chosen:
            chosen.append(i)
    return [rows[i] for i in sorted(chosen)]


# Rows of each kind the org-structure and spend-profile tables hold. The model writes the tables, so every row sent is
# a row it writes: on id 53 the four tables held 5 + 12 + 12 + 3 rows and the answer hit the 2,500-token ceiling.
# The choice is made here, in code, before the model sees the rows; rows not sent are named in the closing line.
SPEND_ROWS_PER_LINE = 2


def _spend_rank(r: dict, ask: dict | None = None) -> tuple:
    b = fg.parse_band(r.get("band"))
    width = (b["hi"] - b["lo"]) if b and b["hi"] != float("inf") else 1e18
    if ask and b and b["kind"] == ask["kind"]:
        _, gap, ov = _band_fit(r, ask)         # gap then overlap: a band that straddles the ask ties its other neighbour
        width = (gap, ov)
    else:
        width = (0.0, width)
    stat = fg.statistic_rank(fg.stat_of(r))
    if _norm(r.get("statistic")) in ("other", "target", "targets", "benchmark target"):
        stat = 6                                        # a target or other printed figure ranks after every measured statistic
    try:
        fk = (0, int(r.get("figure_key")))
    except (TypeError, ValueError):
        fk = (1, str(r.get("figure_key")))
    return (fg._MATCH_RANK[r["match"]], bool(r.get("band_context")), width, fg.is_estimate(r), stat, -fg.period_year(r.get("data_period")),
            -fg._year_num(r.get("report_year")), r["source"], fk)


def shape_for_tables(rows: list[dict], band: str = "") -> tuple[set, list[dict]]:
    """(ids of the rows to keep, rows dropped) for a turn that writes the org-structure and spend-profile tables.
    Headcount mix: one edition per publisher, the newest, at its newest data period (never two editions in one
    column). Spend: at most SPEND_ROWS_PER_LINE rows per line item, one per publisher first, the closest band
    first (exact before adjacent, a band that fits the asked size before a wider one), newest period first.
    Headcount counts and margins are kept as they are. Nothing is changed in a row."""
    keep = {id(r) for r in rows}
    drop: list[dict] = []
    ask = fg.parse_band(band) if band else None
    share = [r for r in rows if fg.row_table_kind(r) == "headcount_share"]
    newest: dict[str, int] = {}
    for r in share:
        pub = fg._edition_key(r)[0]
        newest[pub] = max(newest.get(pub, -1), fg._edition_key(r)[1])
    latest_period: dict[tuple, int] = {}
    for r in share:
        k = fg._edition_key(r)
        if k[1] == newest[k[0]]:
            latest_period[k] = max(latest_period.get(k, -1), fg.period_year(r.get("data_period")))
    for r in share:
        k = fg._edition_key(r)
        if k[1] != newest[k[0]] or fg.period_year(r.get("data_period")) != latest_period.get(k, -1):
            keep.discard(id(r))
            drop.append(r)
    by_line: dict[tuple, list[dict]] = {}
    for r in rows:
        if fg.row_table_kind(r) == "spend_share":
            by_line.setdefault(_item_key(r), []).append(r)
    for grp in by_line.values():
        grp.sort(key=lambda r: _spend_rank(r, ask))
        chosen: list[dict] = []
        pubs: set = set()
        for r in grp:                                   # one row per publisher first
            pub = _norm(r.get("series") or r["source"])
            if pub not in pubs and len(chosen) < SPEND_ROWS_PER_LINE:
                pubs.add(pub)
                chosen.append(r)
        for r in grp:
            if len(chosen) >= SPEND_ROWS_PER_LINE:
                break
            if r not in chosen:
                chosen.append(r)
        # One extra slot for a closest-band row of a publisher not yet shown, when its edition is newer than the
        # oldest chosen one: exact-before-adjacent ranking alone let older exact bands crowd it out.
        oldest_yr = min((fg._year_num(c.get("report_year")) for c in chosen), default=99999)
        for r in grp:
            pub = _norm(r.get("series") or r["source"])
            if (r not in chosen and r["match"] == "adjacent_band" and pub not in pubs
                    and fg._year_num(r.get("report_year")) > oldest_yr):
                chosen.append(r)
                break
        # An ask between two printed bands is as close to both: a chosen adjacent row keeps the same publisher
        # edition's tied neighbour (at most 2 extra rows a line), so both render, each labelled adjacent.
        if ask:
            for c in list(chosen):
                if c["match"] != "adjacent_band":
                    continue
                for r in grp:
                    if (r not in chosen and r["match"] == "adjacent_band" and _norm(r["source"]) == _norm(c["source"])
                            and r.get("report_year") == c.get("report_year") and _band_fit(r, ask) == _band_fit(c, ask)
                            and len(chosen) < SPEND_ROWS_PER_LINE + 2):
                        chosen.append(r)
        for r in grp:
            if r not in chosen:
                keep.discard(id(r))
                drop.append(r)
    return keep, drop


def allocate_caps(subs: list[Sub]) -> dict[int, int]:
    """Row cap per part: each part up to PART_ROWS_CAP, all parts together up to TURN_ROWS_CAP.
    A part that needs less than its share leaves the rest to the others."""
    need = {id(s): min(len(s.candidates), PART_ROWS_CAP) for s in subs}
    caps: dict[int, int] = {}
    left, pending = TURN_ROWS_CAP, [s for s in subs if need[id(s)]]
    while pending:
        share = left // len(pending)
        small = [s for s in pending if need[id(s)] <= share]
        if not small:
            for s in pending:
                caps[id(s)] = share
            break
        for s in small:
            caps[id(s)] = need[id(s)]
            left -= need[id(s)]
            pending.remove(s)
    return caps


def hit_allowance(sub: Sub, max_library: int) -> int:
    """Library articles one part of a split turn may send. A part with stored figure rows gets half the
    tier's per-part count (the numbers come from the figures, the articles add context); a part with
    none, such as the rest-of-question part, gets the full count. Never fewer than one."""
    return max(max_library if not sub.rows else max_library // 2, 1)


def lookup(lib, sub: Sub, tier: str, reports: dict, *, over_time: bool = False,
           include_illustrative: bool = False, row_cap: int | None = None) -> None:
    """Gather and build one part on its own (a single lookup). plan_turn gathers every part
    first, shares the turn's row cap between them, then builds."""
    gather(lib, sub, over_time=over_time, include_illustrative=include_illustrative)
    build(lib, sub, tier, reports, row_cap if row_cap is not None else PART_ROWS_CAP)


def metric_segment(lib, metric: str, sub: Sub, segment: str, include_illustrative: bool = False) -> str:
    """The segment to search THIS metric with: the sub-question's segment only when this metric's own stored rows
    print it. A segment some other metric prints ("Enterprise" on a gross-margin row) narrows a headcount lookup
    to nothing and flags every report without it "different segment". gather() and the shift lookup both use this,
    so the figures sent and the shifts computed come from the same rows."""
    if not segment:
        return ""
    probe = fg.find_figures(lib, metric, band=sub.band or None, all_editions=True, limit=SHIFT_FETCH_LIMIT,
                            include_illustrative=include_illustrative, basis_hint=sub.text)
    return segment if any(_norm(r["segment"]) == _norm(segment) for r in probe["rows"]) else ""


def _pair_variants(question: str) -> list[str] | None:
    """The forms the whole question names, when it names new customer AND expansion: every part is looked up with both, so a
    split part worded for one form still brings the other form's rows (the pair chart needs both from one report)."""
    v = fg.detect_variants(question or "")
    return v if {"new_customer", "expansion"} <= set(v) else None


def gather(lib, sub: Sub, *, over_time: bool = False, include_illustrative: bool = False,
           variants: list[str] | None = None) -> None:
    """Find the rows for one part (sub.candidates, best first) and the notes. Reads only."""
    names = list(sub.metrics)
    rows: list[dict] = []
    seen_keys: set = set()
    # "SaaS", "B2B SaaS", "software" and "company" are not segments (every report is SaaS), and a
    # segment no stored figure prints narrows to nothing: search without it.
    segment = fg.usable_segment(lib, sub.segment)
    if sub.segment and not segment:
        sub.segment_dropped = sub.segment
    all_ed = sub.year == "all" or over_time or bool(sub.history)
    for m in names:
        seg_m = metric_segment(lib, m, sub, segment, include_illustrative)
        if sub.segment and not seg_m:
            sub.segment_dropped = sub.segment
            sub.notes.append(f"Segment not used by the data: {sub.segment}. The figures below are not narrowed to it.")
        res = fg.find_figures(lib, m, band=sub.band or None, segment=seg_m or None,
                              year=(sub.year if sub.year not in ("", "all") else None),
                              all_editions=all_ed, limit=FIGURE_FETCH_LIMIT,
                              include_illustrative=include_illustrative, basis_hint=sub.text,
                              default_window=not all_ed, period_window=not all_ed and not sub.year,
                              population_text=sub.text, variants=variants, scope_asked_segments=True,
                              **(_window_args(sub) if all_ed else {}))
        pop = res.get("population_left_out") or {}
        for lab, n in (pop.get("counts") or {}).items():
            sub.population_left_out[lab] = sub.population_left_out.get(lab, 0) + n
        for lab in res.get("asked_missing") or []:
            if lab not in sub.asked_missing:
                sub.asked_missing.append(lab)
                sub.notes.append(f"No report in this window prints {m} for {lab}. Say that in one plain sentence. Never answer "
                                 f"for {lab} with an all-company figure, and never present one as that group's figure.")
        sub.std_duplicates += res.get("std_duplicates", 0)
        sub.long_run_left_out += res.get("long_run_left_out", 0)
        pw = res.get("period_window")
        if pw:
            sub.window_left_out += pw["left_out"]
            sub.window_from = pw["kept_from"] if not sub.window_from else min(sub.window_from, pw["kept_from"])
            sub.window_widened = sub.window_widened or pw["widened"]
            sub.window_grace += [g for g in pw.get("grace_reports", []) if g not in sub.window_grace]
        sub.fetch_cut += max(res["total_matching"] - res["returned"], 0)
        sub.illustrative_ids |= set(res.get("illustrative_ids", ()))
        sub.illustrative_left_out = len(sub.illustrative_ids)
        sub.notes += res["notes"]
        _dk = {(x.get("report_slug"), x.get("figure_key")) for x in sub.distribution_rows}
        sub.distribution_rows += [x for x in (res.get("distribution_rows") or []) if (x.get("report_slug"), x.get("figure_key")) not in _dk]
        if not res["rows"]:
            sub.notes.append(f"No stored figure was found for the metric labelled '{m}'"
                             + (f" at {sub.band}" if sub.band else "")
                             + ". That label is internal: never quote it. Describe the metric in plain words, say "
                               "plainly that no figure is on file for it, and do not estimate it.")
        for r in res["rows"]:
            key = (r["report_slug"], r["figure_key"])
            if key not in seen_keys:
                seen_keys.add(key)
                r["segment_asked"] = bool(seg_m)      # read by table_render: with a segment asked, no row ranks by segment
                rows.append(r)
    # One window for the whole part: each metric's call windows on its OWN newest year, so a metric printed only by old
    # reports ("Annual Net Dollar Retention": KeyBanc 2021, OpenView 2022) kept its old rows (ask_questions id 109).
    if rows and not all_ed and not sub.year:
        wb = fg.period_window_bounds(rows)
        if wb:
            sub.shift_window = (wb["kept_from"], wb["anchor"])      # the shift lines follow this same window
        rows, pw = fg.apply_period_window(rows)
        if pw:
            sub.window_left_out += pw["left_out"]
            sub.window_from = pw["kept_from"]
            sub.window_widened = sub.window_widened or pw["widened"]
            sub.window_grace = list(pw.get("grace_reports", []))
    # Closest match first, then newest edition first across ALL the sub-query's metrics. Always
    # newest first, change over time included: oldest first let a long run of old editions use up
    # the cap and the character budget before the newest ones (the 2025 rows never reached the model).
    wants = fg.statistic_wants(sub.text)
    fg.mark_period_gap(rows)
    rows.sort(key=lambda r: (r.get("basis_rank", 0), fg._MATCH_RANK[r["match"]], r.get("band_context", False),
                             fg.is_estimate(r),      # an actual before a plan or expectation
                             r.get("period_gap", 0), fg.statistic_rank(fg.stat_of(r), wants),
                             -fg.period_year(r.get("data_period")), fg._has_sample_size(r),
                             -fg._year_num(r.get("report_year")), r["source"]))
    # Noise rule: exact and adjacent-band rows are always sent. Less-close rows (another
    # segment, statistic, basis or a related metric) are sent only when nothing closer
    # exists, at most RELATED_CAP, and the notes say so.
    close = [r for r in rows if r["match"] in CLOSE_MATCHES]
    if close and len(close) < len(rows):
        sub.also_stored += [r for r in rows if r["match"] not in CLOSE_MATCHES]
        sub.notes.append(f"{len(rows) - len(close)} less-close stored figures (another segment, statistic, "
                         "basis or a related metric) were not sent because closer matches exist.")
        rows = close
    elif rows and not close:
        sub.notes.append("There is no exact or adjacent-band match for this. The figures below are the closest stored "
                         "ones, each labelled with how it differs. Say plainly that there is no exact match.")
        cap = RELATED_METRIC_CAP if all(r["match"] == "related_metric" for r in rows) else RELATED_CAP
        if len(rows) > cap:
            sub.notes.append(f"{len(rows) - cap} further less-close figures were not sent.")
            sub.also_stored += rows[cap:]
            rows = rows[:cap]
    sub.candidates = rows



# --- line-item status: shown, left out, or not printed -----------------------------------

STATUS_CAP = 16


def _item_key(r: dict) -> tuple:
    """The line item a row is: an expense function (S&M, R&D, ...) or the metric's name family."""
    line = fg.expense_line_of(r["metric"], r["denominator"], r["unit"])
    return ("line", line) if line else ("name", fg.name_key(r["metric"]) or frozenset({_norm(r["metric"])}))


def status_notes(candidates: list[dict], also_stored: list[dict], sent: set) -> list[str]:
    """For each report and line item in a part, one of three states, so the answer's table cells
    can say the true thing: shown (a row was sent), left out (stored rows exist but were cut by the
    row cap, the document length or the less-close filter) or not printed (no stored row for that
    report, line item and size). Only the left-out and not-printed cells are listed; a part where
    every cell is shown adds nothing. A cell says only "left out" or "not printed": counts and the
    detail are never written inside a table (the turn's record carries them, see left_out_line)."""
    reports: dict[str, str] = {}
    items: dict[tuple, str] = {}
    stored: dict[tuple, int] = {}
    shown: dict[tuple, int] = {}
    for r in list(candidates) + list(also_stored):
        slug = r["report_slug"]
        reports.setdefault(slug, _doc_title(r))
        k = _item_key(r)
        items.setdefault(k, r["metric"])
        stored[(slug, k)] = stored.get((slug, k), 0) + 1
        if (slug, r["figure_key"]) in sent:
            shown[(slug, k)] = shown.get((slug, k), 0) + 1
    if len(items) < 2 and len(reports) < 2:
        return []
    cells = []
    for slug, title in reports.items():
        for k, label in items.items():
            n, sh = stored.get((slug, k), 0), shown.get((slug, k), 0)
            if sh:
                continue
            if n:
                cells.append(f"{label} / {title}: left out. Leave it out of every table (no row, and nothing written in a cell); "
                             "the closing line names it; never \"not printed\" for it.")
            else:
                cells.append(f"{label} / {title}: not printed (no stored row at this size).")
    if not cells:
        return []
    more = len(cells) - STATUS_CAP
    cells = cells[:STATUS_CAP] + ([f"({more} more cells in the same state, not listed.)"] if more > 0 else [])
    return ["Line-item status by report. A table cell or sentence follows this exactly; every line item and report not listed "
            "here was shown above:"] + ["  " + c for c in cells]


LEFT_OUT_LINE_REPORTS = 4


def _join_names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def older_fallback_note(rows: list[dict]) -> str:
    """Round 3, A9: the lookup note for rows marked older_fallback (no report inside the window prints the asked band)."""
    fb = [r for r in rows if r.get("older_fallback")]
    if not fb:
        return ""
    names = []
    for r in fb:
        n = f"{r.get('source') or ''} {r.get('report_year') or ''}".strip() + f" (data year {r.get('older_data_year')})"
        if n not in names:
            names.append(n)
    return ("OLDER DATA: no recent report prints the asked band, so these rows come from older editions and are labelled (older data, "
            "YEAR) in the table: " + "; ".join(names) + ". Write one sentence in the prose naming the report and its data year. Never use "
            "them in the first sentence (the bottom line) and never in a range.")


def stage_split_clause(subs: list, rows: list | None) -> str:
    """Round 12, G5a: the question asked for a company stage ("growth-stage", "Series B", "pre-IPO") and no sent row of the metric carries a
    stage value. One plain line, written by code, so the answer never recasts the stage ask as something else."""
    try:
        asked = fg.asked_populations(" ".join(getattr(s, "text", "") or "" for s in subs))
    except Exception:
        return ""
    if not any(d == "stage" for d, _ in asked):
        return ""
    if any((r.get("std") or {}).get("stage") for r in (rows or [])):
        return ""
    names = [m for s in subs for m in (getattr(s, "metrics", None) or [])]
    name = (names[0] if names else "this metric")
    shown = " ".join(w if (len(w) > 1 and w.isupper()) or "&" in w else w.lower() for w in name.split())
    return f"No report on file splits {shown} by company stage."


def older_data_clause(subs: list[Sub], shown_rows: list[dict] | None = None) -> str:
    """The short clause for rows a plain lookup left out: "Older data (before 2025) left out: 31 figures. Shown from older
    periods: the newest edition of Emergence 2025." (the second sentence only when the grace rule kept an older period of a
    series' newest edition), then "12 long-run scorecard figures left out." for multi-year scorecards. First windowed part
    only for the window. "" when nothing was left out (or history was asked, which turns the window off)."""
    main = next((s for s in subs if s.window_from and s.window_left_out), None)   # the first part that was windowed
    out: list[str] = []
    if main is not None:
        n = main.window_left_out
        out.append(f"Older data (before {main.window_from}) left out: {n} figure{'s' if n != 1 else ''}.")
        grace = list(main.window_grace)
        if shown_rows is not None:
            # Round 3, A7: the sentence names only reports that have a row in what the answer shows. The grace rule keeps an
            # older period at the window, but the cap or the picks can still drop that report's rows afterwards (turn 202).
            shown = set(fg.grace_report_names([], shown_rows, main.window_from))
            grace = [g for g in grace if g in shown]
        if grace:
            out.append(f"Shown from older periods: the newest edition of {_join_names(grace)}.")
    lr = sum(s.long_run_left_out for s in subs)
    if lr:
        out.append(f"{lr} long-run scorecard figure{'s' if lr != 1 else ''} left out.")
    return " ".join(out)


_OLDER_CLAUSE = re.compile(r"(Older data \(before (\d+)\) left out: )(\d+) figures?\.")


def apply_digest_editions(lib, ps: Prestep, question: str, lib_hits: list[dict], sub_hits: list[list[dict]]) -> tuple[list[dict], list[list[dict]]]:
    """Round 4, B2. On a figures turn that does not ask about change over time, leave out a digest of an older report edition when
    a newer edition of the same series has a digest on the same topic. Each drop is recorded in prestep_json."""
    if not ps.active or asks_about_past(question or ""):
        return lib_hits, sub_hits
    out_all, drops = fg.apply_digest_editions(lib, lib_hits)
    if not drops:
        return lib_hits, sub_hits
    ps.digest_edition_drops = drops
    ok = {h.get("id") for h in out_all}
    return out_all, [[h for h in hits if h.get("id") in ok] for hits in sub_hits]


def apply_digest_window(lib, ps: Prestep, lib_hits: list[dict], sub_hits: list[list[dict]]) -> tuple[list[dict], list[list[dict]]]:
    """On a turn where the figures layer ran, leave out a digest article whose report edition falls outside the turn's
    recency window (the first windowed part's window), the same way the figures were windowed. A digest that maps to no
    report stays in and is counted (ps.digests_unmapped). The count joins the "Older data" clause:
    "... left out: 77 figures and 2 digests." Returns the filtered (lib_hits, sub_hits)."""
    main = next((s for s in ps.subs if s.window_from and s.window_left_out), None)
    if not ps.active or main is None:
        return lib_hits, sub_hits
    keep = {r.get("report_slug") for s in ps.subs for r in (s.candidates or [])}
    out_all, info = fg.apply_digest_window(lib, lib_hits, main.window_from, keep)
    ps.digests_unmapped = info["unmapped"]
    if not info["left_out"]:
        return lib_hits, sub_hits
    ok = {h.get("id") for h in out_all}
    ps.digests_left_out = info["left_out"]
    sub_hits = [[h for h in hits if h.get("id") in ok] for hits in sub_hits]
    n = info["left_out"]
    word = f"{n} digest{'s' if n != 1 else ''}"
    if _OLDER_CLAUSE.search(ps.plan_text or ""):
        ps.plan_text = _OLDER_CLAUSE.sub(
            lambda m: f"{m.group(1)}{m.group(3)} figure{'s' if m.group(3) != '1' else ''} and {word}.", ps.plan_text, count=1)
    return out_all, sub_hits


def population_left_out_clause(subs: list[Sub], shown: dict | None = None) -> str:
    """The one short clause for rows the default-population rule left out (public, IPO, top-performer and other slices),
    summed over the turn's parts: "Public, IPO and top-performer figures left out: 74. Ask for them by name." "" when none."""
    total: dict[str, int] = {}
    for s in subs:
        for lab, n in s.population_left_out.items():
            total[lab] = total.get(lab, 0) + n
    for lab, n in (shown or {}).items():          # rows a drawn driver chart prints in "See the numbers" are not left out
        if lab in total:
            total[lab] = max(0, total[lab] - n)
    return fg.population_clause({k: v for k, v in total.items() if v})


def left_out_by_report(candidates: list[dict], also_stored: list[dict], sent: set) -> dict[str, int]:
    """{report title: stored matching rows that were not sent}, over the rows a part found."""
    out: dict[str, int] = {}
    for r in list(candidates) + list(also_stored):
        if (r["report_slug"], r["figure_key"]) not in sent:
            t = _doc_title(r)
            out[t] = out.get(t, 0) + 1
    return out


def left_out_line(per_part: list[dict]) -> str:
    """The one short line that names what was stored but not sent, for the end of the answer (never a table
    row): "Left out (not sent): <report> <N> rows, ...". At most LEFT_OUT_LINE_REPORTS reports are named, most
    rows first; the full list is on the admin row. "" when nothing was left out."""
    total: dict[str, int] = {}
    for d in per_part:
        for t, n in d.items():
            total[t] = total.get(t, 0) + n
    if not total:
        return ""
    ranked = sorted(total.items(), key=lambda kv: (-kv[1], kv[0]))
    named = ranked[:LEFT_OUT_LINE_REPORTS]
    text = ", ".join(f"{t} {n} row{'s' if n != 1 else ''}" for t, n in named)
    if len(ranked) > len(named):
        text += f", and {len(ranked) - len(named)} more report{'s' if len(ranked) - len(named) != 1 else ''}"
    return f"Left out (not sent): {text}."


def pick(lib, sub: Sub, tier: str, row_cap: int) -> None:
    """Apply the row cap to one part and build its definition cards. The figure documents are built
    later, once, for the whole turn (merge_figure_docs). Reads only."""
    names = list(sub.metrics)
    rows = pick_rows(sub.candidates, row_cap, sub.band)
    sub.picked = rows
    sub.capped_rows = len(sub.candidates) - len(rows)
    if sub.capped_rows:
        sub.notes.append(f"{sub.capped_rows} further matching figures were not sent (the oldest and least close go first). "
                         "Ask a narrower question for them.")
    sub.rows = len(rows)
    for r in rows:
        sub.match_mix[r["match"]] = sub.match_mix.get(r["match"], 0) + 1
    if sub.intent == "definition":
        cards = _card_docs(lib, names, CARD_CHARS.get(tier, 6000))
        sub.cards = len(cards)
        sub.docs += cards
        if names and not cards:
            sub.notes.append("No workbook definition card is stored for this metric.")


def _other_line(r: dict, line: str) -> bool:
    """True for a row that is a DIFFERENT expense line from `line` (a row that is no expense line at all is not)."""
    got = fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or "")
    return bool(got) and got != line


def one_line_asked(question: str, todo: list, variant_pair: bool, asked_groups: list) -> str:
    """The one expense line the question names ("sm"), or "". From the words of the question and its parts only."""
    try:
        text = " ".join([question or ""] + [getattr(x, "text", "") or "" for x in todo])
        fk = set(fg._family_tokens(text)[0]) - {"opex"}
        if len(fk) != 1 or fg.detect_expense_families(text) == [fg.BY_FUNCTION_LABEL] or variant_pair or asked_groups:
            return ""
        return next(iter(fk))
    except Exception:
        return ""


def merge_figure_docs(subs: list[Sub], tier: str, reports: dict, only_line: str = "", held_out: set | None = None) -> list[dict]:
    """One figures document per report for the whole turn. The rows every part picked are merged by
    (report, figure), a row keeping the numbers of the parts that asked for it, then built once, so a report
    is one document and one entry in Sources however many parts used it. Each part keeps its own character
    budget (nothing is divided); the merged budget is their sum. Sets, on each part, `documents` (its rows in
    each document), `truncated_rows`, `left_out_by_report` and the line-item status notes, all measured against
    what was really sent. Returns the documents (the caller attaches them to a part)."""
    merged: list[dict] = []
    index: dict[tuple, dict] = {}
    active = [(n, s) for n, s in enumerate(subs, 1) if s.picked]
    for n, s in active:
        for r in s.picked:
            key = (r["report_slug"], r["figure_key"])
            if only_line and _other_line(r, only_line):
                # Round 13, B2: a question about one expense line gives the model that line's rows only; the other lines stay in
                # "See the numbers" (the caller keeps them in the tables through `held_out`). Turn 260 wrote two R&D medians as S&M.
                if held_out is not None:
                    held_out.add(key)
                continue
            if key in index:
                index[key]["asked_by"].append(n)
            else:
                row = dict(r, asked_by=[n])
                index[key] = row
                merged.append(row)
    if not merged:
        return []
    # A group the question named is written into the documents before the all-company reports, so the character budget
    # never cuts the comparison (stable: every other row keeps its order).
    merged.sort(key=lambda r: r.get("asked_pop") is None)
    budget = FIGURES_CHARS.get(tier, 9000) * len(active)
    included: set = set()
    docs, left = _figure_docs(merged, budget, reports, included)
    for d in docs:
        d["parts"] = sorted({n for g in merged if _doc_title(g) == d["title"] for n in g["asked_by"]})
    for n, s in active:
        mine: dict[str, int] = {}
        for r in s.picked:
            if (r["report_slug"], r["figure_key"]) in (held_out or ()):
                included.add((r["report_slug"], r["figure_key"]))          # shown in the tables, not left out
            if (r["report_slug"], r["figure_key"]) in included:
                t = _doc_title(r)
                mine[t] = mine.get(t, 0) + 1
        s.documents = [{"title": t, "rows": c} for t, c in mine.items()]
        s.truncated_rows = sum(1 for r in s.picked if (r["report_slug"], r["figure_key"]) not in included)
        keep_ = (lambda rs: [r for r in rs if not (only_line and _other_line(r, only_line))])      # round 13, B2: the other lines are not the model's
        s.notes += status_notes(keep_(s.candidates), keep_(s.also_stored), included)
        s.left_out_by_report = left_out_by_report(keep_(s.candidates), keep_(s.also_stored), included)
        if s.truncated_rows:
            s.notes.append(f"{s.truncated_rows} matching figures were left out for length; ask a narrower question for them.")
    return docs


def build(lib, sub: Sub, tier: str, reports: dict, row_cap: int) -> None:
    """Pick, then build the figure documents, for one part on its own (a single lookup)."""
    pick(lib, sub, tier, row_cap)
    sub.docs += merge_figure_docs([sub], tier, reports)


PRESTEP_RULES = (
    "\n\nBenchmark figures (only when documents starting \"Stored benchmark figures\" are present):\n"
    "- Each such document holds exact numbers from one published report. State a figure only as "
    "the document prints it, with its band, basis, statistic and sample size when given, and cite it.\n"
    "- Every figure line ends with a match tag. When it is not \"match: exact\", say in plain words how it "
    "differs from what the user asked (the band, basis, statistic, segment or definition), using the text in "
    "brackets after the tag. Never present a close figure as an exact one.\n"
    "- Default to the newest edition of each publisher's report. When a figures document for a newer edition "
    "of the same publisher is present, do not use an older edition's number for the same thing. For a question "
    "about change over time, show every edition in one small table, oldest to newest.\n"
    "- If the lookup notes say nothing close was found, say so plainly. Do not estimate a benchmark from "
    "memory and do not stretch a loosely related figure.\n"
    "- Do not average or combine figures from different reports or bases yourself.\n"
    "- A document titled \"... (workbook definition)\" governs. Give that definition first. If other sources "
    "define the metric differently, say so after it, newest source first.\n"
    "- The question may mix a benchmark ask with a broader one. Answer both: the benchmark part from the "
    "figures, the rest normally.\n"
    "- A report whose document says \"No link on file\" is cited by name only.\n"
    "- Name the publisher in your own sentences (the document title starts with it). The page adds a \"Go "
    "deeper\" line naming each report you cited, so do not write one.\n"
    "\nTable mechanics when figures are present:\n"
    "- If a table helps, its columns are, in this order: metric, band as printed, statistic, value, report and "
    "year. Six rows at most unless the user asked for every edition. Newest report first. Cells hold a value or a "
    "short label only: no match column, no note column, no sentence in a cell.\n"
    "- A caveat about how a figure differs from what was asked (a wider band, another basis) is stated once in a "
    "sentence above or below the table, never in a column and never repeated in each row.\n"
    "- State a period exactly as the figures give it (the years printed), and compute a percent change or "
    "difference only from numbers shown in the answer. Count the years between two dates correctly."
)


_PER_HEAD = re.compile(r"\bper\s+(?:head|employee|fte|person|capita)\b|\b(?:arr|revenue)\s*/\s*(?:head|employee|fte)\b"
                       r"|\bproductivity\b", re.I)
_HEADCOUNT = re.compile(r"\b(?:headcount|head count|employees?|ftes?|staff)\b", re.I)


def _norm(v: str) -> str:
    return " ".join(str(v or "").lower().split())


def _family_key(lib, metric: str) -> frozenset:
    """The metric family a name belongs to: the registry's canonical name when the name resolves to exactly
    one, else the name itself, reduced to its significant words (name_key drops "total" and folds headcount,
    FTEs and employees together). "total employees" and "Headcount: Total" are one family; "Headcount:
    Sales" is another."""
    r = fg.resolve_metric(lib, metric)
    base = r[0]["canonical"] if len(r) == 1 else metric
    return fg.name_key(base) or frozenset({_norm(base)})


def _merge_key(lib, s: Sub) -> tuple:
    """Two parts with the same key are one lookup: same intent, same metric families, same band, same
    segment, same asked basis (revenue or ARR). Not name equality."""
    return (s.intent, frozenset(_family_key(lib, m) for m in s.metrics), _norm(s.band), _norm(s.segment),
            fg.asked_basis(s.text or ""))


def _guard_split(lib, subs: list[Sub], question: str, sig: dict) -> list[Sub]:
    """Three rules the splitter's output must obey, applied before any lookup.
    A2: a headcount metric the user named is never replaced by a per-employee ratio
    the user did not ask for. A4: parts that resolve to the same lookup (same metrics,
    band and segment) are one part; a change-over-time duplicate makes the survivor
    year "all". The slot this frees goes to any detected metric no part covers."""
    asked_ratio = bool(_PER_HEAD.search(question))
    head_terms = [t for t in sig["terms"] if _HEADCOUNT.search(t) and not _PER_HEAD.search(t)]
    if head_terms and not asked_ratio:
        for s in subs:
            if s.intent != "other" and _PER_HEAD.search(" ".join(s.metrics + [s.text])):
                s.metrics = [head_terms[0]]
                s.text = head_terms[0] + (f" at {s.band}" if s.band else "")
    # A shape label the rules chose ("Headcount by function", "Cost of revenue and gross margin") is the
    # lookup for every part that asks for rows of that family, whatever the splitter called its metric.
    for label, belongs in ((fg.HEADCOUNT_FAMILY_LABEL, lambda m: fg.headcount_family_row(m)),
                           (fg.COGS_FAMILY_LABEL, lambda m: bool(fg.cogs_family_row(m, "percent of revenue", "percent")))):
        if label in sig["terms"]:
            for s in subs:
                if s.intent != "other" and s.metrics and all(belongs(m) or m == label for m in s.metrics):
                    s.metrics = [label]
    merged: list[Sub] = []
    for s in subs:
        key = _merge_key(lib, s)
        twin = None
        if s.intent != "other" and s.metrics:
            twin = next((m for m in merged if m.intent != "other" and m.metrics and _merge_key(lib, m) == key), None)
        if twin is None:
            merged.append(s)
            continue
        # One lookup: the names are variants of one metric family (a registry name and a stored name),
        # so the survivor searches under both, keeps the wider search text, and the admin row says so.
        for m in s.metrics:
            if m not in twin.metrics:
                twin.metrics.append(m)
        if len(s.text or "") > len(twin.text or ""):
            twin.text = s.text
        if s.year == "all":
            twin.year = "all"
        twin.merged += 1 + s.merged
    subs = merged
    if len(subs) < MAX_SUBQUERIES:
        # Covered by canonical metric, so the splitter's "NRR" covers the detected "net revenue retention".
        covered: set = set()
        for s in subs:
            if s.intent != "other":
                for m in s.metrics:
                    covered |= {r["canonical"] for r in fg.resolve_metric(lib, m)}
                covered |= {d["canonical"] for d in fg.detect_metrics(lib, s.text)}
        term_canon = {d["term"]: d["canonical"] for d in fg.detect_metrics(lib, question)}
        covered_names = {_norm(m) for s in subs for m in s.metrics}
        covered_fams = {_family_key(lib, m) for s in subs if s.intent != "other" for m in s.metrics}
        missing = [t for t in sig["terms"] if term_canon.get(t) not in covered
                   and _norm(t) not in covered_names and _family_key(lib, t) not in covered_fams]
        lookups = [s for s in subs if s.intent != "other"]
        if missing and lookups:
            ref = lookups[0]
            others = [x for x in subs if x.intent == "other"]
            new = Sub(intent="benchmark", text=" ".join(missing[:2]), metrics=missing[:2], band=ref.band,
                      segment=ref.segment, year="all" if sig["over_time"] else "")
            subs = lookups + [new] + others
            subs = subs[:MAX_SUBQUERIES]
    return subs


def _reserve_other_slot(subs: list[Sub], rest: str) -> list[Sub]:
    """Cap benchmark/definition parts at MAX_BENCHMARK_PARTS and keep the last slot for
    one "other" part (the rest of the question). Parts beyond the cap are not dropped:
    their text and metrics move into the "other" part, so the figures are still looked
    up and the words are still searched for articles. Total parts never exceed
    MAX_SUBQUERIES, so the number of retrievals is unchanged."""
    lookups = [x for x in subs if x.intent != "other"]
    others = [x for x in subs if x.intent == "other"]
    if len(lookups) <= MAX_BENCHMARK_PARTS:
        return subs
    overflow = lookups[MAX_BENCHMARK_PARTS:]
    keep = lookups[:MAX_BENCHMARK_PARTS]
    other = others[0] if others else Sub(intent="other", text=rest or "")
    extra = " ".join(x.text for x in overflow)
    other.text = " ".join(t for t in (other.text, extra) if t).strip()
    for x in others[1:]:
        other.text = (other.text + " " + x.text).strip()
    for x in overflow + others[1:]:
        for m in x.metrics:
            if m not in other.metrics:
                other.metrics.append(m)
    return keep + [other]


_TOTAL_OPEX = re.compile(r"^\s*(?:total\s+)?(?:operating\s+expenses?|opex)\s*$", re.I)


def _apply_part_families(subs: list) -> None:
    """Expense-family detection on each part's OWN text. A part that names Sales and marketing, R&D or G&A as a
    spend line looks those lines up; the splitter's total "Operating Expenses" is dropped from that part only
    when a named line replaces it. Prior-turn metrics are never inherited here (a part's text only)."""
    for s in subs:
        if s.intent == "other":
            continue
        fams = [t for t in fg.detect_expense_families(s.text or "") if t != fg.GENERIC_EXPENSE_LABEL]
        if not fams:
            continue
        keep = [m for m in s.metrics if not _TOTAL_OPEX.match(m) and m not in fams]
        s.metrics = (fams + keep)[:MAX_SUBQUERIES]


COMPANION_REPORTS = 3          # a related measure shows rows from at most this many reports
COMPANION_SIBLING_ROWS_PER_REPORT = 9   # a split of up to three groups, median and both quartiles each (round 16)
COMPANION_ROWS_PER_REPORT = 6  # and at most this many rows from each: two cells of median, weak and good (round 6; round 17, item 7)


def asked_data_is_thin(subs: list, text: str = "") -> bool:
    """K14: the asked data is thin when no lead-eligible row exists for the asked metric, band and population, or only one report has
    one. A lead-eligible row is the asked metric's exact-band actual of the asked population (all companies when none was asked);
    estimates, plans, heuristics, size context and another basis never count."""
    asked_on = bool(fg.asked_selection(fg.asked_populations(text or "")))
    reports = set()
    for sub in subs:
        for r in sub.picked:
            if r.get("match") != "exact" or r.get("band_context") or r.get("other_basis") or fg.is_estimate(r) or fg.is_rule_of_thumb(r):
                continue
            if asked_on and not r.get("asked_pop"):
                continue
            reports.add(r.get("report_slug"))
    return len(reports) < 2


def _sibling_group_words(asked) -> str:
    """The words that name every group of the dimensions a question asked one group of (sales motion, ownership)."""
    dims = {d for d, _v in asked}
    out = []
    if "motion" in dims:
        out.append("sales-led hybrid product-led")
    if dims & {"ownership", "ownership_detail"}:
        out.append("bootstrapped VC-backed PE-backed")
    return " ".join(out)


def pick_companion_rows(rows: list[dict], cap: int) -> list[dict]:
    """Round 17, item 7: the rows a related-measure block keeps from one report. A cell is one period, band and segment; cells that print a
    typical figure (median or mean) come first, each with its weak and good ends, so the block shows every level the report prints
    in the metric's direction. A cell with no typical figure follows, its rows as they came."""
    cells: dict = {}
    for r in rows:
        cells.setdefault((str(r.get("data_period") or ""), (r.get("band") or "").strip(), (r.get("segment") or "").strip()), []).append(r)
    def central(rs):
        c = [r for r in rs if str(fg.stat_of(r) or "").lower() in ("median", "mean")]
        return sorted(c, key=lambda r: 0 if fg.stat_of(r) == "median" else 1)[0] if c else None
    with_c = [(k, rs) for k, rs in cells.items() if central(rs)]
    without = [(k, rs) for k, rs in cells.items() if not central(rs)]
    out: list[dict] = []
    for k, rs in with_c:
        picks = [central(rs)]
        for lv in (("weak", "lagging"), ("strong", "elite")):
            hit = next((r for r in rs if (r.get("std") or {}).get("level") in lv and r not in picks), None)
            if hit:
                picks.append(hit)
        if len(out) + len(picks) > cap and out:
            break
        out += picks
    for k, rs in without:
        for r in rs:
            if len(out) < cap:
                out.append(r)
    return out[:cap]


def companion_lookup(lib, todo: list, tier: str) -> tuple[list[dict], list]:
    """Related measures (round 6). For each registry metric the turn asked about that lists companions (ARR growth and Revenue
    growth list each other), look the companion up with the asked question's own rules (population, band, window, statistic),
    cap it (COMPANION_REPORTS reports, COMPANION_ROWS_PER_REPORT rows each) and keep its rows APART: they never join a part's
    picked rows, so they never reach the main chart, a table, a shift line, a driver chart or a range. Returns (records for the
    prestep log and the answer, bare Subs whose `picked` the figures documents are built from). Reads only."""
    idx = fg._load_metric_index(lib)
    asked: dict[str, list] = {}
    for sub in todo:
        for m in sub.metrics:
            res = fg.resolve_metric(lib, m, idx)
            if len(res) == 1:
                asked.setdefault(res[0]["canonical"], []).append(sub)
    records: list[dict] = []
    csubs: list = []
    seen: set = set()
    for canon, subs in asked.items():
        for comp in lib.get_companions(canon):
            name = comp["metric"]
            if name in asked or (canon, name) in seen:
                continue
            seen.add((canon, name))
            base = subs[0]
            missing_groups: list[str] = []
            # K14: a pair set to "thin" is shown only when the asked metric's data is thin
            thin = asked_data_is_thin(subs, base.text)
            if comp.get("mode") == "thin" and not thin:
                continue
            csub = Sub(intent="benchmark", text=base.text, metrics=[name], band=base.band, segment=base.segment, year=base.year,
                       history=base.history)
            gather(lib, csub, over_time=bool(base.history) or base.year == "all")
            cands = [r for r in csub.candidates if r.get("match") in CLOSE_MATCHES]
            # Round 7, B1: the asked population comes first (round 4, A8). A report that prints it is kept ahead of every
            # all-company row; an all-company row is used only when no report prints the asked population, and says so.
            pop_rows = [r for r in cands if r.get("asked_pop")]          # a pooled equity row (pop_context) is kept as context
            asked_on = bool(fg.asked_selection(fg.asked_populations(base.text)))
            population = "asked" if pop_rows or not asked_on else "all companies"
            if pop_rows:
                cands = pop_rows
            # K14: a thin-data offer for a population nobody prints (CAC payback for product-led companies) shows the metric's other groups
            # of that dimension instead (sales-led and hybrid), each labelled by its group in the block.
            if comp.get("mode") == "thin" and asked_on and not pop_rows:
                words = _sibling_group_words(fg.asked_populations(base.text))
                if words:
                    csub2 = Sub(intent="benchmark", text=base.text + " " + words, metrics=[name], band=base.band, segment=base.segment,
                                year=base.year, history=base.history)
                    gather(lib, csub2, over_time=bool(base.history) or base.year == "all")
                    c2 = [r for r in csub2.candidates if r.get("match") in CLOSE_MATCHES and r.get("asked_pop")]
                    if c2:
                        csub, cands, population = csub2, c2, "sibling groups"
                        # the whole split of each report, one statistic (the median where printed), newest period first
                        stat = "median" if any(fg.stat_of(r) == "median" for r in cands) else fg.stat_of(cands[0])
                        # Round 16, item 9: the quartiles of the same cells ride with the median, so Weak, Typical and Good all show.
                        keep_stats = {stat} | ({"p25", "p75", "bottom_quartile", "top_quartile"} if stat == "median" else set())
                        cands = sorted([r for r in cands if fg.stat_of(r) in keep_stats],
                                       key=lambda r: (-fg.period_year(r.get("data_period")), 0))
                        asked_groups = [pr for pr in fg.asked_populations(base.text) if pr[0] in ("motion", "ownership_detail", "ownership")]
                        for dim, val in asked_groups:
                            if val == "*":
                                continue
                            for slug in dict.fromkeys(r["report_slug"] for r in cands):
                                rs = [r for r in cands if r["report_slug"] == slug]
                                if not any(r.get("asked_pop") == (dim, val) for r in rs):
                                    missing_groups.append(f"{rs[0].get('source') or rs[0].get('report')} doesn't print a "
                                                          f"{fg.GROUP_WORDS.get(val, val)} group.")
            by_report: dict = {}
            for r in cands:
                by_report.setdefault(r["report_slug"], []).append(r)
            keep_slugs = list(by_report)[:COMPANION_REPORTS]
            _cap = COMPANION_SIBLING_ROWS_PER_REPORT if population == "sibling groups" else COMPANION_ROWS_PER_REPORT
            if population == "sibling groups":
                kept = [r for slug in keep_slugs for r in by_report[slug][:_cap]]
            else:
                kept = [r for slug in keep_slugs for r in pick_companion_rows(by_report[slug], _cap)]
            csub.picked = kept
            asked_rows = [r for sub in subs for r in sub.picked if (r.get("canonical_metric") or "") == canon]
            missing = sorted({x for sub in subs for x in sub.asked_missing})
            records.append({
                "asked": canon, "metric": name, "difference": comp["difference"], "rows": kept, "population": population,
                "mode": comp.get("mode", "always"), "reason": "thin" if comp.get("mode") == "thin" else "always",
                "missing_groups": missing_groups,
                "reports": len(keep_slugs), "reports_dropped": max(len(by_report) - len(keep_slugs), 0),
                "rows_dropped": len(cands) - len(kept), "none": not kept, "asked_missing": missing,
                "only_companion": bool(kept) and (not asked_rows or bool(missing)),
                "asked_values": [r["value_num"] for r in asked_rows if r.get("value_num") is not None],
            })
            if kept:
                csubs.append(csub)
    return records, csubs


def plan_turn(lib, question: str, **kw) -> Prestep:
    """Decide and prepare the pre-step for one turn (see `_plan_turn`). The approved question phrases are loaded with the
    metric index and set for the whole turn, so every detector sees them; they are reset when the turn ends."""
    idx = fg._load_metric_index(lib)
    token = fg.set_approved_phrases(idx.get("phrases") or ())
    try:
        return _plan_turn(lib, question, _idx=idx, **kw)
    finally:
        fg.reset_approved_phrases(token)


def sibling_group_rows(lib, rows: list[dict], group: tuple[str, str]) -> tuple[list[dict], list[tuple[str, str]]]:
    """Round 12, R14: the question names ONE group ("bootstrapped growth"), the population filter leaves that group's single figure, and
    a one-dot chart is not drawn. The same report almost always prints the other groups of that dimension for the same metric, period,
    statistic and band (SaaS Capital 2026: bootstrapped 20, equity-backed 25, overall 22 for 2025). Fetch them from THAT report only and
    stamp each as its group, so the group comparison chart can be drawn. Returns (the report's rows for every group it prints, the groups
    in order: the asked one first). Nothing is converted; a report that prints no other group gives ([], [])."""
    dim = "ownership" if group[0] in ("ownership", "ownership_detail") else group[0]
    fam = ("ownership_detail", "ownership") if dim == "ownership" else (dim,)
    seeds = [r for r in rows if r.get("asked_pop") == group and not r.get("pop_context") and r.get("report_slug")]
    cells, seen = [], set()
    for r in seeds:
        key = (r["report_slug"], str(r.get("data_period") or ""), fg.stat_of(r), fg._band_key(r.get("band")))
        if key not in seen:
            seen.add(key)
            cells.append((key, r.get("canonical_metric") or r.get("metric") or ""))
    out: list[dict] = []
    groups: list[tuple[str, str]] = [group]
    slugs: set = set()
    for key, metric in cells[:3]:
        if key[0] in slugs or not metric:
            continue
        res = fg.find_figures(lib, metric, population_text=None, limit=400)
        found: list[tuple[tuple[str, str], dict]] = []
        for x in res.get("rows") or []:
            if (x.get("report_slug"), str(x.get("data_period") or ""), fg.stat_of(x), fg._band_key(x.get("band"))) != key:
                continue
            pops = sorted((p for p in fg.row_populations(x) if p[0] in fam), key=lambda p: p[0] != "ownership_detail")
            if pops:
                g = pops[0]
            elif fg.segment_is_all(x.get("segment")):
                g = ("cohort", "all")                       # the report's own all-company figure
            else:
                continue
            found.append((g, x))
        if len({g for g, _ in found}) < 2 or group not in {g for g, _ in found}:
            continue
        slugs.add(key[0])
        for g, x in found:
            x["asked_pop"] = g
            out.append(x)
            if g not in groups and len(groups) < chart_render.POP_GROUPS_MAX:
                groups.append(g)
    return out, (groups if len(groups) >= 2 else [])


def _plan_turn(lib, question: str, *, tier: str, settings: dict, model: str,
               remaining_usd: float | None, split_model: str | None = None,
               client_factory=None, prior_band: str = "", prior_shifts: list[dict] | None = None,
               user_question: str = "", _idx: dict | None = None) -> Prestep:
    """Decide and prepare the pre-step for one turn. Reads the database,
    makes at most one small model call, writes nothing.

    `prior_band` is the size band the conversation's previous turn asked
    about. A follow-up whose (rewritten) question names no band inherits it;
    a band the question names is never overridden.
    `prior_shifts` are the computed shift lines stored on the conversation's earlier turn; they are merged into this
    turn's own (own first, duplicates dropped, at most MAX_MERGED_SHIFT_LINES), never recomputed."""
    ps = Prestep()
    ps.question = question
    sig = detect(lib, question, _idx=_idx)
    inherit = prior_band if (prior_band and not sig["bands"]) else ""
    vocab = {k: sig[k] for k in ("leftover", "near_miss", "stat_cue", "approved_hits", "ignored") if sig.get(k)}
    if user_question and user_question != question:
        try:
            own = _followup_leftover(lib, user_question, question, bool(sig["metrics"]),
                                     _idx or fg._load_metric_index(lib))
        except Exception:
            _log.exception("follow-up vocabulary capture failed")
            own = []
        if own:
            vocab["leftover_user"] = own
    if not sig["metrics"]:
        ps.outcome = "skipped: no benchmark metric detected"
        ps.signals = vocab        # the leftover phrases of a turn no metric matched are what the vocabulary page reads
        return ps
    ps.active = True
    ps.outcome = "ran"
    ps.system_rules = True
    ps.detected = sig["metrics"]
    ps.signals = {k: sig[k] for k in ("bands", "over_time", "definition", "mixed", "rest_words", "split_reasons", "via_fts")}
    ps.signals.update(vocab)
    if inherit:
        ps.signals["band_inherited"] = inherit
    ps.remaining_usd = remaining_usd
    reports = {r["report_slug"]: r for r in lib.list_benchmark_reports()}

    # Rules-only single lookup: every detected metric against one retrieval.
    rules_intent = "definition" if sig["definition"] else "benchmark"
    single = Sub(intent=rules_intent, text=question, metrics=list(sig["terms"][:MAX_SUBQUERIES]),
                 band=sig["bands"][0] if len(sig["bands"]) == 1 else inherit,
                 year="all" if sig["over_time"] else "")
    ps.subs = [single]
    ps.requested_subs = 1
    ps.formulas = list(sig.get("formulas") or [])
    for fm in ps.formulas:
        single.notes.append(formula_note(fm))

    if sig["needs_split"]:
        smodel = split_model or SPLIT_DEFAULT_MODEL
        ps.split_model = smodel
        ps.est_extra_usd = estimate_extra_usd(model, tier, settings, 2, True, smodel)
        if remaining_usd is not None and ps.est_extra_usd > remaining_usd:
            ps.split_fallback = "over_cap"
        else:
            canon = [r["canonical_metric"] for r in lib.conn.execute(
                "SELECT canonical_metric FROM metric_registry ORDER BY canonical_metric")]
            res = run_split(question, canon, smodel, client_factory)
            ps.input_tokens, ps.output_tokens, ps.cost_usd = res.input_tokens, res.output_tokens, res.cost_usd
            if res.error:
                ps.split_fallback = res.error
            else:
                ps.split_ran = True
                ps.requested_subs = len(res.subs)
                ps.rest_of_question = res.rest
                subs = _guard_split(lib, res.subs, question, sig)
                if inherit:
                    for x in subs:
                        if x.intent != "other" and not x.band:
                            x.band = inherit
                # The split call's parts are what get retrieved; the broader half of the
                # question is retrieved only if the splitter made it a part. When it left it
                # in rest_of_question alone, no article was ever searched for it (the
                # org-structure digests dropped out of a turn this way). Make it a part.
                if res.rest and not any(x.intent == "other" for x in subs) and len(subs) < MAX_SUBQUERIES:
                    subs = subs + [Sub(intent="other", text=res.rest)]
                    ps.requested_subs = len(subs)
                subs = _reserve_other_slot(subs, res.rest)
                ps.requested_subs = len(subs)
                if remaining_usd is not None:
                    allowed = len(subs)
                    while allowed > 1 and (estimate_extra_usd(model, tier, settings, allowed, False) > remaining_usd - res.cost_usd):
                        allowed -= 1
                    if allowed < len(subs):
                        ps.notice = (f"Your remaining monthly budget covered {allowed} of the {len(subs)} parts of this "
                                     "question, so the rest were folded into the last part. Ask the remainder as a follow-up.")
                        dropped = subs[allowed:]
                        subs = subs[:allowed]
                        subs[-1].text = (subs[-1].text + " " + " ".join(d.text for d in dropped)).strip()
                        for d in dropped:
                            for m in d.metrics:
                                if m not in subs[-1].metrics:
                                    subs[-1].metrics.append(m)
                ps.subs = subs
                # A part the splitter left without a metric still gets any the rules found in its text.
                for s in ps.subs:
                    if not s.metrics and s.intent != "other":
                        s.metrics = [d["term"] for d in fg.detect_metrics(lib, s.text)][:2]
                    if sig["over_time"] and not s.year:
                        s.year = "all" if s.intent == "benchmark" else s.year
                _apply_part_families(ps.subs)
    todo = [s for s in ps.subs if s.intent != "other" or s.metrics]
    for s in todo:
        s.history = sig.get("history", "")
        gather(lib, s, over_time=sig["over_time"] and not ps.split_ran, variants=_pair_variants(question))
    caps = allocate_caps(todo)
    for s in todo:
        pick(lib, s, tier, caps.get(id(s), PART_ROWS_CAP))
    if any(m in fg.SHAPE_LABELS for s in ps.subs for m in s.metrics):
        # One choice for the whole turn: a row two parts picked is kept or dropped for both.
        union = list({(r["report_slug"], r["figure_key"]): r for s in todo for r in s.picked}.values())
        keep_ids, dropped = shape_for_tables(union, next((x.band for x in todo if x.band), ""))
        gone = {(r["report_slug"], r["figure_key"]) for r in dropped}
        if gone:
            for s in todo:
                out = [r for r in s.picked if (r["report_slug"], r["figure_key"]) in gone]
                s.picked = [r for r in s.picked if (r["report_slug"], r["figure_key"]) not in gone]
                s.also_stored += out
                s.rows = len(s.picked)
                s.match_mix = {}
                for r in s.picked:
                    s.match_mix[r["match"]] = s.match_mix.get(r["match"], 0) + 1
            ps.table_rows_shaped = len(gone)
    # "What moves it": one extra lookup for a single-metric turn, looking for a split ONE report prints on a driver dimension.
    # Its rows ride in the same figures documents (so the sentence can cite the report) but never enter the tables or the
    # main chart: they are kept apart in ps.drivers and only answer_shape reads them.
    dplan, dsub = None, None
    try:
        picked_all = [r for s_ in todo for r in s_.picked]
        # Drivers run for one metric whose rows are a percent, a ratio or a period (kinds spend, which includes the metric table,
        # and margins). A headcount table, a headcount mix and the AI spread are several line items, never one metric. Until
        # 2026-12 the gate admitted only margins, so CAC payback, retention and growth never got a driver (ask_questions 162).
        other_kinds = set(table_render.kinds_present(picked_all)) - {"margins", "spend"} if picked_all else set()
        if not picked_all:
            ps.drivers_record = {"skipped": "no figure rows were picked", "tried": []}
        elif other_kinds:
            ps.drivers_record = {"skipped": "the turn builds a " + ", ".join(sorted(other_kinds)) + " table (several line items, not one metric)", "tried": []}
        else:
            dplan, ps.drivers_record = drivers_mod._plan(lib, picked_all, " ".join(getattr(x, "text", "") or "" for x in todo))
    except Exception as e:
        _log.exception("driver lookup failed; the answer is built without it")
        dplan = None
        ps.drivers_record = {"skipped": f"the driver lookup failed: {type(e).__name__}", "tried": []}
    if dplan and dplan["rows"]:
        dsub = Sub(intent="benchmark", text="what moves it")
        dsub.picked = list(dplan["rows"])
    csubs: list = []
    try:
        ps.companions, csubs = companion_lookup(lib, todo, tier)
    except Exception:
        _log.exception("related-measure lookup failed; the answer is built without it")
        ps.companions, csubs = [], []
    # Round 13, B2: a question about ONE expense line (S&M) hands the model that line's rows only; the other lines stay in the tables.
    held_out: set = set()
    early_line = ""
    try:
        _et = " ".join([question or ""] + [getattr(x, "text", "") or "" for x in todo])
        if not re.search(r"headcount|employees|\bfte|people|\bmix\b|distribution|\bshare\b", _et, re.I):
            _evp = {"new_customer", "expansion"} <= set(fg.detect_variants(_et))
            _eag = fg.asked_order(_et, fg.asked_selection(fg.asked_populations(_et)))
            early_line = one_line_asked(question, todo, _evp, _eag)
            if early_line and not any(not _other_line(r, early_line) and fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or "") == early_line
                                      for s_ in todo for r in s_.picked):
                early_line = ""
    except Exception:
        early_line = ""
    fdocs = merge_figure_docs(todo + ([dsub] if dsub is not None else []) + csubs, tier, reports, only_line=early_line, held_out=held_out)
    ps.figure_documents = [{"title": d["title"], "rows": d.get("rows", 0), "parts": d.get("parts", [])} for d in fdocs]
    holder = next((s for s in todo if s.picked), None)
    if holder is not None:
        holder.docs += fdocs
    sent_keys = {k for d in fdocs for k in d.get("keys", [])} | held_out
    uniq_rows: dict = {}
    for s in todo:
        for r in s.picked:
            k = (r["report_slug"], r["figure_key"])
            if k in sent_keys and k not in uniq_rows:
                uniq_rows[k] = r
    # A related_metric row (a name that only partly matches the ask) is text for the model, never a table or chart row.
    ps.table_rows = [r for r in uniq_rows.values() if r.get("match") != "related_metric"]
    # A metric stored under more than one definition: each shows apart, with an approved "How these differ" note; a question
    # that names one leads with it (rows filtered) and the other gets one line. Draft notes never render.
    try:
        from . import definition_notes as _dn
        _all_notes = lib.list_definition_notes("approved") + [n for n in lib.list_definition_notes("draft")]
        _use = _dn.approved_for(_all_notes, ps.table_rows)
        if _use:
            _q = " ".join(getattr(x, "text", "") or "" for x in todo)
            _dn.mark_unstated(_use, ps.table_rows)
            ps.definition_block, ps.table_rows, ps.definition_rec = _dn.block(_use, ps.table_rows, _q)
            _lab = {(n["definition_key"]): n["label"] for n in _use}
            for r_ in ps.table_rows:
                k_ = _dn.row_key(r_, _use)
                if k_ in _lab:
                    r_["def_label"] = _lab[k_]
                elif r_.get("def_label") != _dn.NOT_STATED:
                    r_.pop("def_label", None)
    except Exception:
        _log.exception("definition notes failed; the answer is built without them")
    if dplan:
        ps.drivers = drivers_mod.finalize(dplan, sent_keys, " ".join(getattr(x, "text", "") or "" for x in todo)) or {}
    ps.stat_wants = fg.statistic_wants(" ".join(getattr(x, "text", "") or "" for x in todo))
    ps.table_kinds = table_render.kinds_present(ps.table_rows)
    _bands = {b for b in ((getattr(x, "band", "") or "").strip() for x in todo) if b}
    if ps.table_rows and ps.formulas:
        # A formula metric draws one chart per input from the report's own printed figures, at most two (round 2, Part C).
        fch = chart_render.formula_charts(ps.table_rows)
        if fch:
            ps.chart, ps.extra_charts = fch[0], fch[1:2]
    elif ps.table_rows:
        # One main chart per answer: the AI spread (paired dots), a headcount mix (stacked bar), several metrics from one
        # report (metric rows) or one metric (range). None when nothing plots; the shape still applies.
        # The whole question counts, not only the split parts: the splitter often words one part per form and drops the other.
        _asked_v = fg.detect_variants(" ".join([question or ""] + [getattr(x, "text", "") or "" for x in todo]))
        ps.variant_pair = {"new_customer", "expansion"} <= set(_asked_v)
        _all_text = " ".join([question or ""] + [getattr(x, "text", "") or "" for x in todo])
        _groups = fg.asked_order(_all_text, fg.asked_selection(fg.asked_populations(_all_text)))
        ps.asked_groups = list(_groups)
        _pops = None
        if len(_groups) >= 2:
            _fam = {("ownership" if d in ("ownership", "ownership_detail") else d) for d, _ in _groups}
            if len(_groups) > chart_render.POP_GROUPS_MAX:
                ps.pair_skipped = "more than four groups asked"
            elif len(_fam) > 1:
                ps.pair_skipped = "groups on more than one dimension"
            else:
                _pops = _groups
        ps.pop_groups = list(_pops or [])
        try:
            _fk = set(fg._family_tokens(_all_text)[0]) - {"opex"}
            ps.only_line = next(iter(_fk)) if len(_fk) == 1 and not fg.detect_expense_families(_all_text) == [fg.BY_FUNCTION_LABEL] and "mix" not in ps.table_kinds else ""
            _ln = [fg.expense_line_of(r.get("metric") or "", r.get("denominator") or "", r.get("unit") or "") for r in ps.table_rows]
            if ps.only_line and (not _ln or sum(1 for x in _ln if x) * 2 < len(_ln) or ps.only_line not in _ln or ps.variant_pair or ps.asked_groups):
                ps.only_line = ""              # the question is about something else that happens to name a function
        except Exception:
            ps.only_line = ""
        if re.search(r"\bsubscription\b", _all_text, re.I):
            for _r in ps.table_rows:
                if chart_render.is_subscription_form(_r):
                    _r["form_asked"] = True             # round 17, item 2: the question named the subscription form
        ps.chart = chart_render.build_chart(ps.table_rows, next(iter(_bands)) if len(_bands) == 1 else "",
                                            tuple(ps.table_kinds) + (("variant_pair",) if ps.variant_pair else ()), pops=_pops,
                                            only_line=ps.only_line)
        if ps.chart is None and len(_groups) == 1 and _groups[0][0] in fg.SELECT_DIMS and not ps.variant_pair and not ps.only_line:
            # Round 12, R14: one asked group left one figure and no chart; fetch the same report's other groups and draw the comparison.
            try:
                _sib, _sg = sibling_group_rows(lib, ps.table_rows, _groups[0])
                _spec = chart_render.population_pair_spec(_sib, _sg[0][0], _sg, next(iter(_bands)) if len(_bands) == 1 else "") if _sg else None
                if _spec:
                    ps.chart, ps.pop_groups = _spec, list(_sg)
                    _have = {r.get("figure_key") for r in ps.table_rows}
                    ps.table_rows = list(ps.table_rows) + [r for r in _sib if r.get("figure_key") not in _have]
            except Exception:
                _log.exception("sibling group lookup failed; no chart is drawn")
    if (ps.chart or {}).get("kind") == "pop":
        try:
            from . import pop_notes as _pn
            ps.pop_notes = _pn.build(lib, ps.chart, " ".join(getattr(x, "text", "") or "" for x in todo))
        except Exception:
            _log.exception("group size lines failed; the chart is drawn without them")
            ps.pop_notes = []
    if ps.drivers_record.get("tried"):
        drivers_mod.settle_record(ps.drivers_record, ps.drivers, (ps.chart or {}).get("kind"))
    if ps.table_rows:
        rot = chart_render.rule_of_thumb_spec(ps.table_rows)          # a planning heuristic: its own chart, never among actuals
        if rot:
            if ps.chart is None:
                ps.chart = rot
            elif len(ps.extra_charts) < 1:
                ps.extra_charts.append(rot)
    _dist_pool = [r for s in todo for r in getattr(s, "distribution_rows", None) or []]
    if _dist_pool:
        # Run 18, finding 1: a share-of-companies distribution (Benchmarkit's pipeline coverage buckets) is its own chart, drawn under
        # the answer's other charts, with its buckets printed in "See the numbers". It never replaces the main chart.
        try:
            _dspec = chart_render.distribution_spec(_dist_pool)
            if _dspec:
                _dslugs = set(_dspec.get("slugs") or [])
                ps.distribution_chart = _dspec
                ps.distribution_rows = [r for r in _dist_pool if r.get("report_slug") in _dslugs]
        except Exception:
            _log.exception("distribution chart failed; the answer is drawn without it")
    if ps.drivers and (ps.chart or {}).get("kind") not in drivers_mod.CHART_KINDS_OK:
        ps.drivers = {}                  # a driver chart sits under a range chart, a heuristic chart or none; never a multi-line chart
    ps.driver_note = drivers_mod.note(ps.drivers, asked_drivers=bool(_ASKS_DRIVERS.search(" ".join(getattr(x, "text", "") or "" for x in todo)))) if ps.drivers else ""
    ps.left_out_detail = {}
    for s in todo:
        for t, c in s.left_out_by_report.items():
            ps.left_out_detail[t] = ps.left_out_detail.get(t, 0) + c
    shift_block = _shift_notes(lib, ps, todo, prior_shifts)
    corr_block = ""
    try:
        corr_block = _corroborate(lib, ps, todo, _bands_of(todo))
    except Exception:
        _log.exception("corroboration failed; the answer is built without it")
        ps.corroboration, ps.companion_patterns = {}, []
    for s_ in todo:
        order = _order_note(s_.picked)
        if order:
            s_.notes.append(order)
        for extra in (band_order_note(s_.picked), table_kinds_note(s_.picked), older_fallback_note(s_.picked),
                      "" if "mix" in ps.table_kinds else derived_counts_note(s_.picked)):
            if extra:
                s_.notes.append(extra)
    # The text block sent before the question: lookup notes, the plan, the notice.
    lines: list[str] = []
    seen_notes: set[str] = set()
    for s in ps.subs:
        for n in s.notes:
            if n not in seen_notes:
                seen_notes.add(n)
                lines.append(f"- {n}")
    plan: list[str] = []
    if ps.split_ran:
        plan.append("The question was split into parts that were each looked up:")
        for i, s in enumerate(ps.subs, 1):
            plan.append(f"{i}. [{s.intent}] {s.text}")
        if ps.rest_of_question:
            plan.append(f"Not covered by a lookup: {ps.rest_of_question}")
        plan.append("Answer every part, then the rest of the question.")
    # The "Left out (not sent)" line names the pipeline, not the data, so a visitor never sees it: it is kept on the turn's record
    # (prestep_json.left_out_line, with the structured left_out_detail) and nowhere in the answer.
    ps.left_out_line = left_out_line([ps.left_out_detail]) if ps.left_out_detail else ""
    older = older_data_clause(todo, ps.table_rows)
    shown_by_driver: dict[str, int] = {}
    for d in (ps.drivers or {}).get("drawn", []):
        if not d.get("spec"):
            continue
        for _v, r in d["split"]["rows"]:
            for dim, val in fg.row_populations(r):
                if dim == d["dim"]:
                    lab = fg._pop_label(dim, val)
                    shown_by_driver[lab] = shown_by_driver.get(lab, 0) + 1
    pop_clause = population_left_out_clause(todo, shown_by_driver)
    stage_clause = stage_split_clause(todo, ps.table_rows)
    if stage_clause:
        pop_clause = (stage_clause + " " + pop_clause).strip()
    if ps.chart or ps.table_rows:
        # Code puts these lines at the end of "See the numbers" (the shape runs whenever rows were sent, chart or not); the
        # model is not asked to copy them, so the clause never lands in the prose.
        ps.see_clauses = [x for x in (older, pop_clause) if x]
    else:
        if pop_clause:
            plan.append("Population clause (one short sentence, copy it as written, once, at the very end after any closing line; "
                        "do not list the left-out figures and do not mention it anywhere else):\n" + pop_clause)
        if older:
            plan.append("Older-data clause (one short sentence, copy it as written, once, at the very end after any closing line; "
                        "do not list the older reports and do not mention it anywhere else):\n" + older)
    shape_used = any(m in fg.SHAPE_LABELS for s in ps.subs for m in s.metrics)
    if ps.chart:
        plan.append(ANSWER_SHAPE + CHART_NOTE)
        if shape_used:
            # The org structure and spend profile sections and the table placeholders still apply when a chart is drawn
            # (an unregistered spend line now reads neutral, so these turns chart too).
            plan.append(shape_rules(ps.table_kinds))
            if ps.table_kinds:
                plan.append(table_placeholder_note(ps.table_kinds))
    else:
        if shape_used:
            plan.append(shape_rules(ps.table_kinds))      # the org structure and spend profile shape has its own sections
        elif ps.table_rows:
            plan.append(ANSWER_SHAPE)
        if ps.table_kinds:
            plan.append(table_placeholder_note(ps.table_kinds))
    if ps.driver_note:
        plan.append(ps.driver_note)
    for c in ps.companions:
        if c["none"]:
            continue
        txt = (f"RELATED MEASURE: {c['metric']} is a different measure from {c['asked']}; its rows are in the figures documents "
               f"and the system prints them in their own block under \"See the numbers\". Write at most ONE sentence about it, after "
               f"the answer to the question: name it as a different measure, give one of its figures with its [n]. "
               f"Never put a {c['metric']} figure in a range, a level, a change, a chart or a comparison for {c['asked']}, never call "
               f"it {c['asked']}, and never explain the difference yourself.")
        if c.get("mode") == "thin":
            txt = (f"RELATED METRIC: the data for {c['asked']} is thin here, so {c['metric']} is offered beside it. Its rows are in the "
                   f"figures documents and the system prints them, with how the two differ, in their own block headed \"A related metric: "
                   f"{c['metric']}\". Write at most ONE sentence about it after the answer to the question, beginning \"A related metric\": "
                   f"name it, give one of its figures as a token. Never put a {c['metric']} figure in a range, a level, a change, a chart or "
                   f"a comparison for {c['asked']}, never call it {c['asked']}, and never explain the difference yourself.")
        elif c["difference"]:
            txt += f" End that sentence with this text, copied exactly: \"{c['difference']}\""
        if c["only_companion"]:
            who = ", ".join(c["asked_missing"]) or "this question"
            txt += (f" No report in this window prints {c['asked']} for {who}. Say that in the FIRST sentence in plain words, then "
                    f"give the {c['metric']} figure, labelled as a different measure.")
        plan.append(txt)
    if ps.definition_rec:
        if ps.definition_rec.get("mode") == "both":
            plan.append("This metric is stored under more than one definition. Name each definition separately and give each its own "
                        "figures; never put figures of two definitions in one range, one sentence comparison or one pair. Do not "
                        "explain how they differ or which to use: the system adds a \"How these differ\" note after the chart.")
        else:
            plan.append("The question names one definition of this metric. Lead with it. The system adds one line that the other "
                        "definition exists; do not describe the other definition yourself.")
    from . import ai_spread as _ais
    ps.pair_dirs = _ais.direction_lines(ps.chart)
    if ps.pair_dirs:
        plan.append(_ais.DIRECTION_NOTE.format(lines="\n".join("  - " + d["line"] for d in ps.pair_dirs)))
    if ps.variant_pair and (ps.chart or {}).get("kind") == "pair":
        vn = (ps.chart.get("key") or "")
        if "all companies only" in vn:
            plan.append("New customer and expansion figures: " + vn[vn.index("Expansion is printed"):]
                        + " Say this plainly in the answer, once, and never put the two figures in one range.")
        else:
            plan.append("New customer and expansion are two forms of one metric. Give each its own figure and name it; "
                        "never put the two in one range. The first sentence gives both figures, from the pair chart's own report, "
                        "new customer first.")
    if (ps.chart or {}).get("kind") == "pop":
        plan.append("The chart sets " + ", ".join(ps.chart.get("groups") or []) + " against each other, one row per report. The "
                     "first sentence gives each group's figure from the SAME report and cites it. A group a report does not "
                     "print is \"not printed\" there: never fill it from another report. A statement across two reports "
                     "must say they are different surveys and directional only.")
        if ps.chart.get("across"):
            plan.append("The chart ends with an \"Across reports\" block of bars from OTHER reports (each a different survey, period "
                        "and sample, named on its bar). The first sentence is still the same-report comparison. Any sentence that "
                        "puts figures from two reports side by side must say \"across reports\" or name both reports. Never write a "
                        "difference, ratio or range between figures of two different reports.")
    ps.plan_text = "\n".join(
        ([("BENCHMARK LOOKUP NOTES:\n" + "\n".join(lines))] if lines else [])
        + (["\n".join(plan)] if plan else [])
        + ([shift_block] if shift_block else []) + ([corr_block] if corr_block else []))
    return ps


MAX_SHIFT_LINES = 4
# A follow-up prints its own lines first and then the ones computed on the earlier answer, up to this many.
# Four would drop every carried line when the follow-up has four of its own.
MAX_MERGED_SHIFT_LINES = 6
CARRIED_TAG = "computed on the earlier answer in this conversation"


def shift_log_entry(x: dict) -> dict:
    """One computed shift as stored in prestep_json. The endpoints (from, to) and the identity fields are stored so a
    follow-up can code-render and cite a carried line like a fresh one; a row stored before this has only the first five."""
    out = {"line": x["line"], "kind": x["kind"], "size": x["size"], "threshold": x["threshold"], "directional": x["directional"]}
    for k in ("metric", "band", "segment", "statistic", "from", "to", "carried", "level", "divergence", "basis", "line_item", "delta", "unit", "canonical", "short"):
        if x.get(k):
            out[k] = x[k]
    return out


def _shift_text_key(sh: dict) -> str:
    line = str(sh.get("line", "")).strip().casefold()
    line = re.sub(r";?\s*derived from stored reports\s*$", "", line)
    return re.sub(r"\s+", " ", line)


def same_shift(a: dict, b: dict) -> bool:
    """The same computed change: same metric family, band and statistic with the same two endpoints. A row stored
    before endpoints were kept falls back to comparing the line text, ignoring case."""
    if bool(a.get("divergence")) != bool(b.get("divergence")):
        return False        # a divergence line and the line it summarises are different computed lines
    if a.get("from") and a.get("to") and b.get("from") and b.get("to") and a.get("metric") and b.get("metric"):
        def ep(e: dict) -> tuple:
            return (e.get("report_slug", ""), str(e.get("period", "")), str(e.get("value", "")))
        return (fg.name_key(a["metric"]) == fg.name_key(b["metric"])
                and str(a.get("band", "")).casefold() == str(b.get("band", "")).casefold()
                and str(a.get("statistic", "")).casefold() == str(b.get("statistic", "")).casefold()
                and ep(a["from"]) == ep(b["from"]) and ep(a["to"]) == ep(b["to"]))
    return _shift_text_key(a) == _shift_text_key(b)


def merge_shifts(own: list[dict], carried: list[dict] | None, cap: int = MAX_MERGED_SHIFT_LINES) -> list[dict]:
    """The turn's own computed shifts first, then each carried one not already covered, marked carried; at most cap.
    Nothing is recomputed or altered. With no carried lines the own list is returned as it is."""
    merged = list(own or [])
    if not carried:
        return merged
    for c in carried:
        if not isinstance(c, dict) or not c.get("line"):
            continue
        if any(same_shift(c, m) for m in merged):
            continue
        merged.append(dict(c, carried=True))
    return merged[:cap]


def ranking_note(ranking: dict | None) -> str:
    """The notes paragraph for a which-line-moves-most question: the order to rank in, from the computed lines only."""
    if not ranking or not ranking.get("shifts"):
        return ""
    lines = []
    for i, sh in enumerate(ranking["shifts"], 1):
        d = fg.shift_delta(sh)
        lines.append(f"  {i}. {fg.shift_line_label(sh)}: {'up' if d > 0 else 'down'} {fg._num(abs(float(sh.get('size') or abs(d))))} "
                     f"{'points' if sh.get('kind') == 'points' else 'percent'}"
                     + (f" ({'of ARR' if sh.get('basis') == 'arr' else 'of revenue' if sh.get('basis') == 'revenue' else 'basis as printed'}, "
                        f"{(sh.get('to') or {}).get('source', '')}, {(sh.get('from') or {}).get('period', '')} to {(sh.get('to') or {}).get('period', '')})"))
    way = {"up": "the line growing fastest first", "down": "the line falling fastest first"}.get(ranking.get("intent"), "the line moving most first")
    none = ranking.get("none_lines") or []
    return ("RANKING QUESTION: the user asks which line moves most. The first sentence of the answer ranks the computed changes, "
            f"{way}, each with its size, span, report and basis, taken only from the lines below and in this order. When the lines "
            "come from different reports or bases, say so in that same sentence. Never call any line held, flat, stable or "
            "unchanged." + (f" No change was computed for {', '.join(none)}: say exactly that." if none else "")
            + "\nRank order:\n" + "\n".join(lines) + "\n")


def shifts_block(shifts: list[dict], cap: int | None = None, ranking: dict | None = None) -> str:
    """The one notes block that hands computed shift lines to the model, whether they are all fresh, all carried or
    mixed. The system inserts the first `cap` at {{shifts}}; the model types no number of its own."""
    cap = cap or (MAX_MERGED_SHIFT_LINES if any(x.get("carried") for x in shifts) else MAX_SHIFT_LINES)
    n = ("zero", "one", "two", "three", "four", "five", "six")[min(cap, 6)]
    body = "\n".join(f"  {i}. {x['line']}" + (f" [{CARRIED_TAG}]" if x.get("carried") else "")
                     for i, x in enumerate(shifts, 1))
    return (ranking_note(ranking) + "COMPUTED SHIFTS (worked out by the system from the stored reports; these lines are exact; a line marked "
            f"\"{CARRIED_TAG}\" was computed on the previous answer):\n" + body
            + "\nUnder a short heading \"What shifted\", write {{shifts}} on a line of its own, once. The system inserts the "
              f"first {n} of these lines there, or all of them if there are fewer (they are in the order to print; this turn's own lines come first), exact, each with its sources and the tag "
              "\"(derived from stored reports)\". Do not type a computed number yourself. After it you may write one "
              "sentence saying what a report states as the cause, or that none does. No forecast. Never work out, add or "
              "mention any other change over time yourself. A line item with no line here has no computed change: say "
              "\"no computed change\" for it, never that it is flat, stable or unchanged.")

NO_SHIFTS_NOTE = ("COMPUTED SHIFTS: none. The system found no change over time above the threshold in the stored "
                  "reports. Write no \"What shifted\" section, no \"what changed\" claim, and no up, down or change "
                  "figure of your own. Do not subtract one report's number from another's.")


def _shift_notes(lib, ps: "Prestep", subs: list[Sub], carried: list[dict] | None = None) -> str:
    """Compute the turn's shifts (figures.compute_shifts) from an all-editions, recent-window lookup of
    every benchmark part's metrics, and return the notes block that hands the exact lines to the model.
    No model call. Sets ps.shifts / shifts_suppressed / shifts_skipped. "" when nothing is above the
    threshold (smaller moves are left out silently)."""
    rows: list[dict] = []
    seen: set = set()
    looked = False
    for s in subs:
        if s.intent != "benchmark" or not s.metrics:
            continue
        looked = True
        seg = fg.usable_segment(lib, s.segment)
        for m in s.metrics:
            try:
                seg_m = metric_segment(lib, m, s, seg)
                res = fg.find_figures(lib, m, band=s.band or None, segment=seg_m or None, all_editions=True, recent_window=True,
                                      limit=SHIFT_FETCH_LIMIT, basis_hint=s.text, population_text=s.text)
            except Exception:
                _log.exception("shift lookup failed for %r", m)
                continue
            for r in res["rows"]:
                k = (r["report_slug"], r["figure_key"])
                if k not in seen:
                    seen.add(k)
                    if s.shift_window and not asks_about_past(s.text):
                        r["shift_window"] = s.shift_window
                    rows.append(r)
    if not looked:
        return ""
    out = (fg.compute_shifts(rows, lib.shift_rules(), stack_rows=fg.load_stack_rows(lib, rows)) if rows
           else {"shifts": [], "suppressed": 0, "skipped": [], "unpaired": {}})
    ps.shifts_unpaired = out.get("unpaired", {})
    ps.shifts_unpaired_groups = out.get("unpaired_groups", {})
    ps.shifts_outliers = out.get("outliers", [])
    ps.shift_guards = list(out.get("guards") or [])
    bench = [x for x in subs if x.intent == "benchmark" and x.metrics]
    ask_text = " ".join(x.text for x in bench)
    chosen, note = fg.rank_shifts(out["shifts"], MAX_SHIFT_LINES, asked_band=next((x.band for x in bench if x.band), ""),
                                  asked_segment=next((x.segment for x in bench if x.segment), ""), text=ask_text,
                                  quartile_asked=bool(fg.QUARTILE_ASK.search(ask_text)),
                                  levels_asked=fg.asked_levels(ask_text),
                                  best=bool(fg.statistic_wants(ask_text).get("best")),
                                  wants=fg.statistic_wants(ask_text))
    # A chart whose summed total moved between editions prints one code-rendered note instead of the line changes
    # across the break (figures.stack_break); the notes come first and share the print cap.
    ps.shifts = merge_shifts((list(out.get("breaks") or []) + chosen)[:MAX_SHIFT_LINES], carried)
    # A which-line-moves-most question: rank one computed change per line, largest first, and put those lines first.
    intent = fg.ranking_intent(ps.question) or fg.ranking_intent(ask_text)
    ps.ranking = {}
    if intent and ps.shifts:
        ranked = fg.rank_by_intent(ps.shifts, intent)
        have = {fg.shift_line_key(x) for x in ranked}
        asked_keys = []
        for k in fg._family_tokens(ps.question or ask_text)[0]:
            if k in fg._LINE_LABELS and k != "opex" and k not in asked_keys:
                asked_keys.append(k)
        none_lines = [fg._LINE_LABELS[k] for k in asked_keys if k not in have]
        ps.ranking = {"intent": intent, "shifts": ranked, "none_lines": none_lines}
        ps.shifts = ranked + [x for x in ps.shifts if not any(x is r for r in ranked)]
    ps.shifts_suppressed = out["suppressed"] + note["over_cap"]
    ps.shifts_skipped = list(out["skipped"])
    if len(ps.shifts_skipped) > 10:
        ps.shifts_skipped = ps.shifts_skipped[:10] + [f"and {len(out['skipped']) - 10} more"]
    if note["quartile_left_out"]:
        ps.shifts_skipped.append(f"{note['quartile_left_out']} quartile shift(s) left out: the question did not ask for a quartile")
    if note.get("stat_left_out"):
        ps.shifts_skipped.append(f"{note['stat_left_out']} shift(s) left out: a median or mean shift exists and the "
                                 "question did not ask for a quartile, extreme or target")
    for sh in chosen:
        if sh.get("line_item_differs"):
            ps.shifts_outliers.append(f"endpoint basis differs: {sh['metric_from']} (from) vs {sh['metric']} (to) in one computed line; check they are the same line item")
    ps.shifts_given = None
    if not ps.shifts:
        return NO_SHIFTS_NOTE
    # The model is handed only the lines the main chart's scope allows (the same band-and-population filter the shift chart
    # applies); code still prints every computed line under "See the numbers". A turn that drew no chart filters nothing.
    if ps.chart:
        bands = {b for b in ((getattr(x, "band", "") or "").strip() for x in subs) if b}
        band = next(iter(bands)) if len(bands) == 1 else ""
        allowed = chart_render._chart_bands(ps.chart, band)
        ranked_ids = {id(x) for x in (ps.ranking or {}).get("shifts", [])}
        given = [sh for sh in ps.shifts if id(sh) in ranked_ids or chart_render.shift_in_scope(sh, ps.chart, band, allowed, ps.asked_groups)]
        if ps.only_line:
            given = [sh for sh in given if sh.get("line_item") == ps.only_line]                # round 12, G6a
        ps.shifts_given = given
        if len(given) < len(ps.shifts):
            why = ("not about the groups the chart compares" if (ps.chart or {}).get("kind") == "pop"
                   else "not about the population asked" if ps.asked_groups else "outside the main chart's band or population")
            ps.shifts_skipped.append(f"{len(ps.shifts) - len(given)} computed shift(s) not given to the model or drawn in the shift chart: {why}")
        if not given:
            return NO_SHIFTS_NOTE
        return shifts_block(given, ranking=ps.ranking)
    if ps.asked_groups:
        # Round 7, B5: no chart was drawn, but a question that names a population still gets only that population's shift lines.
        given = [sh for sh in ps.shifts if chart_render.shift_for_asked_population(sh, ps.asked_groups)]
        ps.shifts_given = given
        if len(given) < len(ps.shifts):
            ps.shifts_skipped.append(f"{len(ps.shifts) - len(given)} computed shift(s) not given to the model or drawn in the shift chart: not about the population asked")
        if not given:
            return NO_SHIFTS_NOTE
        return shifts_block(given, ranking=ps.ranking)
    return shifts_block(ps.shifts, ranking=ps.ranking)


def answer_shifts(ps) -> list:
    """The computed shift lines that reach the answer: the lines given to the model, drawn in the shift chart and printed under
    "See the numbers" (the main chart's band-and-population scope), never the ones that scope left out (round 8, C4)."""
    given = getattr(ps, "shifts_given", None)
    return list(ps.shifts if given is None else given)


def _bands_of(subs: list) -> str:
    bands = {b for b in ((getattr(x, "band", "") or "").strip() for x in subs) if b}
    return next(iter(bands)) if len(bands) == 1 else ""


def _corroborate(lib, ps: "Prestep", subs: list[Sub], band: str) -> str:
    """Round 7: check a big gap between the charted groups, or a large computed move, against other reports; and give each
    related measure its own pattern line (A6.4). Sets ps.corroboration and ps.companion_patterns; returns the notes block for
    the model ("" when nothing fired). Reads only."""
    text = " ".join(getattr(x, "text", "") or "" for x in subs)
    ps.corroboration, ps.companion_patterns = {}, []
    ch = ps.chart or {}
    gap = None
    if ch.get("kind") == "pop" and len(ps.pop_groups) >= 2:
        gap = corroborate_mod.check_groups(lib, ch, ps.table_rows, text, ps.pop_groups, "pop", band)
    elif ch.get("kind") == "pair" and ch.get("bars"):
        gap = corroborate_mod.check_groups(lib, ch, ps.table_rows, text, [], "ai", band)
    if len(ps.pop_groups) >= 2 and ch.get("kind") == "pop":
        for c in ps.companions:
            if not c.get("rows"):
                continue
            cp = corroborate_mod.companion_pattern(lib, c["metric"], ps.pop_groups, text, band)
            if cp:
                ps.companion_patterns.append(cp)
        if gap is None and any(cp.get("sized") for cp in ps.companion_patterns):
            gap = corroborate_mod.check_groups(lib, ch, ps.table_rows, text, ps.pop_groups, "pop", band, force=True)
    reach = answer_shifts(ps)                  # round 8, C4: only a move that reaches the answer is checked
    move = corroborate_mod.check_moves(lib, reach, text) if reach else None
    rec = gap or move
    if gap and move:
        gap["move"] = move
    ps.corroboration = rec or {}
    parts = [corroborate_mod.notes_block(gap)] if gap else []
    if move:
        parts.append(corroborate_mod.notes_block(move))
    for cp in ps.companion_patterns:
        parts.append(f"RELATED MEASURE PATTERN (computed; a different metric, never merged with the asked metric's line): {cp['line']}")
    return "\n".join(p for p in parts if p)


def _order_note(picked: list[dict]) -> str:
    """The order table rows follow: newest data period first, then the more recent publisher."""
    seen: list[str] = []
    for r in sorted(picked, key=lambda r: (-fg.period_year(r.get("data_period")), -fg._year_num(r.get("report_year")))):
        label = f"{r['source']} {r['report_year']} ({r['data_period']})" if r.get("data_period") else f"{r['source']} {r['report_year']}"
        if label not in seen:
            seen.append(label)
    if len(seen) < 2:
        return ""
    return "Table row order, newest data period first: " + "; ".join(seen[:8]) + ". Follow this order in every table."


def table_kinds_note(picked: list[dict]) -> str:
    """When the sent rows hold more than one kind of figure, say each kind is its own table."""
    kinds = []
    for r in picked:
        k = fg.row_table_kind(r)
        if k in fg.TABLE_KIND_LABELS and k not in kinds:
            kinds.append(k)
    if len(kinds) < 2:
        return ""
    return ("Separate tables by kind of figure: " + "; ".join(fg.TABLE_KIND_LABELS[k] for k in kinds)
            + ". A count of people and a percent never share a column, a percent of headcount is never a spend row, and "
              "gross margin and other margins are never rows of the spend table. Give headcount counts and headcount mix "
              "as two tables next to each other. A row's line says 'table: ...' for the headcount and margin kinds; "
              "a row with no table tag is spend.")


def band_order_note(picked: list[dict]) -> str:
    """Size bands in the order a table lists them: smallest to largest."""
    seen: list[str] = []
    for r in sorted(picked, key=lambda r: fg.band_sort_key(r["band"])):
        b = (r["band"] or "").strip()
        if b and fg.parse_band(b) is not None and b not in seen:
            seen.append(b)
    if len(seen) < 2:
        return ""
    return ("Row order in every table: rows with no size band (a public index) first, then bands smallest to largest ("
            + "; ".join(seen[:8]) + "), and inside one band the newest edition first.")


def derived_counts_note(picked: list[dict]) -> str:
    """Derived headcount counts (share x total) for the headcount mix table, one line each, labelled derived."""
    lines = fg.derive_headcount_counts(picked)
    if not lines:
        return ""
    return ("DERIVED HEADCOUNT COUNTS for the headcount mix table (give each with its share, in a column labelled "
            "derived, and name the total and where it comes from; do not work out any other count yourself): "
            + " | ".join(lines))


def unsent_report_source(lib):
    """`extra` for table_cite: a Sources entry for a report a computed shift reads from but no document was sent for, built
    from the stored report record (title from the endpoint's own printed source, report and year; the report's landing URL, or
    none and then it is cited by name). None when the report is not on file, so a marker is never invented."""
    state: dict = {}

    def extra(row: dict):
        if "reports" not in state:
            state["reports"] = {r["report_slug"]: r for r in lib.list_benchmark_reports()}
            state["landings"] = fg.resolve_landings(lib)
        slug = row.get("report_slug") or ""
        if not slug or slug not in state["reports"]:
            return None
        link = (state["landings"].get(slug) or {}).get("url", "")
        return {"title": _doc_title(row), "url": link, "type": "library", "figures": True,
                "label": fg.report_cite_label(dict(row, link=link))}
    return extra


def table_cite(citations: list, sent_docs: list[dict], extra=None):
    """cite(row) -> the [n] the Sources list uses for the row's report document, or None when that report was not
    sent. A report the prose already cited keeps its number; one it did not is appended to `citations` (same
    entry shape extract_citations builds, next number), so every table row's marker resolves to a Sources entry."""
    by_ident = {tuple(d["identity"]): d for d in sent_docs if d.get("identity")}
    by_slug: dict = {}
    built: dict = {}
    for d_ in sent_docs:
        if d_.get("identity"):
            by_slug.setdefault(d_["identity"][0], []).append(d_)

    def cite(row: dict):
        d = by_ident.get(_row_identity(row))
        if d is None:
            # Round 17, item 9: a row of a report that WAS sent but prints its source or year differently (the identity keys on the
            # printed source, report and year) takes the report's own Sources entry, never a second one built from the stored record.
            same = by_slug.get(row.get("report_slug"), [])
            if len(same) > 1:
                # Round 18, item 4: one report can be sent as more than one document (its rows print the year or the source two ways).
                # A row of that report takes the document whose printed source and report match its own, else the first one sent, so the
                # report keeps the one Sources entry the model already cited (turn 325's Mostly Metrics break lines were [10], not [6]).
                match = [x for x in same if _norm(x["identity"][1]) == _norm(row.get("source")) and _norm(x["identity"][2]) == _norm(row.get("report"))]
                same = match or same
            if same:
                d = same[0]
        if d is None:
            # Round 18, item 4: a report that took a Sources entry through `extra` keeps that one entry (a report slug names one edition).
            # Two rows of it that spell the title two ways (a computed shift line carries the report's display name, a break line did
            # not) used to build two entries, turn 325's [6] and [10].
            d = built.get(row.get("report_slug") or "")
        if d is None and extra is not None:
            # A report that was not sent but a computed shift line reads from: its Sources entry is built from the stored
            # report record, once. `extra(row)` returns {title, url, type, label?} or None.
            d = extra(row)
            if d:
                by_ident[_row_identity(row)] = d
                if row.get("report_slug"):
                    built[row["report_slug"]] = d
        if d is None:
            return None
        for c in citations:
            if c.get("figures") and c.get("title") == d["title"] and c.get("url") == d["url"]:
                return c["n"]
        entry = {"n": len(citations) + 1, "title": d["title"], "url": d["url"], "type": d["type"]}
        for k in ("article_id", "provider", "label"):
            if d.get(k):
                entry[k] = d[k]
        entry["figures"] = True
        citations.append(entry)
        return entry["n"]

    def _entry(n):
        for c in citations:
            if c.get("n") == n:
                return c
        return None

    def use(row: dict, line=None):
        """Page tags (2026-12): `row` is printed in this answer (a table row, a computed line's endpoint, a plans line). Its page,
        if the row recorded one, joins its report's Sources entry through a scratch list that linklib.page_tags.finalize
        turns into the entry's `pages`. Returns the [n] like cite(). Only the `page` column is read, never a note."""
        n = cite(row)
        pg = fg.page_clean(row.get("page")) if n else ""
        if pg:
            e = _entry(n)
            if e is not None:
                e.setdefault("_pg", []).append((pg, line) if line is not None else pg)
        return n

    def peek(row: dict):
        """The [n] an existing Sources entry already has for the row's report, or None. Never adds an entry."""
        d = by_ident.get(_row_identity(row))
        if d is None:
            same = by_slug.get(row.get("report_slug"), [])
            if len(same) > 1:
                match = [x for x in same if _norm(x["identity"][1]) == _norm(row.get("source")) and _norm(x["identity"][2]) == _norm(row.get("report"))]
                same = match or same
            if same:
                d = same[0]
        if d is None:
            d = built.get(row.get("report_slug") or "")
        if d is None:
            return None
        for c in citations:
            if c.get("figures") and c.get("title") == d["title"] and c.get("url") == d["url"]:
                return c["n"]
        return None

    cite.use = use
    cite.peek = peek
    return cite


def dedupe_docs(docs: list[dict]) -> list[dict]:
    """Drop a document already present (same title and body) so two sub-queries
    that found the same report send it once. Workbook definition cards go
    first, then the figures, each group in its original order: the workbook
    definition governs, so nothing outranks it in the prompt."""
    seen: set = set()
    out = []
    for d in docs:
        key = (d["title"], d["body"])
        if key not in seen:
            seen.add(key)
            out.append(d)
    return ([d for d in out if d["title"].endswith(CARD_SUFFIX)]
            + [d for d in out if not d["title"].endswith(CARD_SUFFIX)])
