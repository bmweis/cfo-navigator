"""Benchmark digests admin (2027-01-01): the list and delete on /admin/fpa-buddy/digests, and report quarters
suggested from digests' PUBLISHED dates for the reports page.

Each digest was loaded with a PUBLISHED date (YYYY, YYYY-MM or YYYY-MM-DD; a bare year is stored as January 1). Brian
gave those dates when each report's digests were written, so they are the earlier pass at publication dates. This
module reads them; it never writes a report. `suggest_published_tsv` gives a report data file (report_slug and
published only) that Brian checks and loads through the existing report data preview and load.

Matching a digest to a report: the digest's URL without its `digest` parameter, compared with the report's landing
URL (`figures.resolve_landings`) after dropping the scheme, a leading "www." and a trailing slash. When several reports
share that landing, the digest goes to the one whose report year appears in the digest's title, and to none if that
still leaves more than one. Reads only."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from . import figures as fg
from .db import DIGEST_TAG

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def url_key(url: str) -> str:
    """host + path for matching: no scheme, no "www.", no trailing slash, no query, lower-case host."""
    p = urlsplit(fg.strip_digest_param(url or ""))
    host = (p.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host + (p.path or "").rstrip("/")


def _month(published_at: str) -> tuple[int, int, bool] | None:
    """(year, month, year_only) from a stored published_at. A January 1 date is read as year only, because a
    PUBLISHED line of just YYYY is stored that way."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(published_at or ""))
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return y, mo, (mo == 1 and d == 1)


def quarter_of(year: int, month: int) -> str:
    """4Q'26 style, as Library.clean_published stores it."""
    return f"{(month - 1) // 3 + 1}Q'{year % 100:02d}"


def _digest_rows(lib) -> list[dict]:
    return [dict(r) for r in lib.conn.execute(
        "SELECT id, title, source, url, published_at, saved_at, length(content) AS chars FROM articles "
        "WHERE tags_json LIKE ? ORDER BY lower(source), lower(title), id", (f'%"{DIGEST_TAG}"%',))]


def _report_index(lib) -> tuple[dict, dict[str, list[dict]]]:
    reports = {r["report_slug"]: r for r in lib.list_benchmark_reports()}
    by_key: dict[str, list[dict]] = {}
    for slug, land in fg.resolve_landings(lib).items():
        if land.get("url") and slug in reports:
            by_key.setdefault(url_key(land["url"]), []).append(reports[slug])
    return reports, by_key


def _match(d: dict, by_key: dict[str, list[dict]]) -> str:
    cands = by_key.get(url_key(d["url"]), [])
    if len(cands) == 1:
        return cands[0]["report_slug"]
    title = str(d.get("title") or "")
    hits = [c for c in cands if str(c.get("report_year") or "") and str(c["report_year"]) in title]
    return hits[0]["report_slug"] if len(hits) == 1 else ""


def list_digests(lib) -> list[dict]:
    """Every digest with its matched report slug ("" when none matches) and its published month as text."""
    reports, by_key = _report_index(lib)
    out = []
    for d in _digest_rows(lib):
        slug = _match(d, by_key)
        mo = _month(d.get("published_at") or "")
        when = ""
        if mo:
            when = str(mo[0]) if mo[2] else f"{MONTHS[mo[1] - 1]} {mo[0]}"
        out.append({**d, "report_slug": slug,
                    "report": (reports[slug].get("report") or slug) if slug else "",
                    "published": when})
    return out


def is_digest(lib, article_id: int) -> bool:
    row = lib.conn.execute("SELECT tags_json FROM articles WHERE id = ?", (article_id,)).fetchone()
    return bool(row) and f'"{DIGEST_TAG}"' in (row["tags_json"] or "")


def suggest_published(lib) -> dict:
    """{"suggested": [{"slug", "published", "from"}], "year_only": [slug], "disagree": [slug], "no_digest": [slug],
    "already_set": n}. Only benchmark reports with no published quarter get a suggestion, and only when every dated
    digest matched to them gives the same quarter."""
    reports, by_key = _report_index(lib)
    months: dict[str, list[tuple[int, int, bool]]] = {}
    for d in _digest_rows(lib):
        slug = _match(d, by_key)
        mo = _month(d.get("published_at") or "")
        if slug and mo:
            months.setdefault(slug, []).append(mo)
    out = {"suggested": [], "year_only": [], "disagree": [], "no_digest": [], "already_set": 0}
    for slug, rep in sorted(reports.items()):
        if (rep.get("kind") or "benchmark") != "benchmark":
            continue
        if (rep.get("published") or "").strip():
            out["already_set"] += 1
            continue
        ms = months.get(slug) or []
        dated = [m for m in ms if not m[2]]
        if not ms:
            out["no_digest"].append(slug)
        elif not dated:
            out["year_only"].append(slug)
        else:
            qs = {quarter_of(y, mo) for y, mo, _ in dated}
            if len(qs) == 1:
                y, mo, _ = dated[0]
                out["suggested"].append({"slug": slug, "published": qs.pop(), "from": f"{MONTHS[mo - 1]} {y}"})
            else:
                out["disagree"].append(slug)
    return out


def suggest_published_tsv(lib) -> str:
    """A report data file with report_slug and published only, one line per suggested report. Loading it through
    the report data preview sets those quarters and leaves every other field as it is."""
    s = suggest_published(lib)
    return "report_slug\tpublished\n" + "".join(f"{x['slug']}\t{x['published']}\n" for x in s["suggested"])
