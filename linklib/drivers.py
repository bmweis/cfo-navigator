"""What moves a benchmark metric, from a split ONE report prints (Phase 2 of the drivers work, 2026-12).

Gross margin runs lower for cloud platforms than for horizontal SaaS; CAC payback rises with ACV. An answer shows that as
a small "What moves it" chart, but only from stored figures: a report that prints the metric for several values of one
driver dimension (the same definition, period and statistic, rows differing only on that dimension). Never from anyone's
priors, and never from a number the code works out.

The driver dimensions per metric are data (`metric_drivers`, loaded as a TSV on /admin/fpa-buddy/figures, started from
standard_slices.DRIVER_SEED). Reads only: pure functions over the rows `find_figures` returns (each carries `std`), plus one
extra `find_figures` call per answer (SQL, no model call). A split needs a stamped `std` value on the dimension, so a slice
map row (deal_size, motion, business_type...) is what makes a report's split findable; an unstamped split is invisible.
"""
from __future__ import annotations

import re

from . import chart_render as cr
from . import figures as fg
from . import standard_slices as ss
from . import table_render as tr

DRIVER_CHARTS_MAX = 2          # at most this many dimensions are drawn, in the metric's rank order
CHART_MIN_VALUES = 3           # fewer values than this is a sentence only, no chart
FETCH_LIMIT = 800

DIM_NAMES = {"business_type": "business type", "size": "company size", "deal_size": "ACV", "motion": "sales motion",
             "pricing": "pricing model", "ai_role": "AI role", "stage": "company stage", "ownership": "ownership",
             "market": "market",
             "employees": "headcount"}
# A dimension whose values have a natural order keeps it; any other sorts good end first.
ORDERED = ("size", "deal_size", "stage", "employees", "motion", "pricing")
PRICING_ORDER = ("subscription", "per_seat", "hybrid", "usage", "outcome")     # a pricing split reads in this order
VALUE_LABELS = {
    "business_type": {"horizontal": "Horizontal SaaS and back office", "vertical": "Vertical SaaS", "security": "Security and identity",
                      "data_dev_tools": "Data infra and developer tools", "gtm": "GTM (martech and salestech)",
                      "fintech": "Fintech and payments", "cloud_infra": "Cloud platforms and infra",
                      "marketplace_consumer": "Marketplaces and consumer"},
    "motion": {"slg": "Sales-led", "plg": "Product-led", "hybrid": "Hybrid"},
    "pricing": {"subscription": "Subscription", "per_seat": "Per-seat", "usage": "Usage-based", "hybrid": "Hybrid",
                "outcome": "Outcome-based"},
    "ai_role": {"core": "AI-native", "supporting": "AI-enabled", "none": "Non-AI"},
    "stage": {"early": "Early stage", "growth": "Growth stage", "late": "Late stage"},
    # an ownership split draws at the most detailed level the report prints (vc, pe, bootstrapped, public); a pooled
    # equity-backed row is labelled as the report prints it (see label_of)
    "ownership": {"vc": "VC-backed", "pe": "PE-backed", "bootstrapped": "Bootstrapped", "public": "Public",
                  "equity_backed": "Equity-backed"},
    "market": {"b2b_saas": "B2B SaaS", "b2c": "Consumer", "non_saas": "Non-SaaS", "infrastructure": "Infrastructure"},
}
_OTHER_DIMS = ("cohort", "entity", "market", "pricing", "employees", "stage", "ownership", "ownership_detail", "deal_size", "ai_role",
               "motion", "business_type")


def _stat_ok(r: dict) -> bool:
    """A typical figure (median or mean): a split compares like with like, one statistic across the values."""
    return fg.stat_of(r).strip().lower() in ("median", "mean")


def _eligible(r: dict) -> bool:
    return (not fg.is_estimate(r) and not fg.is_company_row(r) and not fg.is_long_run(r) and not fg.statistic_not_printed(r)
            and cr.unit_suffix(fg.unit_of(r)) is not None and cr._num(r) is not None and _stat_ok(r))


def value_of(r: dict, dim: str):
    """The row's value on the driver dimension, or None. `size` is the printed company-size band (parsed, so "$20-50M" and
    "$20M-$50M" are one); any other dimension is its standard-view value."""
    if dim == "size":
        if not fg.size_basis_comparable(r.get("band_basis")):
            return None
        b = fg.parse_band(r.get("band"))
        return fg._band_key(r.get("band")) if b is not None and b["kind"] == "money" else None
    if dim == "ownership":
        # the most detailed level the row carries: vc or pe under equity_backed, else the top level
        std = r.get("std") or {}
        return std.get("ownership_detail") or std.get("ownership") or None
    v = (r.get("std") or {}).get(dim)
    if dim == "deal_size":
        # std.deal_size only says the row is an ACV split. The value is the PRINTED band, so two printed bands that share one
        # std bucket (<$5K and $5K-$10K are both "<$10k") are two values, never one ambiguous value.
        return fg._band_key(r.get("band")) if v else None
    if dim == "motion" and v:
        # std.motion only says the row is a sales-motion split. The value is the PRINTED label ("Field Sales" and "Inside Sales"
        # both stamp slg but are two values), read from the field the motion was mapped from. A profile-filled motion has no
        # printed label of its own and keeps the standard value.
        return _motion_text(r).lower() or v
    return v or None


