"""The standard view of one stored benchmark figure (SV1, 2026-11).

A read-time mapping layer: `standard_view(row, idx)` says what a stored row is in the standard
vocabulary (which registry metric, which variant and form, which statistic, which cohort) without
ever changing the stored row, its value or its printed labels. Nothing reads the result yet
(consumers start in SV3); `find_figures` stamps it on each row as `row["std"]`.

Pure and deterministic: no I/O, no model call. `idx` is the index `figures._load_metric_index`
builds once per lookup (registry, aliases, safe name-map rows and their overrides, the name-key
family index), so this also works from the read-only audit script, which has no Library.

Rules:
- `metric` is the row's OWN stored name resolved to one registry canonical (canonical name, alias,
  safe name-map row, then the name-key family rule `figures.classify_metric_name` uses). Empty when
  unresolved or ambiguous; `resolved_by` says how it went.
- variant, form and cohort come only from the name-map row for that exact raw name.
- `statistic` is the stored statistic normalized onto the standard list where that is unambiguous.
  A percentile-form p75 (or p25) reads top_quartile (bottom_quartile) ONLY when the same report prints
  no p90 and no p10 for the same metric (idx["pct_ctx"], built once per lookup); otherwise it stays
  p75 (p25), because with a 90th percentile in the report "top" could mean the 90th. `statistic_note`
  says which reading applied (quartile_by_default, percentile_kept, or empty). Explicit quartile words
  ("top quartile", "q3") are always top_quartile. A name-map `statistic_std` fills it only when the
  stored one is empty or uninformative (other, value, reported); when the stored one is a real
  statistic that disagrees, the stored one is kept and `conflict` says so. Never chosen quietly.
- No value is converted: a form (retention or churn) is a label, never an inverted number.

SV2 adds, still additive and read-only:
- A name-map row scoped to one report (`report_slug`) applies to that report's rows only and beats the
  global row for the same raw name (`scope` is "report"; "global" when a global row applied; empty when
  no name-map row did). A scoped row never changes how a name resolves for a lookup in any other report.
- `folded_from`: when the row's own canonical is a registered fold of another standard metric (Gross
  Dollar Churn is the churn form of Gross Dollar Retention), `metric` becomes the target and the fold's
  form or variant is set unless a name-map row already set one. The registry entry itself is untouched.
- size_bucket / size_adjacent / band_printed from the printed band (linklib.standard_slices.size_bucket).
- market, pricing, employees, stage, deal_size, rate_period, denominator (and cohort, after the name map) from the slice map.
SV4.2 adds report profiles: a slice_map row with raw_name `@report` and a report_slug tags every row of that report on
one dimension. A row's OWN tag (slice map or name map) wins; a profile value fills only a dimension the row left empty and
the dimension is listed in `from_profile`, so the admin and the audit can tell a printed tag from an inherited one.
- `level` (the pulse: p90 elite, p75/top quartile strong, median/mean typical, p25/bottom quartile weak,
  p10 lagging) and `level_split` (the same report prints both p75 and p90, or p25 and p10).
"""
from __future__ import annotations

import re

# A stored statistic that says nothing, so a name-map statistic_std may fill it.
UNINFORMATIVE_STATISTICS = frozenset({"", "other", "value", "reported"})

_PCT = re.compile(r"^(?:p\s?(\d{1,2})|(\d{1,2})(?:st|nd|rd|th)(?:\s+percentile)?|percentile\s+(\d{1,2}))$")
_EXACT = {
    "median": "median", "p50": "median", "50th": "median", "50th percentile": "median",
    "mean": "mean", "average": "mean", "avg": "mean",
    "top quartile": "top_quartile", "top_quartile": "top_quartile", "upper quartile": "top_quartile",
    "q3": "top_quartile", "75th": "p75", "75th percentile": "p75",
    "bottom quartile": "bottom_quartile", "bottom_quartile": "bottom_quartile",
    "lower quartile": "bottom_quartile", "q1": "bottom_quartile",
    "25th": "p25", "25th percentile": "p25",
    "top decile": "p90", "bottom decile": "p10",
}


_NAME_STAT = re.compile(r"^\s*(average|avg|mean|median)\b", re.I)
_NAME_STAT_MAP = {"average": "mean", "avg": "mean", "mean": "mean", "median": "median"}


def _lc(s) -> str:
    return " ".join(str(s or "").split()).casefold()


def normalize_statistic(stored) -> str:
    """The stored statistic on the standard list where that is unambiguous, else the stored text
    unchanged (stripped). Empty stays empty."""
    raw = " ".join(str(stored or "").split())
    s = raw.casefold()
    if not s:
        return ""
    if s in _EXACT:
        return _EXACT[s]
    if re.search(r"\btargets?\b", s):
        return "target"
    m = _PCT.match(s)
    if m:
        n = int(next(g for g in m.groups() if g))
        if n == 50:
            return "median"
        if n == 75:
            return "p75"
        if n == 25:
            return "p25"
        if n == 90:
            return "p90"
        if n == 10:
            return "p10"
        return "other_percentile"
    return raw


