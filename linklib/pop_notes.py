"""Lines under a group-comparison chart (round 6, B4, 2026-12-14). Built by code from stored rows; the model writes none of it.

A comparison of bootstrapped, VC-backed and PE-backed ARR growth reads wrongly when the groups differ in size: larger companies
grow slower. So, from the same report that the chart block draws:
  - when the report prints a median ARR (or revenue) for EVERY charted group, one cited line gives them;
  - when a charted group's printed n is under SMALL_N, one sentence says it is a small group (a range uses its lower bound).
Nothing is computed: no size-adjusted figure, no cause."""
from __future__ import annotations


from . import figures as fg
from . import page_tags as _pt

SMALL_N = 10
SIZE_NAME_KEYS = (frozenset({"arr"}), frozenset({"median", "arr"}), frozenset({"annual", "recurring", "revenue"}),
                  frozenset({"revenue"}), frozenset({"annual", "revenue"}), frozenset({"median", "revenue"}),
                  frozenset({"company", "arr"}), frozenset({"company", "revenue"}), frozenset({"average", "arr"}))
_STATS = ("median", "mean")


def money_text(r: dict) -> str:
    """"$71M" from a size row, or "" when the unit is not a money amount this reads with confidence."""
    v = r.get("value_num")
    if v is None:
        return ""
    u = str(r.get("unit") or "").lower().replace(" ", "")
    if u in ("$m", "$mm", "usdm", "usdmillions", "$millions", "millions", "usd(millions)", "$(millions)"):
        return f"${v:g}M"
    if u in ("$k", "usdk", "$thousands", "thousands", "usd(thousands)"):
        return f"${v:g}K"
    if u in ("$", "usd", "dollars", "us$"):
        return f"${v / 1e6:g}M" if abs(v) >= 1e6 else (f"${v / 1e3:g}K" if abs(v) >= 1e3 else f"${v:g}")
    return ""


def group_size_rows(lib, slug: str, group_keys: list, text: str, period: str = "") -> dict:
    """{(dimension, value): row} for the report's own median (else mean) company size, one family of metric only (ARR or
    revenue) for every group, the data period of the chart's row when the report prints it. Empty when no one size metric covers
    a group. Reads only."""
    want = {tuple(g) for g in group_keys}
    names = [n for (n,) in lib.conn.execute("SELECT DISTINCT metric FROM benchmark_figures WHERE report_slug = ?", (slug,))
             if fg.name_key(n) in SIZE_NAME_KEYS]
    for nm in sorted(names, key=lambda n: ("arr" not in fg.name_key(n), n)):       # ARR first, then revenue
        res = fg.find_figures(lib, nm, all_editions=True, limit=400, population_text=text)
        found: dict = {}
        for r in res["rows"]:
            g = r.get("asked_pop")
            if r.get("report_slug") != slug or not g or tuple(g) not in want or not money_text(r):
                continue
            st = fg.stat_of(r)
            if st not in _STATS:
                continue
            rank = (_STATS.index(st), 0 if (period and str(r.get("data_period") or "") == period) else 1)
            if tuple(g) not in found or rank < found[tuple(g)][0]:
                found[tuple(g)] = (rank, r)
        if want <= set(found):                      # one metric must cover every charted group, never a mix of ARR and revenue
            return {g: v[1] for g, v in found.items()}
    return {}


def build(lib, chart: dict | None, text: str) -> list[dict]:
    """One record per chart block (report): {slug, size: [(name, text)], size_label, small: [(name, n_label)], row}. Empty when
    the chart is not a group comparison or has nothing to say."""
    if not chart or chart.get("kind") != "pop":
        return []
    keys = [tuple(k) for k in (chart.get("group_keys") or [])]
    out = []
    for row in chart.get("rows") or []:
        slug = row.get("slug")
        dots = row.get("dots") or []
        if not slug or not dots:
            continue
        rec: dict = {"slug": slug, "label": row.get("label", ""), "size": [], "size_label": "", "small": []}
        for d in dots:
            if d.get("n_lo") is not None and d["n_lo"] < SMALL_N:
                rec["small"].append((d.get("base") or d["name"], d["n_label"]))
        have = [keys[d["gi"]] for d in dots if d.get("gi") is not None and d["gi"] < len(keys)]
        if len(have) == len(dots) and have:
            rows = group_size_rows(lib, slug, have, text, row.get("period", ""))
            if rows and set(have) <= set(rows):
                first = rows[have[0]]
                fam = "ARR" if "arr" in fg.name_key(first.get("metric")) else "revenue"
                # The size line names a statistic only when every size row prints the same one (run 16 follow-up: a mix of medians
                # and means read "Mean ARR"). A mix names each figure's own; a row the report does not label says so once.
                stats = {str(fg.stat_of(rows[g]) or "").strip().lower() for g in have}
                unprinted = any(fg.statistic_not_printed(rows[g]) for g in have)
                label, note, each = fam[:1].upper() + fam[1:], "", False
                if unprinted:
                    note = f" ({fg.STAT_NOT_PRINTED_TEXT})"
                elif len(stats) == 1:
                    label = f"{stats.pop().capitalize()} {fam}"
                else:       # medians for some groups, means for others: each figure says which
                    each = True
                rec["size_label"], rec["size_note"] = label, note
                rec["size"] = [(d.get("base") or d["name"], money_text(rows[keys[d["gi"]]])
                                + (f" ({fg.stat_of(rows[keys[d['gi']]])})" if each else "")) for d in dots]
                rec["size_row"] = rows[have[0]]
                rec["size_rows"] = [rows[keys[d["gi"]]] for d in dots]
        if rec["size"] or rec["small"]:
            out.append(rec)
    return out


def render(notes: list[dict], cite, rows: list[dict]) -> str:
    """The paragraph(s) that go right under the chart. `cite(row)` gives the [n] of the row's report. A record with no citable
    report adds no figure line (a number never goes out without its source); the small-group sentence needs no figure of its own
    but carries the same marker when there is one."""
    lines: list[str] = []
    many = len(notes) > 1
    for rec in notes:
        row = next((r for r in rows if r.get("report_slug") == rec["slug"]), None) or rec.get("size_row")
        use, set_text = _pt.line_scope(cite)
        # the size line prints the group size rows' medians, so those rows' pages are the ones it uses (turn 370 listed p. 12, the
        # all-companies row, for a line that prints p. 16 figures). Without a size line only the report is named: no page.
        size_rows = list(rec.get("size_rows") or []) if rec["size"] else []
        n = None
        if row is not None and cite is not None:
            n = (use(size_rows[0]) if size_rows else cite(row))
            for r_ in size_rows[1:]:
                use(r_)
        mark = f"[{n}]" if n else ""
        where = f"in {rec['label'].split(chr(183))[0].strip()}" if many else "in this report"
        if rec["size"] and mark:
            ln_ = f"{rec['size_label']} {where}{rec.get('size_note', '')}: " + ", ".join(f"{a} {b}" for a, b in rec["size"]) + f".{mark}"
            lines.append(ln_)
            set_text(ln_)
        for name, nl in rec["small"]:
            lines.append(f"{name} is a small group {where} ({nl}).{mark}")
    return "\n\n".join(lines)