def _motion_text(r: dict) -> str:
    """The row's printed motion label: the band when the motion was read from it, else the segment, with a leading
    "primary mode:" removed (KeyBanc 2018 prints "primary mode: Field Sales")."""
    src = (r.get("std") or {}).get("motion_src")
    if src not in ("band", "segment"):
        return ""            # filled by a report profile (or not read from a printed string): there is no printed label
    t = " ".join(str(r.get(src) or "").split())
    return re.sub(r"^primary mode\s*:\s*", "", t, flags=re.I)


def _sentence_case(t: str) -> str:
    """First letter up, the rest down; a short all-capitals acronym ("SLG") stays."""
    t = t.strip()
    if re.fullmatch(r"[A-Z]{2,5}", t):
        return t
    return t[:1].upper() + t[1:].lower()


_MOTION_LEAD = re.compile(r"^(?:primary mode|distribution mode)\s*:\s*|^mode\s+", re.I)
_MOTION_SCOPE = re.compile(r"^excl\.?\s*([^;]+?)\s*;\s*", re.I)
_MOTION_TAIL = re.compile(r"\s+(?:(?:gtm|growth)\s+)?motion$", re.I)


def motion_parts(text) -> tuple[str, str]:
    """(label term, scope sentence) for a printed motion string. "distribution mode: Field sales" and "mode Web-Based Sales" read
    "Field sales", "Web-based sales"; "excl. <$10MM ARR; Field Sales" reads "Field sales" with the scope "Excludes companies
    under $10M ARR."; "sales-led GTM motion" reads "Sales-led". The printed string stays in the record."""
    t = " ".join(str(text or "").split())
    t = _MOTION_LEAD.sub("", t)
    scope = ""
    m = _MOTION_SCOPE.match(t)
    if m:
        t = t[m.end():]
        q = re.sub(r"<\s*\$?\s*(\d+(?:\.\d+)?)\s*(?:MM|M)\b", r"under $\1M", m.group(1).strip(), flags=re.I)
        scope = f"Excludes companies {q}."
    t = _MOTION_TAIL.sub("", t)
    return _sentence_case(t), scope


_PRICING_LEAD = re.compile(r"^(?:primary pricing model|licensing model)\s*:\s*", re.I)
_PRICING_TAIL = re.compile(r"\s+(?:pricing models?|business models?|businesses)$|\s+pricing(?=\s*\(|$)", re.I)


def pricing_term(text) -> str:
    """The pricing term of a printed string: "primary pricing model: hybrid pricing (subscription plus variable)" reads "Hybrid
    pricing (subscription plus variable)", "licensing model: Usage-Based" reads "Usage-based", "Subscription invoicing
    businesses" reads "Subscription invoicing"."""
    t = _PRICING_LEAD.sub("", " ".join(str(text or "").split()))
    for _ in range(2):                          # "Consumption pricing businesses" loses both tails
        t = _PRICING_TAIL.sub("", t)
    return _sentence_case(t)


_ACV_LEAD = re.compile(r"^(?:median\s+)?(?:(?:19|20)\d{2}\s+)?ACV\b\s*:?\s*", re.I)
_ACV_TAIL = re.compile(r"\s*\b(?:median\s+)?ACV\s*$", re.I)


def acv_band(text) -> str:
    """A printed ACV band without its ACV wording and in one spelling: "ACV: <$1K ACV" and "median ACV Below $5K ACV" lose the
    wording, "Less than $1k" reads "<$1K", "Greater than $250k" and "Over $100K" read ">", "Below", "Sub" and "Sub-" read "<",
    and a lower-case k reads K. The caller appends " ACV" once."""
    s = " ".join(str(text or "").split())
    for _ in range(3):
        s2 = _ACV_TAIL.sub("", _ACV_LEAD.sub("", s)).strip()
        if s2 == s:
            break
        s = s2
    s = re.sub(r"^(?:less than|below|under|sub[\s-]?)\s*(?=[$\d])", "<", s, flags=re.I)
    s = re.sub(r"^(?:greater than|more than|over|above)\s*(?=[$\d])", ">", s, flags=re.I)
    return re.sub(r"(\$\d+(?:\.\d+)?)k\b", lambda m: m.group(1) + "K", s)


# A motion value's place in a split: sales-led first (field, then inside), then hybrid or mixed, then product-led, internet or
# self-serve. Within a group the report's printed order is kept.
def _motion_rank(row: dict) -> tuple:
    std_m = (row.get("std") or {}).get("motion")
    text = _motion_text(row).lower()
    group = {"slg": 0, "hybrid": 1, "plg": 2}.get(std_m, 1)
    sub = 0 if "field" in text else 1 if "inside" in text else 2
    return (group, sub if group == 0 else 0)


