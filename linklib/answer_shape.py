"""The shape of a benchmark answer, assembled by code (2026-12).

Top to bottom: the model's bottom line and "who says what" prose, one chart, "See the numbers" (collapsed: the level
tables, plan figures, computed shift lines, the 2020-2022 note and what was left out), "About these reports" (collapsed),
and one line naming each cited report. Everything but the prose is built here from the sent rows; the model writes none of
it. A turn with no chart (several metrics: spend by function, margins by line, headcount) keeps its tables inline where
the model put their placeholders, and gets only the footer.
"""
from __future__ import annotations

import re

from . import chart_render
from . import drivers as drivers_mod
from . import pop_notes as pop_notes_mod
from . import corroborate as corroborate_mod
from . import figures as fg
from . import table_render as tr

SEE_TITLE = "See the numbers"
_DERIVED_PHRASE = re.compile(r"\s*\(?\s*;?\s*derived from stored reports\s*\)?(?=[.,;\s]|$)", re.I)
_WHAT_SHIFTED_HEAD = re.compile(r"^\s*(?:#{1,6}\s*|\*\*)?what(?:'s| is)? (?:shifted|changing)\b[^\n]*$", re.I)


def clean_model_text(text: str, clauses: list[str]) -> str:
    """The model's prose without anything code now writes: table and shift placeholders, a stray "What shifted" heading, and
    any line the model copied from a clause the system places itself."""
    t = tr.PLACEHOLDER.sub("", tr._PARTIAL_TAIL.sub("", text or ""))
    t = tr.SHIFTS_PLACEHOLDER.sub("", t)
    t = _DERIVED_PHRASE.sub("", t)          # the system labels a computed line once, inside "See the numbers"
    keep = []
    for para in re.split(r"\n\s*\n", t):
        p = para.strip()
        if not p or _WHAT_SHIFTED_HEAD.match(p) or any(c and c.strip() and p == c.strip() for c in clauses):
            continue
        keep.append(p)
    return "\n\n".join(keep)


def report_names(rows: list[dict], cite) -> list[tuple[int, str]]:
    """[(n, name)] for each cited report among `rows`, in citation order."""
    seen: dict[int, str] = {}
    for r in rows:
        n = cite(r)
        if n and n not in seen:
            seen[n] = fg.report_cite_name(r)
    return sorted(seen.items())


_DIGEST_SLUG = re.compile(r"[?&]digest=([^&#\s]+)")


_DIGEST_TAIL = re.compile(r"\s*\(digest\b[^)]*\)", re.I)


def citation_name(c: dict, report_names: dict | None = None, digest_names: dict | None = None) -> str:
    """The name a Sources-line entry for a prose citation shows, always a string. A digest of a stored report is named by
    that report's display name; any other document by its label ("Publisher, "Title" (year)"). Never a stringified dict.
    A digest is found by its article id (`digest_names`, {article id: report display name}), then by a ?digest= parameter
    that is the report's slug, then by "(digest" in its label, shown without the tag."""
    from . import citation_label as cl
    c = c or {}
    if digest_names and c.get("article_id") in digest_names:
        return digest_names[c["article_id"]]
    m = _DIGEST_SLUG.search(str(c.get("url") or ""))
    if m and report_names and report_names.get(m.group(1)):
        return report_names[m.group(1)]
    lab = c.get("label")
    if isinstance(lab, dict) and (_DIGEST_TAIL.search(str(lab.get("work") or "")) or _DIGEST_TAIL.search(str(lab.get("org") or ""))):
        org = _DIGEST_TAIL.sub("", str(lab.get("org") or "")).strip()
        work = _DIGEST_TAIL.sub("", str(lab.get("work") or "")).strip()
        who = work if (not org or work.lower().startswith(org.lower())) else f"{org}, {work}".strip(", ")
        return who or org
    if isinstance(lab, dict):
        return cl.label_text(c)
    return str(lab or c.get("title") or "").strip()


_DIGEST_TOPIC = re.compile(r"\(digest:\s*([^)]*)\)", re.I)