def standard_view(row: dict, idx: dict) -> dict:
    """The standard view of one stored figure row: metric, resolved_by, variant, form, statistic,
    statistic_note, cohort, conflict (SV1) plus scope, folded_from, size_bucket, size_adjacent, band_printed,
    market, pricing, employees, stage, deal_size, rate_period, level and level_split (SV2), and motion plus
    from_profile (SV4.2: the dimensions a report profile filled in because the row's own tag was empty)."""
    # Local imports: figures stamps rows through this module, and this module reads figures' resolver.
    from . import figures as fg
    from . import standard_slices as ss

    stored_name = row.get("metric") or ""
    slug = row.get("report_slug") or ""
    scoped = (idx.get("map_scoped") or {}).get((slug, _lc(stored_name)))
    if scoped:
        via, metric, over, scope = "name_map", scoped["canonical"], scoped, "report"
    else:
        via, cans = fg.classify_metric_name(None, stored_name, idx, idx.get("fam"))
        metric = cans[0] if via != "ambiguous_alias" and len(cans) == 1 else ""
        over = (idx.get("map_rows") or {}).get(_lc(stored_name)) or {}
        if over and over.get("canonical") != metric:
            over = {}          # an override only speaks for the metric its own map row names
        scope = "global" if over else ""
    variant, form, cohort = over.get("variant", ""), over.get("form", ""), over.get("cohort", "")

    folded_from = ""
    fold = (idx.get("folds") or {}).get(metric) if metric else None
    if fold:
        folded_from, metric = metric, fold["to"]
        form = form or fold["form"]
        variant = variant or fold["variant"]

    stored_stat = normalize_statistic(row.get("statistic"))
    note = ""
    if stored_stat in ("p75", "p25"):
        if (slug, _lc(stored_name)) in (idx.get("pct_ctx") or ()):
            note = "percentile_kept"
        else:
            stored_stat = "top_quartile" if stored_stat == "p75" else "bottom_quartile"
            note = "quartile_by_default"
    std_stat = over.get("statistic_std", "")
    statistic, conflict = stored_stat, ""
    if std_stat:
        if _lc(stored_stat) in UNINFORMATIVE_STATISTICS:
            statistic = std_stat
        elif stored_stat != std_stat:
            conflict = (f"name map says {std_stat}, row prints {' '.join(str(row.get('statistic') or '').split())}; "
                        "the printed statistic is kept")

    # A report that prints the statistic in the metric's name ("average pipeline coverage ratio for account executives") leaves
    # the statistic column "other"; the name says it. Only a leading word, only when nothing else filled the statistic.
    if _lc(statistic) in UNINFORMATIVE_STATISTICS:
        lead = _NAME_STAT.match(stored_name)
        if lead:
            statistic, note = _NAME_STAT_MAP[lead.group(1).lower()], note or "from_metric_name"

    slices = ss.slice_values(row, idx.get("slices") or {})
    # SV4.2: the report's profile fills only what the row left empty. A name-map cohort is the row's own tag too.
    from_profile: list[str] = []
    for dim, val in ss.profile_values(row, idx.get("slices") or {}).items():
        own = (cohort or slices["cohort"]) if dim == "cohort" else slices[dim]
        if not own:
            slices[dim] = val
            from_profile.append(dim)
    # Where the motion came from ("segment" or "band"); empty when a report profile filled it. The drivers chart prints the
    # row's own string from that field, so "Field Sales" and "Inside Sales" are two printed values of one motion.
    motion_src = "" if "motion" in from_profile else ss.slice_lookup(row, idx.get("slices") or {}, "motion")[1]
    pricing_src = "" if "pricing" in from_profile else ss.slice_lookup(row, idx.get("slices") or {}, "pricing")[1]
    motion_skip = ss.motion_band_skipped(row, idx.get("slices") or {}) and not slices["motion"]
    # Ownership (2026-12-13): a detail implies its parent, a public cohort is ownership public, and a retired stage value
    # (pe_backed, bootstrapped, public) is read as the ownership it always meant (an unmigrated slice_map row).
    stage = slices["stage"]
    ownership, detail = slices["ownership"], slices["ownership_detail"]
    if stage in fg.LEGACY_STAGE:
        ldim, lval = fg.LEGACY_STAGE[stage]
        stage = ""
        if ldim == "ownership_detail":
            detail = detail or lval
        else:
            ownership = ownership or lval
    if detail:
        ownership = "equity_backed" if ownership in ("", "equity_backed") else ownership
    if not ownership and (cohort or slices["cohort"]) == "public":
        ownership = "public"
    bucket, adjacent = ss.size_bucket(row.get("band"), row.get("band_basis"))
    # cohort=single_company is the deprecated alias of entity=single_company (SV4): it reads as the entity.
    entity = slices["entity"] or ("single_company" if (cohort or slices["cohort"]) == "single_company" else "")
    printed = (idx.get("pct_stats") or {}).get((slug, _lc(stored_name)), set())
    return {"metric": metric, "resolved_by": via, "variant": variant, "form": form,
            "statistic": statistic, "statistic_note": note, "cohort": cohort or slices["cohort"],
            "conflict": conflict, "scope": scope, "folded_from": folded_from,
            "size_bucket": bucket, "size_adjacent": adjacent, "band_printed": row.get("band") or "",
            "market": slices["market"], "pricing": slices["pricing"], "employees": slices["employees"],
            "stage": stage, "ownership": ownership, "ownership_detail": detail, "deal_size": slices["deal_size"], "rate_period": slices["rate_period"], "denominator": slices["denominator"],
            "ai_role": slices["ai_role"], "entity": entity, "motion": slices["motion"], "motion_src": motion_src, "motion_skip": motion_skip, "pricing_src": pricing_src, "business_type": slices["business_type"], "from_profile": from_profile,
            "level": ss.level_for(statistic, note, fg.metric_direction(metric or stored_name)), "level_split": ss.level_split(statistic, printed)}