def label_of(r: dict, dim: str, value) -> str:
    if dim == "size":
        return tr.band_display(tr._cell(r.get("band")))
    if dim == "deal_size":
        return f"{acv_band(tr._cell(r.get('band')))} ACV"
    if dim == "employees":
        return f"{value} employees"
    if dim == "motion":
        return motion_parts(_motion_text(r))[0] or VALUE_LABELS["motion"].get(value, str(value))
    if dim == "pricing" and (r.get("std") or {}).get("pricing_src") == "segment":
        return pricing_term(r.get("segment")) or VALUE_LABELS["pricing"].get(value, str(value))
    if dim == "ownership" and value == "equity_backed":
        # a pooled equity row keeps the label the report prints ("Minority / Growth"), never "VC" or "PE"
        return " ".join(str(r.get("segment") or "").split()) or VALUE_LABELS["ownership"]["equity_backed"]
    known = VALUE_LABELS.get(dim, {}).get(value)
    if known:
        return known
    if dim == "pricing":                       # an unmapped pricing value reads like the mapped ones: no trailing "pricing"
        return pricing_term(str(value).replace("_", " ")) or str(value)
    if dim in ("business_type", "motion"):     # a lower-case printed value is sentence-cased like motion and pricing
        t = _sentence_case(str(value).replace("_", " "))
        return re.sub(r"\bSaas\b", "SaaS", t)
    return str(value)


def _ownership(r: dict) -> str:
    """"public" when a printed segment starts with it ("public, Vertical SaaS"). A split of private companies and the same
    split of public ones are two groups, whether or not the report's cohort is stamped."""
    return "public" if str(r.get("segment") or "").strip().lower().startswith("public") else ""


def _pop(r: dict) -> str:
    """The population a split row is about: "public" for a public-company row (the standard view says cohort public, else the
    segment starts with it), else "" (private or all companies). A split never mixes the two."""
    if (r.get("std") or {}).get("cohort") == "public":
        return "public"
    return _ownership(r)


def pop_label(r: dict) -> str:
    """The admin record's word for a row's population: "public", "private" (a printed "private" segment) or "all"."""
    if _pop(r):
        return "public"
    return "private" if str(r.get("segment") or "").strip().lower().startswith("private") else "all"


def _group_key(r: dict, dim: str) -> tuple:
    std = r.get("std") or {}
    others = tuple(std.get(d) or "" for d in _OTHER_DIMS if d != dim and not (dim == "ownership" and d == "ownership_detail"))
    band_is_driver = dim in ("size", "deal_size", "employees") or (dim == "motion" and std.get("motion_src") == "band")
    band = "" if band_is_driver else fg._band_key(r.get("band"))   # for these the band IS the driver
    return (r.get("report_slug"), std.get("metric") or fg.name_key(r.get("metric")) or "", cr._def_key(r, True),
            str(r.get("data_period") or "").strip().lower(), fg.stat_of(r).strip().lower(), cr.unit_suffix(fg.unit_of(r)),
            fg.denominator_group(r.get("denominator"))[0], std.get("rate_period") or "", band, others, _pop(r))


def _populations_ok(r: dict, dim: str, asked: set, allow_public: bool = False) -> bool:
    """A row belongs to the split when it carries no population except the driver's own dimension (a public cohort, a
    performance tier, a single company...), unless the question named it."""
    own = {"size": None}.get(dim, dim)
    own_dims = (own, "ownership_detail") if dim == "ownership" else (own,)
    pops = [p for p in fg.row_populations(r) if p[0] not in own_dims and not (allow_public and p == ("cohort", "public"))]
    return all((d, v) in asked or (d, "*") in asked for d, v in pops)


def _drop_containing_bands(by_val: dict) -> dict:
    """A report can print cumulative bands beside partition bands for one metric ("<$10K" and "<$50K" beside "$10K-$50K"). A band
    that contains another printed band is not a separate group of companies, so it is dropped and the partition is kept."""
    parsed = {v: fg.parse_band(r.get("band")) for v, r in by_val.items()}
    parsed = {v: b for v, b in parsed.items() if b is not None and b["kind"] == "money"}
    gone = {v for v, a in parsed.items()
            if any(w != v and a["lo"] <= b["lo"] and a["hi"] >= b["hi"] and (a["lo"], a["hi"]) != (b["lo"], b["hi"])
                   for w, b in parsed.items())}
    return {v: r for v, r in by_val.items() if v not in gone} if gone else by_val


def _natural_order(dim: str, by_val: dict) -> list:
    values = list(by_val)
    if dim in ("size", "deal_size"):
        return sorted(values, key=lambda v: fg.band_sort_key(by_val[v].get("band")))
    if dim == "motion":
        return sorted(values, key=lambda v: _motion_rank(by_val[v]))       # stable: the printed order within a group
    allowed = PRICING_ORDER if dim == "pricing" else fg.SV_ALLOWED.get(dim)
    if allowed:
        return sorted(values, key=lambda v: allowed.index(v) if v in allowed else len(allowed))
    return list(values)


def _def_matches(key, prefer) -> bool:
    """A split's definition matches the main chart's first section. An unknown definition goes with any."""
    return prefer is None or key is None or key == prefer