def digest_entry(c: dict, report_names: dict | None = None, digest_names: dict | None = None) -> tuple[str, str] | None:
    """(report display name, digest topic) for a citation that is a digest of a stored report, else None. The topic is the text
    after "digest:" in the title ("... (digest: headcount by function)"); a digest with none shows the report name alone."""
    c = c or {}
    name = ""
    if digest_names and c.get("article_id") in digest_names:
        name = digest_names[c["article_id"]]
    else:
        m = _DIGEST_SLUG.search(str(c.get("url") or ""))
        if m and report_names and report_names.get(m.group(1)):
            name = report_names[m.group(1)]
    lab = c.get("label") if isinstance(c.get("label"), dict) else {}
    is_digest = bool(name) or bool(_DIGEST_TAIL.search(str(lab.get("work") or ""))) or bool(_DIGEST_TAIL.search(str(c.get("title") or "")))
    if not is_digest:
        return None
    t = _DIGEST_TOPIC.search(str(c.get("title") or "")) or _DIGEST_TOPIC.search(str(lab.get("work") or ""))
    topic = t.group(1).strip() if t else ""
    if not name:
        work = _DIGEST_TAIL.sub("", str(lab.get("work") or c.get("title") or "")).strip()
        org = _DIGEST_TAIL.sub("", str(lab.get("org") or "")).strip()
        name = work if (not org or work.lower().startswith(org.lower())) else f"{org}, {work}".strip(", ")
    return (name, topic) if name else None


def see_title(n_reports: int = 0, plans: bool = False, left_out: bool = False) -> str:
    """The link label. Always "See the numbers": a longer label wrapped on a phone. What the block holds is the block's job."""
    return SEE_TITLE


_MARKER = re.compile(r"\[(\d{1,3})\]")


def companion_md(ps, cite) -> str:
    """The labelled block for each related measure (round 6): "<Metric> (a related measure)" and a small table of its rows, each
    row's report cited. Code-built; the rows were kept out of every table, chart, range and shift line, so this is the only
    place they print. "" when the turn had no companion rows."""
    out = []
    for c in getattr(ps, "companions", None) or []:
        if not c.get("rows"):
            continue
        thin = c.get("mode") == "thin"
        from . import figure_tokens as _ft
        _mn = _ft.prose_name(c["metric"])
        head = f"**A related metric: {_mn}**" if thin else f"**{c['metric']} (a related measure)**"
        # Round 15 (item 4): Weak, Typical and Good columns in the related metric's OWN direction (the shared level table), never
        # a Statistic column and never "top quartile" text on a lower-is-better metric.
        def _grp(r, c=c):
            all_co = c.get("population") == "all companies" and fg.segment_is_all(tr._cell(r.get("segment")))
            return "All companies" if all_co else (tr._cell(r.get("segment")) or "All")

        def _band(r):
            b = tr._cell(r.get("band"))
            return tr.band_display(b) if b and b.lower() not in ("all", "all sizes") else "All"
        lead = lambda r: [fg.report_cite_name(r) + (f" [{cite(r)}]" if cite and cite(r) else ""), _grp(r), _band(r)]
        tail = lambda r: [tr._cell(r.get("data_period"))]
        tbl, _np = tr.level_table(list(c["rows"]), ["Report", "Group", "Band"], ["Period"], lead, tail, cite)
        lines = [head, ""] + ([c["difference"], ""] if thin and c.get("difference") else []) + [tbl]
        for line in c.get("missing_groups") or []:
            lines += ["", line]
        for cp in getattr(ps, "companion_patterns", None) or []:
            if cp["metric"] == c["metric"]:
                lines.append("")
                lines.append(corroborate_mod.render_line(cp, cite, c["rows"]))
        out.append("\n".join(lines))
    return "\n\n".join(out)