def find_splits(rows: list[dict], dim: str, asked: set, min_values: int = 2, prefer_def=None, allow_public: bool = False) -> list[dict]:
    """Every split of `rows` on one driver dimension, best first: one report, one definition, one period, one statistic,
    rows that differ only on the dimension. A group with two different numbers for one value (the SAME printed band printed
    twice) is ambiguous and is not a split. Order: a definition that matches `prefer_def` first, then the newest edition
    (outside any recency window: a dated split is better than none), then more values, then the report slug. Each is
    {"dim", "slug", "rows": [(value, row)], "top", "def"}."""
    groups: dict = {}
    for r in rows:
        if not _eligible(r) or not _populations_ok(r, dim, asked, allow_public):
            continue
        v = value_of(r, dim)
        if v is None:
            continue
        groups.setdefault(_group_key(r, dim), []).append((v, r))
    cands = []
    for key, items in groups.items():
        by_val: dict = {}
        bad = False
        for v, r in items:
            if v in by_val and cr._num(by_val[v]) != cr._num(r):
                bad = True
                break
            by_val.setdefault(v, r)
        if dim in ("size", "deal_size"):
            by_val = _drop_containing_bands(by_val)
        if bad or len(by_val) < min_values:
            continue
        top = min(by_val.values(), key=cr._edition_key)
        dkey = cr._def_key(top, True)
        cands.append((1 if _pop(top) else 0, 0 if _def_matches(dkey, prefer_def) else 1, cr._edition_key(top), -len(by_val), str(key[0]),
                      key, by_val, top, dkey))
    cands.sort(key=lambda c: c[:5])
    out = []
    for _p, _m, _e, _n, _s, key, by_val, top, dkey in cands:
        order = _natural_order(dim, by_val)
        out.append({"dim": dim, "slug": top.get("report_slug"), "rows": [(v, by_val[v]) for v in order], "top": top, "def": dkey,
                    "population": _pop(top), "population_label": pop_label(top)})
    return out


def find_split(rows: list[dict], dim: str, asked: set, min_values: int = 2, prefer_def=None, allow_public: bool = False) -> dict | None:
    """The best split (see find_splits) or None."""
    found = find_splits(rows, dim, asked, min_values, prefer_def, allow_public)
    return found[0] if found else None


def _direction_sort(split: dict, direction: str) -> list:
    items = list(split["rows"])
    if split["dim"] in ORDERED:
        return items
    rev = direction != "lower"        # high to low for a higher-is-better (or neutral) metric; lowest first when lower is better
    return sorted(items, key=lambda it: cr._num(it[1]), reverse=rev)


def newer_in_series(slug, editions: dict, families: dict) -> bool:
    """True when a report of the same series as `slug` has a newer edition among the stored reports. `editions` is
    {slug: edition key, larger = newer} and `families` {slug: family key}, both over every edition of the metric."""
    fam, mine = families.get(slug), editions.get(slug)
    if fam is None or mine is None:
        return False
    return any(f == fam and o != slug and editions.get(o, mine) > mine for o, f in families.items())


def spec_for(split: dict, metric: str, direction: str, main_defs: set, older: bool = False) -> dict | None:
    """The "driver" chart for one split, or None under CHART_MIN_VALUES values. `older` is True when the split's report is not
    the newest edition of its own series (a newer one exists that does not print the split); the title says so. The title
    always names the period."""
    items = _direction_sort(split, direction)
    if len(items) < CHART_MIN_VALUES:
        return None
    top = split["top"]
    unit = cr.unit_suffix(fg.unit_of(top))
    stat = fg.stat_of(top).strip().capitalize()
    period = tr._cell(top.get("data_period"))
    low = metric if metric[:2].isupper() else metric[:1].lower() + metric[1:]      # "CAC payback" keeps its capitals
    pub = split.get("population") == "public"
    title = f"What moves it: {low} by {DIM_NAMES[split['dim']]}"
    # The wide layout carries the source, period and statistic in a subtitle (E3), so the title stays short; a public split
    # says so there, as #839 did in the title.
    sub = ", ".join(x for x in (cr._short(top), period, stat.lower() if stat else "") if x)
    subtitle = f"{sub}{' (older edition)' if older else ''}{' (public companies)' if pub else ''}"
    order = ("Sorted from the good end." if split["dim"] not in ORDERED and direction != "neutral"
             else "Sorted high to low." if split["dim"] not in ORDERED
             else "Sales-led first, then hybrid, then product-led." if split["dim"] == "motion"
             else "Subscription first, then per-seat, hybrid, usage-based and outcome-based." if split["dim"] == "pricing"
             else "In the order the report prints the groups.")
    dkey = cr._def_key(top, True)
    basis = ""
    if dkey is not None and dkey not in main_defs:
        den = tr._cell(str(top.get("denominator") or ""))
        basis = f" Basis: {den}." if den else ""
    good = {"lower": cr._dir_key("lower", unit), "neutral": "More is not better or worse, so there is no good end.",
            "higher": "Higher is better, so the scale runs from lower on the left to higher on the right."}[direction]
    scopes = []
    if split["dim"] == "motion":
        for _v, r in items:
            sc = motion_parts(_motion_text(r))[1]
            if sc and sc not in scopes:
                scopes.append(sc)
    key = f"{stat}{', public companies' if pub else ''}.{basis} {' '.join(scopes) + ' ' if scopes else ''}{order} {good}"
    return cr.layout({"kind": "driver", "title": title, "subtitle": subtitle, "unit": unit, "dir": direction, "key": key.strip(),
                      "rows": [{"label": label_of(r, split["dim"], v), "v": cr._num(r)} for v, r in items],
                      "slugs": [split["slug"]]})


def _pick(rows: list[dict], dim: str, asked: set, first_def, allow_public: bool = True) -> tuple[dict | None, dict | None]:
    """(the split to draw, a split on another definition for "See the numbers"). The drawn split matches the main chart's
    first section when one does; the other is offered only then (with no match, the one used names its own definition)."""
    found = find_splits(rows, dim, asked, prefer_def=first_def, allow_public=allow_public)
    if not found:
        return None, None
    best = found[0]
    alt = None
    if first_def is not None and _def_matches(best["def"], first_def):
        alt = next((f for f in found[1:] if f["def"] is not None and not _def_matches(f["def"], first_def)
                    and f.get("population") == best.get("population")), None)
    return best, alt


def diagnose(rows: list[dict], dim: str, asked: set, allow_public: bool = True) -> tuple[str, dict | None]:
    """(why no split was found on `dim`, the closest candidate or None). The candidate is the largest group of rows that was
    nearest to a split: {"report", "values"} (printed labels). Reasons are plain sentences for the admin report."""
    valued = [r for r in rows if value_of(r, dim) is not None]
    if not valued:
        return f"no row in any report carries a standard-view value for {DIM_NAMES.get(dim, dim)}", None
    elig = [r for r in valued if _eligible(r)]
    if not elig:
        return "rows carry it but none is a median or mean figure with a unit (or they are estimates or single-company rows)", None
    okp = [r for r in elig if _populations_ok(r, dim, asked, allow_public)]
    if not okp:
        return "rows carry it but only for another population (a tier, a stage, a pricing slice...) the question did not name", None
    groups: dict = {}
    for r in okp:
        groups.setdefault(_group_key(r, dim), []).append((value_of(r, dim), r))
    best = max(groups.values(), key=len)
    vals = {}
    ambiguous = False
    for v, r in best:
        if v in vals and cr._num(vals[v]) != cr._num(r):
            ambiguous = True
        vals.setdefault(v, r)
    cand = {"report": best[0][1].get("report_slug"), "values": [label_of(r, dim, v) for v, r in vals.items()]}
    if ambiguous:
        return "a value is printed twice with different numbers in one report, so the split is ambiguous", cand
    return "no report prints two or more values in one definition, period and statistic", cand


def _cand(sp: dict) -> dict:
    return {"report": sp["slug"], "values": [label_of(r, sp["dim"], v) for v, r in sp["rows"]], "population": sp.get("population_label") or sp.get("population") or "all"}


def _plan(lib, main_rows: list[dict], question: str = "") -> tuple[dict | None, dict]:
    """(plan or None, record). The record is for the admin report and is never empty: `skipped` says why drivers did not run, and
    `tried` holds, for each dimension the metric's driver map names, the candidate split found and why it was dropped."""
    live = [r for r in cr._chartable(main_rows) if not fg.statistic_not_printed(r)]
    base = {(r.get("std") or {}).get("metric") for r in live if not r.get("older_edition")}
    if base:                       # a carried-in older edition never adds a metric (turn 171)
        live = [r for r in live if not r.get("older_edition") or (r.get("std") or {}).get("metric") in base]
    metrics = {(r.get("std") or {}).get("metric") for r in live}
    if len(metrics) != 1 or None in metrics or "" in metrics:
        return None, {"skipped": "the turn's rows are not one standard-view metric", "tried": []}
    metric = metrics.pop()
    registered = ss.drivers_for(ss.load_drivers(lib), metric)
    if not registered:
        return None, {"metric": metric, "skipped": "the metric has no driver map", "tried": []}
    asked = fg.asked_populations(question)
    tried = [{"dim": d, "outcome": "dropped", "reason": "named in the question, so it is already in the answer"}
             for d in registered if any(a[0] == d for a in asked)]
    dims = [d for d in registered if not any(a[0] == d for a in asked)]      # a dimension the question named is already in the answer
    if not dims:
        return None, {"metric": metric, "skipped": "the question named every driver dimension", "tried": tried}
    hint = (question or "") + (" ACV" if any(d in ("deal_size", "employees") for d in dims) else "")
    res = fg.find_figures(lib, metric, band=None, all_editions=True, limit=FETCH_LIMIT, include_illustrative=False,
                          basis_hint=hint, population_text=None)
    pool = list(res.get("rows") or [])
    groups, _ = cr.split_definitions(live)
    first_def = groups[0][0] if groups else None
    all_defs = {cr._def_key(r, True) for r in live} - {None}
    splits, none = [], []
    for d in dims:
        sp, alt = _pick(pool, d, asked, first_def)
        skipped_n = sum(1 for r in pool if d == "motion" and (r.get("std") or {}).get("motion_skip")) if d == "motion" else 0
        extra = ({"band_motion_skipped": skipped_n,
                  "band_motion_skipped_why": "the segment names another split (target customer, delivery mode, pricing or licensing model)"}
                 if skipped_n else {})
        if sp is None:
            none.append(d)
            why, cand = diagnose(pool, d, asked)
            tried.append({"dim": d, "outcome": "dropped", "reason": why, **({"candidate": cand} if cand else {}), **extra})
        elif len(splits) < DRIVER_CHARTS_MAX:
            sp["alt"] = alt
            splits.append(sp)
            tried.append({"dim": d, "outcome": "drawn", "candidate": _cand(sp), **extra})
        else:
            tried.append({"dim": d, "outcome": "dropped", "reason": f"at most {DRIVER_CHARTS_MAX} driver charts are drawn", "candidate": _cand(sp), **extra})
    sent: list[dict] = []
    seen = set()
    for sp in splits:
        for _v, r in sp["rows"] + ((sp.get("alt") or {}).get("rows") or []):
            k = (r.get("report_slug"), r.get("figure_key"))
            if k not in seen:
                seen.add(k)
                sent.append(r)
    out = {"metric": metric, "dims": dims, "splits": splits, "rows": sent, "none": none, "first_def": first_def,
           "direction": fg.metric_direction(live[0]), "main_defs": {first_def} if first_def else all_defs,
           "editions": fg.report_editions(pool), "families": {r.get("report_slug"): fg._family(r) for r in pool}}
    return out, {"metric": metric, "skipped": "", "tried": tried}