def assemble_chart_answer(text: str, ps, shifts: list[dict], cite, wants=None, max_shift_lines: int = tr.SHIFT_LINES,
                          note: str = "", citations: list | None = None,
                          report_names: dict | None = None, digest_names: dict | None = None) -> tuple[str, dict]:
    """(answer text, tinfo) for a benchmark turn: the shape runs whenever the figures layer ran, chart or not. `note` is the
    site's 2020 to 2022 note text ("" for none)."""
    from . import period_note as pn
    rows = list(ps.table_rows)
    chart = getattr(ps, "chart", None)
    bands = {b for b in ((getattr(s, "band", "") or "").strip() for s in getattr(ps, "subs", []) or []) if b}
    band = next(iter(bands)) if len(bands) == 1 else ""
    prose = clean_model_text(text, list(ps.see_clauses))
    tables_md, tinfo = tr.render_tables("", rows, cite, wants=wants, band=band, keep_cited=True)     # "" puts every table at the end, in order
    tinfo["fallback"] = []                                                           # the tables are meant to go in the block
    tinfo.pop("_cited_rows", None)
    about = tinfo.pop("about", "")
    shown_shifts = list(shifts or [])[:max_shift_lines]
    if getattr(ps, "only_line", ""):
        shown_shifts = [sh for sh in shown_shifts if sh.get("line_item") == ps.only_line]          # round 12, G6a: only the asked line
    rank_shifts_ = list((getattr(ps, "ranking", None) or {}).get("shifts") or [])
    if rank_shifts_:
        # A which-line-moves-most question: one row per line, the ranked order, none filtered by the main chart's band.
        shift_chart = chart_render.shift_spec(rank_shifts_, main=chart, band=band, ranking=True)
    else:
        shift_chart = chart_render.shift_spec(shown_shifts, main=chart, band=band, asked=getattr(ps, "asked_groups", None) or None) if shown_shifts else None
    # "What moves it": the driver charts (one report's own split, never part of the main chart or the tables).
    drv = getattr(ps, "drivers", None) or {}
    driver_specs = [d["spec"] for d in drv.get("drawn", []) if d.get("spec")] if (chart or {}).get("kind") in drivers_mod.CHART_KINDS_OK else []
    driver_rows = list(drv.get("rows") or []) if driver_specs else []
    # A split a report prints on another definition than the main chart's goes in "See the numbers", named with its definition.
    alt_md = [t for t in (drivers_mod.alt_table(drv, d, cite) for d in drv.get("drawn", []) if d.get("spec")) if t] if driver_specs else []
    # The rows behind each drawn driver chart are printed in "See the numbers" with their report and citation.
    split_md = [t for t in (drivers_mod.split_table(drv, d, cite) for d in drv.get("drawn", []) if d.get("spec")) if t] if driver_specs else []
    # The reports the answer cites: the prose's markers, the charts and every table row printed in the collapse.
    cited_slugs = set()
    extra_specs = list(getattr(ps, "extra_charts", None) or [])
    # Run 18, finding 1: a share-of-companies distribution is its own chart, with its buckets in "See the numbers".
    dist_spec = getattr(ps, "distribution_chart", None) or None
    dist_rows = list(getattr(ps, "distribution_rows", None) or []) if dist_spec else []
    dist_md = distribution_table(dist_rows, cite) if dist_rows else ""
    for spec in (chart, shift_chart, *driver_specs, *extra_specs, dist_spec):
        cited_slugs.update(x for x in ((spec or {}).get("slugs") or []) if x)
    if alt_md:
        cited_slugs.update((d["alt"]["slug"]) for d in drv.get("drawn", []) if d.get("alt") and d.get("spec"))
    marker_n = {int(m) for m in _MARKER.findall(prose)}
    cited_slugs.update(r.get("report_slug") for r in rows if cite(r) in marker_n)
    cite_n = {r.get("report_slug"): cite(r) for r in rows if r.get("report_slug") in cited_slugs and cite(r)}
    src_rows = rows + [r for r in driver_rows if r.get("report_slug") not in {x.get("report_slug") for x in rows}]
    src_rows += [r for r in dist_rows if r.get("report_slug") not in {x.get("report_slug") for x in src_rows}]
    cite_n.update({r.get("report_slug"): cite(r) for r in dist_rows if r.get("report_slug") in cited_slugs and cite(r)})
    cite_n.update({r.get("report_slug"): cite(r) for r in driver_rows if r.get("report_slug") in cited_slugs and cite(r)})
    about = tr.about_block([r for r in src_rows if r.get("report_slug") in cited_slugs], cite_n) or about
    shift_md, sinfo = tr.render_shifts("{{shifts}}", shifts, cite, max_lines=max_shift_lines)
    shift_md, n_cited = tr.cite_shifts(shift_md, shifts, cite)
    if sinfo.get("lines"):
        tinfo["shifts"] = sinfo
    if n_cited:
        tinfo["shift_lines_cited"] = n_cited
    body = [b for b in (tables_md.strip(),) if b]
    if shift_md.strip():
        body.append("**Changes between editions**\n\n" + shift_md.strip())
    body.extend(split_md)
    body.extend(alt_md)
    if dist_md:
        body.append(dist_md)
    if chart and chart.get("balance"):
        body.append(chart["balance"])
    cmd = companion_md(ps, cite)
    if cmd:
        body.append(cmd)
        tinfo["companions"] = [c["metric"] for c in ps.companions if c.get("rows")]
    # Round 9 (D3): a move's short sentences sit under the shift chart they describe; with no shift chart they go in "See the
    # numbers". A gap's pattern line stays under the main chart, or in "See the numbers" when there is no main chart.
    corr = getattr(ps, "corroboration", None) or {}
    recs_ = [x for x in (corr, corr.get("move")) if x]
    move_lines = []
    # Round 20 (2026-12-28): the code-built comparison lines (the population notes and the pattern line) go in "See the numbers", never
    # as plain paragraphs under the chart. A plain paragraph reaches the code lead's context filter, which treats it as model prose
    # and dropped it (turns 354, 357, 367, 370), and a bare marker line was the tail of one.
    if chart and getattr(ps, "pop_notes", None):
        pn_md = pop_notes_mod.render(ps.pop_notes, cite, rows)      # round 6, B4: code-built, cited
        if pn_md:
            body.append(pn_md)
            tinfo["pop_notes"] = len(ps.pop_notes)
    for rec_ in recs_:
        cl = corroborate_mod.render_line(rec_, cite, rows)
        if cl and rec_.get("trigger") == "move":
            # Round 15 (item 1): a move another report's figures contradict goes in "See the numbers", in plain words, never in the body.
            held = corroborate_mod.render_line(rec_, cite, rows, only={corroborate_mod.VERDICT_BREAKS})
            cl = corroborate_mod.render_line(rec_, cite, rows, skip={corroborate_mod.VERDICT_BREAKS})
            if held:
                body.append(held)
            if cl:
                move_lines.append(cl)
            tinfo["corroboration"] = {"trigger": corr.get("trigger"), "verdict": corr.get("verdict")}
        elif cl:
            body.append(cl)
            tinfo["corroboration"] = {"trigger": rec_.get("trigger"), "verdict": rec_.get("verdict")}
    if move_lines and not shift_chart:
        body.extend(move_lines)
    for g_ in getattr(ps, "shift_guards", None) or []:
        # Round 16: a move blocked because an edition between the endpoints holds the older value. One code-written, cited line; no cause.
        # the row is spelled as the shift endpoints spell it (year and display name), so the report keeps one Sources entry (round 18, item 4)
        n_ = cite({"report_slug": g_["report_slug"], "source": g_.get("source", ""), "report": g_.get("report", ""),
                   "report_year": g_.get("report_year", ""), "report_named": bool(g_.get("report_named"))}) if cite else None
        gline = g_["line"] + (f" [{n_}]" if n_ else "")
        if cite and n_:
            # round 21 rider: the page of the newest edition's row the line prints, tied to the line (earlier editions are other reports)
            from . import page_tags as _pt
            _use, _set = _pt.line_scope(cite)
            _set(gline)
            _use({"report_slug": g_["report_slug"], "source": g_.get("source", ""), "report": g_.get("report", ""),
                  "report_year": g_.get("report_year", ""), "report_named": bool(g_.get("report_named")), "page": g_.get("page", "")})
        body.append(gline)
    try:
        from . import sm_sum
        body.extend(sm_sum.see_lines(rows))          # round 16: the rule for adding Sales and Marketing (or why it cannot be added)
    except Exception:
        pass
    body.extend(c for c in ps.see_clauses if c)
    see = "\n\n".join(body)
    trig = pn.triggering_periods(list(tinfo.get("periods") or []), getattr(ps, "shifts", None))
    see, pinfo = pn.apply_note(see, note, trig)
    ps.period_note = pinfo
    title = see_title(len(cited_slugs), bool(tinfo.get("plans_line")), bool(ps.see_clauses))
    # Round 12 (2026-12-18, Brian's pick): the main chart sits right after the bottom-line paragraph; the "who says what" paragraphs
    # follow it. Driver charts, the extra charts and the change-between-editions chart stay where they were.
    lead, _sep, rest = prose.partition("\n\n") if chart else (prose, "", "")
    from . import page_tags as _pt
    chart_pool = list(rows) + list(driver_rows) + list(dist_rows)

    def _blk(spec):
        t = chart_render.block(spec)
        _pt.record_chart(cite, spec, t, chart_pool)          # round 21 rider: a chart records the pages of the rows it draws
        return t
    parts = [lead]
    if chart:
        parts.append(_blk(chart))
    if rest.strip():
        parts.append(rest.strip())
    for espec in extra_specs:
        parts.append(_blk(espec))
    for dspec in driver_specs:
        parts.append(_blk(dspec))
    if dist_spec:
        parts.append(_blk(dist_spec))
    if getattr(ps, "definition_block", ""):
        parts.append(ps.definition_block)
        tinfo["definitions"] = getattr(ps, "definition_rec", {})
    if shift_chart:
        parts.append(_blk(shift_chart))
        parts.extend(move_lines)
        if move_lines:
            tinfo["_code_paras"] = [m for ml in move_lines for m in ml.split("\n\n")]    # the code lead must not filter these
    if see.strip():
        parts.append(f"::: {title}\n{see}\n:::")
    if about:
        parts.append(about)
    # The line lists every report cited in the prose or drawn in a chart, and nothing else. A prose marker that names a
    # document no figure row speaks for (a digest, an article) is named from the Sources entry itself.
    # Round 4 (2026-12-13): the sources line is gone; "Sources (n)" under the answer is the one list. Here each citation gets
    # the name it shows: a digest of a stored report is that report's display name and the digest's topic. Every [n] visible
    # anywhere in the answer (prose, tables, shift lines, "About these reports") has an entry: a number the model's citations
    # do not carry (a report only a table cites) gets one named from its rows.
    citations = citations if citations is not None else []
    for c in citations:
        name_topic = digest_entry(c, report_names, digest_names)
        if name_topic:
            c["display_name"], c["display_topic"] = name_topic
    shown_n = {int(m) for m in _MARKER.findall("\n\n".join(parts))}
    have_n = {c.get("n") for c in citations}
    names_by_n: dict[int, str] = {}
    for r in src_rows:
        n = cite(r)
        if n and n not in names_by_n:
            names_by_n[n] = fg.report_cite_name(r)
    for n in sorted(shown_n):
        if n not in have_n and n in names_by_n:
            citations.append({"n": n, "title": names_by_n[n], "url": "", "type": "library", "figures": True})
    tinfo["chart"] = chart.get("kind") if chart else ""
    if not chart and src_rows:
        # Round 3, A1: a figures answer with no main chart says why (the record used to show only an empty string).
        tinfo["chart_reason"] = chart_reason(src_rows)
    if driver_specs:
        tinfo["driver_charts"] = [d["dim"] for d in drv.get("drawn", []) if d.get("spec")]
    if shift_chart:
        tinfo["shift_chart"] = True
    if dist_spec:
        tinfo["distribution_chart"] = True
    return "\n\n".join(p for p in parts if p), tinfo