def plan(lib, main_rows: list[dict], question: str = "") -> dict | None:
    """Look for splits for the turn's one metric. `main_rows` are the rows the main chart is built from. Returns
    {"metric", "dims", "splits": [split], "rows": [rows to send], "none": [dims with no split]} or None when the metric has
    no driver map, the question already named every dimension, or nothing was found. Reads only. The lookup is not limited
    to the recency window: a split is the newest edition that prints it, however old, and says so in its title."""
    return _plan(lib, main_rows, question)[0]


# A driver chart sits under a one-metric range chart, under a turn's planning-heuristic chart (a heuristic is not a measured
# range, so the survey split beside it is the only measured chart), or under no chart at all. Any other main chart (a pair,
# a stack, a cost bar, several metrics) is several line items, never one metric.
CHART_KINDS_OK = (None, "range", "driver")


def settle_record(record: dict, finalized: dict | None, chart_kind: str | None) -> dict:
    """The final admin record: a split planned but not drawn gets the reason (rows cut for length, fewer than three values, or the
    main chart is not a range chart). Mutates and returns `record`."""
    drawn = {d["dim"]: d for d in (finalized or {}).get("drawn", [])}
    for t in record.get("tried", []):
        if t.get("outcome") != "drawn":
            continue
        d = drawn.get(t["dim"])
        if d is None:
            t["outcome"], t["reason"] = "dropped", "the split's rows were cut for length before the answer was built"
        elif not d.get("spec"):
            t["outcome"], t["reason"] = "dropped", f"fewer than {CHART_MIN_VALUES} values: named in a sentence only, no chart"
        elif chart_kind not in CHART_KINDS_OK:
            t["outcome"], t["reason"] = "dropped", f"the turn's main chart is a {chart_kind} chart (several line items), so no driver chart is drawn"
    return record


def is_older(plan_: dict, top: dict) -> bool:
    return newer_in_series(top.get("report_slug"), plan_.get("editions") or {}, plan_.get("families") or {})


def finalize(plan_: dict | None, sent_keys: set, question: str = "") -> dict | None:
    """Rebuild the splits from the rows that were really sent (a row cut for length is not in the chart) and draw them."""
    if not plan_:
        return None
    sent = [r for r in plan_["rows"] if (r.get("report_slug"), r.get("figure_key")) in sent_keys]
    asked = fg.asked_populations(question)
    out = []
    for sp in plan_["splits"]:
        again, alt = _pick(sent, sp["dim"], asked, plan_.get("first_def"))
        if again is None:
            continue
        spec = spec_for(again, tr.canonical_display(plan_["metric"]), plan_["direction"], plan_["main_defs"],
                        is_older(plan_, again["top"]))
        out.append({"dim": again["dim"], "split": again, "spec": spec, "alt": alt})
    return {**plan_, "drawn": out, "rows": sent}


def alt_table(plan_: dict, d: dict, cite) -> str:
    """"See the numbers": the split a report prints on another definition than the main chart's, as a small table naming
    that definition. "" when the dimension has no such split."""
    alt = d.get("alt")
    if not alt:
        return ""
    top = alt["top"]
    unit = cr.unit_suffix(fg.unit_of(top)) or ""
    den = tr._cell(str(top.get("denominator") or "")) or "another definition"
    n = tr._use(cite, top)
    mark = f" [{n}]" if n else ""
    pub = ", public companies" if alt.get("population") == "public" else ""
    head = (f"**{plan_['metric']} by {DIM_NAMES[alt['dim']]}, on a different definition**: {cr._short(top)}, "
            f"{tr._cell(top.get('data_period'))}{pub}, {den}.{mark}")
    items = _direction_sort(alt, plan_["direction"])
    name = (lambda r, v: acv_band(tr._cell(r.get("band")))) if alt["dim"] == "deal_size" else (lambda r, v: label_of(r, alt["dim"], v))
    rows = "\n".join(f"| {name(r, v)} | {cr.fmt(cr._num(r))}{unit} | {tr.page_cell([r], cite)} |" for v, r in items)
    return f"{head}\n\n| {DIM_NAMES[alt['dim']].capitalize()} | {fg.stat_of(top).capitalize()} | Page |\n| --- | ---: | --- |\n{rows}"


def split_table(plan_: dict, d: dict, cite) -> str:
    """"See the numbers": the rows behind a drawn driver chart, named with the report, period and definition and cited, so every
    figure the chart and the sentence carry is also printed with its source. "" when the split has no chart."""
    sp = d.get("split")
    if not sp or not d.get("spec"):
        return ""
    top = sp["top"]
    unit = cr.unit_suffix(fg.unit_of(top)) or ""
    den = tr._cell(str(top.get("denominator") or ""))
    n = tr._use(cite, top)
    mark = f" [{n}]" if n else ""
    pub = ", public companies" if sp.get("population") == "public" else ""
    head = (f"**{plan_['metric']} by {DIM_NAMES[sp['dim']]}**: {cr._short(top)}, {tr._cell(top.get('data_period'))}{pub}"
            f"{', ' + den if den else ''}.{mark}")
    items = _direction_sort(sp, plan_.get("direction", "higher"))
    name = (lambda r, v: acv_band(tr._cell(r.get("band")))) if sp["dim"] == "deal_size" else (lambda r, v: label_of(r, sp["dim"], v))
    rows = "\n".join(f"| {name(r, v)} | {cr.fmt(cr._num(r))}{unit} | {tr.page_cell([r], cite)} |" for v, r in items)
    return f"{head}\n\n| {DIM_NAMES[sp['dim']].capitalize()} | {fg.stat_of(top).capitalize()} | Page |\n| --- | ---: | --- |\n{rows}"


def note(finalized: dict | None, asked_drivers: bool = False) -> str:
    """The text block for the model: each split in words, the one sentence it may write, and what it may not say. With no
    split anywhere, a short note allowing a driver to be named only from a cited article, and only when the question asked."""
    if not finalized:
        return ""
    metric = tr.canonical_display(finalized["metric"])
    if not finalized["drawn"]:
        if not asked_drivers:
            return ""
        dims = ", ".join(DIM_NAMES[d] for d in finalized["dims"])
        return (f"WHAT MOVES IT: no stored report splits {metric} by {dims}. If you name what drives it, name it only from a "
                "cited article, with no number; otherwise say that no stored report splits the metric that way.")
    lines = ["WHAT MOVES IT (a split one report prints; the site works out nothing here):"]
    drawn = set()
    for d in finalized["drawn"]:
        sp = d["split"]
        top = sp["top"]
        drawn.add(sp["dim"])
        items = _direction_sort(sp, finalized["direction"])
        vals = "; ".join(f"{label_of(r, sp['dim'], v)} {cr.fmt(cr._num(r))}{cr.unit_suffix(fg.unit_of(r))}" for v, r in items)
        dkey = cr._def_key(top, True)
        den = tr._cell(str(top.get("denominator") or ""))
        diff = ""
        if dkey is not None and dkey not in finalized["main_defs"] and den:
            diff = f" The report's definition ({den}) differs from the main chart's: say so, for example 'on <report>'s <definition> basis'."
        old_txt = (" This report has a newer edition that does not print the split: name its period in the sentence."
                   if is_older(finalized, top) else "")
        alt_txt = (" A split on a different definition is in the numbers below the answer; do not write about it."
                   if d.get("alt") else "")
        pub_txt = (" These are PUBLIC companies: the sentence must say so (for example 'among public companies'), never present the "
                   "split as the typical company's." if sp.get("population") == "public" else "")
        lines.append(f"- {cr._short(top)}, {tr._cell(top.get('data_period'))}, {fg.stat_of(top)} {metric}"
                     f"{' (public companies)' if sp.get('population') == 'public' else ''} by "
                     f"{DIM_NAMES[sp['dim']]}: {vals}.{diff}{old_txt}{alt_txt}{pub_txt}")
    names = ", ".join(DIM_NAMES[x] for x in sorted(drawn))
    lines.append(f"Write ONE sentence about this, cited to that report. Name only {names}. Say what the split shows between its "
                 "ends in plain words (rises with, falls with, ranges from X to Y), with both ends. Do not name or infer any other "
                 "driver: a split by ACV says nothing about sales motion, pricing or company size, and a split by business type "
                 "says nothing about size. Do not explain why. The charts are drawn by the site; do not repeat the numbers beyond "
                 "the two ends.")
    return "\n".join(lines)


# --- flag-only lint -------------------------------------------------------------------------------------------------