def distribution_table(rows: list[dict], cite) -> str:
    """"See the numbers": the buckets a distribution chart draws, one table per report and period, named with the report, period
    and denominator and cited, so every share the chart carries is also printed with its source (run 18, finding 1)."""
    groups: dict = {}
    for r in rows:
        if tr._cell(r.get("band")).lower() == "all buckets" or tr._cell(r.get("segment")).lower().startswith("sum of"):
            continue
        groups.setdefault((r.get("report_slug"), tr._metric_id(r), r.get("data_period")), []).append(r)
    out = []
    for _key, grp in groups.items():
        one_seg = len({tr._cell(r.get("segment")) for r in grp}) == 1 and len({tr._cell(r.get("band")) for r in grp}) > 1
        label = (lambda r: tr._cell(r.get("band"))) if one_seg else (lambda r: tr._cell(r.get("segment")) or tr._cell(r.get("band")))
        grp = sorted(grp, key=lambda r: chart_render._bucket_key(label(r)))
        top = grp[0]
        n = tr._use(cite, top) if cite else None
        mark = f" [{n}]" if n else ""
        den = tr._cell(str(top.get("denominator") or ""))
        head = (f"**{tr.canonical_display(chart_render.canon(grp))}, share of companies**: {chart_render._short(top)}, "
                f"{tr._cell(top.get('data_period'))}{', ' + den if den else ''}.{mark}")
        lines = "\n".join(f"| {label(r)} | {chart_render.fmt(chart_render._num(r))}% | {tr.page_cell([r], cite)} |" for r in grp)
        out.append(f"{head}\n\n| Bucket | Share of companies | Page |\n| --- | ---: | --- |\n{lines}")
    return "\n\n".join(out)