_DIM_WORDS = {
    "deal_size": re.compile(r"\bACV\b|\bdeal size\b|\bcontract size\b|\bprice point\b|\bhigher-priced\b|\blower-priced\b|\bticket size\b", re.I),
    "motion": re.compile(r"\bsales[\s-]led\b|\bproduct[\s-]led\b|\bPLG\b|\bSLG\b|\bsales motion\b|\bself[\s-]serve\b|"
                         r"\bfield sales\b|\binside sales\b", re.I),
    "pricing": re.compile(r"\busage[\s-]based\b|\bper[\s-]seat\b|\bpricing model\b|\bseat[\s-]based\b", re.I),
    "size": re.compile(r"\bcompany size\b|\bbigger companies\b|\blarger companies\b|\bsmaller companies\b|\bat scale\b|\bscale (?:helps|matters|improves)\b", re.I),
    "business_type": re.compile(r"\bbusiness type\b|\bvertical SaaS\b|\bhorizontal\b|\binfrastructure (?:companies|businesses)\b|\bdelivery costs?\b", re.I),
    "stage": re.compile(r"\blate[\s-]stage\b|\bearly[\s-]stage\b|\bcompany stage\b", re.I),
    "ownership": re.compile(r"\bVC[\s-]backed\b|\bPE[\s-]backed\b|\bbootstrapped\b|\bequity[\s-]backed\b|\bventure[\s-]backed\b|\bownership\b", re.I),
    "ai_role": re.compile(r"\bAI[\s-]native\b|\bAI[\s-]enabled\b", re.I),
}
# What a report prints for a sales motion when it prints it as a band or segment string (the untagged-splits audit's pattern):
# the lint pattern above plus the printed forms of the other motions.
MOTION_PRINTED = re.compile(_DIM_WORDS["motion"].pattern + r"|\binternet sales\b|\bmixed\b|\bfield[\s-]dominated\b|\bhybrid\b|"
                            r"\bcontact sales\b|\brequest (?:a )?demo\b|\bfree[\s-]trial\b|\bfreemium\b", re.I)
_CAUSAL = re.compile(r"\b(?:drive[sn]?|driving|because|due to|explains?|explained|reflects?|rises? with|falls? with|depends? on|"
                     r"tends? to|take longer|run longer|run shorter|moves?|moving)\b", re.I)
from .sentences import SPLITTER as _SENT


def driver_dimension_problems(text: str, dims_drawn) -> list[dict]:
    """Flag-only: a sentence about what drives the metric that names a dimension other than the split drawn. [] when no
    driver chart was drawn (the sentence is then bound only by the no-split note)."""
    if not dims_drawn:
        return []
    drawn = set(dims_drawn)
    out = []
    for sent in _SENT.split(text or ""):
        if not _CAUSAL.search(sent):
            continue
        for dim, rx in _DIM_WORDS.items():
            if dim not in drawn and rx.search(sent):
                out.append({"phrase": "driver sentence names a dimension the split does not",
                            "snippet": f"{DIM_NAMES[dim]}: {sent.strip()[:180]}"})
                break
    return out


_QUARTILE = re.compile(r"\b(?:top|bottom)[\s-]quartile\b", re.I)


_Q_WORD = re.compile(r"\b(top|bottom)[\s-]+quartile\b", re.I)
_Q_NUM = re.compile(r"(?<![\w.$])(\d+(?:\.\d+)?)\s?(?:x\b|%|[- ]?months?\b|\s?mo\b|weeks?\b)", re.I)
_Q_MEDIAN = re.compile(r"\bmedian\b[^.\d]{0,40}?(\d+(?:\.\d+)?)", re.I)


def lower_quartile_problems(text: str, rows: list | None) -> list[dict]:
    """Flag-only: on a lower-is-better metric (CAC payback, CAC ratio) "top quartile" means the BEST end, the SHORTEST payback or
    smallest ratio. "top quartile at 8 months and the bottom quartile at 21 months" is correct and is not flagged (turns 187
    and 192). Flagged only when a sentence attaches the word to the wrong end: a top quartile figure above its bottom quartile
    figure, or above the median it states (and a bottom quartile figure below it). A sentence with only one end and no median
    cannot be judged and is left alone."""
    if not rows or not any(fg.metric_direction(r) == "lower" for r in rows):
        return []
    out = []
    for sent in _SENT.split(text or ""):
        if sent.lstrip().startswith("|"):
            continue
        hits = list(_Q_WORD.finditer(sent))
        if not hits:
            continue
        tops: list[float] = []
        bots: list[float] = []
        for k, m in enumerate(hits):
            end = hits[k + 1].start() if k + 1 < len(hits) else len(sent)
            n = _Q_NUM.search(sent, m.end(), min(end, m.end() + 60))
            if n:
                (tops if m.group(1).lower() == "top" else bots).append(float(n.group(1)))
        med = _Q_MEDIAN.search(sent)
        mv = float(med.group(1)) if med else None
        wrong = (tops and bots and max(tops) > min(bots)) or \
                (mv is not None and ((tops and min(tops) > mv) or (bots and max(bots) < mv)))
        if wrong:
            out.append({"phrase": "quartile words on a lower-is-better metric", "snippet": sent.strip()[:200]})
    return out