def chart_reason(rows: list) -> str:
    """Why a turn that sent figure rows drew no main chart: the first test that none of the rows passed."""
    plots = [r for r in rows if chart_render.unit_suffix(fg.unit_of(r)) is not None and chart_render._num(r) is not None]
    if not plots:
        return "no sent row is in a unit a chart draws (a percent, ratio, months or weeks) with a number"
    live = chart_render.tr.drop_split_sm([r for r in chart_render._chartable(plots) if not fg.statistic_not_printed(r)])
    if not live:
        return "every sent row is a plan, an estimate, a company, a long-run scorecard or has no printed statistic"
    if len({chart_render.chart_metric_id(r) for r in live}) > 1:
        return "several metrics, and no one report prints two of them for the band"
    return "no report prints a median or range that plots for the asked band"


# K13 (round 14): a question that names "CAC ratio" and not "LTV" gets one code-written line after the bottom line. Brian's wording
# (2026-12-19): "a related metric", never "if you meant".
CAC_RATIO_NOTE = ("A related metric: LTV to CAC compares a customer's lifetime gross profit with the cost to acquire it. CAC ratio here is "
                  "S&M spend per dollar of new and expansion ARR. Ask for LTV to CAC by name to see it.")


def wants_cac_ratio_note(question: str) -> bool:
    q = question or ""
    return bool(re.search(r"\bcac\s+ratio\b", q, re.I)) and not re.search(r"\bltv\b|\blifetime\s+value\b", q, re.I)


def insert_after_lead(text: str, note: str) -> str:
    """The note as its own paragraph after the first paragraph that is not a fenced block, table or heading. Already there: unchanged."""
    if not note or note in (text or ""):
        return text
    parts = re.split(r"(\n\s*\n)", text or "")
    for i in range(0, len(parts), 2):
        st = parts[i].lstrip()
        if st and not st.startswith((":::", "|", "#", "{{")):
            parts[i] = parts[i].rstrip() + "\n\n" + note
            return "".join(parts)
    return (note + "\n\n" + text) if text else note
