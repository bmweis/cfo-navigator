"""Benchmark figures: parse and validate the zip Brian hands over (issue #738).

A figures zip holds MANIFEST.tsv plus one CSV per report. This module is
HTML-free and writes nothing to the database: the admin page
(/admin/fpa-buddy/figures) renders its preview from `parse_zip()`, and
`Library.replace_benchmark_report()` does the writing, one report per
transaction. The metric-registry seed TSV is parsed here too. See
ARCHITECTURE.md ("Benchmark figures") for the flow.

MANIFEST.tsv: tab-separated, header exactly
    report_slug  file  rows  bytes  sha256
one line per CSV. report_slug must equal the CSV's filename stem.

Each CSV: UTF-8, header exactly the 16 COLUMNS below, every row 16 fields.
Values are stored verbatim. Anything off is rejected, never coerced: one bad
file is refused on its own and the other files can still load.
"""
from __future__ import annotations

import contextvars
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import zipfile
from dataclasses import dataclass, field

from .restore_status import now_iso

COLUMNS = ("source", "report", "report_year", "data_period", "band_basis", "band",
           "segment", "metric", "denominator", "statistic", "value", "unit", "n",
           "page", "read_from", "note")
MANIFEST_NAME = "MANIFEST.tsv"
MANIFEST_COLUMNS = ("report_slug", "file", "rows", "bytes", "sha256")

# Guards against a wrong or hostile file. The real zip is about 0.7 MB.
MAX_ZIP_BYTES = 50 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 300 * 1024 * 1024
MAX_MEMBERS = 2000

AUDIT_FILE = "figures-audit.jsonl"

_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_PLAIN_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$")
_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
# Junk a macOS archiver adds; not data, ignored with a note.
_IGNORED = re.compile(r"(^|/)(__MACOSX/|\.DS_Store$)")


def parse_value_num(value: str) -> float | None:
    """A float only when `value` is unambiguously one plain number, else None.

    Allowed, each at most once: surrounding parentheses (negative), a leading
    `$`, a trailing `%`, `x` or `M`, and comma thousands separators in the
    standard 1,234,567 shape. Ranges, words, dashes, unicode minus signs and
    anything else give None. The stored `value` is never changed; this only
    fills the value_num convenience column."""
    s = (value or "").strip()
    if not s:
        return None
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    if s.startswith("$"):
        s = s[1:]
    if s and s[-1] in "%xM":
        s = s[:-1]
    if not s or s != s.strip():
        return None
    if negative and s[0] in "+-":
        return None
    if "," in s:
        if not _THOUSANDS.match(s):
            return None
        s = s.replace(",", "")
    if not _PLAIN_NUMBER.match(s):
        return None
    num = float(s)
    return -num if negative else num


@dataclass
class FileResult:
    report_slug: str
    file: str
    manifest_rows: int | None = None
    parsed_rows: int | None = None
    sha_ok: bool | None = None
    sha256: str = ""
    rows: list[dict] = field(default_factory=list)   # dicts of COLUMNS + row_no + value_num
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def null_value_num(self) -> int:
        return sum(1 for r in self.rows if r["value_num"] is None)

    def meta(self) -> dict:
        first = self.rows[0] if self.rows else {}
        return {"report_slug": self.report_slug, "source": first.get("source", ""),
                "report": first.get("report", ""), "report_year": first.get("report_year", ""),
                "row_count": self.manifest_rows or 0, "sha256": self.sha256}


@dataclass
class ZipResult:
    zip_sha256: str = ""
    files: list[FileResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)   # whole-zip problems
    notes: list[str] = field(default_factory=list)

    @property
    def loadable(self) -> list[FileResult]:
        return [f for f in self.files if f.ok] if not self.errors else []


def _decode(data: bytes) -> str | None:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def _parse_manifest(text: str, out: ZipResult) -> list[dict]:
    lines = [ln for ln in text.splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        out.errors.append("MANIFEST.tsv is empty.")
        return []
    header = tuple(c.strip() for c in lines[0].split("\t"))
    if header != MANIFEST_COLUMNS:
        out.errors.append("MANIFEST.tsv header must be exactly: " + ", ".join(MANIFEST_COLUMNS)
                          + f". Found: {', '.join(header)}.")
        return []
    entries: list[dict] = []
    for i, ln in enumerate(lines[1:], start=2):
        cells = ln.split("\t")
        if len(cells) != len(MANIFEST_COLUMNS):
            out.errors.append(f"MANIFEST.tsv line {i} has {len(cells)} fields, not {len(MANIFEST_COLUMNS)}.")
            continue
        entries.append({"line": i, **{k: v.strip() for k, v in zip(MANIFEST_COLUMNS, cells)}})
    return entries


def _check_csv(fr: FileResult, text: str) -> None:
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = next(reader)
    except StopIteration:
        fr.errors.append("The CSV is empty.")
        return
    except csv.Error as exc:
        fr.errors.append(f"The CSV could not be read: {exc}.")
        return
    if tuple(header) != COLUMNS:
        fr.errors.append("Wrong header. It must be exactly: " + ", ".join(COLUMNS) + ".")
        return
    rows: list[dict] = []
    try:
        for row_no, cells in enumerate(reader, start=1):
            if len(cells) != len(COLUMNS):
                fr.errors.append(f"Row {row_no} has {len(cells)} fields, not {len(COLUMNS)}.")
                return
            rec = dict(zip(COLUMNS, cells))
            rec["row_no"] = row_no
            rec["value_num"] = parse_value_num(rec["value"])
            rows.append(rec)
    except csv.Error as exc:
        fr.errors.append(f"The CSV could not be read near row {len(rows) + 1}: {exc}.")
        return
    fr.parsed_rows = len(rows)
    if fr.manifest_rows is not None and fr.parsed_rows != fr.manifest_rows:
        fr.errors.append(f"The manifest says {fr.manifest_rows:,} rows; the file has {fr.parsed_rows:,}.")
        return
    fr.rows = rows
    if not rows:
        fr.notes.append("No data rows.")
        return
    for col in ("source", "report", "report_year"):
        vals = {r[col] for r in rows}
        if len(vals) > 1:
            fr.notes.append(f"{col} differs across rows ({len(vals)} values); the report record uses row 1.")
    if fr.null_value_num:
        fr.notes.append(f"{fr.null_value_num:,} of {len(rows):,} values are not plain numbers "
                        "(value_num left empty; value is stored as written).")


def parse_zip(data: bytes) -> ZipResult:
    out = ZipResult(zip_sha256=hashlib.sha256(data).hexdigest())
    if len(data) > MAX_ZIP_BYTES:
        out.errors.append(f"The zip is over {MAX_ZIP_BYTES // (1024 * 1024)} MB.")
        return out
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        out.errors.append("This is not a zip file.")
        return out
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > MAX_MEMBERS:
            out.errors.append(f"The zip holds more than {MAX_MEMBERS:,} files.")
            return out
        if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED_BYTES:
            out.errors.append("The zip unpacks to more than "
                              f"{MAX_UNCOMPRESSED_BYTES // (1024 * 1024)} MB.")
            return out
        ignored = [i.filename for i in infos if _IGNORED.search(i.filename)]
        if ignored:
            out.notes.append(f"Ignored {len(ignored)} macOS archive file(s) such as __MACOSX/ and .DS_Store.")
        members = {i.filename: i for i in infos if not _IGNORED.search(i.filename)}
        if MANIFEST_NAME not in members:
            out.errors.append("MANIFEST.tsv is missing from the top of the zip.")
            return out
        mtext = _decode(zf.read(members[MANIFEST_NAME]))
        if mtext is None:
            out.errors.append("MANIFEST.tsv is not UTF-8 text.")
            return out
        entries = _parse_manifest(mtext, out)
        if out.errors:
            return out
        seen_slugs: dict[str, int] = {}
        seen_files: set[str] = set()
        for e in entries:
            fr = FileResult(report_slug=e["report_slug"], file=e["file"])
            out.files.append(fr)
            slug, fname = e["report_slug"], e["file"]
            if not _SLUG.match(slug):
                fr.errors.append("report_slug must be letters, digits, dot, dash or underscore.")
            stem = os.path.splitext(os.path.basename(fname))[0]
            if slug != stem:
                fr.errors.append(f"report_slug must equal the file name without .csv ({stem!r}).")
            if not fname.lower().endswith(".csv"):
                fr.errors.append("The file must be a .csv.")
            if slug in seen_slugs:
                fr.errors.append(f"Duplicate report_slug (also on manifest line {seen_slugs[slug]}).")
            seen_slugs.setdefault(slug, e["line"])
            if fname in seen_files:
                fr.errors.append("Listed twice in the manifest.")
            seen_files.add(fname)
            try:
                fr.manifest_rows = int(e["rows"])
                want_bytes = int(e["bytes"])
            except ValueError:
                fr.errors.append("rows and bytes must be whole numbers.")
                want_bytes = None
            want_sha = e["sha256"].lower()
            if not _SHA.match(want_sha):
                fr.errors.append("sha256 must be 64 hex characters.")
            if fname not in members:
                fr.errors.append("Listed in the manifest but missing from the zip.")
            if fr.errors:
                continue
            raw = zf.read(members[fname])
            fr.sha256 = hashlib.sha256(raw).hexdigest()
            fr.sha_ok = fr.sha256 == want_sha
            if want_bytes is not None and len(raw) != want_bytes:
                fr.errors.append(f"The manifest says {want_bytes:,} bytes; the file has {len(raw):,}.")
            if not fr.sha_ok:
                fr.errors.append("sha256 does not match the manifest.")
            if fr.errors:
                continue
            text = _decode(raw)
            if text is None:
                fr.errors.append("The file is not UTF-8 text.")
                continue
            _check_csv(fr, text)
        for name in sorted(members):
            if name != MANIFEST_NAME and name not in seen_files:
                fr = FileResult(report_slug=os.path.splitext(os.path.basename(name))[0], file=name)
                fr.errors.append("In the zip but not in the manifest.")
                out.files.append(fr)
    return out


def append_audit(db_path: str, record: dict) -> None:
    """One JSON line per load, on the volume next to the database (beside
    restore-audit.jsonl), so the history survives a restore that swaps the
    database out."""
    rec = {"at": now_iso(), **record}
    path = os.path.join(os.path.dirname(os.path.abspath(db_path)), AUDIT_FILE)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")


# --- Metric registry seed -----------------------------------------------------

@dataclass
class RegistryRow:
    line: int
    canonical_metric: str
    card_url: str
    aliases_line: str
    aliases: list[str]


_CONTAINS = re.compile(r"^\s*contains\s*:\s*", re.I)
_SOURCES = re.compile(r"\bsources?\s*:", re.I)


def split_aliases(contains_line: str) -> list[str]:
    """'Contains: a, B, c. sources: x' -> ['a', 'b', 'c'] (lowercase, in order,
    no duplicates). The sources tail is dropped."""
    s = _CONTAINS.sub("", contains_line or "")
    m = _SOURCES.search(s)
    if m:
        s = s[:m.start()]
    out: list[str] = []
    for part in s.split(","):
        a = " ".join(part.strip().strip(" .;|").split()).lower()
        if a and a not in out:
            out.append(a)
    return out


SHORT_LINK_HOSTS = {"bit.ly", "t.co", "tinyurl.com", "lnkd.in", "ow.ly", "buff.ly", "goo.gl", "is.gd", "rebrand.ly"}


def is_short_link(url: str) -> bool:
    """True for a well-known link shortener host (flagged in the landing import preview)."""
    from urllib.parse import urlparse
    host = (urlparse(url or "").hostname or "").lower()
    return host in SHORT_LINK_HOSTS


def parse_landing_tsv(text: str) -> tuple[list[tuple[int, str, str]], list[str]]:
    """((line, report_slug, landing_url) rows, errors). Two tab-separated
    columns; an optional header line starting with report_slug is skipped.
    A non-http(s) URL, a wrong field count or a repeated slug is an error, and
    any error means nothing should be written."""
    import re
    rows: list[tuple[int, str, str]] = []
    errors: list[str] = []
    seen: set[str] = set()
    for i, ln in enumerate((text or "").splitlines(), start=1):
        if not ln.strip():
            continue
        cells = ln.split("\t")
        if i == 1 and cells[0].strip().lower() == "report_slug":
            continue
        if len(cells) != 2:
            errors.append(f"Line {i} has {len(cells)} fields, not 2.")
            continue
        slug, url = (c.strip() for c in cells)
        if not slug:
            errors.append(f"Line {i} has no report_slug.")
        elif not re.match(r"^https?://[^\s]+$", url, re.I):
            errors.append(f"Line {i} ({slug}): the URL must start with http:// or https:// and have no spaces.")
        elif slug.lower() in seen:
            errors.append(f"Line {i} repeats {slug!r}.")
        else:
            seen.add(slug.lower())
            rows.append((i, slug, url))
    if not rows and not errors:
        errors.append("The file has no rows.")
    return rows, errors


def parse_registry_tsv(text: str) -> tuple[list[RegistryRow], list[str]]:
    """(rows, errors). Three tab-separated columns per line: canonical_metric,
    card_url, the Contains line. An optional header line starting with
    canonical_metric is skipped. Any error means nothing should be written."""
    rows: list[RegistryRow] = []
    errors: list[str] = []
    seen: set[str] = set()
    for i, ln in enumerate((text or "").splitlines(), start=1):
        if not ln.strip():
            continue
        cells = ln.split("\t")
        if i == 1 and cells and cells[0].strip().lower() == "canonical_metric":
            continue
        if len(cells) != 3:
            errors.append(f"Line {i} has {len(cells)} fields, not 3.")
            continue
        name, url, contains = (c.strip() for c in cells)
        if not name:
            errors.append(f"Line {i} has no canonical_metric.")
            continue
        if name.lower() in seen:
            errors.append(f"Line {i} repeats {name!r}.")
            continue
        seen.add(name.lower())
        rows.append(RegistryRow(i, name, url, contains, split_aliases(contains)))
    if not rows and not errors:
        errors.append("The file has no rows.")
    return rows, errors


NAME_MAP_STATUSES = ("safe", "keep_separate", "decision")

# Standard view (SV1): the four optional name-map columns and their allowed values. One constant, so SV2
# can extend a list in one place. `variant` is free text (at most SV_VARIANT_MAX characters, displayed later).
SV_COLUMNS = ("variant", "form", "statistic_std", "cohort")
SV_ALLOWED = {
    # Variants of one metric that must never share a range, a shift pair or a table row (CAC Ratio: new customer, expansion,
    # blended). A CLOSED list for the name map: a TSV cannot load another value (a row already stored with another value
    # round-trips unchanged). Fold variants (metric_fold) stay free text.
    "variant": ("new_customer", "expansion", "blended"),
    "form": ("retention", "churn"),
    "statistic_std": ("median", "mean", "top_quartile", "bottom_quartile", "p75", "p25", "p90", "p10",
                      "other_percentile", "target"),
    # single_company stays on cohort as a DEPRECATED ALIAS of entity=single_company (SV4): it behaves exactly like it and
    # is refused for new loads (standard_slices.deprecated_alias_errors).
    "cohort": ("all", "s1_ipo", "public", "performance_tier", "single_company"),
    # SV2 slice dimensions (slice_map). `cohort` above is shared with the name map.
    "market": ("b2b_saas", "b2c", "non_saas", "infrastructure"),
    # SV4: AI as a product role (out of the default population), and what kind of entity a row is about.
    "ai_role": ("core", "supporting", "none"),
    "entity": ("single_company", "illustrative"),
    "pricing": ("subscription", "per_seat", "usage", "hybrid", "outcome"),
    "employees": ("1-50", "51-200", "201-500", "501-1000", "1000+"),
    # Lifecycle stage only (2026-12-13). Who owns the company is `ownership` / `ownership_detail`; the retired stage values
    # (pe_backed, bootstrapped, public) are in LEGACY_STAGE and are still read, never loaded.
    "stage": ("early", "growth", "late"),
    # Ownership, two levels. `bootstrapped` also covers a report's "independent". `equity_backed` is any outside equity
    # investor; `ownership_detail` (vc or pe) applies under it, and only when the report prints the split. A pooled row
    # ("Equity-backed", "Minority / Growth") has the top level only and is never counted as VC or as PE.
    "ownership": ("bootstrapped", "equity_backed", "public"),
    "ownership_detail": ("vc", "pe"),
    "rate_period": ("monthly", "quarterly", "annual"),
    # SV4.1: what a printed denominator divides by, read from the denominator string. Used ONLY to decide which rows may
    # pair into a shift (pair_key); a figure is never converted. A partial map is safe: see _merge_mapped_denominators.
    "denominator": ("pct_prior_arr", "pct_prior_mrr", "pct_prior_revenue", "pct_revenue", "pct_arr", "pct_headcount",
                    "months", "ratio", "dollars", "dollars_per_fte", "count", "points",
                    # SV4.2: variants that must never pair with their plain form. months_gm_adjusted: CAC payback adjusted for
                    # gross margin. pct_subscription_revenue: a margin or share of subscription revenue only.
                    # pct_prior_revenue_forward: forward (NTM) revenue growth. revenue_per_fte: revenue, not ARR, per employee
                    # (dollars_per_fte stays ARR per FTE). points_fcf / points_ebitda / points_fcf_or_ebitda: Rule of 40 and
                    # similar sums, by the margin term the report prints (points when it does not say).
                    "months_gm_adjusted", "pct_subscription_revenue", "pct_prior_revenue_forward", "revenue_per_fte",
                    "points_fcf", "points_ebitda", "points_fcf_or_ebitda",
                    # 2026-12-12: the two magic numbers. ratio_gross_new_arr: new ARR in the period over S&M spend (KeyBanc's
                    # "magic number (gross)"). ratio_net_new_arr: net new ARR (after churn and contraction) over S&M spend
                    # (Battery's "Net Magic Number"). Pairing and grouping only; no figure is converted.
                    "ratio_gross_new_arr", "ratio_net_new_arr"),
    "deal_size": ("<$10k", "$10-50k", "$50-100k", "$100k+"),
    # SV4.2: the sales motion a split of the sample is about ("both" in a report is hybrid).
    "motion": ("slg", "plg", "hybrid"),
    # Phase 2 (drivers): the kind of business a split of the sample is about (Mostly Metrics' "private, Cloud platforms and
    # infra"). A row carrying one is a subset, so it is out of the default population like any other split; it is
    # the driver chart's "business type" dimension.
    "business_type": ("horizontal", "vertical", "security", "data_dev_tools", "gtm", "fintech", "cloud_infra",
                      "marketplace_consumer"),
}
# The dimensions a slice_map row may name, in display order. Each reads one kind of stored string:
# segment (market, pricing, employees, stage, cohort), a non-size band (employees, deal_size), a
# denominator (rate_period and denominator). linklib.standard_slices does the reading.
SLICE_DIMENSIONS = ("market", "pricing", "employees", "stage", "ownership", "ownership_detail", "cohort", "rate_period",
                    "deal_size", "ai_role", "entity", "denominator", "motion", "business_type")
# Stage values that were ownership, not lifecycle (retired from SV_ALLOWED["stage"] 2026-12-13): stage value -> (dimension,
# value). Read at stamp time so an unmigrated slice_map row still lands in the right place; the startup migration moves the rows.
LEGACY_STAGE = {"pe_backed": ("ownership_detail", "pe"), "bootstrapped": ("ownership", "bootstrapped"),
                "public": ("ownership", "public")}
# SV4.2 report profiles: a slice_map row whose raw_name is PROFILE_MARKER (with a report_slug) tags EVERY row of that
# report, for the dimensions a whole sample can have. rate_period and denominator describe one row, never a sample.
PROFILE_MARKER = "@report"
PROFILE_DIMENSIONS = tuple(d for d in SLICE_DIMENSIONS if d not in ("rate_period", "denominator"))
# A profile EXCLUDES a report from a default answer only on the dimensions that define a different population. On every
# other dimension it describes the sample and never excludes it.
PROFILE_EXCLUDING = ("cohort", "entity", "market", "ai_role", "ownership", "ownership_detail")
SV_VARIANT_MAX = 40
NAME_MAP_HEADER = ("raw_name", "canonical_metric", "status")


VARIANT_LABELS = {"new_customer": "new customer", "expansion": "expansion", "blended": "blended"}
_VARIANT_PATTERNS = (
    ("new_customer", re.compile(r"\bnew[- ](?:customers?|logos?|business|biz)\b|\bnew[- ]cac\b|\bnew[- ]customer[- ]cac\b", re.I)),
    ("expansion", re.compile(r"\bexpansion\b|\bupsell\w*|\bcross-?sell\w*", re.I)),
    ("blended", re.compile(r"\bblended\b", re.I)),
)


# --- approved question phrases (2026-12 vocabulary) ----------------------------------------------------------
# A phrase an admin approved on /admin/fpa-buddy/vocabulary (question_phrase_map) teaches a detector one more way to say
# something it already knows. plan_turn sets the approved list for the whole turn (a context variable, reset when the
# turn ends); the detectors below read it, so no call site passes it around. Values come from the lists the standard
# view already uses (SV_ALLOWED), never free text.
PHRASE_KINDS = ("variant", "dimension", "cue", "metric", "expense_line")
CUE_VALUES = ("over_time", "top_performer", "typical", "best", "level_elite", "level_strong", "level_weak", "level_lagging",
              "range", "extreme")
# 2026-12 (vocabulary page): the "expense line" kind. An approved phrase names one lookup the expense rules already know.
# Read ONLY by detect_expense_families and detect_shape_terms; it never writes metric_aliases and never makes a registry row
# (the expense lines are code-defined families, not registry metrics). value -> the lookup label it adds.
EXPENSE_LINE_VALUES = ("sm", "rd", "ga", "cs", "opex", "by_function", "all_functions", "headcount_by_function", "cost_of_revenue")
# The dimensions a question can name as a population, each with the closed value list in SV_ALLOWED.
PHRASE_DIMENSIONS = ("cohort", "market", "pricing", "employees", "stage", "ownership", "ownership_detail", "ai_role", "entity",
                     "motion", "business_type", "deal_size")
_APPROVED_PHRASES: contextvars.ContextVar = contextvars.ContextVar("approved_question_phrases", default=())


def phrase_value_error(kind: str, value: str) -> str:
    """"" when (kind, value) is allowed, else the reason. A metric value is checked against the registry by the caller."""
    if kind == "variant":
        return "" if value in SV_ALLOWED["variant"] else f"'{value}' is not a variant ({', '.join(SV_ALLOWED['variant'])})"
    if kind == "cue":
        return "" if value in CUE_VALUES else f"'{value}' is not a cue ({', '.join(CUE_VALUES)})"
    if kind == "dimension":
        dim, _, val = (value or "").partition(":")
        if dim not in PHRASE_DIMENSIONS:
            return f"'{dim}' is not a dimension ({', '.join(PHRASE_DIMENSIONS)})"
        return "" if val in SV_ALLOWED.get(dim, ()) else f"'{val}' is not a {dim} value ({', '.join(SV_ALLOWED.get(dim, ()))})"
    if kind == "metric":
        return "" if (value or "").strip() else "a metric phrase needs a metric"
    if kind == "expense_line":
        return "" if value in EXPENSE_LINE_VALUES else f"'{value}' is not an expense line ({', '.join(EXPENSE_LINE_VALUES)})"
    return f"'{kind}' is not a kind ({', '.join(PHRASE_KINDS)})"


def set_approved_phrases(rows):
    """Set the approved phrases for this turn: rows of (phrase, kind, value). Returns the reset token."""
    return _APPROVED_PHRASES.set(tuple((" ".join(str(p).lower().split()), k, v) for p, k, v in rows or ()))


def reset_approved_phrases(token) -> None:
    _APPROVED_PHRASES.reset(token)


def approved_hits(text) -> set[tuple[str, str]]:
    """The (kind, value) pairs an approved phrase names in `text` (whole words, case-insensitive). Empty when none."""
    rows = _APPROVED_PHRASES.get()
    if not rows:
        return set()
    low = " ".join(str(text or "").lower().split())
    return {(k, v) for p, k, v in rows if p and re.search(r"(?<![a-z0-9])" + re.escape(p) + r"(?![a-z0-9])", low)}


def detect_variants(text: str) -> list[str]:
    """The variants a question or metric name names ("new customer", "expansion", "blended"), in the order of VARIANT_LABELS."""
    t = text or ""
    extra = {v for k, v in approved_hits(t) if k == "variant"}
    return [v for v, rx in _VARIANT_PATTERNS if rx.search(t) or v in extra]


def _variant_text(vs) -> str:
    return " and ".join(VARIANT_LABELS.get(v, v) for v in vs)


def apply_variants(rows: list[dict], asked: list[str]) -> list[str]:
    """Stamp each row with its variant and say, in `gaps`, when two forms of one metric meet. Only a metric that has at
    least one row with a stored variant is touched. Asked a variant: a row printing another one is `different_definition`
    (never `exact`), a row with no variant gets a "not stated" gap, and rows of the asked variant sort first. Asked none: a
    row whose metric is stored in more than one form says so. Returns notes."""
    notes: list[str] = []
    by_metric: dict[str, set] = {}
    for r in rows:
        v = (r.get("std") or {}).get("variant") or ""
        r["variant"] = v
        r["variant_asked"] = False
        if v in VARIANT_LABELS:
            by_metric.setdefault(r.get("canonical_metric") or "", set()).add(v)
    if not by_metric:
        return notes
    for r in rows:
        forms = by_metric.get(r.get("canonical_metric") or "")
        if not forms:
            continue
        v = r["variant"]
        if asked:
            if v in asked:
                r["variant_asked"] = True
            elif v:
                _flag(r, "different_definition", f"variant: the report prints the {_variant_text([v])} form; you asked for the "
                                                  f"{_variant_text(asked)} form")
            else:
                r["gaps"].append("variant not stated: the report's label does not say which form of the metric this is")
        elif v and len(forms) > 1:
            r["gaps"].append(f"variant: this is the {_variant_text([v])} form; the same metric is also stored as "
                             f"{_variant_text(sorted(forms - {v}))}. Never combine them in one range or shift.")
    if asked:
        have = {v for fs in by_metric.values() for v in fs} & set(asked)
        miss = [v for v in asked if v not in have]
        if miss:
            notes.append(f"No stored figure is labelled the {_variant_text(miss)} form of this metric; any row shown is another "
                         "form or has no stated form, and says so in its gaps.")
        rows.sort(key=lambda r: 0 if r.get("variant_asked") else 1)          # stable: the asked form first
    elif any(len(fs) > 1 for fs in by_metric.values()):
        notes.append("This metric is stored in more than one form (" + _variant_text(sorted(set().union(*by_metric.values())))
                     + "). Give each form its own figure and name it; never one range across forms.")
    return notes


def parse_name_map_tsv(text: str) -> tuple[list[dict], list[str]]:
    """(rows, errors) for a metric-name map file: header `raw_name<TAB>canonical_metric<TAB>status`
    (required) then, optionally and in any order, `variant`, `form`, `statistic_std`, `cohort` and
    `report_slug` (SV2: a row that applies to that one report; empty means global). One
    row per line. Format errors only; the checks that need the database are in plan_name_map. The
    same raw name twice with different values is an error; an identical repeat is dropped. Each row
    has an `extras` dict holding exactly the optional columns the header names (so a three-column
    file leaves the stored extras alone). A value off its allowed list, a variant over 40 characters,
    or any extra set on a keep_separate or decision row is refused."""
    rows: list[dict] = []
    errors: list[str] = []
    seen: dict[str, tuple] = {}
    lines = [(i, ln) for i, ln in enumerate((text or "").splitlines(), start=1) if ln.strip()]
    if not lines:
        return [], ["The file has no rows."]
    head = [c.strip().lower() for c in lines[0][1].split("\t")]
    extra_cols = head[3:]
    if (head[:3] != list(NAME_MAP_HEADER) or any(c not in SV_COLUMNS + ("report_slug",) for c in extra_cols)
            or len(set(extra_cols)) != len(extra_cols)):
        return [], ["The first line must be the header: raw_name, canonical_metric, status (tab-separated), "
                    "then optionally variant, form, statistic_std, cohort, report_slug."]
    expected = len(head)
    for i, ln in lines[1:]:
        cells = ln.split("\t")
        if extra_cols and len(cells) < expected:
            cells += [""] * (expected - len(cells))     # an editor may strip trailing empty cells
        if len(cells) != expected:
            errors.append(f"Line {i} has {len(cells)} fields, not {expected}.")
            continue
        raw, canon, status = (c.strip() for c in cells[:3])
        extras = {c: " ".join(v.split()) for c, v in zip(extra_cols, cells[3:])}
        slug = extras.pop("report_slug", "")
        key = (_lc(raw), slug.casefold())
        if not key[0]:
            errors.append(f"Line {i} has no raw_name.")
            continue
        status = status.lower()
        if status not in NAME_MAP_STATUSES:
            errors.append(f"Line {i}: status {status!r} is not one of safe, keep_separate, decision.")
            continue
        if status == "safe" and not canon:
            errors.append(f"Line {i}: {raw!r} is safe but has no canonical_metric.")
            continue
        if status != "safe" and canon:
            errors.append(f"Line {i}: {raw!r} is {status}, so canonical_metric must be empty.")
            continue
        bad = False
        for col, v in extras.items():
            if col != "variant":
                v = extras[col] = v.lower()
            if not v:
                continue
            if status != "safe":
                errors.append(f"Line {i}: {raw!r} is {status}, so {col} must be empty.")
                bad = True
            elif col == "variant":
                if len(v) > SV_VARIANT_MAX:
                    errors.append(f"Line {i}: variant for {raw!r} is {len(v)} characters; the limit is {SV_VARIANT_MAX}.")
                    bad = True
            elif v not in SV_ALLOWED[col]:
                errors.append(f"Line {i}: {col} {v!r} is not one of {', '.join(SV_ALLOWED[col])}.")
                bad = True
        if bad:
            continue
        val = (canon.casefold(), status, tuple(sorted(extras.items())))
        if key in seen:
            if seen[key] != val:
                errors.append(f"Line {i}: {raw!r} appears twice with different values.")
            continue
        seen[key] = val
        rows.append({"line": i, "raw": raw, "raw_lower": key[0], "canonical": canon, "status": status,
                     "extras": extras, "report_slug": slug})
    if not rows and not errors:
        errors.append("The file has no rows.")
    return rows, errors


def plan_name_map(lib, rows: list[dict]) -> dict:
    """What loading these rows would do, with every refusal reason. Reads only.
    {"errors": [...], "writes": [...], "new": n, "changed": n, "unchanged": n}. A safe row must
    name a registry canonical (matched ignoring case, stored in the registry's spelling); a short
    alias is refused, and so is a GLOBAL raw name that is already an alias or canonical of a
    different metric. A report-scoped row (SV2) skips that alias refusal, since its whole purpose is
    a generic name ("growth rate") that means something else in one report, but its report_slug must
    be a loaded report. A write is (raw_name_lower, canonical_metric, status) for a global row from a
    file with no standard-view columns (those columns stay as stored), (..., variant, form,
    statistic_std, cohort) for a global row from a file that carries them, and always
    (..., variant, form, statistic_std, cohort, report_slug) for a scoped row; a row whose only
    difference is a standard-view column counts as changed."""
    idx = _load_metric_index(lib)
    has_scope = _name_map_has_scope(lib)
    existing = {}
    for r in lib.conn.execute("SELECT * FROM metric_name_map"):
        d = dict(r)
        existing[(d["raw_name_lower"], (d.get("report_slug") or "") if has_scope else "")] = (
            d["canonical_metric"] or "", d["status"], *(d.get(c) or "" for c in SV_COLUMNS))
    slugs = {r["report_slug"].casefold(): r["report_slug"]
             for r in lib.conn.execute("SELECT report_slug FROM benchmark_reports")}
    errors: list[str] = []
    writes: list[tuple] = []
    counts = {"new": 0, "changed": 0, "unchanged": 0}
    for r in rows:
        canonical = ""
        slug = (r.get("report_slug") or "").strip()
        if slug:
            real = slugs.get(slug.casefold())
            if real is None:
                errors.append(f"Line {r['line']}: report_slug {slug!r} is not a loaded report.")
                continue
            slug = real
        if r["status"] == "safe":
            c = idx["canon"].get(r["canonical"].casefold())
            if c is None:
                owners = sorted(idx["claims"].get(r["canonical"].casefold(), ()))
                hint = (f" It is an alias of {', '.join(repr(o) for o in owners)}; use the full canonical name."
                        if owners else "")
                errors.append(f"Line {r['line']}: {r['canonical']!r} is not a canonical metric in the registry.{hint}")
                continue
            canonical = c
            owners = idx["claims"].get(r["raw_lower"], set())
            if not slug and idx["canon"].get(r["raw_lower"], canonical) != canonical:
                errors.append(f"Line {r['line']}: {r['raw']!r} is already the canonical name "
                              f"{idx['canon'][r['raw_lower']]!r}, not {canonical!r}.")
                continue
            if not slug and owners and owners != {canonical}:
                errors.append(f"Line {r['line']}: {r['raw']!r} is already an alias of "
                              + ", ".join(repr(o) for o in sorted(owners)) + f", not {canonical!r}; the alias is not overwritten.")
                continue
        old = existing.get((r["raw_lower"], slug))
        extras = r.get("extras") or {}
        # Columns the file does not carry keep what is stored; columns it carries replace it.
        merged = tuple(extras[c] if c in extras else (old[2 + k] if old else "")
                       for k, c in enumerate(SV_COLUMNS))
        new = (canonical, r["status"], *merged)
        v_new = merged[SV_COLUMNS.index("variant")]
        if v_new and v_new not in SV_ALLOWED["variant"] and not (old and old[2] == v_new):
            errors.append(f"Line {r['line']}: variant {v_new!r} is not one of {', '.join(SV_ALLOWED['variant'])}.")
            continue
        if old is None:
            counts["new"] += 1
        elif old == new:
            counts["unchanged"] += 1
            continue
        else:
            counts["changed"] += 1
        if slug:
            writes.append((r["raw_lower"], canonical, r["status"], *merged, slug))
        elif extras:
            writes.append((r["raw_lower"], canonical, r["status"], *merged))
        else:
            writes.append((r["raw_lower"], canonical, r["status"]))
    return {"errors": errors, "writes": writes, **counts}


def _name_map_has_scope(lib) -> bool:
    """True when metric_name_map has the SV2 report_slug column (a read-only database opened before the
    migration does not)."""
    return any(c[1] == "report_slug" for c in lib.conn.execute("PRAGMA table_info(metric_name_map)"))


def export_name_map_tsv(lib) -> str:
    """Every metric_name_map row, all columns, in the upload format, so the file loads back unchanged
    (0 new, 0 changed). Always carries the four standard-view columns. The report_slug column (SV2) is
    added only when at least one report-scoped row exists, so a map with none keeps the SV1 header."""
    rows = [dict(r) for r in lib.conn.execute("SELECT * FROM metric_name_map ORDER BY raw_name_lower")]
    scoped = _name_map_has_scope(lib) and any(r.get("report_slug") for r in rows)
    if scoped:
        rows.sort(key=lambda r: (r["raw_name_lower"], r.get("report_slug") or ""))
    cols = ["raw_name_lower", "canonical_metric", "status", *SV_COLUMNS] + (["report_slug"] if scoped else [])
    clean = lambda v: " ".join(str(v or "").split())
    out = ["\t".join(NAME_MAP_HEADER + SV_COLUMNS + (("report_slug",) if scoped else ()))]
    for d in rows:
        out.append("\t".join(clean(d.get(c)) for c in cols))
    return "\n".join(out) + "\n"


# =============================================================================
# Phase B (issue #738): the query layer. No model calls, no HTML, read-only.
# Everything below takes an open Library and returns plain dicts, so the admin
# MCP tools (webapp/mcp_figures.py) and FP&A Buddy's pre-step
# (linklib/benchmark_prestep.py) read the same stored figures the same way.
# =============================================================================
import statistics as _stats
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Severity order of a figure's `match` flag: the worst gap on a row names it,
# and `gaps` lists every gap in words. `different_statistic` and
# `different_segment` extend the brief's list: without them a p25 row served
# for a median question would have to be called one of the others.
MATCH_ORDER = ("exact", "adjacent_band", "different_segment", "different_statistic",
               "different_basis", "different_definition", "related_metric")
_MATCH_RANK = {m: i for i, m in enumerate(MATCH_ORDER)}

DEFAULT_LIMIT = 60
NO_LINK_NOTE = "no link on file"


def _lc(s) -> str:
    return " ".join(str(s or "").split()).casefold()


# --- landing URLs (B0) ---------------------------------------------------------

def strip_digest_param(url: str) -> str:
    """The URL without its `digest` query parameter (other parameters stay)."""
    p = urlsplit((url or "").strip())
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k != "digest"]
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), ""))


def _digest_slug_of(url: str) -> str:
    for k, v in parse_qsl(urlsplit(url or "").query, keep_blank_values=True):
        if k == "digest":
            return v
    return ""


def resolve_landings(lib) -> dict[str, dict]:
    """report_slug -> {"url", "how"} for every loaded report. Order: the
    admin-set URL, then landing_url, then the linked digest article (digest
    parameter removed), then the one digest article whose URL carries
    ?digest=<report_slug>. `how` is manual | landing_url | article |
    digest_slug | none (url is ""). Several candidates is "none": never a guess."""
    digests: dict[str, list[str]] = {}
    for r in lib.conn.execute("SELECT url FROM articles WHERE url LIKE '%digest=%'"):
        slug = _digest_slug_of(r["url"])
        if slug:
            digests.setdefault(slug, []).append(r["url"])
    out: dict[str, dict] = {}
    # A database opened read-only before the Phase B migration has no manual
    # column yet (scripts/report_figure_landings.py); read it as empty.
    has_manual = any(c[1] == "landing_url_manual"
                     for c in lib.conn.execute("PRAGMA table_info(benchmark_reports)"))
    manual_sql = "landing_url_manual" if has_manual else "'' AS landing_url_manual"
    for r in lib.conn.execute(
            f"SELECT report_slug, landing_url, {manual_sql}, article_id FROM benchmark_reports"):
        slug = r["report_slug"]
        url, how = "", "none"
        if (r["landing_url_manual"] or "").strip():
            url, how = r["landing_url_manual"].strip(), "manual"
        elif (r["landing_url"] or "").strip():
            url, how = strip_digest_param(r["landing_url"]), "landing_url"
        elif r["article_id"]:
            a = lib.conn.execute("SELECT url FROM articles WHERE id = ?", (r["article_id"],)).fetchone()
            if a and a["url"]:
                url, how = strip_digest_param(a["url"]), "article"
        if not url and len(digests.get(slug, [])) == 1:
            url, how = strip_digest_param(digests[slug][0]), "digest_slug"
        out[slug] = {"url": url, "how": how}
    return out


# --- metric resolution (B1) ----------------------------------------------------

_PULSE_STATS = frozenset({"p90", "p75", "top_quartile", "p25", "bottom_quartile", "p10"})


def _load_metric_index(lib) -> dict:
    """canonical (lowercase) -> display name; alias (lowercase) -> set of
    canonical names. Aliases come from metric_aliases AND from each registry
    row's Contains line, because metric_aliases keeps one owner per alias (the
    seed's first-wins rule) while the Contains lines show every claimant. An
    alias a human edited (edited=1) is that metric's alone. metric_name_map
    rows count only when status is 'safe' with a canonical; 'keep_separate' and
    'decision' rows are review records and never resolve a name."""
    canon: dict[str, str] = {}
    card: dict[str, str] = {}
    claims: dict[str, set[str]] = {}
    for r in lib.conn.execute("SELECT canonical_metric, card_url, aliases_line FROM metric_registry"):
        c = r["canonical_metric"]
        canon[c.casefold()] = c
        card[c] = r["card_url"] or ""
        for a in split_aliases(r["aliases_line"]):
            claims.setdefault(a, set()).add(c)
    for r in lib.conn.execute("SELECT alias, canonical_metric, edited FROM metric_aliases"):
        a = r["alias"].casefold()
        if r["edited"]:
            claims[a] = {r["canonical_metric"]}
        else:
            claims.setdefault(a, set()).add(r["canonical_metric"])
    mapped: dict[str, set[str]] = {}
    map_rows: dict[str, dict] = {}      # raw name (lowercase) -> its standard-view overrides (safe rows only)
    map_scoped: dict[tuple[str, str], dict] = {}   # (report_slug, raw lowercase) -> the same, for a row scoped to one report
    where = "WHERE status = 'safe' AND canonical_metric IS NOT NULL AND canonical_metric <> ''"
    try:
        found = list(lib.conn.execute(
            f"SELECT raw_name_lower, canonical_metric, {', '.join(SV_COLUMNS)}, report_slug FROM metric_name_map {where}"))
    except sqlite3.OperationalError:    # a read-only database not yet migrated to SV2: no scoped rows
        try:
            found = list(lib.conn.execute(
                f"SELECT raw_name_lower, canonical_metric, {', '.join(SV_COLUMNS)} FROM metric_name_map {where}"))
        except sqlite3.OperationalError:    # not yet migrated to SV1 either: no overrides
            found = list(lib.conn.execute(f"SELECT raw_name_lower, canonical_metric FROM metric_name_map {where}"))
    for r in found:
        raw = r["raw_name_lower"].casefold()
        keys = r.keys()
        entry = {"canonical": r["canonical_metric"], **{c: (r[c] or "") if c in keys else "" for c in SV_COLUMNS}}
        slug = (r["report_slug"] or "") if "report_slug" in keys else ""
        if slug:
            # A scoped row speaks for one report's rows only. It never joins `mapped`, so it never changes
            # how a name resolves for a lookup (find_figures) in any other report.
            map_scoped[(slug, raw)] = entry
            continue
        mapped.setdefault(r["canonical_metric"], set()).add(raw)
        map_rows[raw] = entry
    idx = {"canon": canon, "card": card, "claims": claims, "mapped": mapped, "map_rows": map_rows,
           "map_scoped": map_scoped}
    # (report_slug, lower-cased stored metric name) -> the percentile-ish statistics that report prints for
    # the metric (p90, p75, top_quartile, p25, bottom_quartile, p10). standard_view reads p75/p25 as quartiles
    # only when no p90/p10 is printed, and the pulse level_split reads the pairs. One small read-only query.
    from .standard_view import normalize_statistic
    ctx: set[tuple[str, str]] = set()
    pct_stats: dict[tuple[str, str], set[str]] = {}
    for r in lib.conn.execute("SELECT DISTINCT report_slug, metric, statistic FROM benchmark_figures"):
        st = normalize_statistic(r["statistic"])
        if st in _PULSE_STATS:
            k = (r["report_slug"] or "", " ".join(str(r["metric"] or "").split()).casefold())
            pct_stats.setdefault(k, set()).add(st)
            if st in ("p90", "p10"):
                ctx.add(k)
    idx["pct_ctx"] = ctx
    idx["pct_stats"] = pct_stats
    from .standard_slices import load_slices, load_folds
    idx["slices"] = load_slices(lib)
    idx["folds"] = load_folds(lib)
    # Approved question phrases (variant, dimension and cue kinds) ride in the same load; a metric phrase lives in
    # metric_aliases already. A database not yet migrated has no table: no phrases.
    try:
        idx["phrases"] = [(r["phrase"], r["kind"], r["value"]) for r in lib.conn.execute(
            "SELECT phrase, kind, value FROM question_phrase_map WHERE status = 'approved' AND kind IN ('variant','dimension','cue','expense_line')")]
    except sqlite3.OperationalError:
        idx["phrases"] = []
    idx["fam"] = family_index(idx)      # name_key -> canonicals; built once with the index (standard_view reads it)
    return idx


def resolve_metric(lib, text: str, _index: dict | None = None) -> list[dict]:
    """[{canonical, match}] for a metric phrase. An exact canonical name beats
    any alias. An alias claimed by several metrics returns all of them with
    match "ambiguous_alias". An unknown phrase returns []."""
    idx = _index or _load_metric_index(lib)
    t = _lc(text)
    if not t:
        return []
    if t in idx["canon"]:
        return [{"canonical": idx["canon"][t], "match": "canonical"}]
    owners = sorted(idx["claims"].get(t, ()))
    if len(owners) == 1:
        return [{"canonical": owners[0], "match": "alias"}]
    if len(owners) > 1:
        return [{"canonical": o, "match": "ambiguous_alias"} for o in owners]
    for c, names in idx["mapped"].items():
        if t in names:
            return [{"canonical": c, "match": "name_map"}]
    return []


def _names_for(idx: dict, canonical: str) -> set[str]:
    names = {canonical.casefold()}
    names |= {a for a, owners in idx["claims"].items() if canonical in owners}
    names |= idx["mapped"].get(canonical, set())
    return names


def _scoped_for(idx: dict, canonical: str) -> list[tuple[str, str]]:
    """(report_slug, lower-cased stored name) pairs a report-scoped name-map row points at `canonical`."""
    return [k for k, e in (idx.get("map_scoped") or {}).items() if e.get("canonical") == canonical]


def _mapped_away(idx: dict, canonical: str, row) -> bool:
    """True when a report-scoped name-map row sends this stored row to a different metric than `canonical`."""
    e = (idx.get("map_scoped") or {}).get(((row["report_slug"] or ""), _lc(row["metric"] or "")))
    return bool(e) and e.get("canonical") != canonical


def _scoped_rows(lib, idx: dict, canonical: str) -> list:
    """Stored rows a report-scoped name-map row renames to `canonical`. Scoped rows never join idx["mapped"] (they
    must not change how a name resolves in any other report), so a stored name that only a scoped row maps to
    `canonical` is never among the name candidates; these are fetched by (report, name) instead (A10)."""
    out = []
    for slug, raw in _scoped_for(idx, canonical):
        out += list(lib.conn.execute(
            "SELECT * FROM benchmark_figures WHERE report_slug = ? AND lower(trim(metric)) = ?", (slug, raw)))
    return out


RESOLVED_BY = ("canonical", "alias", "name_map", "name_key_family", "ambiguous_alias", "none")


def family_index(idx: dict) -> dict[frozenset, set[str]]:
    """name_key -> canonical metrics whose known names (canonical, aliases, safe mapped names)
    fold to that key. find_figures returns a stored name when its key is in this index for the
    resolved metric, so this is the same rule, built once for a whole list of names."""
    out: dict[frozenset, set[str]] = {}
    for c in idx["canon"].values():
        for n in _names_for(idx, c):
            k = name_key(n)
            if k:
                out.setdefault(k, set()).add(c)
    return out


def classify_metric_name(lib, raw: str, idx: dict | None = None, fam: dict | None = None) -> tuple[str, list[str]]:
    """(resolved_by, canonicals) for one stored metric string, by the precedence find_figures
    uses: canonical, alias, name_map (resolve_metric), then name_key_family (the stored name
    folds to the same key as a known name of exactly one metric). Several owners, by alias or
    by family, is "ambiguous_alias". No match is ("none", [])."""
    idx = idx or _load_metric_index(lib)
    res = resolve_metric(lib, raw, idx)
    if res:
        if len(res) > 1:
            return "ambiguous_alias", sorted(x["canonical"] for x in res)
        return res[0]["match"], [res[0]["canonical"]]
    k = name_key(raw)
    owners = sorted((fam if fam is not None else family_index(idx)).get(k, ())) if k else []
    if len(owners) == 1:
        return "name_key_family", owners
    if len(owners) > 1:
        return "ambiguous_alias", owners
    return "none", []


def detect_metrics(lib, text: str, _index: dict | None = None) -> list[dict]:
    """Metric mentions in free text, by rules only: every registry name or
    alias that appears as whole words, longest phrase first, a phrase inside a
    longer one already found is dropped. [{canonical, term, match}] in order of
    appearance. No model call."""
    idx = _index or _load_metric_index(lib)
    low = _lc(text)
    terms: dict[str, str] = {}
    for c in idx["canon"]:
        terms[c] = "canonical"
    for a in idx["claims"]:
        terms.setdefault(a, "alias")
    for c, names in idx["mapped"].items():
        for n in names:
            terms.setdefault(n, "name_map")
    found: list[tuple[int, int, str]] = []
    taken: list[tuple[int, int]] = []
    for term in sorted(terms, key=len, reverse=True):
        if len(term) < 3:
            continue
        m = re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", low)
        if not m:
            continue
        s, e = m.span()
        # a phrase inside a longer one found already is dropped; so is one that overlaps it (K9, turn 277: "LTV to CAC ratio" found the
        # LTV/CAC alias "ltv to cac" first, and "cac ratio" then overlapped its tail and was read as a second metric)
        if any(s < te and e > ts for ts, te in taken):
            continue
        taken.append((s, e))
        found.append((s, e, term))
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for s, e, term in sorted(found):
        for r in resolve_metric(lib, term, idx):
            key = (r["canonical"], term)
            if key not in seen:
                seen.add(key)
                out.append({"canonical": r["canonical"], "term": term, "match": r["match"]})
    return out


# --- bands ---------------------------------------------------------------------

# "MM" and "million" are millions: a unit followed by another letter used to drop the unit
# ($5MM read as 5, $10MM as 1). The unit must still end at a non-letter, so "5 months" and
# "10 employees" stay unitless.
_BAND_NUM = re.compile(r"(\d+(?:\.\d+)?)\s*(mm|million|[kmb])?(?![a-z])", re.I)
_UNIT = {"k": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6, "b": 1e9}


def parse_band(text) -> dict | None:
    """Parse a printed band only so bands can be ordered and compared; the
    printed text is always kept verbatim elsewhere. {lo, hi, kind} where kind
    is money ($), pct (%) or count; hi may be inf. None when it cannot be
    read ("All", "n/a")."""
    s = str(text or "").strip().lower()
    if not s:
        return None
    s = s.replace(",", "").replace("–", "-").replace("—", "-").replace("−", "-")
    s = re.sub(r"\bto\b", "-", s)
    kind = "money" if "$" in s else ("pct" if "%" in s else "count")
    nums = [(float(m.group(1)), (m.group(2) or "").lower()) for m in _BAND_NUM.finditer(s)]
    if not nums:
        return None
    if kind == "count" and any(u for _, u in nums):
        kind = "money"
    if len(nums) >= 2:
        (a, ua), (b, ub) = nums[0], nums[1]
        ua = ua or ub
        lo, hi = a * _UNIT.get(ua, 1), b * _UNIT.get(ub, 1)
        if hi < lo:
            lo, hi = hi, lo
        return {"lo": lo, "hi": hi, "kind": kind}
    n, u = nums[0]
    v = n * _UNIT.get(u, 1)
    if re.search(r"(<|under|below|less than|up to)", s):
        return {"lo": 0.0, "hi": v, "kind": kind}
    if re.search(r"(>|over|above|more than|greater than|at least)|\+", s):
        return {"lo": v, "hi": float("inf"), "kind": kind}
    return {"lo": v, "hi": v, "kind": kind}


_BASIS = {"annual recurring revenue": "arr", "arr": "arr", "revenue": "revenue",
          "annual revenue": "revenue", "employees": "employees", "headcount": "employees",
          "fte": "employees", "ftes": "employees"}


def _basis_key(s) -> str:
    t = _lc(s)
    return _BASIS.get(t, t)


# A band printed on one of these bases is a tier of something other than company size (an ACV or ARPA price tier, a
# customer count, a headcount range), so it is never "exact" or "adjacent" to a company ARR or revenue band
# (ask_questions id 104: High Alpha "Greater than $250k" by ACV matched a $20M-$50M ask as containing it).
# ARR and revenue stay comparable (a band labelled ARR in one edition and revenue in the next is the same size ask);
# an empty, "none" or unrecognised basis is left alone (fail open: nothing is dropped on a value we have not seen).
NON_SIZE_BASES = frozenset({"other", "employees", "customers", "acv", "arpa", "price"})


def size_basis_comparable(basis) -> bool:
    """True when a figure's band basis can be matched against a company-size (ARR or revenue) band."""
    return _basis_key(basis) not in NON_SIZE_BASES


# A printed band is near the asked one when the gap between them is at most this factor: $5M-$10M is near $10M-$20M (no gap),
# $1M-$5M is near it (10 / 5 = 2), Under $1M is not (10 / 1 = 10), and $50M+ is near $10M-$20M (50 / 20 = 2.5).
NEAR_BAND_FACTOR = 3.0


def band_is_near(b: dict | None, pb: dict | None) -> bool:
    """True when printed band `b` lies within NEAR_BAND_FACTOR of asked band `pb` (both parse_band results of one kind). A band
    below the ask compares its top with the ask's bottom, a band above compares its bottom with the ask's top."""
    if not b or not pb:
        return True
    try:
        if b["hi"] <= pb["lo"]:
            return b["hi"] > 0 and pb["lo"] / b["hi"] <= NEAR_BAND_FACTOR
        if b["lo"] >= pb["hi"]:
            return pb["hi"] > 0 and b["lo"] / pb["hi"] <= NEAR_BAND_FACTOR
    except (TypeError, ZeroDivisionError):
        return True
    return True


def is_share_distribution(r: dict) -> bool:
    """True for a bucket of a distribution a report prints as the share of its companies in each bucket (Benchmarkit 2025's
    pipeline coverage ratio, p101: the share of companies at <2.5x, 2.5x-3x and so on, banded on the bucket, not on company
    size). Such a row is never a typical value of the metric, so it never joins the metric's table; it is drawn as its own
    distribution chart with its own table (run 18, finding 1)."""
    if size_basis_comparable(r.get("band_basis")):
        return False
    stat = _lc(r.get("statistic"))
    den = _lc(r.get("denominator"))
    if "%" not in str(r.get("unit") or "") and _lc(r.get("unit")) not in ("percent", "pct"):
        return False
    return "share" in stat or "share of" in den or "of companies" in den


# The question itself names a non-size basis (ACV, ARPA, a price tier, employees or headcount): those rows are what
# was asked for, so a question with no size band keeps them. Matched on the metric name and the user's own words.
# Deliberately broad on the "keep" side: a false hit only returns the pre-Phase-1 behaviour (every row).
_NAMES_NON_SIZE_BASIS = re.compile(
    r"\b(?:acv|arpa|arpu|price tiers?|pricing tiers?|price points?|plan tiers?|employees?|headcount|ftes?|"
    r"customer counts?|number of customers)\b", re.I)


def names_non_size_basis(*texts) -> bool:
    """True when the metric or the question names ACV, ARPA, a price tier, employees or a customer count."""
    return bool(_NAMES_NON_SIZE_BASIS.search(" ".join(str(t or "") for t in texts)))


# A segment cell that means "every company": empty, "all", "overall", the index wordings the publishers use. Stored text
# is never rewritten; this only decides how a row ranks and what the Segment column calls it.
# A segment that names the whole sample is the all-company case (2026-12-13, turn 208: KeyBanc's "overall survey group" was counted
# as a segment and its magic-number rows were left out of a band-less lookup).
_ALL_SEGMENTS = frozenset({"", "all", "overall", "total population", "all saas companies", "overall survey group", "overall survey",
                           "all respondents", "total respondents", "all survey respondents", "all companies", "all surveyed companies",
                           "total sample", "overall sample", "entire sample", "whole sample", "all participants", "total"})


def segment_is_all(segment) -> bool:
    """True for the all-segment case (case-insensitive, spacing collapsed). One helper for ranking and the "All" label."""
    return _lc(segment) in _ALL_SEGMENTS


# Performance-tier segments: a publisher splits one population into a top tier and the rest ("Pacesetters" and "Others",
# ICONIQ State of Scaling 2026, read from the stored rows). A tier median is not the typical company, so a plain question
# leaves tier rows out when no segment was asked. Stored text is never changed; add a name only when a stored report prints it.
PERFORMANCE_TIER_SEGMENTS = frozenset({"pacesetters", "others"})
# "leader(s)" is a top-performer cue only next to a performance word ("top leaders", "market leaders", "leaders in the
# category"); "finance leader" and "first-time finance leader" are job titles (2026-12 vocabulary fixes).
_LEADER_CUE = (r"(?:top|best|market|category|industry|performance|class)[\s-]+leaders?\b|"
               r"\bleaders?\s+(?:in|of)\s+(?:the\s+|their\s+)?(?:market|category|industry|space|class)\b")
_TOP_PERFORMER_CUE = re.compile(r"top[\s-]*performer|best[\s-]*in[\s-]*class|high[\s-]*perform|pacesetter|" + _LEADER_CUE +
                                r"|top[\s-]*quartile|top\s+decile", re.I)


def segment_is_tier(segment) -> bool:
    """True for a performance-tier segment (Pacesetters, Others). Next to segment_is_all; one helper for the leave-out rule."""
    return _lc(segment) in PERFORMANCE_TIER_SEGMENTS


def asks_for_tiers(text) -> bool:
    """True when the question is about top performers or best in class: tier rows are what was asked."""
    return bool(_TOP_PERFORMER_CUE.search(str(text or ""))) or ("cue", "top_performer") in approved_hits(text)


# The pulse levels a question can ask for (SV4), next to asks_for_tiers and built on the same top-performer cue: the one
# place a "which levels did the question name" decision is made. asks_for_tiers itself keeps its meaning (it also keeps the
# performance-tier POPULATION, which a bottom-quartile question must not pull in).
_LEVEL_CUES = (
    ("elite", re.compile(r"\belite\b|top[\s-]*decile|\bp\s?90\b|90th", re.I)),
    ("strong", re.compile(r"top[\s-]*quartile|upper[\s-]*quartile|\bp\s?75\b|75th|\bstrong(?:est)?\b|best[\s-]*in[\s-]*class|"
                          r"top[\s-]*performer|high[\s-]*perform|pacesetter|" + _LEADER_CUE, re.I)),
    ("weak", re.compile(r"bottom[\s-]*quartile|lower[\s-]*quartile|\bp\s?25\b|25th|\bweak(?:est)?\b|\bunderperform|laggards?", re.I)),
    ("lagging", re.compile(r"bottom[\s-]*decile|\bp\s?10\b|10th|\blagging\b|\bworst\b", re.I)),
)


def asked_levels(text) -> set[str]:
    """The pulse levels (elite, strong, weak, lagging) the question names; typical is always shown. A bare "quartile" or
    "percentile" names the strong and weak levels both."""
    t = str(text or "")
    out = {lv for lv, rx in _LEVEL_CUES if rx.search(t)}
    out |= {v[len("level_"):] for k, v in approved_hits(t) if k == "cue" and v.startswith("level_")}
    if re.search(r"quartile|percentile|\bquartiles\b", t, re.I) and not out:
        out |= {"strong", "weak"}
    return out


# --- the default population (SV3) ----------------------------------------------------------------------
# A plain answer shows the all-company rows: cohort all or empty, no performance tier, no public or IPO cohort, no
# pricing, stage or other slice. A population the question names is shown instead of left out. Read from the standard
# view (`row["std"]`); a row with no slice stamp keeps today's segment rule (segment_is_tier). Stored text never changes.
_OUT_COHORTS = ("public", "s1_ipo", "performance_tier")
# Every pricing value is out of the default (SV4, reversing SV3's exception for subscription and per_seat): a row only
# carries a pricing tag because the report split its companies by pricing model, so it is always a subset.
_OUT_PRICING = ("subscription", "per_seat", "usage", "hybrid", "outcome")
# A single company's rows are never a benchmark unless the question names the company, or names a population the row
# also carries; an illustrative (unnamed or worked-example) company is never shown.
COMPANY_ROW_CAP = 5
# Plain words for the one left-out clause, in display order.
POPULATION_LABELS = {"public": "public", "s1_ipo": "IPO", "performance_tier": "top-performer",
                     "single_company": "single-company", "pricing": "pricing-model", "stage": "company-stage",
                     "bootstrapped": "bootstrapped", "equity_backed": "equity-backed", "vc": "VC-backed", "pe": "PE-backed",
                     "employees": "headcount-band", "deal_size": "deal-size", "market": "non-B2B-SaaS",
                     "infrastructure": "infrastructure", "ai_role": "AI-role", "motion": "sales-motion",
                     "business_type": "business-type"}


def _pop_label(dim: str, value: str) -> str:
    """The plain word for one (dimension, value) population in the left-out clause."""
    if dim in ("cohort", "entity"):
        return POPULATION_LABELS.get(value, value)
    if dim == "market" and value == "infrastructure":
        return POPULATION_LABELS["infrastructure"]
    if dim in ("ownership", "ownership_detail"):
        return POPULATION_LABELS.get(value, value)
    return POPULATION_LABELS.get(dim, dim)
_ASK_POPULATION = (
    # "public market(s)" names public-company figures only with a word that says so; on its own it is about valuation or exits.
    (re.compile(r"\bpublic(?:ly)?\b(?!\s+markets?\b(?!\s+(?:compan|saas|comps?\b|peers?|benchmark|figures?|data|metrics?|multiples?\s+(?:and|of)\s+(?:compan|saas))))|\blisted compan", re.I),
     (("cohort", "public"), ("ownership", "public"))),
    # "pre-IPO" is a stage (late), not the IPO cohort.
    (re.compile(r"(?<!pre-)(?<!pre )(?<!pre)\bipo\b|\bs-?1\b|\bgoing public\b", re.I), (("cohort", "s1_ipo"),)),
    # Ownership (2026-12-13). A detail (vc, pe) implies its parent (equity_backed); "equity-backed" asks for every equity row.
    (re.compile(r"\bpe[\s-]?(?:backed|owned)\b|\bprivate[\s-]equity(?:[\s-](?:backed|owned))?\b|\bsponsor[\s-]backed\b", re.I), (("ownership_detail", "pe"),)),
    (re.compile(r"\bvc[\s-]?(?:backed|funded)\b|\bventure[\s-](?:backed|funded)\b|\bvc compan", re.I), (("ownership_detail", "vc"),)),
    (re.compile(r"\bequity[\s-]backed\b|\binvestor[\s-]backed\b|\bfunded compan", re.I), (("ownership", "equity_backed"), ("ownership_detail", "*"))),
    (re.compile(r"\bbootstrapped\b|\bself[\s-]funded\b|\bfounder[\s-]funded\b|\bindependent(?:ly[\s-](?:owned|funded))?(?=\s+(?:compan|business|saas|software|startup|vendor))|\bindependently[\s-](?:owned|funded)\b", re.I),
     (("ownership", "bootstrapped"),)),
    (re.compile(r"\bseries\s+[ab]\b", re.I), (("stage", "early"),)),
    (re.compile(r"\bseries\s+[c-e]\b", re.I), (("stage", "growth"),)),
    (re.compile(r"\bearly[\s-]stage\b", re.I), (("stage", "early"),)),
    (re.compile(r"\bgrowth[\s-]stage\b", re.I), (("stage", "growth"),)),
    (re.compile(r"\blate[\s-]stage\b|\bpre[\s-]ipo\b", re.I), (("stage", "late"),)),
    (re.compile(r"\busage[\s-]based\b|\bconsumption\b|\bmetered\b", re.I), (("pricing", "usage"),)),
    (re.compile(r"\bper[\s-]seat\b|\bseat[\s-]based\b", re.I), (("pricing", "per_seat"),)),
    (re.compile(r"\bsubscription[\s-](?:pricing|model|plans?)\b|\bsubscription[\s-]priced\b", re.I), (("pricing", "subscription"),)),
    (re.compile(r"\bhybrid pricing\b|\bhybrid (?:usage|seat)\b", re.I), (("pricing", "hybrid"),)),
    (re.compile(r"\boutcome[\s-](?:based|pricing)\b|\bvalue[\s-]based pricing\b", re.I), (("pricing", "outcome"),)),
    (re.compile(r"\bb2c\b|\bconsumer (?:saas|compan)", re.I), (("market", "b2c"),)),
    (re.compile(r"\binfrastructure\b|\bmodel (?:providers?|labs?)\b|\bgpu clouds?\b|\bcloud (?:providers?|hosting)\b", re.I),
     (("market", "infrastructure"),)),
    (re.compile(r"\bsales[\s-]led\b|\bslg\b", re.I), (("motion", "slg"),)),
    (re.compile(r"\bproduct[\s-]led\b|\bplg\b|\bself[\s-]serve\b", re.I), (("motion", "plg"),)),
    (re.compile(r"\bhybrid (?:motion|go[\s-]to[\s-]market|gtm|sales)\b", re.I), (("motion", "hybrid"),)),
    (re.compile(r"\bai[\s-]native\b|\bai[\s-]first\b|\bai (?:is )?core\b|\bcore to the product\b", re.I), (("ai_role", "core"),)),
    (re.compile(r"\bai[\s-]enabled\b|\bai as a feature\b|\bsupporting ai\b|\bai feature|\badopt(?:ed|ing) ai\b", re.I), (("ai_role", "supporting"),)),
    (re.compile(r"\bnon[\s-]?ai\b|\btraditional (?:saas|software|compan)|\blegacy (?:saas|software|compan)|\bno ai\b|\bwithout ai\b|\bpre[\s-]?ai\b", re.I),
     (("ai_role", "none"),)),
)


def row_populations(row: dict) -> list[tuple[str, str]]:
    """The non-default populations a row belongs to, as (dimension, value) pairs read from its standard view: cohort
    public, IPO or performance tier; an entity (a single company or an illustrative one); any pricing slice, an AI role,
    any stage, employees or deal-size slice; a market that is not B2B SaaS (infrastructure included). A row with no
    stamp is still a tier row when its segment is one (segment_is_tier). [] = default. cohort=single_company is the
    deprecated alias of entity=single_company and reads as the entity."""
    std = row.get("std") or {}
    out: list[tuple[str, str]] = []
    cohort = std.get("cohort") or ""
    if cohort in _OUT_COHORTS:
        out.append(("cohort", cohort))
    elif segment_is_tier(row.get("segment")):
        out.append(("cohort", "performance_tier"))
    entity = std.get("entity") or ("single_company" if cohort == "single_company" else "")
    if entity:
        out.append(("entity", entity))
    # SV4.2: a tag that came from the report's profile (std.from_profile) excludes only on the dimensions that define a
    # different population; a row's own tag on any dimension keeps the older rule (it is there because the report split).
    inherited = set(std.get("from_profile") or ())
    keep = lambda d: d not in inherited or d in PROFILE_EXCLUDING
    # Ownership (2026-12-13): the detail first (a VC row reads "VC-backed" in the left-out clause), then the top level. A
    # public-cohort row is already a cohort population, so ownership=public adds nothing for it.
    if std.get("ownership_detail") and keep("ownership_detail"):
        out.append(("ownership_detail", std["ownership_detail"]))
    own = std.get("ownership") or ""
    if own and keep("ownership") and not (own == "public" and cohort == "public"):
        out.append(("ownership", own))
    for dim in ("stage", "employees", "deal_size", "ai_role", "motion", "business_type"):
        if std.get(dim) and keep(dim):
            out.append((dim, std[dim]))
    if std.get("pricing") in _OUT_PRICING and keep("pricing"):
        out.append(("pricing", std["pricing"]))
    if std.get("market") and std["market"] != "b2b_saas":
        out.append(("market", std["market"]))
    return out


def is_company_row(row: dict) -> bool:
    return ("entity", "single_company") in row_populations(row)


# A price increase, uplift, hike or realization is a source of expansion revenue, never a pricing MODEL: it is cut out
# before the pricing patterns run, so "usage" or "per-seat" are set only by those words (2026-12 vocabulary).
_PRICE_ACTION = re.compile(
    r"\bpric(?:e|ing)[\s-]+(?:increases?|uplifts?|hikes?|realization|raises?|rises?)\b|\bprice[\s-]+changes?\b", re.I)
# A size read from headcount: "200 employees", "50-100 FTEs", "a 200-person company".
_SIZE_BY_HEADCOUNT = re.compile(
    r"\b\d[\d,]*\s*k?\+?\s*(?:(?:-|\u2013|to)\s*\d[\d,]*\s*k?\s*)?(?:full[\s-]time\s+)?(?:employees|ftes?|people|headcount)\b|"
    r"\b\d[\d,]*[\s-]person\b", re.I)
_NAMES_OTHER_BASIS = re.compile(
    r"\b(?:acv|arpa|arpu|price tiers?|pricing tiers?|price points?|plan tiers?|customer counts?|number of customers)\b", re.I)


def headcount_names_size(text) -> bool:
    """True when headcount reads as the size of the company ("companies with 200 employees") and no ARR or revenue band
    is named. "Headcount mix at $20M" and "headcount by function" ask ABOUT headcount and name no size by it."""
    t = str(text or "")
    return bool(_SIZE_BY_HEADCOUNT.search(t)) and not re.search(r"\$\s?\d", t)


def asked_populations(text) -> set[tuple[str, str]]:
    """The populations the question names, as (dimension, value) pairs ((dimension, "*") covers any value). One detector,
    next to asks_for_tiers (which supplies the top-performer cue); a company name is checked per row (company_named)."""
    raw = str(text or "")
    t = _PRICE_ACTION.sub(" ", raw)
    out: set[tuple[str, str]] = set()
    if asks_for_tiers(raw):
        out.add(("cohort", "performance_tier"))
    for rx, pairs in _ASK_POPULATION:
        if rx.search(t):
            out.update(pairs)
    if any(d == "motion" for d, _ in out) and re.search(r"\bhybrid\b(?!\s+pric)", t, re.I):
        out.add(("motion", "hybrid"))                # "sales-led vs hybrid vs product-led": hybrid is named bare beside the others
    if _NAMES_OTHER_BASIS.search(t) or headcount_names_size(t):
        out.update((("employees", "*"), ("deal_size", "*")))
    for k, v in approved_hits(raw):
        if k == "dimension" and not phrase_value_error(k, v):
            dim, _, val = v.partition(":")
            out.add((dim, val))
    # Ownership closure. "Equity-backed" asked directly (by a pattern or an approved phrase) asks for every equity row, VC, PE
    # and pooled; that is decided BEFORE a detail adds its parent below, so "VC-backed" alone never asks for PE rows. A detail
    # (vc, pe) implies its parent, and ownership public and the public cohort are one population.
    if ("ownership", "equity_backed") in out:
        out.add(("ownership_detail", "*"))
    if any(d == "ownership_detail" and v != "*" for d, v in out):
        out.add(("ownership", "equity_backed"))
    if ("ownership", "public") in out:
        out.add(("cohort", "public"))
    if ("cohort", "public") in out:
        out.add(("ownership", "public"))
    if any(d == "ai_role" for d, _ in out):
        # An AI group named (or "vs" one): the comparison groups of the same split are asked for too (the AI spread).
        out.add(("ai_role", "*"))
    return out


def company_named(row: dict, text) -> bool:
    """True when the question names the single company a single_company row is about (its segment, as a whole word)."""
    seg = _lc(row.get("segment"))
    return bool(seg) and bool(re.search(r"(?<![a-z0-9])" + re.escape(seg) + r"(?![a-z0-9])", _lc(text)))


def _covered(pops: list[tuple[str, str]], asked: set) -> bool:
    return all((d, v) in asked or (d, "*") in asked for d, v in pops)


def apply_population(rows: list[dict], text) -> dict:
    """Keep the default population (see above), per metric. Returns {"rows", "left_out" (rows), "counts" {label: n},
    "fail_open" [labels], "illustrative" (rows)}.
    - An illustrative company's row (entity illustrative) is never shown, even when asked; it is not in `counts` (the
      clause says "ask for them by name", which would be wrong for it).
    - A single_company row is kept when the question names the company, OR when it carries another population (cohort,
      market, any slice) and the question names all of those ("NRR at IPO" keeps rows tagged s1_ipo + single_company).
      A company row with no other slice is kept only by name. Rows kept by the second route (no company named) are at most
      COMPANY_ROW_CAP per metric, newest edition first, then by name; the rest are counted as single-company left out.
    - Per metric, when at least one row is in the default population, every row of another population the question did not
      name is left out. When NONE is (only public figures exist for it), the metric's rows are kept and `fail_open` names
      what they are, so a question is never answered with nothing."""
    asked = asked_populations(text)
    groups: dict = {}
    for r in rows:
        key = (r.get("std") or {}).get("metric") or r.get("canonical_metric") or _lc(r.get("metric"))
        groups.setdefault(key, []).append(r)
    gone: set[int] = set()
    illus: set[int] = set()
    fail_open: list[str] = []

    def _ok(r: dict) -> bool:
        pops = row_populations(r)
        if ("entity", "single_company") in pops:
            return company_named(r, text) or _covered([p for p in pops if p[0] != "entity"], asked)
        return _covered(pops, asked)

    for grp in groups.values():
        for r in grp:
            pops = row_populations(r)
            if ("entity", "illustrative") in pops:
                illus.add(id(r))
                gone.add(id(r))
            elif ("entity", "single_company") in pops and not _ok(r):
                gone.add(id(r))
            elif ("entity", "single_company") in pops and not [p for p in pops if p[0] != "entity"] and not company_named(r, text):
                gone.add(id(r))        # a company row with no other slice is kept only by its name
        live = [r for r in grp if id(r) not in gone]
        ok = [r for r in live if _ok(r)]
        if ok:
            okids = {id(x) for x in ok}
            gone |= {id(r) for r in live if id(r) not in okids}
            # the group route's company rows: newest edition first, then by name, at most COMPANY_ROW_CAP
            by_group = [r for r in ok if is_company_row(r) and not company_named(r, text)]
            by_group.sort(key=lambda r: (-_year_num(r.get("report_year")), -period_year(r.get("data_period")), _lc(r.get("segment")),
                                         str(r.get("figure_key"))))
            gone |= {id(r) for r in by_group[COMPANY_ROW_CAP:]}
        elif live:
            for r in live:
                for d, v in row_populations(r):
                    lab = _pop_label(d, v)
                    if lab not in fail_open:
                        fail_open.append(lab)
    counts: dict[str, int] = {}
    left: list[dict] = []
    for r in rows:
        if id(r) in gone and id(r) not in illus:
            left.append(r)
            pops = row_populations(r)
            d, v = ("entity", "single_company") if is_company_row(r) else (pops[0] if pops else ("cohort", ""))
            lab = _pop_label(d, v)
            counts[lab] = counts.get(lab, 0) + 1
    kept = [r for r in rows if id(r) not in gone]
    _mark_pooled_ownership(kept, asked)
    return {"rows": kept, "left_out": left, "counts": counts, "fail_open": fail_open,
            "illustrative": [r for r in rows if id(r) in illus]}


# --- asked populations drive SELECTION (round 4, A8) ----------------------------------------------------
# apply_population only EXCLUDES rows of populations the question did not name. Nothing gave the rows of a population
# it DID name any priority, so with more all-company rows than the cap, KeyBanc's VC and Bootstrapped rows (ask_questions
# id 209) were cut and the answer compared two all-company numbers. The dimensions below get a selection path; size
# (ARR and revenue bands, employees) stays on the band-matching path and employees/cohort/ai_role keep theirs.
SELECT_DIMS = ("ownership", "ownership_detail", "motion", "pricing", "stage", "business_type", "deal_size")


def asked_selection(asked: set) -> set[tuple[str, str]]:
    """The (dimension, value) pairs a question names on the selection dimensions. A wildcard (deal_size, any value) is the
    exclusion rule's, not a group to compare. A detail (vc, pe) implies its parent (equity_backed): the parent is not a group
    the user named unless "equity-backed" was asked directly (which adds ownership_detail *)."""
    out = {(d, v) for d, v in asked if d in SELECT_DIMS and v != "*"}
    if any(d == "ownership_detail" for d, _ in out) and ("ownership_detail", "*") not in asked:
        out.discard(("ownership", "equity_backed"))
    return out


def asked_order(text, groups) -> list:
    """The asked groups in the order the question names them (a stable order for a chart's columns and its title)."""
    t = _PRICE_ACTION.sub(" ", str(text or ""))
    pos: dict = {}
    for rx, pairs in _ASK_POPULATION:
        m = rx.search(t)
        if m:
            for pr in pairs:
                pos.setdefault(pr, m.start())
    for m in re.finditer(r"\bhybrid\b", t, re.I):
        pos.setdefault(("motion", "hybrid"), m.start())
    return sorted(groups, key=lambda g: (pos.get(g, 10 ** 9), g))


# Round 8, C2: the pooled label ("VC and PE pooled") is for a row whose PRINTED group is generic equity backing and nothing else
# ("Equity-backed", "VC-backed or PE-backed", "VC/PE"). A report's growth-equity or minority group ("Minority / Growth") is
# its own group: it keeps its printed name and is left out unless the question asks for it.
_GENERIC_EQUITY = re.compile(
    r"^\s*(?:"
    r"(?:equity|investor|institution(?:al)?|sponsor)[\s-]*(?:backed|funded)"
    r"|(?:vc|pe|venture)[\s-]*(?:backed)?\s*(?:/|,|&|and|or)\s*(?:vc|pe|private equity)(?:[\s-]*backed)?"
    r"|externally[\s-]*funded|funded"
    r")\s*$", re.I)


def is_generic_equity_segment(segment) -> bool:
    """True when a row's printed segment names generic equity backing only (not a specific group such as growth equity)."""
    return bool(_GENERIC_EQUITY.match(str(segment or "")))


def mark_asked_population(rows: list[dict], text) -> set[tuple[str, str]]:
    """Set row["asked_pop"] (the (dimension, value) it is the group for, or None) on every row, and return the asked
    selection pairs. A pooled equity-backed row stands in for an asked VC or PE only when no row of the lookup prints the
    detail asked (it keeps its "VC and PE pooled" label from _mark_pooled_ownership)."""
    sel = asked_selection(asked_populations(text))
    for r in rows:
        r["asked_pop"] = None
    if not sel:
        return sel
    printed = {p for r in rows for p in row_populations(r)}
    detail_asked = {p for p in sel if p[0] == "ownership_detail"}
    detail_printed = bool(detail_asked & printed)
    for r in rows:
        pops = [p for p in row_populations(r) if p[0] in SELECT_DIMS]
        hit = [p for p in pops if p in sel]
        std = r.get("std") or {}
        pooled = (std.get("ownership") == "equity_backed" and not std.get("ownership_detail")
                  and is_generic_equity_segment(r.get("segment")))
        if pooled and detail_asked and ("ownership_detail", "*") not in asked_populations(text):
            if not detail_printed:
                r["asked_pop"] = ("ownership", "equity_backed")    # stand-in: selection priority only, never a chart group
            continue
        if not hit:
            continue
        # most specific pair first (a VC row is the group "vc", not "equity-backed")
        hit.sort(key=lambda p: (p[0] != "ownership_detail", p[0]))
        r["asked_pop"] = hit[0]
    return sel


GROUP_WORDS = {"slg": "sales-led", "plg": "product-led", "hybrid": "hybrid", "vc": "VC-backed", "pe": "PE-backed",
               "bootstrapped": "bootstrapped", "equity_backed": "equity-backed", "public": "public", "all": "all companies"}


def group_word(dim: str, value: str) -> str:
    """The plain name of one asked group, for a sentence."""
    return GROUP_WORDS.get(value) or str(value).replace("_", " ")


def asked_missing(rows: list[dict], sel: set) -> list[str]:
    """Plain names of an asked population no row of the lookup prints (a pooled stand-in does not count for a VC or PE)."""
    have = {r["asked_pop"] for r in rows if r.get("asked_pop")}
    return [group_word(d, v) for d, v in sorted(sel) if (d, v) not in have]


POOLED_NOTE = "VC and PE pooled"


def _mark_pooled_ownership(rows: list[dict], asked: set) -> None:
    """A question that names VC-backed or PE-backed (a detail, not "equity-backed") still gets a pooled equity-backed row
    (a report that prints one equity group with no VC and PE split) as CONTEXT: the row says "VC and PE pooled" and is never
    the figure behind the lead or a range. A row that carries a detail is the group asked about, never context."""
    if not any(d == "ownership_detail" and v != "*" for d, v in asked) or ("ownership_detail", "*") in asked:
        return
    for r in rows:
        std = r.get("std") or {}
        if (std.get("ownership") == "equity_backed" and not std.get("ownership_detail")
                and is_generic_equity_segment(r.get("segment"))):
            r["pop_context"] = POOLED_NOTE
            gaps = r.setdefault("gaps", [])
            note = f"{POOLED_NOTE}: the report does not split VC from PE; context only, not the figure for the group asked"
            if note not in gaps:
                gaps.append(note)


# --- segment groups (2026-12) ----------------------------------------------------------------------------
# A report that prints an all-company row for a band and ALSO splits it by some segment (solution type, region,
# financing...) puts both in the candidate set. The segment rows are a subset the question did not ask about, so they
# stay out of the general table unless the question names the segment or its group. A report that prints only segment
# rows for a band keeps them. Stored text never changes; the rows left out are counted in the left-out clause.
SEGMENT_GROUPS = (
    # (label for the clause, segment names the group holds, words in a question that name the group)
    ("solution-type", frozenset({"horizontal", "vertical", "other"}),
     re.compile(r"\bvertical\b|\bhorizontal\b|\bsolution[\s-]type\b|\bvertical[\s-]saas\b", re.I)),
    ("region", frozenset({"north america", "us", "u.s.", "europe", "emea", "apac", "asia", "latam", "rest of world", "row", "international"}),
     re.compile(r"\bregion|\bnorth america\b|\bu\.?s\.?\b|\bunited states\b|\beurope|\bemea\b|\bapac\b|\basia\b|\blatam\b|\binternational\b", re.I)),
    # Ownership (2026-12-13; was "financing"): the same idea as the ownership dimension, kept for a segment no slice-map row
    # tags yet. A TAGGED row is apply_population's job (it never reaches here); this only catches the untagged strings.
    ("ownership", frozenset({"venture-backed", "vc-backed", "vc", "vc backed", "pe-backed", "pe", "pe / control", "bootstrapped",
                            "independent", "self-funded", "funded", "unfunded", "equity-backed", "minority / growth"}),
     re.compile(r"\bfinanc|\bfunded\b|\bvc[\s-]?(?:backed|funded)\b|\bventure[\s-](?:backed|funded)\b|\bpe[\s-]?(?:backed|owned)\b|"
                r"\bequity[\s-]backed\b|\binvestor[\s-]backed\b|\bbootstrapped\b|\bprivate equity\b|\bownership\b", re.I)),
)
SEGMENT_OTHER_LABEL = "segment"


def segment_group_of(segment) -> tuple[str, "re.Pattern | None"]:
    """(group label, question cue) for a printed segment; an unlisted segment is its own ("segment", None) group, named
    only by its own text."""
    seg = _lc(segment)
    for label, names, cue in SEGMENT_GROUPS:
        if seg in names:
            return label, cue
    return SEGMENT_OTHER_LABEL, None


def _segment_named(row: dict, text) -> bool:
    """True when the question names the row's segment: its own text as a whole word, or the cue of its group."""
    label, cue = segment_group_of(row.get("segment"))
    t = str(text or "")
    if cue is not None and cue.search(t):
        return True
    return company_named(row, t)


def apply_segment_groups(rows: list[dict], text) -> dict:
    """Leave out a report's segment rows for a band when the same report prints an all-company row for that metric and band,
    unless the question names the segment or its group. Rows that belong to a population (tier, AI role, pricing...) are
    apply_population's job and are never touched here. Returns {"rows", "left_out", "counts" {group label: n}}."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        key = (r.get("report_slug"), (r.get("std") or {}).get("metric") or r.get("canonical_metric") or _lc(r.get("metric")),
               _band_key(r.get("band")), _lc(r.get("data_period")))
        groups.setdefault(key, []).append(r)
    gone: set[int] = set()
    counts: dict[str, int] = {}
    for grp in groups.values():
        if not any(segment_is_all(r.get("segment")) and not row_populations(r) for r in grp):
            continue
        for r in grp:
            if segment_is_all(r.get("segment")) or row_populations(r) or _segment_named(r, text):
                continue
            gone.add(id(r))
            label = segment_group_of(r.get("segment"))[0]
            counts[label] = counts.get(label, 0) + 1
    return {"rows": [r for r in rows if id(r) not in gone], "left_out": [r for r in rows if id(r) in gone], "counts": counts}


def apply_asked_scope(rows: list[dict], text) -> dict:
    """Round 10 (E6): on a question that names a population, a row whose printed segment is an industry or business type the
    question did not name (Maxio "Developer and Engineering", "Transportation, Logistics, and Supply Chain" on a "revenue growth
    for bootstrapped" question, ask_questions 231) is left out of the table, the same scope the shift chart already has. All-company
    rows, rows of the asked population, a segment the question names, and rows of another population (apply_population's job)
    stay. A metric whose every row would go keeps them (a question is never answered with nothing). Returns
    {"rows", "left_out", "counts" {label: n}}."""
    groups: dict = {}
    for r in rows:
        key = (r.get("std") or {}).get("metric") or r.get("canonical_metric") or _lc(r.get("metric"))
        groups.setdefault(key, []).append(r)
    gone: set[int] = set()
    counts: dict[str, int] = {}
    for grp in groups.values():
        drop = []
        for r in grp:
            seg = _lc(r.get("segment"))
            if (r.get("asked_pop") or not seg or segment_is_all(seg) or seg in _PRIVATE_ALL_SEGMENTS
                    or row_populations(r) or _segment_named(r, text)):
                continue
            drop.append(r)
        if drop and len(drop) < len(grp):
            for r in drop:
                gone.add(id(r))
                label = segment_group_of(r.get("segment"))[0]
                label = "industry or business-type" if label == SEGMENT_OTHER_LABEL else label
                counts[label] = counts.get(label, 0) + 1
    return {"rows": [r for r in rows if id(r) not in gone], "left_out": [r for r in rows if id(r) in gone], "counts": counts}


_PRIVATE_ALL_SEGMENTS = frozenset({"private", "private companies", "private saas", "private saas companies"})   # chart_render's all-company names


def population_clause(counts: dict) -> str:
    """The one left-out clause: "Public, IPO and top-performer figures left out: 74. Ask for them by name." "" when none."""
    n = sum(counts.values())
    if not n:
        return ""
    order = list(POPULATION_LABELS.values())
    labs = sorted(counts, key=lambda k: order.index(k) if k in order else 99)
    phrase = labs[0] if len(labs) == 1 else ", ".join(labs[:-1]) + " and " + labs[-1]
    return f"{phrase[:1].upper() + phrase[1:]} figures left out: {n}. Ask for them by name."


_QUARTILE_TOKENS = {"p25", "p75", "top_quartile", "bottom_quartile", "upper_quartile", "lower_quartile", "q1", "q3"}
_DECILE_TOKENS = {"p10", "p90", "top_decile", "bottom_decile"}
_GOOD_LEVELS = ("strong", "elite")
_BAD_LEVELS = ("weak", "lagging")


def _shift_stat_text(a: dict, b: dict) -> str:
    """The statistic a computed shift line names: level words for a quartile or decile (round 9, D2), the stored text otherwise."""
    st = b.get("statistic") or ""
    if not st:
        return "statistic not stated"
    tok = (stat_of(b) or st).strip().lower().replace("-", "_").replace(" ", "_")
    if tok in _QUARTILE_TOKENS | _DECILE_TOKENS and shift_level(b) in _GOOD_LEVELS + _BAD_LEVELS:
        return level_words(tok, shift_level(b), metric_direction(b))
    if tok in ("other", "value", "reported"):
        return ""       # round 15: the stored code "other" is not a statistic a reader can use ("(other, private)" read as a label)
    return st


def level_words(statistic, level: str = "", direction: str = "higher") -> str:
    """Round 9 (D2): a statistic as the answer reads it, never "p25" or "bottom_quartile". `level` is the row's pulse level
    (`std.level`), which is already direction-aware: a positional p25 on a lower-is-better metric is the good end, a printed
    "bottom quartile" is the bad end. A quartile or decile reads "best/worst" on a lower-is-better metric (the answer rules ban
    "top quartile" there) and "top/bottom" otherwise. Median, mean and every other statistic keep their own words."""
    raw = str(statistic or "").strip()
    s = raw.lower().replace("-", "_").replace(" ", "_")
    noun = "quartile" if s in _QUARTILE_TOKENS else "decile" if s in _DECILE_TOKENS else ""
    if noun and level in _GOOD_LEVELS + _BAD_LEVELS:
        good = level in _GOOD_LEVELS
        word = ("best" if good else "worst") if direction == "lower" else ("top" if good else "bottom")
        return f"{word} {noun}"
    return raw.replace("_", " ") if noun else raw


_PAGE_NUM = re.compile(r"^\d+(?:\s*[-\u2013]\s*\d+)?$")
_SECTION_KINDS = re.compile(r"(?i)^(?:sheet|section|tab|chapter|appendix|table|chart|figure|slide|exhibit|worksheet)\b")


def page_clean(page) -> str:
    """A stored page as a bare label: "p. 11", "pp. 11-12", "p11" and "47" become "11", "11-12", "47". A value that is not a
    page number ("sheet Historic", "Using NBA Metrics") is returned as stored. "" when the row recorded no page. Never reads a
    note: only the `page` column. The "p" prefix is removed only before a number, so a word is never cut."""
    t = str(page or "").strip()
    return re.sub(r"(?i)^pp?\.\s*|^pp?(?=\d)", "", t).strip()


def is_page_number(label: str) -> bool:
    """True for a cleaned label that is a page number or a page range ("11", "11-12"); anything else is a section."""
    return bool(_PAGE_NUM.match(str(label or "").strip()))


def section_text(label: str) -> str:
    """A section as it prints: as stored when it already names its kind ("sheet Historic"), else section "Using NBA Metrics"."""
    t = str(label or "").strip()
    return t if _SECTION_KINDS.match(t) else f'section "{t}"'


def page_text(page) -> str:
    """A stored page as it prints: "p. 11". A page that already starts with "p." is not prefixed again, an empty page prints
    nothing, and a value that is not a page number prints as a section, never as "p. sheet Historic"."""
    raw = str(page or "").strip()
    t = page_clean(page)
    if not t:
        return ""
    if not is_page_number(t):
        return section_text(t)
    return raw if re.match(r"(?i)^p+\.", raw) else f"p. {t}"      # "P. 16" prints as stored (round 9, D11)


def _page_key(p: str) -> tuple:
    m = re.match(r"\d+", p)
    return (0, int(m.group()), p) if m and is_page_number(p) else (1, 0, p)


def pages_list(pages) -> list[str]:
    """Cleaned, deduplicated pages, ascending (numeric order, then sections)."""
    return sorted({page_clean(p) for p in (pages or []) if page_clean(p)}, key=_page_key)


def pages_text(pages) -> str:
    """The pages a source entry lists: "p. 11", "pp. 16 and 26", "pp. 10, 16 and 26" (no cap), then any sections:
    "pp. 16 and 26, sheet Historic". "" for none."""
    ps = pages_list(pages)
    nums = [p for p in ps if is_page_number(p)]
    secs = [section_text(p) for p in ps if not is_page_number(p)]
    if not nums:
        out = ""
    elif len(nums) == 1:
        out = f"p. {nums[0]}"
    else:
        out = "pp. " + ", ".join(nums[:-1]) + " and " + nums[-1]
    return ", ".join(([out] if out else []) + secs)


def stat_of(row: dict) -> str:
    """The statistic a row is ranked and shown by: the standard statistic when the standard view has one, else the stored
    text. One helper, so ranking, the statistic intent and the table column cannot read two different statistics."""
    s = (row.get("std") or {}).get("statistic") or ""
    return s if s and s != "other_percentile" else (row.get("statistic") or "")


STAT_NOT_PRINTED_TEXT = "statistic not printed"
_NOTE_STAT_NOT_PRINTED = re.compile(
    r"statistic[^.;]{0,40}\b(?:not|isn['\u2019]?t|is not|never)\s+(?:been\s+)?(?:printed|stated|shown|given)"
    r"|\b(?:chart|figure|table)?\s*title\s+(?:is\s+|was\s+)?(?:cut\s*off|truncated|missing)", re.I)


def statistic_not_printed(row: dict) -> bool:
    """True when the report does not say which statistic a figure is: the stored statistic is "other" (and the
    standard view could not fill it in), or the row's own note says the statistic is not printed or the chart title is
    cut off. Such a figure is quoted only as "statistic not printed", never as a typical, median or percentile value.
    A target or plan is a different case (it says what it is) and is not "not printed"."""
    if re.search(r"\b(?:targets?|plan|goal)\b", str(row.get("statistic") or ""), re.I):
        return False
    if is_rule_of_thumb(row):
        return False             # a planning heuristic has no statistic to be missing: it is a heuristic, not a measured figure
    if _NOTE_STAT_NOT_PRINTED.search(str(row.get("note") or "")):
        return True
    return (stat_of(row) or "").strip().lower() == "other"


# --- editions ------------------------------------------------------------------

_YEAR_IN_NAME = re.compile(r"\b(?:19|20)\d{2}\b")


def _family_name(row: dict) -> str:
    """The series name of a report's family key: its "Same series as" override when one is set,
    else its title with years removed. Lower case, spacing collapsed. The override only groups
    editions; the title a report is shown under is never changed."""
    name = (row.get("series_override") or "").strip() or (row.get("report") or "")
    return _lc(_YEAR_IN_NAME.sub("", name))


# First element of an overridden family key. A derived key starts with a normalized source string,
# which can never contain a NUL, so the two kinds of key cannot collide.
SERIES_KEY = "\x00series"


def _family(row: dict) -> tuple[str, str]:
    """The family key. With a "Same series as" override it is (SERIES_KEY, override name): the override
    ALONE, so editions whose source string changed still join. Without one it is (source, title
    without years), unchanged."""
    if (row.get("series_override") or "").strip():
        return (SERIES_KEY, _family_name(row))
    return (_lc(row.get("source")), _family_name(row))


def family_label(fam: tuple[str, str]) -> str:
    """A family key as plain text for CSVs and logs."""
    return f"series: {fam[1]}" if fam[0] == SERIES_KEY else f"{fam[0]} | {fam[1]}"


def family_members(reports: list[dict], rep: dict) -> tuple[str, list[dict]]:
    """(effective series name, the OTHER reports in the same family, newest year first) for the
    edit page. `reports` are Library.list_benchmark_reports() rows."""
    fam = _family(rep)
    others = [r for r in reports if r["report_slug"] != rep["report_slug"] and _family(r) == fam]
    others.sort(key=lambda r: (-_year_num(r["report_year"]), r["report_slug"]))
    return fam[1], others


def _series_label(r: dict) -> str:
    """The name a report's series is shown under: its override as typed, else its title with the year removed, spelled
    as printed. Spacing collapsed. Display only; the key is `_family`."""
    return " ".join(((r.get("series_override") or "").strip() or _YEAR_IN_NAME.sub("", r.get("report") or "")).split())


def series_info(reports: list[dict]) -> dict[str, dict]:
    """report_slug -> {"name", "editions", "set_here"}: the series each report belongs to and how many reports (itself
    included) share its family key. A series of one has "editions" 1. `reports` are Library.list_benchmark_reports()
    rows. This is how an admin sees a split series: two names for what should be one."""
    count: dict[tuple, int] = {}
    for r in reports:
        count[_family(r)] = count.get(_family(r), 0) + 1
    return {r["report_slug"]: {"name": _series_label(r) or "\u2014", "editions": count[_family(r)],
                               "set_here": bool((r.get("series_override") or "").strip())}
            for r in reports}


def family_name_options(reports: list[dict]) -> list[str]:
    """Series names worth suggesting on the edit page and the inline editor: every name set as an override, plus each
    derived series that already has two or more editions (a title shared by one report is not a series yet, and
    listing all of them is noise). One entry per distinct lower-case name."""
    seen: dict[str, str] = {}
    count: dict[tuple, int] = {}
    for r in reports:
        count[_family(r)] = count.get(_family(r), 0) + 1
    for r in reports:
        if (r.get("series_override") or "").strip() or count[_family(r)] >= 2:
            label = _series_label(r)
            if label:
                seen.setdefault(label.lower(), label)
    return sorted(seen.values(), key=str.lower)


# A row from a worked example is not survey data. Matched on the fields a loader fills
# for an example company (data period, segment, note, metric), never on the report name.
_ILLUSTRATIVE = re.compile(r"illustrative|\bexample\b|worked example|hypothetical|sample company", re.I)


def is_illustrative(row: dict) -> bool:
    return any(_ILLUSTRATIVE.search(str(row.get(f) or "")) for f in ("data_period", "segment", "note", "metric"))


_N_NUMS = re.compile(r"\d[\d,]*")
_N_RANGE = re.compile(r"(?:n\s*=\s*)?(\d[\d,]*)\s*[-\u2013]\s*(\d[\d,]*)", re.I)


def sample_n(row: dict) -> tuple[str, int | None]:
    """The group size a row prints: ("n=8", 8), ("n=7-9", 7) for a range (the lower bound decides "small"), ("", None) when
    none is stored. It is the row's own n as stored: a report that prints one n for a whole chart stores it on every row, and
    the schema cannot tell that from a group's own n."""
    t = str(row.get("n") or "").strip()
    if not t or t.lower() in ("n/a", "na", "-", "none", "not stated"):
        return "", None
    m = _N_RANGE.fullmatch(t)
    if m:
        return f"n={m.group(1)}-{m.group(2)}", int(m.group(1).replace(",", ""))
    nums = _N_NUMS.findall(t)
    if not nums:
        return "", None
    return f"n={nums[0]}", int(nums[0].replace(",", ""))


def _has_sample_size(row: dict) -> int:
    """0 when the report states a sample size (a survey), 1 when it does not."""
    n = str(row.get("n") or "").strip().lower()
    return 0 if n and n not in ("n/a", "na", "-", "none", "not stated") else 1


# Words that are not a segment: every report is a SaaS report, so the word narrows nothing.
GENERIC_SEGMENT_WORDS = {"saas", "b2b", "b2c", "software", "company", "companies", "startup", "startups",
                         "business", "businesses", "tech", "technology", "cloud", "all", "any", "the", "a", "an", "and"}


def usable_segment(lib, segment) -> str:
    """The segment to search with, or "". A generic word ("SaaS", "B2B SaaS", "software",
    "company") is dropped, and so is one no stored figure uses: pass a segment only when
    the question states one that the figures print."""
    seg = " ".join(str(segment or "").lower().replace("/", " ").split())
    if not seg:
        return ""
    words = re.findall(r"[a-z0-9]+", seg)
    if not words or all(w in GENERIC_SEGMENT_WORDS for w in words):
        return ""
    stored = {_lc(r[0]) for r in lib.conn.execute("SELECT DISTINCT segment FROM benchmark_figures")}
    return seg if _lc(seg) in stored else ""


_YEAR_4 = re.compile(r"(?<!\d)\d{4}(?!\d)")
_YEAR_2 = re.compile(r"\b(?:CY|FY)[\s-]*'?(\d{2})(?!\d)", re.I)


def _year_num(y) -> int:
    """The year a period names, -1 when none. A four-digit year wins ("Q2 2023", "FY2025"); otherwise a two-digit
    calendar or fiscal year ("CY-24", "CY-24 or LTM", "FY24") reads as 20xx. "LTM" alone names no year."""
    text = str(y or "")
    m = re.search(r"\d{4}", text)
    if m:
        return int(m.group())
    m = _YEAR_2.search(text)
    return 2000 + int(m.group(1)) if m else -1


_PE_YEAR4 = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_PE_YEAR2 = re.compile(r"(?:\b(?:CY|FY)[\s-]*'?|\b[12]H|\bQ[1-4][\s-]*'?)(\d{2})(?!\d)", re.I)


# --- what a data period string DATES (round 16 follow-up, after the production audit of #872) -------------------
# A stored data_period carries text that is not the period: a report edition prefix ("2023 edition; Q1 2020"), a
# survey, fielding or market-data date ("(Dec 2023 survey)", ", market data 7 Nov 2023", "(about CY2025)"), the older
# side of a comparison ("Q2 2026 vs Q4 2025"), and an explicit end date ("2013-08-16 to 2026-10-13 (max on 2021-11-09)").
# `period_core` reduces the string to the text that dates it; every end-year and end-month reader goes through it.
_EDITION_PREFIX = re.compile(r"^\s*(?:19|20)\d{2}\s+edition\s*;\s*", re.I)
_EXPLICIT_END = re.compile(r"\bto\s+((?:19|20)\d{2}-\d{2}-\d{2})(?!\d)", re.I)
_NOISE_PAREN = re.compile(r"\([^()]*\b(?:survey|fielding|about)\b[^()]*\)", re.I)
_MARKET_DATA = re.compile(r"[,;]?\s*market data\b.*$", re.I)
_VS = re.compile(r"\s+vs\.?\s+", re.I)


_SURVEY_DATA_PAREN = re.compile(r"^\s*(?:19|20)\d{2}\s+survey\s*\(([^)]*(?:19|20)\d{2}[^)]*)\)\s*$", re.I)


def period_core(period) -> str:
    """The part of a data_period string that dates it. In order, stopping at the first that applies:
    1. a leading "<year> edition;" prefix is dropped (the edition year is not a data period);
    2. an explicit "to YYYY-MM-DD" end date wins, and is returned alone;
    3. parenthesised survey, fielding or "about" dates and a trailing "market data <date>" are dropped;
    0. "<year> survey (<what the data covers>)": the survey year only says when it was fielded, so the parenthesis dates the
       row ("2026 survey (growth 2024 to 2025)" ends in 2025, as "2024 (from 2025 survey)" ends in 2024);
    4. in "A vs B" the LATER endpoint is kept, with its own quarter or month ("Q2 2026 vs Q4 2025" keeps the first,
       "2025 vs 2026" the second); a tie keeps the first.
    A string that names no year once reduced falls back to the text after step 1. Idempotent."""
    text = _EDITION_PREFIX.sub("", str(period or ""), count=1)
    m = _SURVEY_DATA_PAREN.match(text)
    if m:                                       # "2026 survey (growth 2024 to 2025)": the survey year is not the data; the parenthesis is
        text = m.group(1).strip()
    ends = _EXPLICIT_END.findall(text)
    if ends:
        return ends[-1]
    core = _MARKET_DATA.sub("", _NOISE_PAREN.sub("", text)).strip()
    parts = [x.strip() for x in _VS.split(core) if x.strip()] or [core]
    if len(parts) > 1:
        keyed = [(period_end_month(x), -i, x) for i, x in enumerate(parts)]
        dated = [k for k in keyed if k[0] is not None]
        core = max(dated)[2] if dated else parts[0]
    else:
        core = parts[0]
    if not (_PE_YEAR4.search(core) or _PE_YEAR2.search(core)):
        return text.strip()
    return core


def period_end_year(period) -> int | None:
    """The year a data period ENDS in, None when it names none. `_year_num` takes the first year, so a range
    ("Q2 2024 to Q2 2025") reads as its start; this reads the last year named in the text ("2010-1H21" is 2021,
    "Q2 2020 to Q2 2021" is 2021, "12 months ending Mar 2023" is 2023, "CY-24" is 2024; "LTM to Jan-Feb 2026
    submission (about CY2025)" is 2026, the numerically latest year, not the last printed). A four-digit year or a
    two-digit CY/FY/H/Q year counts. `_year_num` stays as it is (it has many callers) and is the fallback."""
    text = period_core(period)
    hits = [(m.start(), int(m.group())) for m in _PE_YEAR4.finditer(text)]
    hits += [(m.start(), 2000 + int(m.group(1))) for m in _PE_YEAR2.finditer(text)]
    if hits:
        # the LATEST year named, not the last one printed: "LTM to Jan-Feb 2026 submission (about CY2025)" ends in
        # 2026, though 2025 is printed after it
        return max(hits, key=lambda h: (h[1], h[0]))[1]
    y = _year_num(text)
    return y if y > 0 else None


def period_year(period) -> int:
    """The year a data period ENDS in, -1 when it names none (SV4.2). Use this, not `_year_num`, wherever a data period
    is ordered, windowed or measured: `_year_num` reads the FIRST year, so "Q2 2024 to Q2 2025" would count as 2024."""
    y = period_end_year(period)
    return y if y is not None else -1


# The recency window for a plain (no history asked) lookup: the newest ACTUAL period-end year among the rows
# plus this many years before it. Fewer than WINDOW_MIN_REPORTS reports inside widens it once, by one year.
PERIOD_WINDOW_BACK = 1
WINDOW_MIN_REPORTS = 3


# A report's NEWEST edition of a series (a publisher family, for the metric asked) is never dropped as "older data" while
# its figures are current enough to be what the publisher last said: its rows stay when their period ends within this
# many months of the window's anchor. (Emergence's 2025 edition prints CY-24 data for AI-native retention; the newer
# 2026 edition prints none, so for that metric the 2025 edition is the newest there is.) An older edition of a series,
# or a newest edition past this age, follows the plain window.
NEWEST_EDITION_GRACE_MONTHS = 24


def _metric_key(r: dict):
    return (r.get("std") or {}).get("metric") or r.get("canonical_metric") or name_key(r.get("metric")) or _lc(r.get("metric"))


def _newest_edition_ids(rows: list[dict]) -> set[int]:
    """ids (id()) of the rows that belong to the newest edition of their series FOR THEIR METRIC: an edition counts
    only for the metrics it prints, so a newer edition without this metric does not push an older one out."""
    ed = report_editions(rows)
    best: dict[tuple, tuple] = {}
    for r in rows:
        k = (_family(r), _metric_key(r))
        e = ed[r.get("report_slug") or r.get("report")]
        if k not in best or e > best[k]:
            best[k] = e
    return {id(r) for r in rows if ed[r.get("report_slug") or r.get("report")] == best[(_family(r), _metric_key(r))]}


def _grace_ids(rows: list[dict], anchor_month: int | None) -> set[int]:
    """Rows kept by the newest-edition grace: the rows of an edition's NEWEST data period, when that edition is the
    newest of its series for its metric and its newest period ends within NEWEST_EDITION_GRACE_MONTHS of the anchor.
    Its older history periods (a "Q2 2022 to Q2 2023" row inside a 2025 edition) follow the plain window."""
    if anchor_month is None:
        return set()
    newest = _newest_edition_ids(rows)
    top: dict[tuple, int] = {}
    for r in rows:
        if id(r) in newest and not is_estimate(r):
            m = period_end_month(r.get("data_period"))
            if m is not None:
                k = (_family(r), _metric_key(r))
                top[k] = max(top.get(k, m), m)
    out: set[int] = set()
    for r in rows:
        if id(r) not in newest or is_estimate(r):
            continue
        k = (_family(r), _metric_key(r))
        y, m = period_end_year(r.get("data_period")), period_end_month(r.get("data_period"))
        if k in top and m is not None and y == top[k] // 12 - (1 if top[k] % 12 == 0 else 0) \
                and anchor_month - top[k] <= NEWEST_EDITION_GRACE_MONTHS:
            out.add(id(r))
    return out


def _anchor_month(rows: list[dict]) -> int | None:
    ms = [period_end_month(r.get("data_period")) for r in rows if not is_estimate(r)]
    ms = [m for m in ms if m is not None]
    return max(ms) if ms else None


def period_window_bounds(rows: list[dict]) -> dict | None:
    """The window `apply_period_window` would use for these rows, whether or not it drops anything: {anchor, back,
    kept_from, widened}, None when no row has a readable actual period (no anchor, no window). The shift lines reuse
    this so they follow the same window as the table above them. (The newest-edition grace is a keep rule of the
    window, not part of its bounds: shift endpoints still need the plain window.)"""
    years = [(r, period_end_year(r.get("data_period"))) for r in rows]
    actual = [y for r, y in years if y is not None and not is_estimate(r)]
    if not actual:
        return None
    anchor = max(actual)
    back, widened = PERIOD_WINDOW_BACK, False
    grace = _grace_ids(rows, _anchor_month(rows))
    kept = _window_keep(years, anchor, back, grace)
    if len(_window_reports(kept)) < WINDOW_MIN_REPORTS and len(kept) < len(rows):
        back, widened = back + 1, True
    return {"anchor": anchor, "back": back, "kept_from": anchor - back, "widened": widened}


def _window_keep(years: list, anchor: int, back: int, grace: set | None = None) -> list[dict]:
    # A row whose period names no year is left out here: the part has readable periods (there is an anchor), so an
    # undated row ("historical") must not crowd dated ones. With no readable period at all there is no window.
    grace = grace or set()
    return [r for r, y in years if is_rule_of_thumb(r) or (y is not None and (is_estimate(r) or y >= anchor - back or id(r) in grace or r.get("older_edition") or r.get("older_fallback")))]


def _window_reports(kept: list[dict]) -> set:
    return {r.get("report_slug") or r.get("report") for r in kept if period_end_year(r.get("data_period")) is not None}


LONG_RUN_YEARS = 2        # a period whose years span more than this ("data 2013-Q2 2025") is a long-run scorecard, not current data
_YEAR4 = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


def period_span_years(period) -> int:
    """Years between the earliest and latest four-digit year a data period names: "Q2 2024 to Q2 2025" is 1,
    "2025 scorecard (data 2013-Q2 2025)" is 12, "CY-24" and a bare year are 0."""
    ys = [int(y) for y in _YEAR4.findall(str(period or ""))]
    return max(ys) - min(ys) if ys else 0


def is_long_run(row: dict) -> bool:
    """A row whose period spans more than LONG_RUN_YEARS years: a multi-year scorecard. It stays out of default tables,
    charts and shifts and appears only when history, a year or every edition was asked."""
    return period_span_years(row.get("data_period")) > LONG_RUN_YEARS


def grace_report_names(rows: list[dict], kept: list[dict], kept_from: int) -> list[str]:
    """Display names ("Emergence 2025") of the reports whose rows are shown from a period before the window only
    because they are the newest edition of their series (the grace rule). Newest first, each once."""
    names: dict[str, tuple] = {}
    for r in kept:
        y = period_end_year(r.get("data_period"))
        if y is not None and y < kept_from and not is_estimate(r):
            nm = " ".join(x for x in (str(r.get("source") or "").strip(), str(r.get("report_year") or "").strip()) if x)
            if nm:
                names.setdefault(nm, (-(_year_num(r.get("report_year")) or 0), nm))
    return [n for n, _ in sorted(names.items(), key=lambda kv: kv[1])]


def apply_period_window(rows: list[dict]) -> tuple[list[dict], dict | None]:
    """(rows inside the recency window, info). Anchor = the newest period-end year among rows that are not
    estimates; kept = anchor and `PERIOD_WINDOW_BACK` years before it, plus the newest edition of each series for
    its metric while its period ends within NEWEST_EDITION_GRACE_MONTHS of the anchor. An estimate belongs to the
    newest edition (the caller only windows newest-edition rows), so it is kept whatever its year. When the part has a
    readable period, a row whose period names no year is left out (counted in left_out), so an undated row cannot
    crowd dated ones; with no readable actual year there is no anchor and nothing is dropped (info None).
    When fewer than WINDOW_MIN_REPORTS reports are inside, the window widens once by a year.
    info = {anchor, kept_from, left_out, widened}."""
    b = period_window_bounds(rows)
    if b is None:
        return rows, None
    years = [(r, period_end_year(r.get("data_period"))) for r in rows]
    kept = _window_keep(years, b["anchor"], b["back"], _grace_ids(rows, _anchor_month(rows)))
    if len(kept) == len(rows):
        return rows, None
    return kept, {"anchor": b["anchor"], "kept_from": b["kept_from"], "left_out": len(rows) - len(kept), "widened": b["widened"],
                  "grace_reports": grace_report_names(rows, kept, b["kept_from"])}


# --- shift endpoints: about a year back -----------------------------------------------------------------------
# With a recency window the newer endpoint of a shift must sit inside the window, and the older endpoint is the point
# whose period ends closest to 12 months before it (9 to 15 months counts as about a year). With none, the nearest
# earlier point within 36 months. Nothing within 36 months: no line, counted as "no point within 3 years".
YEAR_BACK_MIN_MONTHS = 9
YEAR_BACK_MAX_MONTHS = 15
YEAR_BACK_FALLBACK_MONTHS = 36
_MONTH_NAME = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", re.I)
_QUARTER = re.compile(r"\bQ([1-4])\b", re.I)
_HALF = re.compile(r"(?<![A-Za-z0-9])([12])H(?![A-Za-z])|\bH([12])\b", re.I)


# A period printed as a range: "Q2 2024 to Q2 2025", "2024 - Q2 2026", "FY2023-FY2024", "2010-1H21", "Jan to Mar 2025".
# An ISO date ("2026-05-09") is not a range: its hyphen is followed by two digits and another hyphen, never a year or a letter.
_RANGE_SEP = re.compile(r"\s+(?:to|through|thru|until)\s+|\s*[\u2013\u2014]\s*|\s+-\s+|(?<=\d)-(?=(?:[A-Za-z]|[12][HQh]|\d[HQhq]|(?:19|20)\d{2}(?!\d)))", re.I)


def period_end_part(period) -> str:
    """The text of a data period's END: the part after its last range separator, or the whole text when it is not a
    range. "Q2 2024 to Q2 2025" is "Q2 2025"; "Q2 2024 to 2025" is "2025" (a bare year); "2026-05-09" is a date, so it is
    returned whole. Span text, the 9-month floor and the month a period ends in all read this, never the start."""
    text = period_core(period)
    parts = _RANGE_SEP.split(text)
    return parts[-1].strip() if len(parts) > 1 else text


def period_end_month(period) -> int | None:
    """Months since year 0 of the month a data period ENDS in (year*12 + month), None when it names no year. The month
    comes from the last ISO date, month name, quarter or half the text names ("Q1 2026" is March, "2H25" December);
    a bare year ("2025", "CY-24", "FY24") is read as December."""
    y = period_end_year(period)
    if y is None:
        return None
    text = period_end_part(period)       # a range is dated by its end ("Q2 2024 to 2025" ends in a bare year, read as December)
    iso = _period_months(text)
    if iso is not None and iso // 12 == y:
        return iso
    marks: list[tuple[int, int]] = []
    marks += [(m.start(), _MONTHS[m.group(1).lower()[:3]]) for m in _MONTH_NAME.finditer(text)]
    marks += [(m.start(), int(m.group(1)) * 3) for m in _QUARTER.finditer(text)]
    marks += [(m.start(), 6 if (m.group(1) or m.group(2)) == "1" else 12) for m in _HALF.finditer(text)]
    month = max(marks)[1] if marks else 12
    return y * 12 + month


# SV4.1: a shift line needs at least this many months between the period ends of its two figures. Respondents change
# from one edition to the next, so a short move is more likely a different set of companies than a real shift. Applied
# only when BOTH periods name a month, quarter, half or date (period_is_precise); a bare year ("2025", "CY-24", "FY24")
# is read as December by period_end_month, which cannot honestly measure a span, so such a pair keeps today's behavior.
MIN_SHIFT_SPAN_MONTHS = 9
SPAN_UNDER_REASON = f"span under {MIN_SHIFT_SPAN_MONTHS} months"
_PRECISE_PERIOD = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|\bQ[1-4]\b|"
                             r"(?<![A-Za-z0-9])[12]H(?![A-Za-z])|\bH[12]\b|(?<!\d)(?:19|20)\d{2}-\d{2}(?!\d)", re.I)


def period_is_precise(period) -> bool:
    """True when a data period names a month, quarter, half or ISO date, so its end month is measured, not assumed."""
    return period_end_month(period) is not None and bool(_PRECISE_PERIOD.search(period_end_part(period)))


def span_months(a: dict, b: dict) -> int | None:
    """Months between the period ends of two figures (b minus a), or None when either period is not precise enough to measure."""
    if not (period_is_precise(a.get("data_period")) and period_is_precise(b.get("data_period"))):
        return None
    return period_end_month(b["data_period"]) - period_end_month(a["data_period"])


def year_back_older(newer: dict, candidates: list[dict]) -> dict | None:
    """The older endpoint for `newer`: among candidates whose period ends earlier, the one closest to 12 months back when
    any is 9 to 15 months back (on a tie the later one); else the nearest earlier one within 36 months; else None.
    A candidate measurably closer than MIN_SHIFT_SPAN_MONTHS (9) is never chosen, so the "nearest earlier" fallback is
    the nearest one at least 9 months back."""
    nm = period_end_month(newer.get("data_period"))
    if nm is None:
        return None
    gaps = []
    for c in candidates:
        cm = period_end_month(c.get("data_period"))
        if cm is not None and cm < nm:
            sm = span_months(c, newer)
            if sm is not None and sm < MIN_SHIFT_SPAN_MONTHS:
                continue
            gaps.append((nm - cm, c))
    about = [(g, c) for g, c in gaps if YEAR_BACK_MIN_MONTHS <= g <= YEAR_BACK_MAX_MONTHS]
    if about:
        return min(about, key=lambda x: (abs(x[0] - 12), x[0]))[1]
    near = [(g, c) for g, c in gaps if g <= YEAR_BACK_FALLBACK_MONTHS]
    return min(near, key=lambda x: x[0])[1] if near else None


def in_shift_window(r: dict, win) -> bool:
    """True when the row's data period ends inside the part's window (kept_from, anchor)."""
    y = period_end_year(r.get("data_period"))
    return y is not None and win[0] <= y <= win[1]


def mark_period_gap(rows: list[dict]) -> None:
    """Set r["period_gap"]: how many years the row's data period is behind the newest data period
    of the SAME report (0 = newest, or unreadable). Within a report the newest period ranks first
    ("FY2025" before "FY2024"); across reports every report's newest period ties."""
    newest: dict[str, int] = {}
    for r in rows:
        y = period_year(r.get("data_period"))
        if y > 0:
            newest[r["report_slug"]] = max(newest.get(r["report_slug"], -1), y)
    for r in rows:
        y = period_year(r.get("data_period"))
        r["period_gap"] = (newest[r["report_slug"]] - y) if (y > 0 and r["report_slug"] in newest) else 0


# The recent window for an over-time question ("how has it changed over the past few years").
# One cutoff for the metric: editions more than EDITION_WINDOW_YEARS before the newest edition on
# file (any publisher) are left out for EVERY publisher, including one whose only edition is old; at
# most EDITION_WINDOW_COUNT editions are kept per publisher and report family, newest first.
# "since 2015" replaces the year cutoff and the count; "historically" and "all editions" turn the
# window off (find_figures(all_editions=True) alone). Left-out editions are named in the note.
# If the cutoff would leave nothing, the newest edition of each family is kept and the note says so.
EDITION_WINDOW_COUNT = 4
EDITION_WINDOW_YEARS = 5


def report_editions(rows: list[dict]) -> dict:
    """{report_slug: edition key}: the report's place in time, (year, month in title, data-period year), the
    largest `_edition_order` of its rows (the month and data period come per row, so one value per report is
    taken). Same-year editions of one family (February and May 2026) therefore rank by month."""
    out: dict = {}
    for r in rows:
        k = _edition_order(r)[:3]
        slug = r.get("report_slug") or r.get("report")
        if slug not in out or k > out[slug]:
            out[slug] = k
    return out


def apply_edition_window(rows: list[dict], from_year: int | None = None) -> tuple[list[dict], str]:
    """(rows inside the window, plain note naming the editions left out). A row whose
    year cannot be read is kept (it sorts last). Editions are ranked newest first by
    `report_editions`, so two editions in one year are two editions, not one."""
    years = [_year_num(r["report_year"]) for r in rows if _year_num(r["report_year"]) > 0]
    if not years:
        return rows, ""
    cutoff = from_year if from_year else max(years) - EDITION_WINDOW_YEARS
    ed = report_editions(rows)
    by_family: dict[tuple, set] = {}
    for r in rows:
        if _year_num(r["report_year"]) > 0:
            by_family.setdefault(_family(r), set()).add(ed[r.get("report_slug") or r.get("report")])
    keep_years: dict[tuple, set] = {}
    for fam, eds in by_family.items():
        keep = {e for e in eds if e[0] >= cutoff}
        if not from_year:
            keep = set(sorted(keep, reverse=True)[:EDITION_WINDOW_COUNT])
        keep_years[fam] = keep
    fallback = ""
    if not any(keep_years.values()):
        # Nothing is inside the window: use the newest edition on file for each family, and say so.
        keep_years = {fam: {max(eds)} for fam, eds in by_family.items()}
        fallback = ("No edition on file falls inside the recent window"
                    + (f" (since {from_year})" if from_year else "")
                    + "; the newest edition on file is used instead. Say so plainly.")
    kept, dropped = [], set()
    for r in rows:
        y = _year_num(r["report_year"])
        if y <= 0 or ed[r.get("report_slug") or r.get("report")] in keep_years.get(_family(r), ()):
            kept.append(r)
        else:
            dropped.add((r["report"], r["report_year"]))
    note = fallback
    if dropped:
        note += (" " if note else "") + (
            "Older editions outside the recent window were left out: "
            + "; ".join(f"{n} ({y})" for n, y in sorted(dropped, key=lambda t: (-_year_num(t[1]), t[0])))
            + ". Ask \"since <year>\" or \"historically\" for them.")
    return kept, note



# --- republished figures -------------------------------------------------------------------
# A report can print another survey's numbers and say so in its footer. Brian marks that in the admin
# UI (benchmark_reports.cited_source, optionally for one metric family). The figures layer then never
# shows the republisher as a second, independent source: when the original is stored and prints the
# same cell, the original keeps the row and notes "also printed in <republisher>"; when it is not
# stored, the row is labelled "<republisher>, citing <cited source>" and is one series with it.

def _words(text: str) -> set:
    return set(re.findall(r"[a-z0-9&]+", _lc(text)))


def find_cited_original(cited: str, reports: dict, exclude_slug: str) -> str:
    """Slug of the stored report a cited-source name points at (every word of the name is in the report's
    publisher, title and year), or ""."""
    need = _words(cited)
    if not need:
        return ""
    for slug, rep in reports.items():
        if slug != exclude_slug and need <= _words(f"{rep.get('source', '')} {rep.get('report', '')} {rep.get('report_year', '')}"):
            return slug
    return ""


def _cell_key(r: dict) -> tuple:
    return (name_key(r["metric"]) or frozenset({_lc(r["metric"])}), _lc(r["band"]), _basis_key(r["band_basis"]),
            _lc(r["segment"]), _lc(r["statistic"]), _lc(r["unit"]), _lc(r["value"]))


def collapse_republished(rows: list[dict], reports: dict) -> tuple[list[dict], list[str]]:
    """(rows, notes). See the section comment. `reports` is {slug: benchmark_reports row}."""
    notes: list[str] = []
    cells: dict[tuple, dict] = {}
    for r in rows:
        cells.setdefault((r["report_slug"], _cell_key(r)), r)
    drop: set[int] = set()
    folded: dict[str, int] = {}
    for r in rows:
        rep = reports.get(r["report_slug"]) or {}
        cited = (rep.get("cited_source") or "").strip()
        if not cited:
            continue
        fam = (rep.get("cited_source_metric") or "").strip()
        if fam and _lc(fam) not in _lc(r["metric"]):
            continue
        orig_slug = find_cited_original(cited, reports, r["report_slug"])
        who = ", ".join(x for x in (r["source"], r["report"]) if x) + (f" ({r['report_year']})" if r["report_year"] else "")
        r["cited_source"] = cited
        r["series"] = (reports[orig_slug]["source"] if orig_slug else cited)
        o = cells.get((orig_slug, _cell_key(r))) if orig_slug else None
        if o is not None and o is not r:
            if who not in o["also_printed_in"]:
                o["also_printed_in"].append(who)
            drop.add(id(r))
            folded[who] = folded.get(who, 0) + 1
            continue
        r["gaps"].append(f"republished: this report says its figures come from {cited}; it is one series with that source, "
                         "not a second source")
    if folded:
        notes.append("Republished figures were folded into the original: "
                     + "; ".join(f"{n} row(s) of {w}" for w, n in folded.items())
                     + ". Each original row says where else it is printed. Never count them as two sources.")
    return [r for r in rows if id(r) not in drop], notes


# --- computed shifts ------------------------------------------------------------------------
# A change between two editions of one series, worked out here from stored rows and handed to the
# model as exact lines. Reported only above a per-metric threshold: 3 points for a percent metric,
# 10 percent relative for everything else (metric_registry.shift_threshold overrides). Smaller
# moves are left out silently; the count is kept for the admin row.

DEFAULT_SHIFT_POINTS = 3.0
DEFAULT_SHIFT_RELATIVE = 10.0


def _is_percent(unit) -> bool:
    u = _lc(unit)
    return "%" in u or "percent" in u or u in ("pct", "pp")


def shift_rule(unit, canonical: str = "", rules: dict | None = None) -> tuple[float, str]:
    """(threshold, kind): the registry rule for the metric when it has one, else the default for its unit."""
    if rules and _lc(canonical) in rules:
        t, k = rules[_lc(canonical)]
        if t is not None and k in ("points", "relative"):
            return float(t), k
    return (DEFAULT_SHIFT_POINTS, "points") if _is_percent(unit) else (DEFAULT_SHIFT_RELATIVE, "relative")


def _num_word(x: float) -> str:
    return f"{x:g}"


def shift_rule_text(threshold: float, kind: str) -> str:
    """"more than 3 points" or "more than 10 percent relative change": how one rule reads to an admin."""
    return (f"more than {_num_word(threshold)} points" if kind == "points"
            else f"more than {_num_word(threshold)} percent relative change")


def metric_shift_overview(lib) -> dict[str, dict]:
    """canonical metric -> {"figures": stored figure rows, "in_effect": text}. The text is what compute_shifts really
    applies: the metric's own rule when it has one ("Custom: ..."), else shift_rule's default for the unit of the
    figures stored under that metric ("Default: ..."). A default can differ by unit, so a metric whose stored figures
    mix percent and non-percent units says so; one with no stored figures says the default depends on its unit.
    One grouped query over benchmark_figures, no per-metric lookups."""
    idx = _load_metric_index(lib)
    rules = lib.shift_rules()
    by_name: dict[str, dict[str, int]] = {}
    for r in lib.conn.execute("SELECT lower(metric) AS m, unit, COUNT(*) AS n FROM benchmark_figures GROUP BY lower(metric), unit"):
        by_name.setdefault(r["m"], {})[r["unit"] or ""] = r["n"]
    pct = shift_rule_text(DEFAULT_SHIFT_POINTS, "points")
    rel = shift_rule_text(DEFAULT_SHIFT_RELATIVE, "relative")
    out: dict[str, dict] = {}
    for canon in idx["canon"].values():
        units: dict[str, int] = {}
        for nm in _names_for(idx, canon):
            for u, n in by_name.get(nm, {}).items():
                units[u] = units.get(u, 0) + n
        if _lc(canon) in rules and rules[_lc(canon)][0] is not None and rules[_lc(canon)][1] in ("points", "relative"):
            text = "Custom: " + shift_rule_text(*shift_rule(None, canon, rules))
        else:
            defaults = {shift_rule(u, canon, None) for u in units}
            if not defaults:
                text = f"Default: {pct} for a percent unit, {rel} otherwise (no figures stored yet)"
            elif len(defaults) == 1:
                text = "Default: " + shift_rule_text(*next(iter(defaults)))
            else:
                text = f"Default: {pct} for a percent unit, {rel} otherwise (this metric has both)"
        out[canon] = {"figures": sum(units.values()), "in_effect": text}
    return out


def _num(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".")


def report_cite_name(r: dict) -> str:
    """How a reader sees a report cited. A report with an admin display name ("KeyBanc Private SaaS Survey 2025")
    is cited by that name alone: the provider and year are already in it. A report still under the name the file
    printed keeps "<Source>, <Report> (<year>)", since a bare "2026 Startup Benchmarks Report" names no publisher."""
    if r.get("report_named") and (r.get("report") or "").strip():
        return str(r["report"]).strip()
    who = (r.get("source") or "").strip()
    title = ", ".join(x for x in (who, r.get("report") or "") if x) or (r.get("report") or "")
    if r.get("report_year"):
        title += f" ({r['report_year']})"
    return title


def report_cite_label(r: dict) -> dict:
    """The citation_label dict for a report: the display name alone (no source prefix, no year suffix, the year is in
    the name) when the report has one, else the Chicago-style label built from source, title and year."""
    if r.get("report_named") and (r.get("report") or "").strip():
        return {"org": "", "work": " ".join(str(r["report"]).split()), "year": "", "kind": "report"}
    from .citation_label import make_label
    return make_label(source=r.get("source"), title=r.get("report"), year=r.get("report_year"),
                      url=r.get("link") or "", kind="report")


def report_display_names(lib) -> dict[str, str]:
    """{report_slug: how a reader sees that report cited} from the stored report records (display name when set)."""
    out = {}
    for rep in lib.list_benchmark_reports():
        out[rep["report_slug"]] = report_cite_name({
            "report_named": bool((rep.get("report_override") or "").strip()), "report": rep.get("report"),
            "source": rep.get("source"), "report_year": rep.get("report_year")})
    return out


def _ends(r: dict) -> str:
    """"<publisher>, <report>, <period>" with the publisher named once: a report title that already starts with the
    publisher's name is not preceded by it again. Display only."""
    src, rep = str(r["source"] or "").strip(), str(r["report"] or "").strip()
    who = rep if (r.get("report_named") or (src and rep.lower().startswith(src.lower()))) else f"{src}, {rep}".strip(", ")
    return who + (f", {r['data_period']}" if r["data_period"] else "")


def _band_key(text) -> tuple:
    """One key for a printed band, so "$20-50M" and "$20M-$50M" are the same band. A band that cannot
    be read keeps its lower-cased text ("" = no band)."""
    b = parse_band(text)
    if b is None:
        return ("text", _lc(text))
    return (b["kind"], b["lo"], b["hi"])



_PERIOD_WORDS = re.compile(r"\b(?:at|end|of|the|in|as|q[1-4]|(?:19|20)\d{2}|full|time|equivalent|fte|ftes|percent|pct)\b|[%,;()]")
_SEG_NOISE = {"public", "index", "overall", "median", "company", "companies", "constituents", "the", "of", "a", "and",
              "excluded", "excl", "only"}


def _denom_key(text) -> str:
    """The denominator without its wording: "full-time equivalent employees at end of Q2 2022",
    "full-time employees" and "FTE employees" are one ("employees"); "revenue" and "percent of
    revenue" are one. A different base ("arr", "headcount") stays different."""
    t = _PERIOD_WORDS.sub(" ", _lc(text))
    return " ".join(_stem(w) for w in re.findall(r"[a-z0-9]+", t))


def _seg_key(text) -> str:
    """A segment without the report's wording around it: "public index, top 10 median" and
    "public; top 10 companies" are one ("top 10"); "all 112 companies" and "all 144 companies" are one
    ("all"). A real difference ("fintech", "top 10" vs "all") stays."""
    t = re.sub(r"\ball\s+\d+\b|\(?\b\d+-company\s+index\)?|\boverall\b", " all ", _lc(text))
    words = [w for w in re.findall(r"[a-z0-9]+", t) if w not in _SEG_NOISE]
    return " ".join(dict.fromkeys(words)) if "all" in words else " ".join(words)


RATIO_METRICS = frozenset({"CAC Ratio", "Magic Number", "Burn Multiple"})
_PER_DOLLAR = re.compile(r"\$\s?1\b|\bper\s+\$|\bper\s+dollar", re.I)


def unit_of(r: dict):
    """The unit a row is grouped and charted by. A ratio the report prints with unit "$" (Benchmarkit 2023's New CAC Ratio:
    dollars of S&M per $1 of ARR) is the same measure as one printed with unit "x" in 2025 and 2026, so it reads "x" for
    pairing, grouping and charting. Only a row that is clearly a ratio: a standard denominator of "ratio", a "per $1"
    denominator, or a ratio metric. The stored unit and the value are never changed (2026-12-12, item 12)."""
    u = r.get("unit")
    if str(u or "").strip() == "$":
        s = r.get("std") or {}
        if s.get("denominator") == "ratio" or _PER_DOLLAR.search(str(r.get("denominator") or "")) or str(s.get("metric") or "") in RATIO_METRICS:
            return "x"
    return u


def _unit_key(unit) -> str:
    return "%" if _is_percent(unit) else _lc(unit)


_PEOPLE_WORDS = {"count", "number", "total", "n", "fte", "employee", "headcount", "people", "person", "staff", "worker", "head"}


_UNSTATED_DENOM = re.compile(r"^\W*(?:not\s+stated|unstated|n/?a|none|unknown|not\s+specified)\W*$", re.I)
_TIER1_NOISE = re.compile(r"\b(?:total|lines?|an?)\b")
_REVENUES = re.compile(r"\brevenues\b")

# SV4.1: NEW denominator wordings do not go here. They are mapped through the slice map's `denominator` dimension (a
# printed denominator string -> a standard denominator), which is data an admin loads, not code. This table passed its
# "more than about ten entries" trigger on 2026-11-27 and stays only as the fallback for a row the map has not placed.
# Tier 2: explicit, confident equivalents. Each maps a tier-1 key to the key it joins, with the reason.
# "gaap revenue" = "revenue": the same base, only the accounting basis is spelled out. It is listed only as the
# WHOLE phrase, so "gaap subscription revenue", "gaap recurring revenue" and "gaap arr" never match (a
# subscription, recurring, ARR, MRR or named-product-line base is a different base and stays apart).
_DENOM_SYNONYMS = {
    "gaap revenue": "revenue",
    # Subscription revenue with the accounting basis spelled out, in either word order ("% of GAAP subscription
    # revenue", "percent of subscription GAAP revenue"). Same logic as "gaap revenue"; it never joins total revenue.
    "gaap subscription revenue": "subscription revenue",
    "subscription gaap revenue": "subscription revenue",
    # The retention family (Net/Gross Dollar Retention, Gross Dollar Churn, Net New ARR) divides by the ARR the
    # cohort started with, and publishers spell that four ways. They group as one starting-ARR base. Deliberately
    # NOT here, each its own group: "prior period arr" / "prior arr" (the prior period may be a quarter, not the
    # cohort start), "average bop and eop arr", "starting arr annualized", a dated "arr contracted at ...",
    # "window not defined", "as ndr", and any text naming MRR.
    "beginning arr": "starting arr",
    "beginning cohort arr": "starting arr",
    "cohort arr": "starting arr",
    # ARR growth (percent change in ARR over twelve months): publishers word the one measure seven ways. Each key
    # below is the tier-1 key of one printed wording and joins the first ("year over year arr growth"). The metric
    # name is part of every series key, so a bare "year over year" here can never merge ARR growth with another
    # metric's growth. "prior arr" and "prior period arr" (retention bases) stay apart: those are not these.
    "yoy arr growth": "year over year arr growth",                         # "YoY ARR growth"
    "arr year earlier": "year over year arr growth",                       # "% of ARR a year earlier"
    "current arr minu arr 12 month prior arr 12 month prior": "year over year arr growth",   # "(current ARR minus ARR 12 months prior) / ARR 12 months prior"
    "year over year": "year over year arr growth",                         # "percent year over year"
    "arr prior year arr 1": "year over year arr growth",                   # "ARR / Prior Year ARR - 1"
    "prior year arr": "year over year arr growth",                         # "percent of prior-year ARR"
}
_PLUS = re.compile(r"\s*\+\s*")
_EMPLOYEES = re.compile(r"\bemployees\b")
_FTES = re.compile(r"\bftes?\b")


def _dedupe_adjacent(key: str) -> str:
    out: list[str] = []
    for w in key.split():
        if not out or out[-1] != w:
            out.append(w)
    return " ".join(out)


def denominator_group(raw) -> tuple[str, str]:
    """(group key, tier) for a stored denominator string, used to PAIR and GROUP only (nothing stored is rewritten).
    tier is "" when nothing but formatting was removed, "synonym" when a tier-2 equivalent applied, "own" for an
    empty or "not stated" denominator, which group alone and never join a stated basis.
      Tier 1, formatting only: case, punctuation, "percent of" / "% of" / "as a percent of", "total", "line",
        "a"/"an", whitespace, a period or year tail, plural "revenues", "+" = "plus", and "FTE"/"FTEs"/"employees"
        read as the one word "employee" (the shared period-word list used to DROP "fte", so "ARR per FTE" became
        "arr per" and "EOP ARR / EOP FTEs" became "eop arr eop"; a role token such as "AE" is never dropped).
      Tier 2, `_DENOM_SYNONYMS`.
    Never merged here: revenue vs ARR, MRR vs ARR, subscription or recurring revenue vs total revenue,
    percent of revenue vs percent of ARR, margin-adjusted vs plain (any extra word keeps a key apart)."""
    text = str(raw or "").strip()
    if not text:
        return "", "own"
    if _UNSTATED_DENOM.match(text):
        return "(not stated)", "own"
    t = _PLUS.sub(" plus ", _lc(text))
    t = _REVENUES.sub("revenue", _TIER1_NOISE.sub(" ", t))
    t = _FTES.sub("employee", _EMPLOYEES.sub("employee", t))
    key = _dedupe_adjacent(_denom_key(t))
    if key in _DENOM_SYNONYMS:
        return _DENOM_SYNONYMS[key], "synonym"
    return key, ""


def _series_denom(r: dict) -> str:
    """The denominator as part of a series key. For a count (not a percent) a denominator that only restates
    what is counted ("full-time employees" for a metric named "Employees", or the bare word "count") says
    nothing a second edition could differ on, so it is no part of the key. A percent keeps its real base
    ("revenue", "arr", "employees") because that is a different figure."""
    dk = denominator_group(r.get("denominator"))[0]
    if _is_percent(r.get("unit")):
        return dk
    metric_words = {_stem(w) for w in re.findall(r"[a-z0-9]+", _lc(r.get("metric")))}
    words = set(dk.split())
    return "" if words <= ({_stem(w) for w in _PEOPLE_WORDS} | {_stem(w + "s") for w in _PEOPLE_WORDS} | metric_words) else dk


UNPAIRED_NAMES_PER_REASON = 10
_KEY_FIELDS = ((0, "metric name"), (1, "band"), (4, "segment"), (5, "statistic"), (6, "denominator"), (7, "unit"),
               # a stamped row's standard dimensions (pair_key positions 9+)
               (9, "variant"), (10, "form"), (11, "cohort"), (12, "entity"), (13, "market"), (14, "pricing"),
               (15, "employees"), (16, "stage"), (17, "ownership"), (18, "ownership detail"), (19, "deal size"), (20, "AI role"),
               (21, "rate period"))


def _key_text(i: int, v) -> str:
    if i == 0:
        if isinstance(v, tuple) and v and v[0] == "std":
            return str(v[1])
        return " ".join(sorted(v)) if isinstance(v, (set, frozenset)) else str(v)
    if i == 6 and isinstance(v, tuple) and len(v) == 2 and v[0] == "std":
        return f"{v[1]} (standard)"
    if i == 1 and isinstance(v, tuple) and v and v[0] != "text":
        return f"{v[0]} {v[1]}-{v[2]}"
    return str(v[1] if isinstance(v, tuple) and len(v) == 2 and v[0] == "text" else v) or "(none)"


def _single_edition_reason(key: tuple, by_series: dict, groups: dict) -> tuple[str, str]:
    """(reason, detail). "single edition" only when the publisher stored one edition of this exact figure and
    nothing else that could be its other edition. When the same publisher has another edition of a figure that
    differs in exactly one of metric name, band, segment, statistic, denominator or unit, say which, and name the
    publisher, the metric and the two values with the editions they come from (detail, for the admin row)."""
    years = {_year_num(r["report_year"]) for rows in by_series.values() for r in rows}
    for other_key, other_series in groups.items():
        if other_key is key or other_key == key:
            continue
        shared = set(other_series) & set(by_series)
        if not shared:
            continue
        other_years = {_year_num(r["report_year"]) for ser, rows in other_series.items() if ser in by_series for r in rows}
        if not other_years - years:
            continue
        # a stamped key is longer than an unstamped one (pair_key): compare the positions both have
        differ = [i for i in range(min(len(key), len(other_key))) if key[i] != other_key[i]]
        if len(differ) == 1 and differ[0] in dict(_KEY_FIELDS):
            i = differ[0]
            ser = sorted(shared)[0]
            src = (by_series[ser][0].get("series") or by_series[ser][0]["source"])
            ed_a = sorted({_year_num(r["report_year"]) for r in by_series[ser]})
            ed_b = sorted({_year_num(r["report_year"]) for r in other_series[ser]})
            name = by_series[ser][0]["metric"]
            detail = (f"{src}: {name} ({dict(_KEY_FIELDS)[i]}): '{_key_text(i, key[i])}' in {'/'.join(map(str, ed_a))} "
                      f"vs '{_key_text(i, other_key[i])}' in {'/'.join(map(str, ed_b))}")
            return f"editions exist but {dict(_KEY_FIELDS)[i]} differs", detail
    rows = [r for v in by_series.values() for r in v]
    r0 = rows[0] if rows else {}
    return "single edition", f"{r0.get('series') or r0.get('source', '')}: {r0.get('metric', '')} ({r0.get('band') or 'no band'}) only in {'/'.join(str(y) for y in sorted(years))}"


def _bands_overlap(a, b) -> bool:
    """Two printed bands cover mostly the same sizes ("$25M-$50M" and "$20M-$50M"), or are the same text."""
    pa, pb = parse_band(a), parse_band(b)
    if pa is None or pb is None:
        return _lc(a) == _lc(b)
    if pa["kind"] != pb["kind"]:
        return False
    lo, hi = max(pa["lo"], pb["lo"]), min(pa["hi"], pb["hi"])
    if hi < lo:
        return False
    narrow = min(pa["hi"] - pa["lo"], pb["hi"] - pb["lo"])
    return narrow == 0 or (hi - lo) >= 0.5 * narrow


def _endpoint_outliers(shifts: list[dict], ok: list[dict], rules: dict | None) -> list[str]:
    """Flag-only. For each computed shift inside one publisher's series, an endpoint that differs from
    every OTHER publisher's value for the same metric, period year, band basis, band and statistic by
    more than twice the shift threshold is recorded with the other values. Nothing is changed or hidden:
    the shift line still goes to the model; this is a note for the admin row."""
    notes: list[str] = []
    for sh in shifts:
        if sh["directional"]:
            continue
        thr = sh["threshold"]
        for side in ("from", "to"):
            e = sh[side]
            cands = [r for r in ok if r["report"] == e["report"] and r["source"] == e["source"]
                     and r["data_period"] == e["period"] and r["value"] == e["value"]
                     and _lc(r["metric"]) and (r["metric"] == sh["metric"]) and _lc(r["statistic"]) == _lc(sh["statistic"] or "")]
            if not cands:
                continue
            ep = cands[0]
            others = [r for r in ok
                      if _lc(r.get("series") or r["source"]) != _lc(ep.get("series") or ep["source"])
                      and (name_key(r["metric"]) or frozenset({_lc(r["metric"])})) == (name_key(ep["metric"]) or frozenset({_lc(ep["metric"])}))
                      and period_year(r["data_period"]) == period_year(ep["data_period"]) > 0
                      and _basis_key(r["band_basis"]) == _basis_key(ep["band_basis"])
                      and _lc(r["statistic"]) == _lc(ep["statistic"])
                      and _unit_key(r["unit"]) == _unit_key(ep["unit"])
                      and _bands_overlap(r["band"], ep["band"])]
            if not others:
                continue
            if all(abs(r["value_num"] - ep["value_num"]) > 2 * thr for r in others if r.get("value_num") is not None) \
                    and any(r.get("value_num") is not None for r in others):
                vals = "; ".join(f"{_ends(r)} {r['value']}" for r in others[:4])
                notes.append(f"endpoint outlier vs other publishers: {sh['metric']} at {sh['band'] or 'no band'} "
                             f"({sh['statistic'] or 'statistic not stated'}), {_ends(ep)} {ep['value']}; others for the same period, "
                             f"band and statistic: {vals}")
    return notes


# A computed shift inside one report may say "same respondents and definition" only when nothing stored for
# its two endpoints contradicts it. Either endpoint read from the report's TEXT, an endpoint with no sample
# size, or two different notes on the rows means the stored rows do not prove it, so the line carries a plain
# note of how each endpoint is printed instead (ask_questions id 85: a 2021 figure stated in the text, a 2022
# figure read from a chart, the band labelled ARR in one and revenue in the other).
SHIFT_LARGE_RELATIVE_PCT_PER_YEAR = 20   # round 7: a relative-kind move (months, ratios) over this percent a year is a "large move" for the corroboration check
SHIFT_OUTLIER_POINTS_PER_YEAR = 15      # a computed move of more than this many points a year is noted for the admin row
_BASIS_WORD = re.compile(r"\b(ARR|revenue|GAAP)\b", re.I)


def _endpoint_basis_word(r: dict) -> str:
    m = _BASIS_WORD.search(str(r.get("note") or ""))
    w = (m.group(1) if m else str(r.get("band_basis") or "")).strip()
    return w.upper() if w.upper() in ("ARR", "GAAP") else w.lower()


def _same_report_unproven(a: dict, b: dict) -> bool:
    """True when the stored rows do not support "same respondents and definition" for two endpoints of one report."""
    na, nb = _lc(a.get("note")), _lc(b.get("note"))
    return (_lc(a.get("read_from")) == "text" or _lc(b.get("read_from")) == "text"
            or not str(a.get("n") or "").strip() or not str(b.get("n") or "").strip()
            or (bool(na or nb) and na != nb))


def _endpoint_how(r: dict) -> str:
    rf = _lc(r.get("read_from"))
    n = str(r.get("n") or "").strip()
    src = "stated in the report's text" if rf == "text" else "from its chart" if rf == "chart" else "from its table" if rf == "table" else "read from the report"
    size = f"n={n}" if n else "no sample size"
    return f"{r['data_period']} figure {src} ({size})"


def same_report_note(a: dict, b: dict) -> str:
    """The plain note that replaces the same-respondents claim. States how each endpoint is printed; never says
    or implies the figure is wrong."""
    parts = [_endpoint_how(a), _endpoint_how(b)]
    wa, wb = _endpoint_basis_word(a), _endpoint_basis_word(b)
    if wa and wb and wa.lower() != wb.lower():
        parts.append(f"band labelled {wa} for {a['data_period']}, {wb} for {b['data_period']}")
    return "; ".join(parts)


def _basis_text_note(a: dict, b: dict) -> str:
    """When the two endpoints print the denominator in different words (one group, two raw strings), the line keeps
    each endpoint's own stated basis, so grouping never hides that the labels differed."""
    da, db_ = str(a.get("denominator") or "").strip(), str(b.get("denominator") or "").strip()
    if not da or not db_ or _lc(da) == _lc(db_) or not _series_denom(a):
        return ""
    # The line already names both endpoints (report and period), so the note repeats only the two wordings.
    return f"; basis worded differently: '{da}' ({a.get('data_period') or 'period not stated'}), '{db_}' ({b.get('data_period') or 'period not stated'})"


def _within_report_pair(series_rows: list[dict]):
    """The best pair is one report's own history: when the newest edition of a publisher's series prints
    the same figure for two or more data periods (Q2 2022, 2023, 2024, 2025 in one table), its earliest to
    its latest period is the same respondents and the same definition. Returns (earlier, later) or None. The caller
    also pairs a newer, different edition with the most recent prior point (_newest_edition_pair).
    A period printed twice with different values never reaches here (compute_shifts skips those rows)."""
    by_rep: dict[str, list[dict]] = {}
    for r in series_rows:
        by_rep.setdefault(r.get("report_slug") or r["report"], []).append(r)
    best = None
    for rep_rows in by_rep.values():
        years: dict[int, dict] = {}
        for r in rep_rows:
            y = period_year(r["data_period"])
            if y > 0:
                years.setdefault(y, r)
        if len(years) < 2:
            continue
        ed = max(_year_num(r["report_year"]) for r in rep_rows)
        if best is None or ed > best[0]:
            ys = sorted(years)
            best = (ed, years[ys[0]], years[ys[-1]])
    return None if best is None else (best[1], best[2])


_ESTIMATE = re.compile(r"\b(?:estimates?|estimated|forecasts?|forecasted|targets?|plans?|planned|budgets?|projected|projections?|guidance|outlook)\b"
                       r"|\b(?:(?:CY|FY)\s?)?(?:19|20)\d{2}\s?[ep]\b|\b[ep]\s?(?:19|20)\d{2}\b", re.I)
# A period that says it looks forward: "2026 (forward-looking, from 2025 survey)", "2024 priorities (Dec 2023 survey)".
# Read on the data period only: a metric name may carry "priorities" and still be an actual.
_PLAN_PERIOD = re.compile(r"\bforward[\s-]looking\b|\bpriorit(?:y|ies)\b", re.I)


_EXPECTATION_NOTE = re.compile(r"\brespondent expectations?\b|\bexpectations?\b", re.I)
_PLAN_TEXT = re.compile(r"\b(?:expected|expectations?|ntm|forward|next[\s-]12[\s-]months?|next[\s-]twelve[\s-]months?)\b", re.I)


_RULE_OF_THUMB = re.compile(r"rule[\s-]of[\s-]thumb|planning heuristic", re.I)


def is_rule_of_thumb(r: dict) -> bool:
    """A planning heuristic a report states (Mostly Metrics' pipeline coverage of 2x, 2.5x and 3x by segment): not survey
    data, so never placed among actuals: its own chart and line, out of the actuals tables."""
    return bool(_RULE_OF_THUMB.search(str(r.get("data_period") or "")) or _RULE_OF_THUMB.search(str(r.get("note") or "")))


def is_estimate(r: dict) -> bool:
    """A row that is a plan, estimate, forecast, target, budget or expectation rather than an actual: its data period
    or metric name says so ("2026E", "2026 estimate", "2023 targets"), its denominator or note speaks of what is
    expected or forward (NTM), or its standard denominator is forward revenue growth (pct_prior_revenue_forward).
    One detector: the window, shifts, the pick order, the tables and the plans line all read it. Never an endpoint of
    a shift: actual to estimate is not a change."""
    if _ESTIMATE.search(str(r.get("data_period") or "")) or _ESTIMATE.search(str(r.get("metric") or "")):
        return True
    if _PLAN_PERIOD.search(str(r.get("data_period") or "")):
        return True
    if (r.get("std") or {}).get("denominator") == "pct_prior_revenue_forward":
        return True
    return bool(_PLAN_TEXT.search(str(r.get("denominator") or "")) or _EXPECTATION_NOTE.search(str(r.get("note") or "")))


# --- cross-edition chart-total guard -------------------------------------------------------------------------
# A publisher can change what a chart shows between editions (Mostly Metrics' spend chart: summed totals near
# 130 percent of revenue in two editions, near 100 in the next, with the same six lines). Pairing any one line
# across that break reads one change of method as a one-year collapse. The summed stack total (the six function
# lines summed) of one band is compared edition to edition; when it moves more than this many points between
# consecutive editions, no line of that chart is paired across them. A total in points between editions, not per year.
STACK_BREAK_POINTS = 15
STACK_FUNCTIONS = ("sales", "marketing", "product", "engineering", "g&a", "support")
_STACK_ALIASES = {"general and administrative": "g&a", "general & administrative": "g&a", "g and a": "g&a",
                  "r&d": "engineering"}
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MONTH_WORD = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+((?:19|20)\d{2})\b", re.I)


def stack_function(r: dict) -> str:
    """The function a "spend: <Function>" percent-of-revenue row belongs to (one of STACK_FUNCTIONS), else ""."""
    m = re.match(r"\s*spend\s*:\s*(.+?)\s*$", str(r.get("metric") or ""), re.I)
    if not m or "revenue" not in _lc(r.get("denominator")):
        return ""
    f = _lc(m.group(1))
    f = _STACK_ALIASES.get(f, f)
    return f if f in STACK_FUNCTIONS else ""


def _edition_month(r: dict) -> int:
    """Months since year 0 of the edition, from the month and year its title prints ("February 2026 edition"),
    else from the last ISO date of its data period, else 0 (unknown; editions then order by year only)."""
    m = _MONTH_WORD.search(str(r.get("report") or ""))
    if m:
        return int(m.group(2)) * 12 + _MONTHS[m.group(1).lower()[:3]]
    pm = _period_months(r.get("data_period"))
    return pm or 0


def _edition_order(r: dict) -> tuple:
    return (_year_num(r.get("report_year")), _edition_month(r), period_year(r.get("data_period")), str(r.get("report_slug") or ""))


def _stack_series_key(r: dict) -> tuple:
    return (_lc(r.get("series") or r.get("source")), _band_key(r.get("band")), _seg_key(r.get("segment")),
            _basis_key(r.get("band_basis")), _series_denom(r), _lc(r.get("statistic")))


def stack_totals(rows: list[dict]) -> list[dict]:
    """The summed stack total of every (report, band, segment, basis, denominator, period, statistic) group in which
    ALL six STACK_FUNCTIONS are stored with one value each: [{key, report_slug, order, total, row}]. A group with a
    function missing, or a function stored with two different values, gets no total (never estimated). `row` is one
    of the group's rows, for naming the edition and page."""
    groups: dict[tuple, dict[str, list[dict]]] = {}
    for r in rows:
        f = stack_function(r)
        if not f or r.get("value_num") is None or not _is_percent(r.get("unit")):
            continue
        gk = (r.get("report_slug") or r.get("report"),) + _stack_series_key(r) + (_lc(r.get("data_period")),)
        groups.setdefault(gk, {}).setdefault(f, []).append(r)
    out = []
    for gk, by_f in groups.items():
        if set(by_f) != set(STACK_FUNCTIONS):
            continue
        vals = {f: {round(x["value_num"], 6) for x in rs} for f, rs in by_f.items()}
        if any(len(v) != 1 for v in vals.values()):
            continue
        rep = by_f["sales"][0]
        out.append({"key": gk[1:7], "report_slug": rep.get("report_slug") or "", "order": _edition_order(rep),
                    "total": sum(next(iter(v)) for v in vals.values()), "row": rep})
    return out


def load_stack_rows(lib, rows: list[dict]) -> list[dict]:
    """Every stored "spend: <Function>" percent-of-revenue row of each report that has one in `rows`, so a stack
    total can be summed even when the lookup asked for one function. [] when `rows` holds no such line."""
    slugs = sorted({r.get("report_slug") for r in rows if r.get("report_slug") and stack_function(r)})
    if not slugs:
        return []
    marks = ",".join("?" for _ in slugs)
    found = [dict(x) for x in lib.conn.execute(
        f"SELECT * FROM benchmark_figures WHERE report_slug IN ({marks}) AND lower(metric) LIKE 'spend:%'", tuple(slugs))]
    apply_report_overrides(lib, found)
    return [_row_out(x, {}, "") for x in found]


def _edition_label(r: dict) -> str:
    m = _MONTH_WORD.search(str(r.get("report") or ""))
    if m:
        return f"{m.group(1).capitalize()[:3]} {m.group(2)}"
    return str(r.get("report") or r.get("report_year") or "").strip()


def stack_break(a: dict, b: dict, totals: list[dict]) -> dict:
    """Judge a cross-edition pair of one chart's lines. Returns {"state": ...}:
    "none" (not a stack line, or the same report); "ok" (no consecutive-edition total between the two endpoints,
    inclusive, moved more than STACK_BREAK_POINTS); "unknown" (a total could not be built for an endpoint, so the
    pair is allowed and the admin row says the check was not possible); "break" with `breaks` = [(earlier, later,
    total_earlier, total_later), ...] over the consecutive editions between the endpoints, and `after` = the
    report_slugs of the editions after the last break (the newest side)."""
    fa = stack_function(a)
    if not fa or stack_function(b) != fa or (a.get("report_slug") or "") == (b.get("report_slug") or ""):
        return {"state": "none"}
    key = _stack_series_key(a)
    mine = sorted((t for t in totals if t["key"] == key), key=lambda t: t["order"])
    # one total per edition: the group of the endpoint's own period when it has one, else the newest period
    by_ed: dict[str, dict] = {}
    for t in mine:
        by_ed[t["report_slug"]] = t
    ta, tb = by_ed.get(a.get("report_slug") or ""), by_ed.get(b.get("report_slug") or "")
    if ta is None or tb is None:
        return {"state": "unknown"}
    chain = [t for t in sorted(by_ed.values(), key=lambda t: t["order"]) if ta["order"] <= t["order"] <= tb["order"]]
    breaks = [(x, y) for x, y in zip(chain, chain[1:]) if abs(y["total"] - x["total"]) > STACK_BREAK_POINTS]
    if not breaks:
        return {"state": "ok"}
    last = breaks[-1][1]["order"]
    return {"state": "break", "breaks": breaks, "after": [t["report_slug"] for t in chain if t["order"] >= last]}


def _band_prose(band: str) -> str:
    from . import table_render as _tr
    return _tr.band_display(band or "") or "no band"


def _break_shift(brk: tuple, series_label: str, band: str, denom: str) -> dict:
    x, y = brk
    ra, rb = x["row"], y["row"]
    pages = [p for p in dict.fromkeys(str(r.get("page") or "").strip() for r in (ra, rb)) if p]
    pg = f" ({' and '.join(pages)})" if pages else ""
    unit = " percent of revenue" if "revenue" in _lc(denom) else " percent"
    line = (f"{series_label}: summed spend lines (the six function lines the report prints, added together) for the {_band_prose(band)} band moved from "
            f"{_num(x['total'])} to {_num(y['total'])}{unit} between the {_edition_label(ra)} and {_edition_label(rb)} "
            f"editions{pg}. Line changes are not computed across these editions; derived from stored reports")
    ends = lambda r: {"report_slug": r.get("report_slug", ""), "source": r.get("source", ""), "report": r.get("report", ""),
                      "year": r.get("report_year", ""), "period": r.get("data_period", ""), "value": _num(x["total"] if r is ra else y["total"]),
                      "report_named": bool(r.get("report_named"))}
    return {"metric": "spend totals", "band": band, "segment": ra.get("segment", ""), "statistic": "", "unit": "percent",
            "kind": "break", "break": True, "threshold": STACK_BREAK_POINTS, "delta": round(y["total"] - x["total"], 4),
            "size": round(abs(y["total"] - x["total"]), 4), "directional": False, "from": ends(ra), "to": ends(rb), "line": line}


def _newest_edition_pair(series_rows: list[dict], a: dict, b: dict):
    """The within-report pair covers one edition's own history; when the series' NEWEST edition (by _edition_order)
    is a different report and prints a later data period for the same line, it must not be dropped. Returns
    (most recent earlier point, newest edition's latest point), or None. Both shifts are emitted, each labelled."""
    newest = max(series_rows, key=_edition_order)
    slug = newest.get("report_slug") or newest["report"]
    if slug in {a.get("report_slug") or a["report"], b.get("report_slug") or b["report"]}:
        return None
    same = [r for r in series_rows if (r.get("report_slug") or r["report"]) == slug and period_year(r["data_period"]) > 0]
    if not same:
        return None
    n = max(same, key=lambda r: period_year(r["data_period"]))
    prior = [r for r in series_rows if (r.get("report_slug") or r["report"]) != slug
             and 0 < period_year(r["data_period"]) < period_year(n["data_period"])]
    if not prior:
        return None
    # a prior point measurably under MIN_SHIFT_SPAN_MONTHS before the newest point is no endpoint; where several qualify,
    # the one closest to 12 months back wins (9 to 15 counts), else the most recent
    prior = [r for r in prior if (span_months(r, n) is None or span_months(r, n) >= MIN_SHIFT_SPAN_MONTHS)]
    if not prior:
        return None
    about = [r for r in prior if span_months(r, n) is not None
             and YEAR_BACK_MIN_MONTHS <= span_months(r, n) <= YEAR_BACK_MAX_MONTHS]
    if about:
        return min(about, key=lambda r: (abs(span_months(r, n) - 12), span_months(r, n))), n
    p = max(prior, key=lambda r: (period_year(r["data_period"]), _edition_order(r)))
    return p, n


def shift_level(r: dict) -> str:
    """The pulse level of a figure row (SV4): its standard view's level, else the level of its stored statistic read
    through the same normalizer the standard view uses. "" for a statistic with no level (a target, "other")."""
    from . import standard_slices as ss, standard_view as sv
    lv = (r.get("std") or {}).get("level")
    return lv if lv else ss.level_for(sv.normalize_statistic(r.get("statistic")))


_DIVERGENT_LEVELS = ("strong", "weak")


def _stat_words(statistic: str) -> str:
    return " ".join(str(statistic or "").replace("_", " ").split()) or "the other statistic"


def divergence_shifts(shifts: list[dict]) -> list[dict]:
    """One computed divergence line per series, metric, band and pair of periods in which the typical level (median or
    mean) and the strong or weak level (top or bottom quartile) moved in OPPOSITE directions, both above the metric's
    shift threshold ("Median rose 4 points while top quartile fell 3 (High Alpha, Q2 2025 to Q2 2026)"). Pairing is
    always one level to the same level: both lines come from compute_shifts, which never pairs across statistics. The
    typical line it replaces is marked `covered_by_divergence` (rank_shifts prints the divergence line in its place
    unless the question asked for the other levels), so the answer is not longer. The line is code, never a model sentence."""
    groups: dict[tuple, list[dict]] = {}
    for sh in shifts:
        if sh.get("level") not in ("typical",) + _DIVERGENT_LEVELS or sh.get("divergence"):
            continue
        k = (sh.get("series", ""), name_key(sh["metric"]) or _lc(sh["metric"]), _band_key(sh["band"]), _seg_key(sh.get("segment") or ""),
             sh["from"].get("report_slug", ""), sh["to"].get("report_slug", ""), str(sh["from"].get("period", "")),
             str(sh["to"].get("period", "")), bool(sh.get("directional")), sh.get("kind"))
        groups.setdefault(k, []).append(sh)
    out: list[dict] = []
    for grp in groups.values():
        typ = [x for x in grp if x["level"] == "typical" and not x.get("covered_by_divergence")]
        if not typ:
            continue
        t = sorted(typ, key=lambda x: (_lc(x["statistic"]) != "median", -(x.get("size") or 0)))[0]
        opp = [x for x in grp if x["level"] in _DIVERGENT_LEVELS and (x["delta"] > 0) != (t["delta"] > 0)
               and x["delta"] and t["delta"]]
        if not opp:
            continue
        o = max(opp, key=lambda x: (x.get("size") or 0) / (x.get("threshold") or 1))
        unit_txt = "points" if t["kind"] == "points" else "percent"
        d1, d2 = ("rose" if t["delta"] > 0 else "fell"), ("rose" if o["delta"] > 0 else "fell")
        a, b = t["from"], t["to"]
        seg = f", {t['segment']}" if (t.get("segment") or "").strip() else ""
        who = t.get("series") or b["source"]
        stat_t, stat_o = _stat_words(t.get("stat_std") or t["statistic"]), _stat_words(o.get("stat_std") or o["statistic"])
        line = (f"{t['metric']} at {t['band'] or 'no band'}{seg}: {stat_t} {d1} {_num(t['size'])} {unit_txt} while {stat_o} {d2} "
                f"{_num(o['size'])} {unit_txt} ({who}, {a.get('period', '')} to {b.get('period', '')}; from {a['value']} to {b['value']} "
                f"at {stat_t}, {o['from']['value']} to {o['to']['value']} at {stat_o}); "
                + ("different surveys, directional only" if t.get("directional") else f"one series: {who}")
                + "; derived from stored reports")
        t["covered_by_divergence"] = True
        div = {k: v for k, v in t.items() if k not in ("line", "covered_by_divergence")}
        div.update({"divergence": True, "line": line, "level": "typical", "other_level": o["level"], "other_statistic": o["statistic"]})
        out.append(div)
    return out


def _denom_slot(r: dict):
    """The denominator part of a pair key. A row whose printed denominator the slice map placed (std.denominator) is
    ("std", value); any other row keeps today's `_series_denom` (the formatting-and-synonym group). Two mapped rows pair
    only when their values match; a mapped and an unmapped row are reconciled by _merge_mapped_denominators."""
    d = (r.get("std") or {}).get("denominator")
    return ("std", d) if d else _series_denom(r)


_STD_PAIR_SLICES = ("cohort", "entity", "market", "pricing", "employees", "stage", "ownership", "ownership_detail", "deal_size", "ai_role", "rate_period", "motion",
                    "business_type")


def std_stamped(r: dict) -> bool:
    """A row the standard view resolved to a registry metric (std.metric). Only these pair by the standard key."""
    return bool((r.get("std") or {}).get("metric"))


_SEG_TAG_DIMS = ("entity", "market", "pricing", "employees", "stage", "ownership", "ownership_detail", "deal_size", "ai_role", "motion", "business_type")


def key_segment(r: dict, any_slice: bool) -> str:
    """The segment part of a standard-view key (pair_key and _std_cell_key share it). A row carrying a slice tag (a
    cohort other than empty or "all", or entity, market, pricing, employees, stage, deal size, AI role) keeps its printed
    segment: ICONIQ's "Pacesetters" and "Others" share one cohort tag and are two figures, never one conflict. A row
    with no such tag keeps the older rule (the segment is dropped when only a rate period maps it, and "All" and blank
    are one), so a figure printed once blank and once as "All" still folds."""
    if segment_is_all(r.get("segment")):
        return ""
    std = r.get("std") or {}
    inherited = set(std.get("from_profile") or ())     # a report-profile tag is on every row: it never makes a row "tagged"
    tagged = (((std.get("cohort") or "") not in ("", "all") and "cohort" not in inherited)
              or any(std.get(k) for k in _SEG_TAG_DIMS if k not in inherited))
    if tagged or is_company_row(r) or not any_slice:
        return _seg_key(r.get("segment"))
    return ""


# Round 16: a department's spend printed as "Spend as % of revenue: Sales", "spend as % of revenue, Sales" or "spend: Sales" is one series
# whatever the edition's wording (Mostly Metrics words it three ways across four editions). The key is the department, not the printed
# name's word set, so the edition that drops "revenue" from the name still pairs. Only a name of the "spend ... : <department>" shape
# matches; every other name keeps the word-set key.
_DEPT_SPEND = re.compile(r"^\s*spend\b(?:\s+as\s+(?:a\s+)?(?:%|percent(?:age)?)\s+of\s+(?:total\s+)?revenue)?\s*[:,\-\u2013]\s*(.+?)\s*$", re.I)
_DEPT_WORDS = {"sales": "sales", "marketing": "marketing", "support": "support", "customer support": "support", "product": "product",
               "engineering": "engineering", "g&a": "ga", "ga": "ga", "general and administrative": "ga", "s&m": "sm",
               "sales and marketing": "sm", "r&d": "rd", "research and development": "rd"}


def dept_spend_key(name) -> str:
    """The department of a "spend ... : <department>" metric name (sales, marketing, support, product, engineering, ga, sm, rd), else ""."""
    m = _DEPT_SPEND.match(str(name or ""))
    if not m:
        return ""
    return _DEPT_WORDS.get(re.sub(r"\s+", " ", re.sub(r"[^a-z& ]", "", m.group(1).lower())).strip(), "")


def pair_key(r: dict) -> tuple:
    """The key two rows must share to be paired into one shift series (SV4).
    STAMPED (std.metric set): ("std", standard metric), the band printed (parsed: "$20-50M" and "$20M-$50M" are one), the
    band basis, the raw segment only when no slice maps it (and a single company's own name), the standard statistic,
    the denominator (the slice map's standard denominator when both rows carry one, else the denominator group), the unit, the basis group, then variant, form, rate period, cohort, entity, market, pricing,
    employees, stage, deal size and AI role. A report that RENAMES a metric between editions still pairs, because the
    key reads the standard metric, never the printed name.
    UNSTAMPED: today's key, the printed name's word set (name_key), unchanged.
    A stamped row never pairs with an unstamped one (the first element differs). Positions 0..8 keep the layout
    _single_edition_reason reads; the standard dimensions follow at 9+."""
    band = _band_key(r["band"])
    if not std_stamped(r):
        dept = dept_spend_key(r.get("metric"))
        return ((("dept_spend", dept) if dept else (name_key(r["metric"]) or frozenset({_lc(r["metric"])}))), band, bool(r.get("band_context")),
                _basis_key(r["band_basis"]),
                _seg_key(r["segment"]), _lc(r["statistic"]), _denom_slot(r), _unit_key(unit_of(r)),
                r.get("basis_group") or "")
    std = r["std"]
    sl = tuple(std.get(k) or "" for k in _STD_PAIR_SLICES)
    # a single company pairs only with itself; any other row keeps its raw segment only when no slice maps it
    seg = key_segment(r, any(sl))
    return (("std", std["metric"]), band, bool(r.get("band_context")), _basis_key(r["band_basis"]), seg,
            _lc(stat_of(r)), _denom_slot(r), _unit_key(unit_of(r)), r.get("basis_group") or "",
            std.get("variant") or "", std.get("form") or "") + sl


def _merge_mapped_denominators(groups: dict) -> dict:
    """SV4.1. pair_key puts a mapped row (std.denominator) and an unmapped row in different groups. This puts them back
    together exactly where today's rule would have paired them, so a PARTIAL map never removes a pair that computes today:
    an unmapped group whose denominator group equals the group of some mapped row's printed denominator, with every other
    key part equal, joins that mapped group. Two mapped groups with different standard denominators never merge. When
    more than one mapped group could take it, the one holding the most rows wins (then the lowest key text), so the
    outcome never depends on dict order. Returns the groups unchanged when nothing is mapped."""
    mapped = [k for k in groups if isinstance(k[6], tuple)]
    if not mapped:
        return groups

    def rest(k):
        return k[:6] + k[7:]
    out = {k: {s: list(v) for s, v in bs.items()} for k, bs in groups.items()}
    for uk in [k for k in groups if not isinstance(k[6], tuple)]:
        cands = []
        for mk in mapped:
            if rest(mk) != rest(uk):
                continue
            if any(_series_denom(r) == uk[6] for rows in groups[mk].values() for r in rows):
                cands.append(mk)
        if not cands:
            continue
        mk = min(cands, key=lambda k: (-sum(len(v) for v in out[k].values()), str(k)))
        for s, rows in out.pop(uk).items():
            out[mk].setdefault(s, []).extend(rows)
    return out


def denominator_blocked_pairs(rows: list[dict]) -> list[dict]:
    """Pairs of figures from two reports of one publisher series that match on everything but the denominator (after the
    slice map's standard denominators and the old group rule have both had their say). Read-only audit helper (SV4.1):
    each item is {metric, series, report_a, report_b, denominator_a, denominator_b, group_a, group_b}, one per pair of
    figures, with the earlier report first. Classification of these strings into the `denominator` dimension is done from
    this list."""
    groups: dict[tuple, dict[str, list[dict]]] = {}
    for r in rows:
        if r.get("match") not in ("exact", "adjacent_band") or r.get("other_basis") or r.get("value_num") is None:
            continue
        groups.setdefault(pair_key(r), {}).setdefault(_lc(r.get("series") or r["source"]), []).append(r)
    groups = _merge_mapped_denominators(groups)
    by_rest: dict[tuple, list[tuple]] = {}
    for k in groups:
        by_rest.setdefault(k[:6] + k[7:], []).append(k)
    out: list[dict] = []
    for keys in by_rest.values():
        for i, ka in enumerate(keys):
            for kb in keys[i + 1:]:
                for ser in set(groups[ka]) & set(groups[kb]):
                    for a in groups[ka][ser]:
                        for b in groups[kb][ser]:
                            if (a.get("report_slug") or a["report"]) == (b.get("report_slug") or b["report"]):
                                continue
                            a, b = sorted((a, b), key=lambda r: (_year_num(r["report_year"]), period_year(r["data_period"])))
                            out.append({"metric": b["metric"], "series": a.get("series") or a["source"],
                                        "report_a": a.get("report_slug") or a["report"], "report_b": b.get("report_slug") or b["report"],
                                        "denominator_a": a.get("denominator") or "", "denominator_b": b.get("denominator") or "",
                                        "group_a": denominator_group(a.get("denominator"))[0],
                                        "group_b": denominator_group(b.get("denominator"))[0]})
    return out


_DEPT_PRETTY = {"sm": "S&M", "ga": "G&A", "rd": "R&D"}
_N_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}


def _edition_name(r: dict) -> str:
    """"May 2026" for a report titled "... May 2026 edition"; else the report title or its year."""
    m = _MONTH_WORD.search(str(r.get("report") or ""))
    if m:
        return f"{m.group(1).capitalize()} {m.group(2)}"
    return str(r.get("report") or r.get("report_year") or "").strip()


def intermediate_guard(a: dict, b: dict, series_rows: list[dict], size: float, thr: float, kind: str) -> dict | None:
    """Round 16. A shift between two editions of one series, with one or more editions of the SAME series between them, whose whole move
    happens in the last step: the edition just before the newer endpoint sits within the shift threshold of the older end, AND the newer value
    lies outside the range of the earlier editions (round 19). That is one edition's break, not a trend, so the line is blocked and this
    record is written instead. None when the pair is not such a case.
    {series, source, report_slug, report, edition, period, value, metric, band, earlier: [{report_slug, period, value}], lo, hi, n, line}.
    Never states a cause."""
    sa, sb = a.get("report_slug"), b.get("report_slug")
    if not sa or not sb or sa == sb:
        return None
    # Round 19, item 2: a guard line states a typical figure only (median, mean, or a single printed value). A bottom-quartile 20% beside
    # a table that shows the report's median 37% read as the typical (turn 334). A quartile, decile, extreme or target series prints none.
    # (A series whose statistic is not printed, stored "other", still guards: its line names no statistic. Its pairs are not quartiles.)
    _st0 = stat_of(b)
    if statistic_rank(_st0) > 3 or statistic_rank(_st0) == 3 and _lc(_st0) != "other":
        return None
    # Editions are ordered by their own edition date (report year and month), not by the data period: a period such as "LTM to Jan-Feb
    # 2026 submission (about CY2025)" has no single end month that period_end_month reads correctly.
    eo = lambda r: _edition_order(r)[:2]
    ea, eb = eo(a), eo(b)
    if ea[0] <= 0 or eb[0] <= 0:
        return None
    by_rep: dict[str, dict] = {}
    for r in series_rows:
        slug = r.get("report_slug")
        if not slug or slug == sb or eo(r)[0] <= 0 or eo(r) >= eb or r.get("value_num") is None:
            continue
        cur = by_rep.get(slug)
        if cur is None or _edition_order(r) > _edition_order(cur):
            by_rep[slug] = r
    between = [r for slug, r in by_rep.items() if slug != sa and ea < eo(r) < eb]
    if not between:
        return None
    prior = max(between, key=_edition_order)
    d = abs(prior["value_num"] - a["value_num"])
    gap = (d / abs(a["value_num"]) * 100 if a["value_num"] else float("inf")) if kind == "relative" else d
    if gap > thr:
        return None                   # the move began before the last step: a real change over several editions
    earlier = sorted(by_rep.values(), key=_edition_order)
    vals = [r["value_num"] for r in earlier]
    lo, hi = min(vals), max(vals)
    # Round 19 (Brian's call): a guard also needs the newest value OUTSIDE the earlier editions' range. A newest figure inside it (23%
    # against 17% to 28%) shows no break from what the series already printed, so no guard line is written for it.
    if lo <= b["value_num"] <= hi:
        return None
    fmt = lambda x: _num(x) + ("%" if _is_percent(b["unit"]) else ("x" if str(b["unit"]).strip().lower() == "x" else (f" {b['unit']}" if b["unit"] else "")))
    dept = dept_spend_key(b.get("metric"))
    # Round 18, item 5: the metric is named as the composed sentences name it (the K11 prose map: "CAC payback", not "CAC Payback"), and
    # the band is spelled as they spell it ("$25-50M", not "$25M-$50M").
    from . import figure_tokens as _ft, table_render as _tr
    label = f"{_DEPT_PRETTY.get(dept, dept)} spend" if dept else (_ft.metric_prose(b) or str(b.get("metric") or "").strip())
    band_txt = _tr.band_display(b.get("band") or "") or "no band"
    n = len(earlier)
    nw = _N_WORDS.get(n, str(n))
    src = str(b.get("series") or b.get("source") or "")
    poss = src + ("'" if src.endswith("s") else "'s")
    rng = fmt(lo) if lo == hi else f"{fmt(lo)} to {fmt(hi)}"
    st = _lc(stat_of(b))
    st = {"average": "mean", "avg": "mean", "p50": "median", "50th percentile": "median", "50th": "median"}.get(st, st)
    if st in ("median", "mean"):
        # round 19, item 2: the line names its statistic ("a median of 23% ... against medians of 17% to 28%")
        now_txt = f"a {st} of {fmt(b['value_num'])}"
        then_txt = f"a {st} of {rng}" if lo == hi else f"{st}s of {rng}"
    else:
        now_txt, then_txt = fmt(b["value_num"]), rng
    line = (f"{poss} {_edition_name(b)} edition prints {now_txt} for {label} at {band_txt}, "
            f"against {then_txt} in its {nw} earlier edition{'s' if n != 1 else ''}.")
    return {"series": src, "source": b.get("source", ""), "report_slug": sb, "report": b.get("report", ""), "edition": _edition_name(b),
            "report_year": b.get("report_year", ""), "report_named": bool(b.get("report_named")),
            "period": b["data_period"], "value": b["value"], "metric": b["metric"], "band": b["band"], "segment": b.get("segment", ""),
            "earlier": [{"report_slug": r.get("report_slug", ""), "period": r["data_period"], "value": r["value"],
                         "figure_key": r.get("figure_key", "")} for r in earlier],
            "lo": lo, "hi": hi, "n": n, "figure_key": b.get("figure_key", ""), "page": b.get("page", ""), "statistic": st, "line": line}


def compute_shifts(rows: list[dict], rules: dict | None = None, stack_rows: list[dict] | None = None) -> dict:
    """Denominators pair by `denominator_group` (formatting and one explicit synonym), not by raw string; a pair
    spanning two raw strings prints both on the line. {shifts, suppressed, skipped, unpaired}. `unpaired` counts, by short reason, every candidate that
    produced no line ("single edition", "same data period", "not an exact or adjacent-band figure", ...).
    WINDOW (Phase 3a): a row tagged `shift_window` = (kept_from, anchor) (the part's recency window, set by
    benchmark_prestep._shift_notes) is paired by `_windowed_series`: the newer endpoint inside the window, the older
    about a year back (`year_back_older`), a cross-publisher pair with both endpoints inside the window. Rows with no
    tag (history asked, a named year, all editions) keep the earliest-to-latest spans below.
    A figure the report prints against no size band (a public index, "top 10") is its own series: it
    pairs only with the same index in another edition. `rows` come from an all-editions, recent-window lookup.
    shifts: largest first, each {metric, band, statistic, unit, kind, threshold, delta, size, from, to,
    directional, line}. A change inside one publisher's series is preferred: one report's own history (earliest to
    latest period of the newest edition that prints two or more), AND, when the series' newest edition (by
    _edition_order) is a different report with a later data period, a second line from the most recent prior point
    to that newest point (_newest_edition_pair; the newest edition is never silently dropped); otherwise earliest to
    newest edition in the window. A pair across publishers is used only when no publisher has two editions, and is
    labelled directional. A cell that holds different values inside one report is skipped and named in
    `skipped`. A republisher's row is one series with the source it cites (row["series"]).
    `stack_rows` (load_stack_rows) lets a cross-edition pair of one spend chart's lines be judged against the chart's
    summed total (stack_break): a total that moved more than STACK_BREAK_POINTS between consecutive editions blocks
    every line of that chart across the break, and `breaks` carries one code-rendered note per publisher and band."""
    rows = [r for r in rows if not is_long_run(r)]      # a multi-year scorecard is never an endpoint of a change
    skipped: list[str] = []
    break_shifts: dict[tuple, dict] = {}
    break_warnings: list[str] = []
    totals = stack_totals(stack_rows) if stack_rows else []
    unpaired: dict[str, int] = {}
    unpaired_groups: dict[str, list[str]] = {}

    def _why(reason: str, detail: str = "") -> None:
        unpaired[reason] = unpaired.get(reason, 0) + 1
        if detail:
            names = unpaired_groups.setdefault(reason, [])
            if detail not in names and len(names) < UNPAIRED_NAMES_PER_REASON:
                names.append(detail)

    ok: list[dict] = []
    for r in rows:
        if r["match"] not in ("exact", "adjacent_band"):
            _why("not an exact or adjacent-band figure")
            continue
        if r.get("other_basis"):
            _why("other basis")
            continue
        if r.get("value_num") is None:
            _why("value is not a plain number")
            continue
        if any(g.startswith("values differ within the report") for g in r["gaps"]):
            label = f"{r['metric']} at {r['band'] or 'no band'} in {_ends(r)}: the report prints different values for the same figure, so no shift was computed for it"
            if label not in skipped:
                skipped.append(label)
            continue
        if _lc(r.get("data_period")).startswith("change"):
            _why("a change figure, not a level")
            continue
        if is_estimate(r):
            est_label = f"{r['metric']} in {_ends(r)}: {r['data_period']} is an estimate, so it was not used as a shift endpoint"
            if est_label not in skipped:
                skipped.append(est_label)
            _why("endpoint is an estimate")
            continue
        ok.append(r)
    base = pair_key
    groups: dict[tuple, dict[str, list[dict]]] = {}
    for r in ok:
        groups.setdefault(base(r), {}).setdefault(_lc(r.get("series") or r["source"]), []).append(r)
    groups = _merge_mapped_denominators(groups)
    shifts: list[dict] = []
    big_moves: list[str] = []
    suppressed = 0
    guards: dict[tuple, dict] = {}
    ctx: dict = {"rows": []}

    def _emit(a: dict, b: dict, directional: bool, within_report: bool = False, newest: bool = False) -> None:
        nonlocal suppressed
        sm = span_months(a, b)
        if sm is not None and sm < MIN_SHIFT_SPAN_MONTHS:
            _why(SPAN_UNDER_REASON, f"{b['metric']} at {b['band'] or 'no band'}: {_ends(a)} to {_ends(b)} ({sm} months)")
            return
        thr, kind = shift_rule(b["unit"], b.get("canonical_metric", ""), rules)
        delta = b["value_num"] - a["value_num"]
        if kind == "relative":
            if not a["value_num"]:
                return
            size = abs(delta) / abs(a["value_num"]) * 100
        else:
            size = abs(delta)
        if size <= thr:
            suppressed += 1
            return
        if not within_report:
            g = intermediate_guard(a, b, ctx["rows"], size, thr, kind)
            if g:
                gk = (g["series"], g["report_slug"], g["metric"], g["band"], g["segment"])
                guards.setdefault(gk, g)
                _why("intermediate edition holds the older value", f"{b['metric']} at {b['band'] or 'no band'}: {_ends(a)} to {_ends(b)}")
                return
        unit = "percent" if _is_percent(b["unit"]) else (b["unit"] or "")
        unit_txt = "points" if kind == "points" else "percent"
        direction = "up" if delta > 0 else "down"
        v = lambda x: _num(x["value_num"]) + ("%" if _is_percent(x["unit"]) else (f" {x['unit']}" if x["unit"] else ""))
        sp = span_text(a, b)
        span = f", {sp}" if sp else ""
        _par = ", ".join(x for x in (_shift_stat_text(a, b), (b.get("segment") or "").strip()) if x)
        line = (f"{b['metric']} at {b['band'] or 'no band'}" + (f" ({_par})" if _par else "") + f": {direction} {_num(size)} "
                f"{unit_txt}, from {v(a)} ({_ends(a)}) to {v(b)} ({_ends(b)}){span}; "
                + ("different surveys, directional only" if directional else
                   ((f"one series: {a['series'] or a['source']}, {same_report_note(a, b)}" if _same_report_unproven(a, b)
                     else f"one series: {a['series'] or a['source']}, the same report's own history (same respondents and definition)")
                    if within_report else f"one series: {a['series'] or a['source']}"))
                + _basis_text_note(a, b)
                + "; derived from stored reports")
        yrs = max(period_year(b["data_period"]) - period_year(a["data_period"]), 1)
        large_pts = kind == "points" and size / yrs > SHIFT_OUTLIER_POINTS_PER_YEAR
        # Round 7: the same idea for a metric shifted by a relative size (months, ratios): a move over this share a year is large too,
        # so a CAC payback that went from 22 to 37 months in a quarter is checked like a growth rate that moved 20 points.
        large = large_pts or (kind == "relative" and size / yrs > SHIFT_LARGE_RELATIVE_PCT_PER_YEAR)
        if large_pts:
            big_moves.append(f"large move: {b['metric']} at {b['band'] or 'no band'}" + (f" ({_shift_stat_text(a, b)})" if _shift_stat_text(a, b) else "") + f", "
                             f"{_num(size)} points over {yrs} year{'s' if yrs != 1 else ''}, {_ends(a)} to {_ends(b)}; "
                             f"check the two endpoints measure the same thing")
        shifts.append({"metric": b["metric"], "band": b["band"], "segment": b["segment"], "statistic": b["statistic"], "unit": unit, "kind": kind,
                       "metric_from": a["metric"], "line_item_differs": _lc(a["metric"]) != _lc(b["metric"]),
                       "threshold": thr, "delta": round(delta, 4), "size": round(size, 4), "directional": directional,
                       "from": {"report_slug": a.get("report_slug", ""), "source": a["source"], "report": a["report"], "year": a["report_year"], "period": a["data_period"],
                                "value": a["value"], "report_named": bool(a.get("report_named")),
                                "figure_key": a.get("figure_key", ""), "page": a.get("page", "")},
                       "to": {"report_slug": b.get("report_slug", ""), "source": b["source"], "report": b["report"], "year": b["report_year"], "period": b["data_period"],
                              "value": b["value"], "report_named": bool(b.get("report_named")),
                              "figure_key": b.get("figure_key", ""), "page": b.get("page", "")},
                       "newest_edition": newest, "line": line, "_norm": size / thr, "large_move": large,
                       "pop_std": {d_: (b.get("std") or {}).get(d_, "") for d_ in SELECT_DIMS},
                       "basis": denominator_basis(str(b.get("denominator") or ""), str(b.get("metric") or "")),
                       "line_item": expense_line_of(str(b.get("metric") or ""), str(b.get("denominator") or ""), str(b.get("unit") or "")),
                       "level": shift_level(b), "series": a.get("series") or a["source"], "stat_std": stat_of(b),
                       "ai_role": (b.get("std") or {}).get("ai_role", ""), "short": b.get("short_name", ""),
                       "canonical": (b.get("std") or {}).get("metric") or b.get("canonical_metric", "")})

    def _cross(a: dict, b: dict, series_rows: list[dict], newest: bool = False) -> tuple[bool, bool]:
        """Pair two editions of one series, judged against the chart-total guard. Returns (made, tried)."""
        made_, tried_ = False, False
        sb = stack_break(a, b, totals) if (stack_rows is not None) else {"state": "none"}
        if sb["state"] == "unknown":
            w = (f"break check not possible: {a['source']} {a['metric']} at {a['band'] or 'no band'}, {_ends(a)} to {_ends(b)}: "
                 f"a summed stack total could not be built for one of the two editions (a function line is missing), so the pair was allowed")
            if w not in break_warnings:
                break_warnings.append(w)
        if sb["state"] == "break":
            for brk in sb["breaks"]:
                bk = (_stack_series_key(a)[:2], brk[0]["report_slug"], brk[1]["report_slug"])
                if bk not in break_shifts:
                    break_shifts[bk] = _break_shift(brk, a.get("series") or a["source"], a["band"], a.get("denominator", ""))
                    skipped.append("chart total moved between editions, no line paired across them: " + break_shifts[bk]["line"].rsplit("; derived", 1)[0])
            _why("chart total moved between editions", f"{a.get('series') or a['source']} {a['metric']} at {a['band'] or 'no band'}")
            tried_ = True
            # a newer side with two or more editions still pairs inside itself; a lone newest edition prints no shift
            after = [r2 for r2 in series_rows if (r2.get("report_slug") or "") in set(sb["after"])]
            per_rep: dict[str, dict] = {}
            for r2 in after:
                cur2 = per_rep.get(r2.get("report_slug") or "")
                if cur2 is None or period_year(r2["data_period"]) > period_year(cur2["data_period"]):
                    per_rep[r2.get("report_slug") or ""] = r2
            if len(per_rep) >= 2:
                pair = sorted(per_rep.values(), key=_edition_order)
                a2, b2 = pair[0], pair[-1]
                if period_year(b2["data_period"]) > period_year(a2["data_period"]) or period_year(b2["data_period"]) <= 0:
                    made_ = True
                    _emit(a2, b2, False)
            return made_, tried_
        _emit(a, b, False, newest=newest)
        return True, False

    def _windowed_series(series_rows: list[dict], win) -> tuple[bool, bool]:
        """One publisher's series under a recency window: the newer endpoint is the series' latest point inside the
        window; the older is the point about a year before it (year_back_older), from the same report first, then from
        another edition. Returns (made, tried)."""
        inwin = [r for r in series_rows if in_shift_window(r, win) and period_end_month(r.get("data_period")) is not None]
        if not inwin:
            _why("endpoint outside the recency window")
            return False, True
        n = max(inwin, key=lambda r: (period_end_month(r["data_period"]), _edition_order(r)))
        nslug = n.get("report_slug") or n["report"]
        nm = period_end_month(n["data_period"])
        same = [r for r in series_rows if (r.get("report_slug") or r["report"]) == nslug]
        older = year_back_older(n, same)
        if older is not None:
            newest = (max(series_rows, key=_edition_order).get("report_slug") or max(series_rows, key=_edition_order)["report"]) == nslug
            _emit(older, n, False, within_report=True, newest=newest)
            return True, False
        others = [r for r in series_rows if (r.get("report_slug") or r["report"]) != nslug]
        older = year_back_older(n, others)
        if older is not None:
            newest = (max(series_rows, key=_edition_order).get("report_slug") or max(series_rows, key=_edition_order)["report"]) == nslug
            return _cross(older, n, series_rows, newest=newest)
        earlier = [r for r in series_rows if (period_end_month(r["data_period"]) or nm) < nm]
        if earlier and all((span_months(r, n) is not None and span_months(r, n) < MIN_SHIFT_SPAN_MONTHS) for r in earlier):
            _why(SPAN_UNDER_REASON, f"{n['metric']} at {n['band'] or 'no band'}: only points under {MIN_SHIFT_SPAN_MONTHS} months before {_ends(n)}")
        elif earlier:
            _why("no point within 3 years")
        elif any(period_end_month(r["data_period"]) == nm and r is not n for r in series_rows):
            _why("same data period in both editions")
        else:
            return False, False        # one point only: the single-edition reason below names it
        return False, True

    for key, by_series in groups.items():
        made = False
        tried = False
        win = next((r["shift_window"] for v in by_series.values() for r in v if r.get("shift_window")), None)
        for series_rows in by_series.values():
            ctx["rows"] = series_rows
            if win:
                m, t = _windowed_series(series_rows, win)
                made, tried = made or m, tried or t
                continue
            within = _within_report_pair(series_rows)
            if within is not None:
                a, b = within
                made = True
                _emit(a, b, False, within_report=True)
                nb = _newest_edition_pair(series_rows, a, b)
                if nb is not None:
                    _emit(nb[0], nb[1], False, newest=True)
                continue
            by_ed: dict[int, dict] = {}
            for r in series_rows:
                y = _year_num(r["report_year"])
                if y <= 0:
                    continue
                cur = by_ed.get(y)
                if (cur is None or period_year(r["data_period"]) > period_year(cur["data_period"])
                        or (period_year(r["data_period"]) == period_year(cur["data_period"]) and _edition_order(r) > _edition_order(cur))):
                    by_ed[y] = r        # two editions in one year with the same data year: the later edition
            if len(by_ed) < 2:
                continue
            ys = sorted(by_ed)
            a, b = by_ed[ys[0]], by_ed[ys[-1]]
            ya, yb = period_year(a["data_period"]), period_year(b["data_period"])
            if ya > 0 and yb > 0 and yb <= ya:
                _why("same data period in both editions")
                tried = True
                continue          # the same data period printed twice is not a change
            m, t = _cross(a, b, series_rows)
            made, tried = made or m, tried or t
        if not made and len(by_series) >= 2:
            if win:
                pts = []
                for v in by_series.values():
                    iw = [r for r in v if in_shift_window(r, win) and period_end_month(r.get("data_period")) is not None]
                    if iw:
                        pts.append(max(iw, key=lambda r: (period_end_month(r["data_period"]), _edition_order(r))))
                if len(pts) >= 2:
                    b = max(pts, key=lambda r: (period_end_month(r["data_period"]), _edition_order(r)))
                    a = year_back_older(b, [r for r in pts if r is not b])
                    if a is not None:
                        _emit(a, b, True)
                    else:
                        _why("same data period in both editions")
                else:
                    _why("endpoint outside the recency window")
                continue
            newest = sorted((max(v, key=lambda x: (period_year(x["data_period"]), _year_num(x["report_year"])))
                             for v in by_series.values()),
                            key=lambda x: (period_year(x["data_period"]), _year_num(x["report_year"])))
            a, b = newest[-2], newest[-1]
            if period_year(a["data_period"]) < period_year(b["data_period"]):
                _emit(a, b, True)
            else:
                _why("same data period in both editions")
        elif not made and not tried:
            _why(*_single_edition_reason(key, by_series, groups))
    shifts.extend(divergence_shifts(shifts))
    shifts.sort(key=lambda s: (-s["_norm"], s["line"]))
    for s in shifts:
        s.pop("_norm", None)
    outliers = _endpoint_outliers(shifts, ok, rules) + big_moves
    outliers = outliers + break_warnings
    return {"shifts": shifts, "suppressed": suppressed, "skipped": skipped, "unpaired": unpaired, "outliers": outliers,
            "unpaired_groups": unpaired_groups, "breaks": list(break_shifts.values()), "guards": list(guards.values())}


QUARTILE_ASK = re.compile(r"quartile|percentile|\bp\s?(?:10|25|75|90)\b|top\s+(?:25|10|decile)|bottom\s+(?:25|10)|upper\s+(?:half|quartile)|lower\s+quartile", re.I)
_QUARTILE_STATS = re.compile(r"^(?:p\s?\d{1,2}|top[\s_-]?quartile|bottom[\s_-]?quartile|(?:upper|lower)[\s_-]?quartile|q[13]|top[\s_-]?decile|bottom[\s_-]?decile)$")
_GENERIC_SEG = {"", "all", "overall", "total", "top 10", "all companies"}


def is_quartile_stat(statistic) -> bool:
    return bool(_QUARTILE_STATS.match(_lc(statistic).strip()))


def _stat_rank(statistic, best: bool = False) -> int:
    t = _lc(statistic)
    if best and (is_quartile_stat(t) or re.search(r"\btargets?\b", t)):
        return -1
    return 0 if t == "median" else (1 if t in ("mean", "average", "avg") else 2)


def shift_tier(sh: dict, asked_band: str = "", asked_segment: str = "", text: str = "") -> int:
    """1 = the headline series for the asked metric: no segment (or an index/overall one, or the segment asked) and a band
    that is the asked size, no band, or unreadable. 2 = a segment or cohort the question names. 3 = any other cohort."""
    seg = _seg_key(sh.get("segment") or "")
    band = sh.get("band") or ""
    asked_seg = _seg_key(asked_segment or "")
    seg_generic = (not seg) or seg in _GENERIC_SEG or seg == "all"
    seg_asked = bool(asked_seg) and (seg == asked_seg or asked_seg in seg)
    band_ok = (not band) or parse_band(band) is None or (bool(asked_band) and _bands_overlap(band, asked_band)) or not asked_band
    if (seg_generic or seg_asked) and band_ok:
        return 1
    t = _lc(text)
    named = (bool(seg) and seg in t) or (bool(band) and _lc(band) in t)
    return 2 if named else 3


# --- ranking questions (round 4, 2026-12-13, turn 205) -----------------------------------------------------------------
# "Which of those lines is growing fastest?" asks for an ORDER. The answer opens by ranking the computed changes: the line
# moving most first, then the others, each with its size, span, report and basis. Detection is by rule, no model call.
_RANK_WHICH = re.compile(r"\b(?:which|what)\b", re.I)
_RANK_SUPER = re.compile(r"\b(?:fastest|quickest|most|biggest|largest|greatest|top)\b", re.I)
_RANK_UP = re.compile(r"\b(?:grow(?:ing|s|th)?|grew|ris(?:e|es|ing)|rose|increas\w*|climb\w*|expand\w*|accelerat\w*)\b", re.I)
_RANK_DOWN = re.compile(r"\b(?:fall(?:s|ing)?|fell|declin\w*|drop\w*|shrink\w*|shrank|decreas\w*|contract\w*)\b", re.I)
_RANK_ANY = re.compile(r"\b(?:chang\w*|mov(?:e|es|ing|ed)|shift\w*)\b", re.I)
_RANK_THINGS = re.compile(r"\b(?:lines?|items?|categor(?:y|ies)|functions?|expenses?|metrics?|segments?|ones?|those|these|spend)\b", re.I)


def ranking_intent(text, need_things: bool = True) -> str:
    """"up" (growing, rising), "down" (falling, shrinking), "abs" (changing or moving most) or "" when the text is not a
    which-line-moves-most question. Needs a which/what, a superlative, a change verb and a word for the things ranked."""
    t = str(text or "")
    if not (_RANK_WHICH.search(t) and _RANK_SUPER.search(t)):
        return ""
    if need_things and not (_RANK_THINGS.search(t) or len(set(_family_tokens(t)[0]) - {"opex"}) >= 2):
        return ""
    if _RANK_DOWN.search(t) and not _RANK_UP.search(t):
        return "down"
    if _RANK_UP.search(t):
        return "up"
    if _RANK_ANY.search(t):
        return "abs"
    return ""


_LINE_LABELS = {"sm": "S&M", "rd": "R&D", "ga": "G&A", "cs": "Customer success", "opex": "Total opex", "sales": "Sales", "mkt": "Marketing"}


def shift_line_key(sh: dict) -> str:
    """The expense line a computed shift is about ("sm", "rd", ...), else the metric's own name key. Older stored shifts have no
    line_item; it is read from the metric name."""
    k = sh.get("line_item") or expense_line_of(str(sh.get("metric") or ""), "", "percent")
    return k or _lc(sh.get("metric") or "")


def shift_line_label(sh: dict) -> str:
    return _LINE_LABELS.get(shift_line_key(sh)) or str(sh.get("metric") or "").strip()


def shift_delta(sh: dict) -> float:
    """The signed change of a computed shift: new minus old in the shift's own unit (points) or percent."""
    try:
        return float(sh["delta"])
    except (KeyError, TypeError, ValueError):
        pass
    def v(e):
        try:
            return float(re.sub(r"[^\d.\-]", "", str((sh.get(e) or {}).get("value", ""))))
        except ValueError:
            return None
    a, b = v("from"), v("to")
    if a is not None and b is not None:
        d = b - a
        if sh.get("kind") == "relative" and a:
            return d / abs(a) * 100
        return d
    m = re.search(r"\b(up|down)\s+([\d.]+)", str(sh.get("line") or ""))
    if m:
        return (1 if m.group(1) == "up" else -1) * float(m.group(2))
    return 0.0


def rank_by_intent(shifts: list[dict], intent: str) -> list[dict]:
    """One computed shift per line (the first in the incoming order, which rank_shifts already chose), ordered for the
    question: "up" largest rise first, rising lines before falling ones; "down" largest fall first; "abs" largest move first.
    Nothing is recomputed. A divergence line (a summary of two levels) is not a line."""
    best: dict[str, dict] = {}
    for sh in shifts or []:
        if sh.get("divergence"):
            continue
        best.setdefault(shift_line_key(sh), sh)
    pool = list(best.values())
    if intent == "down":
        pool.sort(key=shift_delta)
    elif intent == "abs":
        pool.sort(key=lambda x: -abs(shift_delta(x)))
    else:
        pool.sort(key=lambda x: -shift_delta(x))
    return pool


def rank_shifts(shifts: list[dict], cap: int, asked_band: str = "", asked_segment: str = "", text: str = "",
                quartile_asked: bool = False, best: bool = False, wants: dict | None = None,
                levels_asked: set | None = None) -> tuple[list[dict], dict]:
    """(the shifts to print, in the order to print them, and a note dict). The CODE chooses and orders; the model
    prints the first four of the list (the system inserts them; six when lines carried from the earlier answer are merged). Order: tier (headline series, then a named cohort, then other cohorts), median
    before mean before other, then size. A bottom or top quartile shift is left out unless the question asked for a
    quartile. The best shift of each different metric comes before a second one of the same metric, so a spend line
    cannot push the headcount line off the list. EXCEPTION, the newest edition: a line flagged newest_edition (the
    series' newest edition paired with its most recent prior point) sorts ahead of older-only lines of the same tier and
    statistic and counts as its own family, so the newest figure is never the second line of a family that the cap
    cuts (ask_questions id 95: Employees 131 to 99 sat behind 225 to 131 and three other families). The cap itself
    is unchanged; the lowest-ranked older-only line gives way. Returns note {"quartile_left_out": n}."""
    # SV4 per-level shifts: every pair is one level to the same level. The typical level prints as always. Another
    # level prints only when the question names it (levels_asked, or the older quartile/best cues); otherwise a
    # series whose typical and strong (or weak) level moved in opposite directions prints ONE computed divergence line
    # in place of its typical line (divergence_shifts), so the answer is not longer.
    other_asked = bool(quartile_asked or best or levels_asked)
    pool, quart = [], 0
    for sh in shifts:
        if other_asked and sh.get("divergence"):
            continue        # the question asked for the levels themselves: print those lines, not a summary of them
        if not other_asked and sh.get("covered_by_divergence"):
            continue        # its divergence line prints in its place
        lvl = sh.get("level") or ""
        if levels_asked and lvl in ("elite", "strong", "weak", "lagging") and lvl not in levels_asked and not (quartile_asked or best):
            quart += 1
            continue
        if is_quartile_stat(sh.get("statistic")) and not (quartile_asked or best or levels_asked) and not sh.get("divergence"):
            quart += 1
            continue
        pool.append(sh)
    # Statistic intent, the same rule the tables use (apply_statistic_intent; shifts carry `statistic` at the top
    # level, so no adapter is needed): a plain or typical question keeps median, mean and single-value shifts and leaves
    # out "other", min/max and target ones WHEN a central shift exists. All kinds, margins included.
    stat_gone = 0
    if wants is not None:
        pool, stat_gone = apply_statistic_intent(pool, wants)
    # A line that reaches the newest edition of its series (_newest_edition_pair) sorts ahead of an older-only line of the
    # same tier and statistic, and is its own family, so the history line of the same metric cannot push it into `rest`.
    ordered = sorted(pool, key=lambda sh: (shift_tier(sh, asked_band, asked_segment, text), _stat_rank(sh.get("statistic"), best),
                                           0 if sh.get("newest_edition") else 1,
                                           -(sh.get("size") or 0) / (sh.get("threshold") or 1), sh["line"]))
    seen: set = set()
    first, rest = [], []
    for sh in ordered:
        # One family per expense line ("Sales and Marketing Expenses % of Revenue" and "S&M expense" are both S&M), so
        # two spend lines cannot push the headcount or margin line off the printed list.
        line_item = expense_line_of(sh["metric"], "", "percent") if sh.get("unit") == "percent" else ""
        fam = ("expense", line_item) if line_item else (name_key(sh["metric"]) or frozenset({_lc(sh["metric"])}))
        if sh.get("newest_edition"):
            fam = ("newest", fam)
        if sh.get("level") in ("strong", "weak", "elite", "lagging"):
            fam = ("level", sh["level"], fam)
        (rest if fam in seen else first).append(sh)
        seen.add(fam)
    return (first + rest)[:cap], {"quartile_left_out": quart, "stat_left_out": stat_gone,
                                  "over_cap": max(len(first) + len(rest) - cap, 0)}


# --- find_figures --------------------------------------------------------------

_FTS_STOP = {"the", "of", "and", "for", "a", "an", "in", "to", "per", "by", "rate", "ratio", "metric"}


def apply_report_overrides(lib, rows: list[dict]) -> None:
    """Sets source/report/report_year on stored figure rows to what the admin edited on the report's
    edit page (benchmark_reports.*_override). The stored rows stay as the CSV printed them; this is
    applied on read, so a reload of the zip can never undo an edit."""
    reports = {r["report_slug"]: r for r in lib.list_benchmark_reports()}
    for row in rows:
        rep = reports.get(row.get("report_slug"))
        if not rep:
            continue
        row["sample_note"] = rep.get("sample_note") or ""    # shown in the "About these reports" block; never in a figure cell
        row["short_name"] = rep.get("short_name") or ""      # a chart row label only; never a citation
        if rep["source_override"] or rep["report_override"] or rep["year_override"] or rep["series_override"]:
            row["source"], row["report"], row["report_year"] = rep["source"], rep["report"], rep["report_year"]
            row["series_override"] = rep["series_override"]  # read by _family; never shown
            row["report_named"] = bool((rep["report_override"] or "").strip())  # read by report_cite_*; never shown


def _fts_metric_rows(lib, text: str, cap: int = 400) -> list[dict]:
    toks = [t for t in re.findall(r"[a-z0-9]+", _lc(text)) if len(t) > 2 and t not in _FTS_STOP]
    if not toks:
        return []
    q = "metric : (" + " AND ".join(f'"{t}"' for t in toks) + ")"
    try:
        rows = lib.conn.execute(
            """SELECT f.* FROM benchmark_figures_fts x JOIN benchmark_figures f ON f.id = x.rowid
               WHERE benchmark_figures_fts MATCH ? ORDER BY bm25(benchmark_figures_fts) LIMIT ?""",
            (q, cap)).fetchall()
    except Exception:
        return []
    return [dict(r) for r in rows]


def _row_out(r: dict, landings: dict, canonical: str, idx: dict | None = None) -> dict:
    land = landings.get(r["report_slug"], {"url": "", "how": "none"})
    out = {
        "series_override": r.get("series_override", ""),  # internal: read by _family, removed before find_figures returns
        "report_named": bool(r.get("report_named")),  # the report has an admin display name (provider + title + year)
        "figure_key": r["id"], "report_slug": r["report_slug"], "source": r["source"], "report": r["report"],
        "report_year": r["report_year"], "data_period": r["data_period"],
        "short_name": r.get("short_name") or "",        # the report's short chart name (chart row labels only)
        "sample_note": r.get("sample_note") or "",      # the report's own one-line sample description (apply_report_overrides sets it on the raw row)
        "band_basis": r["band_basis"], "band": r["band"], "segment": r["segment"],
        "metric": r["metric"], "canonical_metric": canonical, "denominator": r["denominator"],
        "statistic": r["statistic"], "value": r["value"], "value_num": r["value_num"],
        "unit": r["unit"], "n": r["n"], "page": r["page"],
        "read_from": r["read_from"], "note": r["note"],
        "link": land["url"], "link_note": "" if land["url"] else NO_LINK_NOTE,
        "match": "exact", "gaps": [],
        # Republished figures: the original a report cites as its source, the series a row belongs to
        # (a republisher's row counts as one series with the source it cites) and the republishers
        # whose identical cell was folded into this row.
        "cited_source": "", "series": r["source"], "also_printed_in": [],
        # SV3: raw labels of rows folded into this one by the standard-view dedupe (never printed).
        "also_printed_as": [],
    }
    if idx is not None:
        # Standard view (SV1): a read-time stamp, additive. Nothing reads it yet; the stored row's own
        # fields above are never changed by it.
        from .standard_view import standard_view
        out["std"] = standard_view(r, idx)
    return out


def _flag(row: dict, match: str, gap: str) -> None:
    row["gaps"].append(gap)
    if _MATCH_RANK[match] > _MATCH_RANK[row["match"]]:
        row["match"] = match


# --- statistic ranking (a preference, never a drop) ---------------------------------------
# A point lookup wants the median, then the mean, then a single printed value. Quartiles follow
# them; they move up (right behind the median) only when the question asks for a range or spread.
# Minimum and maximum come last unless the question asks for them. A lower-ranked statistic is
# what a row cap cuts first; nothing is removed because of its statistic.
_WANT_RANGE = re.compile(r"\b(?:ranges?|spread|quartiles?|interquartile|percentiles?|p25|p75|iqr)\b")
_WANT_EXTREME = re.compile(r"\b(?:min|max|minimum|maximum|lowest|highest|smallest|largest)\b")
# "Typical" is the default and needs no cue: median, then mean. A best-in-class cue moves top quartile, top decile and
# target rows to the front. When a typical cue is also present ("typical ... for a high performing company") it wins:
# the question asks what is normal, so nothing is pulled forward. Used by find_figures, pick_rows and the tables.
_WANT_BEST = re.compile(r"\b(?:good|strong|best|top|high[- ]performing|high[- ]performers?|top[- ]performers?|best[- ]in[- ]class|"
                        r"elite|leading|aim(?:ing)? for|targets?|to aspire)\b")
_WANT_TYPICAL = re.compile(r"\b(?:typical|typically|average|norm|normal|median|common|commonly|usual|usually)\b")


def statistic_wants(text: str) -> dict:
    low = _lc(text)
    hits = approved_hits(text)
    typical = bool(_WANT_TYPICAL.search(low)) or ("cue", "typical") in hits
    best_cue = bool(_WANT_BEST.search(low)) or ("cue", "best") in hits
    return {"range": bool(_WANT_RANGE.search(low)) or ("cue", "range") in hits,
            "extreme": bool(_WANT_EXTREME.search(low)) or ("cue", "extreme") in hits,
            "best": best_cue and not typical, "typical": typical}


def statistic_cue(text: str) -> str:
    """Which statistic cue won, for the admin row: "typical", "best", "typical over best" (both words present; typical
    wins, as it always has), or "" when neither."""
    low = _lc(text)
    hits = approved_hits(text)
    typical = bool(_WANT_TYPICAL.search(low)) or ("cue", "typical") in hits
    best = bool(_WANT_BEST.search(low)) or ("cue", "best") in hits
    return "typical over best" if typical and best else "typical" if typical else "best" if best else ""


_TOP_STAT = re.compile(r"^(?:top[\s_-]?quartile|upper[\s_-]?quartile|top[\s_-]?decile|p\s?(?:75|90)|q3|75th|90th)")


def statistic_rank(statistic, wants: dict | None = None) -> float:
    wants = wants or {}
    s = _lc(statistic)
    if wants.get("best") and (_TOP_STAT.match(s) or re.search(r"\btargets?\b", s)):
        return -1          # a best-in-class question leads with the top quartile, decile and target rows
    if s in ("median", "p50", "50th percentile", "50th"):
        return 0
    if s in ("mean", "average", "avg"):
        return 1
    if s in ("min", "minimum", "max", "maximum", "lowest", "highest"):
        return 2.5 if wants.get("extreme") else 5
    if re.match(r"^(p\d+|\d+(st|nd|rd|th)( percentile)?|q[1-4]|(top|bottom|upper|lower) quartile|top_quartile|bottom_quartile)", s):
        return 1.5 if wants.get("range") else 4
    if s == "other" or re.search(r"\btargets?\b", s):
        return 3          # "other" is a printed extreme (a decile row, a best-in-class row) and a target is a plan: both after the central values
    return 2          # empty, "value", "reported": the single printed value


def apply_statistic_intent(rows: list[dict], wants: dict | None) -> tuple[list[dict], int]:
    """(rows, n left out). For a plain or "typical" question the table shows central values only: quartile, decile,
    min/max, "other" and target rows are left out WHEN at least one median, mean or single printed value is present
    (so a question never ends up with an empty table). A best-in-class, range or extreme question keeps everything."""
    wants = wants or {}
    if wants.get("best") or wants.get("range") or wants.get("extreme"):
        return rows, 0
    if not any(statistic_rank(stat_of(r)) <= 2 for r in rows):
        return rows, 0
    keep = [r for r in rows if statistic_rank(stat_of(r)) <= 2]
    return keep, len(rows) - len(keep)


_ISO_DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})-(\d{2})(?:-(\d{2}))?(?!\d)")


def _period_months(period) -> int | None:
    """Months since year 0 for the last ISO date ("2026-05-09") a data period prints, else None."""
    ms = _ISO_DATE.findall(str(period or ""))
    if not ms:
        return None
    y, m, _d = ms[-1]
    return int(y) * 12 + int(m)


def span_text(a: dict, b: dict) -> str:
    """The time between a shift's two endpoints, from their data periods. Both dated to the month: under 12 months is
    "a span of about N months"; otherwise years from the data year ("a 2-year span"). "" when the years are equal and no
    month dates are printed. Display only."""
    ma, mb = _period_months(a.get("data_period")), _period_months(b.get("data_period"))
    if ma is not None and mb is not None and mb > ma:
        n = mb - ma
        if n < 12:
            return f"a span of about {n} month{'s' if n != 1 else ''}"
        return f"a {round(n / 12)}-year span"
    ya, yb = period_year(a.get("data_period")), period_year(b.get("data_period"))
    return f"a {yb - ya}-year span" if ya > 0 and yb > ya else ""


_TOTAL_FTE_KEY = None
_SHORT_TOTAL_OK = {"no"}      # "No. of employees" is still a total


def is_total_fte_row(row: dict) -> bool:
    """True for a total headcount row: "Total employees", "Headcount: Total", "FTEs". The family
    name_key() folds headcount, FTEs and employees together and drops "total"."""
    global _TOTAL_FTE_KEY
    if _TOTAL_FTE_KEY is None:
        _TOTAL_FTE_KEY = name_key("Total employees")
    name = _lc(row.get("metric"))
    # name_key() drops tokens of two or fewer characters, so "AE headcount" and "CS headcount" fold to the same key as
    # "Total employees". A short role token left in the name makes the row a role's headcount, not the company total.
    if any(len(w) <= 2 and w not in _NAME_STOP and w not in _SHORT_TOTAL_OK for w in re.findall(r"[a-z0-9]+", _PAREN.sub(" ", name))):
        return False
    return bool(_TOTAL_FTE_KEY) and name_key(row.get("metric") or "") == _TOTAL_FTE_KEY \
        and not _PER_HEAD_NAME.search(name)


_HEAD_DENOM = re.compile(r"\b(?:headcount|head count|employees?|ftes?|staff)\b")


_INCLUDING_HEAD = re.compile(r"\b(?:including|incl\.?|inclusive of)\s+(?:total\s+)?(?:headcount|head count|personnel)(?:\s+costs?)?")


# --- direction: which end of a metric is good (2026-12-08) ----------------------------------------------------------
# Every chart puts the good end on the right. "lower" metrics (CAC payback, churn, burn multiple) run their axis from
# high on the left to low on the right and map p25 to Good; "neutral" metrics (spend lines as a percent of revenue,
# headcount shares, absolute sizes) have no good end and their levels read Low, Typical, High. Anything else is "higher".
_DIR_LOWER = re.compile(r"churn|payback|burn multiple|cac ratio|per \$1 (?:of )?new arr|months to recover|sales cycle|\bdso\b|"
                        r"days sales|\bramp\b|capital consumption|customer acquisition cost|^cac$|net burn|gross burn", re.I)
_DIR_NEUTRAL = re.compile(r"expenses? as a|operating expense|\bopex\b|headcount|\bspend\b|"
                          r"^(?:arr|mrr|acv|tcv|arpa|revenue|bookings|billings|deferred revenue|contracted arr|net new arr|"
                          r"revenue run rate|gross profit)(?:\s*\(.*\))?$", re.I)


_SPEND_NAME = re.compile(r"\bexpenses?\b|\bspend\b|\br&d\b|\bs&m\b|\bg&a\b|sales (?:and|&) marketing|research (?:and|&) development|"
                         r"general (?:and|&) administrative|\bcogs\b|cost of revenue", re.I)


def metric_direction(row_or_name) -> str:
    """"lower", "higher" or "neutral" for a figure row (or a metric name). Default "higher"."""
    if isinstance(row_or_name, dict):
        r = row_or_name
        name = ((r.get("std") or {}).get("metric") or r.get("canonical_metric") or r.get("metric") or "")
        raw = str(r.get("metric") or "")
        try:
            kind = row_table_kind(r)
        except Exception:
            kind = ""
        if kind in ("headcount_share", "headcount_count"):
            return "neutral"
        if kind == "spend_share" and expense_line_of(raw, r.get("denominator") or "", r.get("unit") or ""):
            return "neutral"
        names = [str(name), raw]
    else:
        names = [str(row_or_name or "")]
    for n in names:
        if n and _DIR_LOWER.search(n):
            return "lower"
    for n in names:
        if n and _DIR_NEUTRAL.search(n.strip()):
            return "neutral"
    for n in names:
        if n and _SPEND_NAME.search(n):
            return "neutral"          # a spend line is neutral whatever its printed name, registered or not
    if isinstance(row_or_name, dict) and row_or_name.get("std") and not row_or_name["std"].get("metric"):
        return "neutral"              # no standard metric resolved: no known good end, so none is claimed
    return "higher"


def row_table_kind(row: dict) -> str:
    """Which table a stored row belongs in: "headcount_count" (a number of people), "headcount_share"
    (a percent of headcount: "Engineering headcount mix 32%"), "spend_share" (a percent of revenue or ARR)
    or "other". A share of headcount is never a spend row, and a count is never in a percent column."""
    unit = row.get("unit") or ""
    denom = _lc(row.get("denominator"))
    name = _lc(row.get("metric"))
    if _is_percent(unit):
        # "% of ending ARR, including headcount" is a spend ratio whose cost base includes people, not a share of headcount.
        denom = _INCLUDING_HEAD.sub("", denom)
        if _HEAD_DENOM.search(denom) or ("headcount" in name and "mix" in name) or ("headcount" in name and not re.search(r"revenue|arr", denom)):
            return "headcount_share"
        if re.search(r"\bmargin\b|\bprofit", name) and not expense_line_of(row.get("metric") or "", row.get("denominator") or "", unit):
            return "margin"
        if re.search(r"revenue|arr", denom) or expense_line_of(row.get("metric") or "", row.get("denominator") or "", unit):
            return "spend_share"
        # A growth rate printed "percent year over year" has neither word in its denominator; it is still a percent
        # row the percent table shows (ask_questions id 104: Benchmarkit's $20M-$50M median of 15 was sent and never shown).
        if re.search(r"\bgrowth\b|\byoy\b", name) and re.search(r"year|yoy|prior|annual", denom):
            return "spend_share"
        # A retention rate whose denominator is a formula or a cohort description names neither revenue nor ARR
        # (Jurassic: "1 plus (upsold minus ...) / sum of MRR from same cohort"; OpenView: "annual, after churn,
        # including upsell and expansion, in cohorts"): the metric name decides, so it is not "other" (id 106).
        if re.search(r"\bretention\b", name):
            return "spend_share"
        return "other"
    if _lc(unit) in ("count", "fte", "ftes", "employees", "people", "") and _HEAD_DENOM.search(name):
        return "headcount_count"
    return "other"


TABLE_KIND_LABELS = {"headcount_count": "headcount counts (a number of people)",
                     "headcount_share": "headcount mix (a percent of headcount)",
                     "margin": "margins (a result, never in the spend table)",
                     "spend_share": "spend (a percent of revenue or ARR)"}


def _edition_key(r: dict) -> tuple:
    """(publisher, edition year) a row belongs to for pairing a share with its total. A republisher's row
    that cites its original ("Example High 2025 SaaS Benchmarks") belongs to the original's edition."""
    series = _lc(r.get("series") or r.get("source"))
    cm = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)", str(r.get("cited_source") or ""))
    return (series, int(cm.group(1)) if cm else _year_num(r.get("report_year")))


_SHARE_PREFIX = re.compile(r"^\s*(?:percent of employees by department|headcount distribution by function|headcount mix by department|"
                           r"headcount share|headcount mix|share of headcount|headcount)\s*[:,\-]?\s*", re.I)
_SHARE_NOT_A_FUNCTION = re.compile(r"\bsums?\b|not assigned|unassigned|\bpoints\b|\btotal of\b|\bspend\b|\bexpenses?\b|\bshare of \w+ headcount\b", re.I)
# A label that groups functions but is not one: "By Department", "Function", "All".
# Two functions printed as one row ("engineering plus product and design") is not one function's share.
_COMBINED_FUNCTIONS = re.compile(r"\bplus\b|\+|\bcombined\b", re.I)
# A headcount growth rate ("headcount growth", "yoy change") is a rate of change, not a function's share of headcount.
_NOT_A_FUNCTION_SHARE = re.compile(r"\b(?:growth|rate|change)\b", re.I)
_GENERIC_FUNCTION_LABEL = re.compile(r"^(?:by\s+)?(?:departments?|functions?|teams?|all|total|other functions?)$", re.I)


def share_function(r: dict) -> str:
    """The function a headcount share row is about, as printed: "headcount share: sales" and "headcount share Sales" give
    "sales"; a row named "Percent of employees by department" with the function in its segment gives the segment.
    "" when neither says."""
    metric = str(r.get("metric") or "")
    cand = re.sub(r"\s+share$", "", re.sub(r"\s*\((?:implied)\)\s*$", "", _SHARE_PREFIX.sub("", metric)).strip(), flags=re.I).strip()
    if cand and cand != metric.strip():
        return cand
    return str(r.get("segment") or "").strip() or ("" if cand == metric.strip() else cand)


def mix_function_ok(r: dict) -> bool:
    """True when a headcount-share row is one function's share the data names: not a sum, a total or a
    "points not assigned" row, not a growth rate ("headcount growth", "yoy change"), and a function can be read
    from its metric name or its segment."""
    if _SHARE_NOT_A_FUNCTION.search(str(r.get("metric") or "")) or _SHARE_NOT_A_FUNCTION.search(str(r.get("segment") or "")):
        return False
    fn = share_function(r).strip()
    if _NOT_A_FUNCTION_SHARE.search(fn) or _NOT_A_FUNCTION_SHARE.search(str(r.get("metric") or "")):
        return False
    return bool(fn) and not _GENERIC_FUNCTION_LABEL.match(fn) and not _COMBINED_FUNCTIONS.search(fn)


def function_key(text) -> str:
    """One key for a function name: "CS & Support", "CS and support" and "cs support" are one."""
    t = re.sub(r"\((?:implied)\)", " ", _lc(text).replace("&", " and "))
    return " ".join(w for w in re.findall(r"[a-z0-9]+", t) if w not in ("and", "the", "of"))


def share_label(r: dict) -> str:
    """The metric name with the function it is about, for a line that has to say which function a number belongs to:
    a row whose function sits in its segment ("Percent of employees by department", segment "Sales") reads
    "Percent of employees by department: Sales"."""
    metric = str(r.get("metric") or "")
    fn = share_function(r)
    return metric if (not fn or function_key(fn) in function_key(metric)) else f"{metric}: {fn}"


def derive_headcount_counts(rows: list[dict], cap: int = 12) -> list[str]:
    """Derived counts for the headcount mix table: a function's share of headcount times the total headcount
    the SAME edition prints for the same size band and data period, rounded to a whole person. A share row a
    republisher prints for its original counts as that original's. The total with the same statistic is used
    when there is one, else the median total (the line names both statistics). Each line names the share, the
    total and where both come from, and says it is derived. Nothing is stored or changed; a share with no total
    in the same edition, band and period gets no line (it is shown as a share only)."""
    totals: dict[tuple, list[dict]] = {}
    for r in rows:
        if r.get("value_num") is None or not is_total_fte_row(r) or row_table_kind(r) != "headcount_count":
            continue
        if _lc(r.get("data_period")).startswith("change"):
            continue
        k = (_edition_key(r), _band_key(r["band"]), period_year(r["data_period"]))
        totals.setdefault(k, []).append(r)
    lines: list[str] = []
    seen: set = set()
    for r in rows:
        if r.get("value_num") is None or row_table_kind(r) != "headcount_share" or is_total_fte_row(r):
            continue
        k = (_edition_key(r), _band_key(r["band"]), period_year(r["data_period"]))
        # A share from another report of the same publisher is not that report's total; only a republisher's row
        # (it cites its original) is matched across reports.
        cands = [x for x in (totals.get(k) or []) if x.get("report_slug") == r.get("report_slug") or r.get("cited_source")]
        t = next((x for x in cands if _lc(x["statistic"]) == _lc(r["statistic"])), None) \
            or next((x for x in cands if _lc(x["statistic"]) == "median"), None) or (cands[0] if cands else None)
        label = share_label(r)
        if t is None or (k, label) in seen:
            continue
        seen.add((k, label))
        count = int(r["value_num"] * t["value_num"] / 100 + 0.5)
        stats = (f"a {_lc(r['statistic'])} share times a {_lc(t['statistic'])} total" if _lc(r["statistic"]) != _lc(t["statistic"])
                 else f"a product of two {_lc(t['statistic']) or 'printed'} figures")
        lines.append(f"{label} at {r['band'] or 'no band'} ({r['statistic'] or 'statistic not stated'}): about {count} people "
                     f"(derived, not in report: {_num(r['value_num'])}% x {_num(t['value_num'])} total, rounded; share from {_ends(r)}, "
                     f"total from {_ends(t)}; {stats}, not a median count)")
        if len(lines) >= cap:
            break
    return lines


def band_sort_key(band) -> tuple:
    """Smallest first, by the band's upper edge and then its lower edge: $5-25M, $20-50M, then a cover-all
    band such as <$100M, and an open top (>$100M) last. A band that cannot be read sorts after the readable
    ones, by its text."""
    p = parse_band(band)
    if p is None:
        return (1, 0.0, 0.0, _lc(band))
    return (0, p["hi"] if p["hi"] != float("inf") else 1e18, p["lo"], "")


_PER_HEAD_NAME = re.compile(r"\bper\b|/|%|percent|growth|attrition|turnover")


def value_key(r: dict) -> str:
    """The value of a row as one comparable string: the same number printed with or without a decimal ("2" and "2.0",
    "3.60") is ONE value, never a conflict. A value that is not one plain number compares as its lowercased text."""
    n = parse_value_num(str(r.get("value") or ""))
    if n is None:
        n = r.get("value_num") if isinstance(r.get("value_num"), (int, float)) else None
    return repr(round(float(n), 9)) if n is not None else _lc(r.get("value"))


def _unique_cells(rows: list[dict]) -> tuple[list[dict], int, dict]:
    """The one place a "cell" is defined: (report, data_period, band_basis, band, segment, metric,
    denominator, statistic, unit). Returns (rows kept in figure_key order with exact duplicates dropped,
    duplicates_removed, {cell: [kept rows]}). A cell holding more than one kept row is a conflict."""
    seen: set = set()
    cells: dict[tuple, list[dict]] = {}
    out: list[dict] = []
    removed = 0
    for r in sorted(rows, key=lambda x: x["figure_key"]):
        cell = (r["report_slug"], _lc(r["data_period"]), _basis_key(r["band_basis"]), _lc(r["band"]), _lc(r["segment"]),
                _lc(r["metric"]), _lc(r["denominator"]), _lc(r["statistic"]), _lc(r["unit"]))
        full = cell + (value_key(r),)
        if full in seen:
            removed += 1
            continue
        seen.add(full)
        cells.setdefault(cell, []).append(r)
        out.append(r)
    return out, removed, cells


def cell_conflicts(rows: list[dict]) -> list[list[dict]]:
    """Every conflicting cell: the group of kept rows that share one cell but print different values.
    Uses the same cell definition as dedupe_cells, so the two cannot drift."""
    _out, _removed, cells = _unique_cells(rows)
    return [grp for grp in cells.values() if len(grp) > 1]


def dedupe_cells(rows: list[dict]) -> tuple[list[dict], int, int]:
    """Collapse identical rows inside one report (same period, band, segment, metric, denominator,
    statistic, unit and value: the same cell extracted twice). Where one cell holds different values
    (201 and 200), both stay and each says "values differ within the report". Returns
    (rows, duplicates_removed, conflicting_cells). First stored row (lowest figure_key) is kept."""
    out, removed, cells = _unique_cells(rows)
    conflicts = 0
    for grp in cells.values():
        if len(grp) > 1:
            conflicts += 1
            vals = " and ".join(sorted({str(g["value"]) for g in grp}))
            for g in grp:
                g["gaps"].append(f"values differ within the report: it prints {vals} for the same figure")
    keep = {id(r) for r in out}
    return [r for r in rows if id(r) in keep], removed, conflicts


_READ_RANK = {"table": 0, "chart": 1, "text": 2}
_LABEL_SUFFIX = re.compile(r"[(\[]|\s[-\u2013\u2014:]\s|:")


def _std_cell_key(r: dict):
    """The key of one figure in the standard view, value left out, or None when the row has no standard metric.
    (report, metric, variant, form, parsed printed band, any non-size basis, cohort and slices, the raw segment only when
    no slice maps it, period, statistic, unit, denominator group). Two labels that print the same cell share it."""
    std = r.get("std") or {}
    if not std.get("metric"):
        return None
    slices = tuple(std.get(k) or "" for k in ("cohort", "entity", "market", "pricing", "employees", "stage", "ownership", "ownership_detail", "deal_size", "rate_period",
                                              "ai_role", "motion", "business_type"))
    # a single company's rows keep the company name: two companies in one cohort are two cells, never one conflict
    seg = key_segment(r, any(slices))
    seg = _lc(r.get("segment")) if seg else ""
    basis = "" if size_basis_comparable(r.get("band_basis")) else _basis_key(r.get("band_basis"))
    band = _band_key(r.get("band"))     # the printed band, parsed: "$20M-$50M" and "$20-50M" are one band, $5-6M and $6-7M are not
    return (r.get("report_slug"), std["metric"], std.get("variant") or "", std.get("form") or "", band, basis, slices, seg,
            _lc(r.get("data_period")), std.get("statistic") or _lc(r.get("statistic")), _lc(r.get("unit")),
            denominator_group(r.get("denominator"))[0])


def dedupe_std_cells(rows: list[dict]) -> tuple[list[dict], int, int]:
    """Fold rows that print the same figure under two labels ("Net Dollar Retention" and "NDR") into one, by the standard
    view. Same key and same value: one row stays (read from a table, then a chart, then text; then the label without a
    suffix; then the lowest figure key) and the losing labels go to `also_printed_as` (kept, never printed). Same key with
    different values is a conflict: both stay and each says so, as dedupe_cells does. A row with no standard metric is
    left alone. Returns (rows, rows_folded, conflicting_keys)."""
    groups: dict = {}
    for r in rows:
        k = _std_cell_key(r)
        if k is not None:
            groups.setdefault(k, []).append(r)
    gone: set[int] = set()
    conflicts = 0
    for grp in groups.values():
        if len(grp) < 2:
            continue
        by_val: dict = {}
        for r in grp:
            by_val.setdefault(value_key(r), []).append(r)
        for dups in by_val.values():
            if len(dups) < 2:
                continue
            best = min(dups, key=lambda x: (_READ_RANK.get(_lc(x.get("read_from")), 3),
                                            bool(_LABEL_SUFFIX.search(str(x.get("metric") or ""))), x["figure_key"]))
            for x in dups:
                if x is best:
                    continue
                gone.add(id(x))
                lab = " ".join(str(x.get("metric") or "").split())
                if lab and _lc(lab) != _lc(best.get("metric")) and lab not in best["also_printed_as"]:
                    best["also_printed_as"].append(lab)
        if len(by_val) > 1:
            conflicts += 1
            vals = " and ".join(sorted({str(g["value"]) for g in grp}))
            msg = f"values differ within the report: it prints {vals} for the same figure"
            for g in grp:
                if id(g) not in gone and msg not in g["gaps"]:
                    g["gaps"].append(msg)
    return [r for r in rows if id(r) not in gone], len(gone), conflicts


def reference_slugs(lib) -> set[str]:
    """Slugs of reports marked kind='reference' (a glossary, a metrics reference): definitions only, never figures."""
    try:
        return {r[0] for r in lib.conn.execute("SELECT report_slug FROM benchmark_reports WHERE kind = 'reference'")}
    except Exception:
        return set()


def _url_key(url: str) -> str:
    u = re.sub(r"^https?://(?:www\.)?", "", (url or "").strip().lower())
    return u.split("#")[0].rstrip("/")


def _landing_slugs(lib) -> dict[str, list[str]]:
    """{normalized landing URL: [report slugs]} for every loaded report that has a landing page. A digest whose address,
    with ?digest= removed, is a report's landing page is a digest of that report (the production KeyBanc digests carry
    their own digest slug and a source name that is not the report title, so the slug and title links never matched)."""
    seen: dict[str, list] = {}
    for slug, v in resolve_landings(lib).items():
        k = _url_key(v.get("url") or "")
        if k:
            seen.setdefault(k, []).append(slug)
    return seen


def _pick_by_landing(landing: dict, url: str, title: str, years: dict[str, int]) -> str:
    """The one report slug a digest belongs to by its landing page, else "". One report on that page: it. Several (three
    Emergence editions share one page): the one whose edition year is the only year written in the digest's title ("Beyond
    Benchmarks 2024 (digest: ...)"). Anything else is not a guess."""
    cands = landing.get(_url_key(strip_digest_param(url)), [])
    if len(cands) == 1:
        return cands[0]
    ys = {int(y) for y in re.findall(r"\b(20\d\d)\b", re.sub(r"\(digest:.*", "", title or "", flags=re.I))}
    if len(cands) > 1 and len(ys) == 1:
        hit = [c for c in cands if years.get(c) == next(iter(ys))]
        if len(hit) == 1:
            return hit[0]
    return ""


def reference_article_ids(lib) -> set[int]:
    """ids of the digest and extract articles that belong to a report marked kind='reference': they contribute nothing
    to Buddy or MCP retrieval (a reference report holds definitions or conference recaps, never figures to cite). Links
    are exact, never guessed: the report's own article_id; a digest whose ?digest=<slug> parameter IS the report's slug;
    an article carrying the digest tag whose source IS the report's title (the rule the loader uses to link a digest).
    A digest with none of these links is not found, and the PR names how to link one. Reprints are NOT here: a reprint
    is a real saved article and stays findable everywhere except Buddy's retrieval on a turn where the figures layer
    ran (see reprint_article_ids and agent.retrieve(exclude_reprints=True))."""
    from .db import DIGEST_TAG
    try:
        refs = lib.conn.execute("SELECT report_slug, report, article_id FROM benchmark_reports WHERE kind = 'reference'").fetchall()
    except Exception:
        return set()
    if not refs:
        return set()
    slugs = {r["report_slug"] for r in refs}
    titles = {_lc(r["report"]) for r in refs if (r["report"] or "").strip()}
    out = {r["article_id"] for r in refs if r["article_id"]}
    landing = _landing_slugs(lib)
    ry = {r["report_slug"]: _year_num(r["year_override"] or r["report_year"]) for r in
          lib.conn.execute("SELECT report_slug, report_year, year_override FROM benchmark_reports")}
    for a in lib.conn.execute("SELECT id, url, title, source, tags_json FROM articles WHERE url LIKE '%digest=%' OR tags_json LIKE ?",
                              (f'%"{DIGEST_TAG}"%',)):
        if _digest_slug_of(a["url"]) in slugs:
            out.add(a["id"])
        elif _digest_slug_of(a["url"]) and _pick_by_landing(landing, a["url"], a["title"], ry) in slugs:
            out.add(a["id"])
        elif f'"{DIGEST_TAG}"' in (a["tags_json"] or "") and _lc(a["source"]) in titles:
            out.add(a["id"])
    return out


def reprint_article_ids(lib) -> set[int]:
    """ids of the articles whose address is listed in a loaded report's reprint_urls (a newsletter that republished the
    report's figures). Matched through Library.get_article_by_url, so http/https, www and a trailing slash all match. An
    address with no saved article matches nothing. Only Buddy's retrieval leaves these out, and only on a turn where the
    figures layer ran, so the answer quotes the report itself; search_archive, /read and every other search still find them."""
    try:
        rows = lib.conn.execute("SELECT reprint_urls FROM benchmark_reports WHERE reprint_urls <> ''").fetchall()
    except Exception:
        return set()
    out: set[int] = set()
    for r in rows:
        for url in (r["reprint_urls"] or "").split("|"):
            url = url.strip()
            if not url:
                continue
            art = lib.get_article_by_url(url)
            if art:
                out.add(art["id"] if isinstance(art, dict) else art.id)
    return out


def web_result_matches(lib) -> dict[str, dict]:
    """{normalized address: {"action": "fold"|"drop", "slug", "report"}} for the web results Buddy must not list as their own
    source on a turn where the figures layer ran. "fold": the address is a loaded report's own landing page (landing_url or
    landing_url_manual), so the result is the same document as the report's source entry and never a second one. "drop": the
    address is in a report's reprint_urls (a newsletter that republished its figures), the same rule saved articles follow.
    Addresses are normalized as Library.get_article_by_url does (http or https, www or not, trailing slash, tracking
    parameters), so every spelling of one address matches."""
    from .db import normalize_url
    try:
        rows = lib.conn.execute("SELECT report_slug, report, landing_url, landing_url_manual, reprint_urls "
                                "FROM benchmark_reports").fetchall()
    except Exception:
        return {}
    out: dict[str, dict] = {}
    for r in rows:
        for url in ((r["landing_url_manual"] or "").strip(), (r["landing_url"] or "").strip()):
            n = normalize_url(url) if url else ""
            if n:
                out.setdefault(n, {"action": "fold", "slug": r["report_slug"], "report": r["report"] or r["report_slug"]})
    for r in rows:
        for url in (r["reprint_urls"] or "").split("|"):
            n = normalize_url(url.strip()) if url.strip() else ""
            if n and n not in out:
                out[n] = {"action": "drop", "slug": r["report_slug"], "report": r["report"] or r["report_slug"]}
    return out


def filter_web_hits(lib, hits: list[dict]) -> tuple[list[dict], list[dict]]:
    """(kept hits, record) for web results on a figures turn: a result whose address is a loaded report's own page is folded
    into that report's source entry (left out as a second entry), one listed in any report's reprint_urls is dropped. The
    record names each one: {url, title, action, report_slug, report}."""
    if not hits:
        return list(hits or []), []
    from .db import normalize_url
    m = web_result_matches(lib)
    if not m:
        return list(hits), []
    kept, rec = [], []
    for h in hits:
        hit = m.get(normalize_url(str(h.get("url") or "").strip()))
        if hit:
            rec.append({"url": h.get("url", ""), "title": h.get("title", ""), "action": hit["action"],
                        "report_slug": hit["slug"], "report": hit["report"]})
        else:
            kept.append(h)
    return kept, rec


def digest_report_map(lib) -> dict[int, dict]:
    """{article id: {"slug", "year"}} for every digest article that maps to a loaded report, by the same exact links
    reference_article_ids uses: the report's own article_id, a ?digest=<slug> that IS the report's slug, or a digest-tagged
    article whose source IS the report's title. `year` is the report's edition year: the newest actual period-end year its
    figures print, else its edition year (year_override first). A digest with none of these links is not in the map."""
    from .db import DIGEST_TAG
    try:
        reps = lib.conn.execute("SELECT report_slug, report, report_year, year_override, article_id FROM benchmark_reports").fetchall()
    except Exception:
        return {}
    by_slug = {r["report_slug"]: r for r in reps}
    by_title = {_lc(r["report"]): r for r in reps if (r["report"] or "").strip()}
    years: dict[str, int] = {}
    for f in lib.conn.execute("SELECT report_slug, data_period, statistic, note, metric FROM benchmark_figures"):
        y = period_end_year(f["data_period"])
        if y is not None and not is_estimate(dict(f)):
            years[f["report_slug"]] = max(years.get(f["report_slug"], 0), y)

    def info(rep) -> dict:
        slug = rep["report_slug"]
        y = years.get(slug) or _year_num(rep["year_override"] or rep["report_year"])
        return {"slug": slug, "year": y if y and y > 0 else 0}

    out: dict[int, dict] = {}
    landing = _landing_slugs(lib)
    for r in reps:
        if r["article_id"]:
            out[r["article_id"]] = info(r)
    ry = {r["report_slug"]: _year_num(r["year_override"] or r["report_year"]) for r in reps}
    for a in lib.conn.execute("SELECT id, url, title, source, tags_json FROM articles WHERE url LIKE '%digest=%' OR tags_json LIKE ?",
                              (f'%"{DIGEST_TAG}"%',)):
        if a["id"] in out:
            continue
        rep = by_slug.get(_digest_slug_of(a["url"]))
        if rep is None and _digest_slug_of(a["url"]):
            rep = by_slug.get(_pick_by_landing(landing, a["url"], a["title"], ry))
        if rep is None and f'"{DIGEST_TAG}"' in (a["tags_json"] or ""):
            rep = by_title.get(_lc(a["source"]))
        if rep is not None:
            out[a["id"]] = info(rep)
    return out


_DIGEST_TOPIC_RX = re.compile(r"\(digest:\s*([^)]*)\)", re.I)


def digest_topic(title) -> str:
    """The topic a digest's title names ("... (digest: headcount by function)"), lowercased with spaces collapsed; "" for none."""
    m = _DIGEST_TOPIC_RX.search(str(title or ""))
    return re.sub(r"\s+", " ", m.group(1)).strip().lower() if m else ""


def apply_digest_editions(lib, hits: list[dict]) -> tuple[list[dict], list[dict]]:
    """(hits, drops). Round 4, B2 (2026-12-13): a digest of an OLDER edition is left out of retrieval when a newer edition of the
    same report series has a digest on the same topic (turn 207 cited High Alpha 2025's AI-headcount digest beside the 2026
    edition's figures). Only digests that map to a loaded report and name a topic are judged; a digest with no newer same-topic
    edition, no topic or no mapped report stays in. Nothing is stored or deleted. Each drop is {"digest", "year", "newer_year"}."""
    drops: list[dict] = []
    if not hits:
        return hits, drops
    dmap = digest_report_map(lib)
    if not dmap:
        return hits, drops
    try:
        reps = {r["report_slug"]: dict(r) for r in lib.conn.execute(
            "SELECT report_slug, source, report, series_override FROM benchmark_reports")}
    except Exception:
        return hits, drops
    titles = {a["id"]: a["title"] for a in lib.conn.execute(
        f"SELECT id, title FROM articles WHERE id IN ({','.join('?' for _ in dmap)})", tuple(dmap))}
    newest: dict[tuple, int] = {}
    key_of: dict[int, tuple] = {}
    for aid, m in dmap.items():
        rep, topic = reps.get(m["slug"]), digest_topic(titles.get(aid))
        if not rep or not topic or not m.get("year"):
            continue
        k = (_family(rep), topic)
        key_of[aid] = k
        newest[k] = max(newest.get(k, 0), m["year"])
    kept = []
    for h in hits:
        aid = h.get("id")
        k = key_of.get(aid)
        if k and dmap[aid]["year"] < newest[k]:
            drops.append({"digest": str(titles.get(aid) or ""), "year": dmap[aid]["year"], "newer_year": newest[k]})
            continue
        kept.append(h)
    return kept, drops


def apply_digest_window(lib, hits: list[dict], window_from: int, keep_slugs=()) -> tuple[list[dict], dict]:
    """(hits without the digests whose report edition is older than the turn's window, {"left_out", "unmapped"}).
    A digest is left out when it maps to a report whose edition year (see digest_report_map) is before `window_from`
    and none of that report's figures survived the figure window (`keep_slugs`). A digest that maps to no report stays
    in and is counted as "unmapped". Pure over the hits it is given; nothing is stored or deleted."""
    from .db import DIGEST_TAG
    info = {"left_out": 0, "unmapped": 0}
    if not hits or not window_from:
        return hits, info
    ids = [h.get("id") for h in hits if h.get("id") is not None]
    if not ids:
        return hits, info
    dmap = digest_report_map(lib)
    marks = ",".join("?" for _ in ids)
    digest_rows = list(lib.conn.execute(
        f"SELECT id, url, tags_json, title, source FROM articles WHERE id IN ({marks}) AND (url LIKE '%digest=%' OR tags_json LIKE ?)",
        (*ids, f'%"{DIGEST_TAG}"%')))
    digest_ids = {r["id"] for r in digest_rows}
    title_year = {}
    for r in digest_rows:
        ys = [int(y) for y in _YEAR4.findall(f"{r['title'] or ''} {r['source'] or ''}")]
        if ys:
            title_year[r["id"]] = max(ys)
    keep = set(keep_slugs or ())
    kept: list[dict] = []
    for h in hits:
        hid = h.get("id")
        if hid not in digest_ids:
            kept.append(h)
            continue
        m = dmap.get(hid)
        if m is None:
            # No link to a loaded report: its edition year is read from its own title or source ("... Report 2023"). A
            # digest that names a year before the window is left out like a mapped one; one that names none stays in
            # and is counted as unmapped.
            ty = title_year.get(hid)
            if ty and ty < window_from:
                info["left_out"] += 1
            else:
                info["unmapped"] += 1
                kept.append(h)
        elif m["year"] and m["year"] < window_from and m["slug"] not in keep:
            info["left_out"] += 1
        else:
            kept.append(h)
    return kept, info


OLDER_EDITION_GRACE_MONTHS = 24


def older_edition_exact_rows(all_rows: list[dict], newest_rows: list[dict], ed: dict, newest: dict, band, family_reports=None) -> list[dict]:
    """E7 (2026-12): the PRIOR edition's exact-band rows for a series whose newest edition prints no exact-band row.
    The rule, per family (a series of editions of one report, any metric name in it): keep only when the newest edition
    prints no exact-band row at all (a row whose metric is named differently in another edition still counts), only from the
    IMMEDIATELY prior edition of the series on file (`family_reports`, the benchmark_reports records; without it the prior
    edition among `all_rows`), and only within OLDER_EDITION_GRACE_MONTHS of the newest. An edition two back is never kept.
    Kept rows are marked (older_edition=True, a plain gap). Only for a plain band question."""
    if not band:
        return []
    exact_new = {_family(r) for r in newest_rows if r.get("match") == "exact" and not r.get("band_context")
                 and r.get("match") != "related_metric"}
    # A carried-in row never adds a metric to the turn: only rows of a metric the newest editions already carry.
    mid = lambda r: (r.get("std") or {}).get("metric") or name_key(r.get("metric") or "") or _lc(r.get("metric"))
    allowed = {mid(r) for r in newest_rows if r.get("match") != "related_metric"}
    prior: dict = {}
    for fam, e in newest.items():
        if fam in exact_new:
            continue
        pool = [_edition_order(x)[:2] for x in (family_reports or []) if _family(x) == fam] or \
               [v[:2] for sl, v in ed.items() if any(_family(r) == fam and (r.get("report_slug") or r.get("report")) == sl for r in all_rows)]
        older = [v for v in pool if v < e[:2]]
        if older:
            prior[fam] = max(older)
    out: list[dict] = []
    for r in all_rows:
        if r.get("match") != "exact" or r.get("band_context"):
            continue
        slug = r.get("report_slug") or r.get("report")
        fam = _family(r)
        if fam not in prior or ed[slug][:2] != prior[fam]:
            continue
        if allowed and mid(r) not in allowed:
            continue
        if (newest[fam][0] - ed[slug][0]) * 12 > OLDER_EDITION_GRACE_MONTHS:
            continue
        out.append(r)
    for r in out:
        r["older_edition"] = True
        r["gaps"] = list(r.get("gaps") or []) + ["older edition: the newest edition prints no figure in this band"]
    return out


def formula_for(lib, canonical: str) -> dict | None:
    """{"formula": str, "inputs": [str, ...]} for a registry metric that is a formula of other metrics (round 2, Part C), else
    None. An input that resolves to no registry metric (the user's own opportunity count) is named but never looked up."""
    try:
        row = lib.conn.execute("SELECT formula_inputs FROM metric_registry WHERE canonical_metric = ?", (canonical,)).fetchone()
    except sqlite3.OperationalError:
        return None
    if not row or not (row["formula_inputs"] or "").strip():
        return None
    try:
        d = json.loads(row["formula_inputs"])
    except ValueError:
        return None
    if not isinstance(d, dict) or not isinstance(d.get("inputs"), list) or not d["inputs"]:
        return None
    return {"formula": str(d.get("formula") or ""), "inputs": [str(x) for x in d["inputs"]]}


OLDER_FALLBACK_REPORTS = 2


def prints_asked_band(r: dict, band) -> bool:
    """True when the row's printed band IS the asked size: the same band, or one inside the asked size bucket. A wider band
    that merely contains the ask (a "$20M-$100M" sample, tagged exact by the match rule) does not print the band."""
    from . import standard_slices as ss
    if not band:
        return False
    if _band_key(r.get("band")) == _band_key(band):
        return True
    want = ss.size_bucket(band, "")[0]
    got = (r.get("std") or {}).get("size_bucket") or ss.size_bucket(r.get("band"), r.get("band_basis") or "")[0]
    return bool(want and got == want)


def older_fallback_rows(pool: list[dict], shown: list[dict], band) -> list[dict]:
    """Round 3, A9. When no report inside the period window prints the asked band for the metric (the older-edition rule has
    already run, and its rows count as printing it), fall back to older editions that do: the newest edition first, at most
    OLDER_FALLBACK_REPORTS reports, each report's newest data period, never past the long-run cut-off. The rows are copies
    marked older_fallback and older_data_year; they show in "See the numbers" and never feed a chart, range, shift or the
    bottom line."""
    if not band:
        return []
    ok = lambda r: (not r.get("band_context") and r.get("match") != "related_metric" and not is_estimate(r) and not is_long_run(r)
                    and not is_company_row(r) and prints_asked_band(r, band))
    if any(ok(r) for r in shown):
        return []
    seen = {id(r) for r in shown}
    cand = [r for r in pool if id(r) not in seen and ok(r) and segment_is_all(str(r.get("segment") or ""))]
    if not cand:
        return []
    ed = report_editions(cand)
    by: dict = {}
    for r in cand:
        by.setdefault(r.get("report_slug") or r.get("report"), []).append(r)
    out: list[dict] = []
    for slug in sorted(by, key=lambda k: ed[k], reverse=True)[:OLDER_FALLBACK_REPORTS]:
        rs = by[slug]
        top = max(period_year(r.get("data_period")) for r in rs)
        for r in rs:
            if period_year(r.get("data_period")) == top:
                c = dict(r)
                c["older_fallback"] = True
                c["older_data_year"] = top if top and top > 0 else _year_num(r.get("report_year"))
                c["gaps"] = list(c.get("gaps") or []) + ["older data: no report inside the recent window prints this band"]
                out.append(c)
    return out


def find_figures(lib, metric: str, band=None, segment=None, statistic=None, year=None,
                 basis=None, denominator=None, all_editions: bool = False,
                 limit: int = DEFAULT_LIMIT, include_illustrative: bool = False,
                 basis_hint: str = "", recent_window: bool = False,
                 from_year: int | None = None, default_window: bool = False,
                 period_window: bool = False, population_text: str | None = None,
                 include_reference: bool = False, variants: list | None = None,
                 scope_asked_segments: bool = False) -> dict:
    """Stored figures for a metric, exact matches first, every gap disclosed.

    `population_text` (the question) turns on the default-population rule (apply_population): public, IPO,
    top-performer, single-company and other slice rows are left out unless the question names them, and counted in
    `population_left_out`. Off (None) for a caller that wants every row (the MCP tool). A named `segment` also turns it
    off. Rows of a report marked kind='reference' are never returned unless `include_reference` is set.

    Returns {rows, resolution, notes, total_matching, returned, truncated,
    unplaced_bands}. Each row carries the figure's own fields verbatim plus
    `match` (see MATCH_ORDER), `gaps` (plain-words list of how it differs from
    the request), `canonical_metric` and `link` (the report's landing URL, or
    "" with link_note "no link on file"). Within each report, rows that agree
    with a requested basis, denominator, segment or statistic are kept and the
    rest dropped; when none agree, the report's rows are kept and flagged.
    A requested band returns the containing band, or else the bands either
    side. The newest edition per publisher and report family is used unless
    all_editions=True or `year` is given. all_editions returns every edition, NEWEST first (a
    cap cuts the oldest); `recent_window=True` limits that to the recent window
    (apply_edition_window) and `from_year` to editions from that year on.

    Expense families (S&M, R&D, G&A, customer success, total opex): rows are found by rules
    on the stored name and denominator and returned in basis groups (revenue, ARR, basis not
    stated), the asked basis first. The asked basis is read from `metric`, `denominator` and
    `basis_hint` (the user's own words). Each row carries `basis_group` and `other_basis`;
    nothing is converted, merged or averaged. `groups` lists the groups present."""
    idx = _load_metric_index(lib)
    landings = resolve_landings(lib)
    notes: list[str] = []
    distribution_rows: list[dict] = []        # run 18, finding 1: share-of-companies buckets set aside by the no-band filter
    resolution = resolve_metric(lib, metric, idx)
    ambiguous = len(resolution) > 1 and all(r["match"] == "ambiguous_alias" for r in resolution)
    if ambiguous:
        notes.append(f"'{metric}' is used for more than one metric ("
                     + ", ".join(r["canonical"] for r in resolution)
                     + "); figures for each are returned and none is assumed.")

    cand: list[tuple[dict, str]] = []     # (row, canonical)
    seen_ids: set[int] = set()
    related = False
    targets = [r["canonical"] for r in resolution]
    stored_names: list[str] | None = None
    for canonical in targets:
        names = _names_for(idx, canonical) | {_lc(metric)}
        # A stored name that differs from a known name only by a symbol or a parenthetical
        # ("Gross Margin %", "Gross Margin % (LTM)") is the same metric.
        if stored_names is None:
            stored_names = [r[0] for r in lib.conn.execute("SELECT DISTINCT lower(trim(metric)) FROM benchmark_figures")]
        keys = {k for k in (name_key(n) for n in names) if k}
        names |= {n for n in stored_names if n and name_key(n) in keys}
        marks = ",".join("?" for _ in names)
        for r in list(lib.conn.execute(
                f"SELECT * FROM benchmark_figures WHERE lower(trim(metric)) IN ({marks})", tuple(names))) \
                + _scoped_rows(lib, idx, canonical):
            if _mapped_away(idx, canonical, r):
                continue         # a report-scoped name-map row sends this row to another metric
            if r["id"] not in seen_ids:
                seen_ids.add(r["id"])
                cand.append((dict(r), canonical))
    if not resolution:
        # A stored name of the same family ("Gross Margin" and "Gross Margin - Total") is the same metric.
        names = {_lc(metric)}
        fam = name_key(metric)
        if fam:
            names |= {r[0] for r in lib.conn.execute("SELECT DISTINCT lower(trim(metric)) FROM benchmark_figures")
                      if r[0] and name_key(r[0]) == fam}
        marks = ",".join("?" for _ in names)
        for r in lib.conn.execute(f"SELECT * FROM benchmark_figures WHERE lower(trim(metric)) IN ({marks})", tuple(names)):
            seen_ids.add(r["id"])
            cand.append((dict(r), ""))
    # Expense families: "S&M expense", "Sales and marketing" and "S&M % of Revenue" are one
    # family, found by rules on the stored name and denominator (see expense_line_of).
    fam_keys = expense_family_request(metric)
    family_mode = False
    if fam_keys:
        for r in family_candidates(lib, fam_keys):
            if r["id"] not in seen_ids:
                seen_ids.add(r["id"])
                cand.append((r, ""))
                family_mode = True
        family_mode = family_mode or any(expense_line_of(r["metric"], r["denominator"], r["unit"]) for r, _ in cand)
        if family_mode:
            # A row found only by its name (not through the registry) must pass the family
            # rule too: a dollar-amount "S&M expense" is not a percent-of-revenue figure.
            cand = [(r, c) for r, c in cand
                    if c or expense_line_of(r["metric"], r["denominator"], r["unit"])]
    if metric in SHAPE_LABELS:
        for r in shape_candidates(lib, metric):
            if r["id"] not in seen_ids:
                seen_ids.add(r["id"])
                cand.append((r, ""))
        # Cost of revenue comes in revenue and ARR forms: grouped by basis like the expense families.
        family_mode = family_mode or metric == COGS_FAMILY_LABEL
    basis_ask = asked_basis(f"{metric} {basis_hint}", denominator) if family_mode else ""
    if not cand:
        for r in _fts_metric_rows(lib, metric):
            if targets and all(_mapped_away(idx, t, r) for t in targets):
                continue         # renamed to another metric by a report-scoped name-map row
            cand.append((r, targets[0] if len(targets) == 1 else ""))
        related = bool(cand)
        if related:
            notes.append(f"No figure is stored under '{metric}' or a registered name for it; these are "
                         "figures whose metric name contains the same words, which may measure something different.")

    apply_report_overrides(lib, [r for r, _ in cand])
    if not include_reference:
        ref = reference_slugs(lib)
        if ref:
            cand = [(r, c) for r, c in cand if r["report_slug"] not in ref]
    illustrative_left_out = 0
    illustrative_ids: list[int] = []
    if not include_illustrative:
        kept_cand = [(r, c) for r, c in cand if not is_illustrative(r)]
        illustrative_ids = [r["id"] for r, _ in cand if is_illustrative(r)]
        illustrative_left_out = len(illustrative_ids)
        cand = kept_cand
        if illustrative_left_out:
            notes.append(f"{illustrative_left_out} illustrative rows left out (a worked example company, not survey data).")

    rows = [_row_out(r, landings, canon, idx) for r, canon in cand]
    if not include_illustrative or population_text is not None:
        # An illustrative company (entity illustrative in the standard view) is never shown to a question, even when asked.
        std_illus = [r for r in rows if ("entity", "illustrative") in row_populations(r)]
        if std_illus:
            gone_ids = {id(x) for x in std_illus}
            rows = [r for r in rows if id(r) not in gone_ids]
            illustrative_ids += [r["figure_key"] for r in std_illus]
            illustrative_left_out = len(illustrative_ids)
    rows, dup_removed, dup_conflicts = dedupe_cells(rows)
    rows, std_dups, std_conflicts = dedupe_std_cells(rows)
    dup_conflicts += std_conflicts
    if dup_removed:
        notes.append(f"{dup_removed} duplicate row(s) inside a report (the same figure stored twice) were collapsed to one.")
    pop_out = {"counts": {}, "n": 0, "fail_open": []}
    asked_miss: list[str] = []
    if population_text is not None and not (segment and str(segment).strip()):
        pop = apply_population(rows, population_text)
        rows = pop["rows"]
        pop_out = {"counts": pop["counts"], "n": len(pop["left_out"]), "fail_open": pop["fail_open"]}
        asked_sel = mark_asked_population(pop["rows"], population_text)
        asked_miss = asked_missing(pop["rows"], asked_sel) if (asked_sel and not pop["fail_open"]) else []
        seg = apply_segment_groups(rows, population_text)
        rows = seg["rows"]
        for lab, n in seg["counts"].items():                # one left-out clause carries both (population_clause)
            pop_out["counts"][lab] = pop_out["counts"].get(lab, 0) + n
        pop_out["n"] += len(seg["left_out"])
        if asked_sel and scope_asked_segments:        # the table lookup only; shift, pattern and driver lookups keep every segment
            sc = apply_asked_scope(rows, population_text)
            rows = sc["rows"]
            for lab, n in sc["counts"].items():
                pop_out["counts"][lab] = pop_out["counts"].get(lab, 0) + n
            pop_out["n"] += len(sc["left_out"])
        if pop["fail_open"]:
            notes.append("Only " + ", ".join(pop["fail_open"]) + " figures are stored for this metric, so they are shown "
                         "and must be labelled as that population, not as the typical company.")
    if dup_conflicts:
        notes.append(f"{dup_conflicts} figure(s) are printed with different values inside one report; both values are "
                     "returned and flagged. Name both; do not pick one.")
    for row in rows:
        if related:
            _flag(row, "related_metric", "metric name only partly matches the request")
        if ambiguous:
            _flag(row, "different_definition", "the requested term names more than one metric")
    # Variants (new customer, expansion, blended): a named variant is returned first, a different one is
    # `different_definition`, and two forms of one metric never read as one (F, 2026-12).
    asked_variants = list(variants) if variants is not None else detect_variants(f"{metric} {population_text or ''}")
    notes += apply_variants(rows, asked_variants)

    if year is not None and str(year).strip():
        want = _year_num(year)
        rows = [r for r in rows if _year_num(r["report_year"]) == want]
        if not rows:
            notes.append(f"No stored figure for that metric is from a {year} edition.")

    # Basis groups (family mode only): the revenue-basis and ARR-basis forms of one measure
    # are returned together, never merged or converted, the asked basis first. The match
    # flag is NOT changed (a row in the other group is kept as exact or adjacent_band);
    # `other_basis` and a plain-words gap say it.
    groups_out: list[dict] = []
    for r in rows:
        r["basis_group"] = ""          # only set for an expense-family row
        r["other_basis"] = False
        r["basis_rank"] = 0
        r["band_context"] = False      # True: band not stated / not placeable, sent as context
    if family_mode:
        rank_map = dict(_BASIS_RANK_DEFAULT)
        if basis_ask:
            rank_map = {basis_ask: 0, ("arr" if basis_ask == "revenue" else "revenue"): 1, "unstated": 2}
        for r in rows:
            g = basis_group_of(r)
            r["basis_group"] = g
            r["basis_rank"] = rank_map[g]
            if basis_ask and g not in (basis_ask, "unstated"):
                r["other_basis"] = True
                r["gaps"].append(f"other basis: this figure is stated {BASIS_LABELS[g]}; you asked {BASIS_LABELS[basis_ask]}")
            elif g == "unstated" and not is_gross_margin_row(r):
                r["gaps"].append("basis not stated: the report does not say whether this is a percent of revenue or of ARR")
        present = sorted({r["basis_group"] for r in rows}, key=lambda g: rank_map[g])
        groups_out = [{"basis": g, "label": BASIS_LABELS[g], "asked": g == basis_ask,
                       "count": sum(1 for r in rows if r["basis_group"] == g)} for g in present]
        if basis_ask and any(g["basis"] not in (basis_ask, "unstated") for g in groups_out):
            other = [g for g in groups_out if g["basis"] not in (basis_ask, "unstated")][0]
            notes.append(f"Figures are grouped by basis. You asked {BASIS_LABELS[basis_ask]}; the other basis "
                         f"({other['label']}) is also on file and is returned flagged as other basis. "
                         "The two are never converted, merged or averaged.")
        elif len(groups_out) > 1:
            notes.append("Figures are grouped by basis (" + "; ".join(g["label"] for g in groups_out)
                         + "). The two are never converted, merged or averaged.")

    # Per-report refinement: keep rows that agree with a request, else flag.
    by_report: dict[str, list[dict]] = {}
    for r in rows:
        by_report.setdefault(r["report_slug"], []).append(r)
    asks = [("band_basis", basis, _basis_key, "different_basis", "basis"),
            ("denominator", None if family_mode else denominator, _lc, "different_basis", "denominator"),
            ("segment", segment, _lc, "different_segment", "segment"),
            ("statistic", statistic, _lc, "different_statistic", "statistic")]
    for slug, grp in by_report.items():
        for field_, want, norm, match, label in asks:
            if want is None or not str(want).strip():
                continue
            agree = [r for r in grp if norm(r[field_]) == norm(want)]
            if agree:
                grp[:] = agree
            else:
                for r in grp:
                    _flag(r, match, f"{label}: report prints '{r[field_] or 'not stated'}', you asked for '{want}'")
    rows = [r for grp in by_report.values() for r in grp]

    # Band: containing band, else the bands either side, per report and basis.
    unplaced = 0
    context: list[dict] = []
    pb = parse_band(band) if band not in (None, "") else None
    if band not in (None, "") and pb is None:
        notes.append(f"The requested band '{band}' could not be read, so bands were not matched.")
    if band in (None, "") and not names_non_size_basis(metric, basis_hint, denominator) \
            and _basis_key(basis) not in NON_SIZE_BASES:
        # No size asked and no other basis named: a band that is not company size (ACV, ARPA, a price tier, headcount)
        # must not share the default table with ARR bands (ask_questions id 106). Fail open: when nothing else is on
        # file the rows stay, with a note.
        other_basis = [r for r in rows if not size_basis_comparable(r["band_basis"])]
        if other_basis:
            shown = sorted({f"{r['band']} ({r['segment'] or r['band_basis']})" for r in other_basis})[:4]
            if len(other_basis) < len(rows):
                rows = [r for r in rows if size_basis_comparable(r["band_basis"])]
                # Run 18, finding 1: a share-of-companies distribution is set aside, not dropped, so the answer can draw it as its
                # own chart. It never joins the metric's table (a bucket's share is not a typical value of the metric).
                distribution_rows = [r for r in other_basis if is_share_distribution(r)]
                rest = [r for r in other_basis if not is_share_distribution(r)]
                if rest:
                    shown = sorted({f"{r['band']} ({r['segment'] or r['band_basis']})" for r in rest})[:4]
                    notes.append(f"{len(rest)} figure(s) banded by something other than company size "
                                 f"(for example {'; '.join(shown)}) were left out. Ask for that basis by name "
                                 "(ACV, ARPA, a price tier, employees) to see them.")
                if distribution_rows:
                    reps = sorted({r["report"] for r in distribution_rows})
                    notes.append(f"{len(distribution_rows)} figure(s) print the share of companies in each bucket of this metric "
                                 f"({'; '.join(reps)}). They are not a typical value, so they are not in the figures above; code "
                                 "draws them as their own distribution chart under the answer. Do not quote those shares.")
            else:
                notes.append(f"Every figure on file for this metric is banded by something other than company size "
                             f"(for example {'; '.join(shown)}); they are returned as printed.")
    if pb is not None and pb["kind"] == "money" and _basis_key(basis) not in NON_SIZE_BASES:
        other_basis = [r for r in rows if not size_basis_comparable(r["band_basis"])]
        if other_basis:
            rows = [r for r in rows if size_basis_comparable(r["band_basis"])]
            shown = sorted({f"{r['band']} ({r['segment'] or r['band_basis']})" for r in other_basis})[:4]
            notes.append(f"{len(other_basis)} figure(s) are banded on something other than company ARR or revenue "
                         f"(for example {'; '.join(shown)}), so they were not matched against the size you asked and are left out.")
    if pb is not None:
        groups: dict[tuple, list[dict]] = {}
        for r in rows:
            groups.setdefault((r["report_slug"], _basis_key(r["band_basis"])), []).append(r)
        kept: list[dict] = []
        far_rows: list[dict] = []
        for g in groups.values():
            placed = [(r, parse_band(r["band"])) for r in g]
            ok = [(r, b) for r, b in placed if b is not None and b["kind"] == pb["kind"]]
            unplaced += len(g) - len(ok)
            for r, b in placed:
                if b is None or b["kind"] != pb["kind"]:
                    if population_text is not None and not (segment and str(segment).strip()) \
                            and not segment_is_all(r.get("segment")) and not _segment_named(r, population_text) \
                            and not (row_populations(r) and _covered(row_populations(r), asked_populations(population_text))):
                        # A context row only frames the asked band, so it is an all-company row. A segment row (a
                        # financing, region or solution-type split) the question did not name is left out and counted.
                        lab = segment_group_of(r.get("segment"))[0]
                        pop_out["counts"][lab] = pop_out["counts"].get(lab, 0) + 1
                        pop_out["n"] += 1
                        continue
                    r["band_context"] = True
                    shown = (r["band"] or "").strip() or "no band"
                    seg = (r["segment"] or "").strip()
                    _flag(r, "adjacent_band",
                          f"band not stated or does not apply: the report prints '{shown}'"
                          + (f" for {seg}" if seg and _lc(seg) != "all" else " (all company sizes)")
                          + f", not the size you asked ('{band}')")
                    context.append(r)
            inside = [r for r, b in ok if b["lo"] <= pb["lo"] and pb["hi"] <= b["hi"]
                      or _lc(r["band"]) == _lc(band)]
            if inside:
                kept += inside
                continue
            overlap = [(r, b) for r, b in ok if b["lo"] <= pb["hi"] and pb["lo"] <= b["hi"]]
            if overlap:
                for r, _ in overlap:
                    _flag(r, "adjacent_band", f"band: report prints '{r['band']}', you asked for '{band}'")
                kept += [r for r, _ in overlap]
                continue
            below = [(r, b) for r, b in ok if b["hi"] <= pb["lo"]]
            above = [(r, b) for r, b in ok if b["lo"] >= pb["hi"]]
            pick = []
            if below:
                top = max(b["hi"] for _, b in below)
                pick += [r for r, b in below if b["hi"] == top]
            if above:
                bot = min(b["lo"] for _, b in above)
                pick += [r for r, b in above if b["lo"] == bot]
            for r in pick:
                _flag(r, "adjacent_band", f"band: report prints '{r['band']}', you asked for '{band}'")
            # Run 18, finding 2: the nearest band a report prints is only "adjacent" when it is near the asked one. ChartMogul
            # Billing 2025 prints ARR growth for Under $1M ARR only, and that rode into a $10M-$20M answer as "adjacent band".
            near = [r for r in pick if band_is_near(parse_band(r["band"]), pb)]
            far_rows += [r for r in pick if r not in near]
            kept += near
        if far_rows and not kept and not context:
            kept = far_rows          # fail open: when nothing else is on file the far rows stay, flagged as adjacent
        elif far_rows:
            shown = sorted({f"{r['band']} ({r['report']})" for r in far_rows})[:4]
            notes.append(f"{len(far_rows)} figure(s) print only a band far from the size you asked (for example {'; '.join(shown)}), "
                         "so they were left out.")
        rows = kept + context
        if unplaced:
            notes.append(f"{unplaced} figure(s) have a band that cannot be placed against a size "
                         "(for example 'All' or a financing segment). They are not the band you asked; "
                         f"at most {ALL_SIZES_CAP} (newest edition per publisher) are returned below the "
                         "exact and adjacent-band figures, labelled as context.")

    _fallback_pool = list(rows)          # round 3, A9: every row that passed the band, basis and segment filters
    # Editions.
    if not all_editions and not (year is not None and str(year).strip()):
        ed = report_editions(rows)
        newest: dict[tuple, tuple] = {}
        for r in rows:
            f = _family(r)
            e = ed[r.get("report_slug") or r.get("report")]
            if f not in newest or e > newest[f]:
                newest[f] = e
        older = sorted({(r["report"], r["report_year"]) for r in rows
                        if ed[r.get("report_slug") or r.get("report")] < newest[_family(r)]})
        before_editions = rows
        rows = [r for r in rows if ed[r.get("report_slug") or r.get("report")] == newest[_family(r)]]
        kept_older = older_edition_exact_rows(before_editions, rows, ed, newest, band, list(lib.list_benchmark_reports()))
        if kept_older:
            rows = rows + kept_older
            _kept_names = {(r["report"], r["report_year"]) for r in kept_older}
            older = [o for o in older if o not in _kept_names]
            for fam_name in sorted({r["report"] for r in kept_older}):
                notes.append(f"{fam_name} is an older edition, kept because the newest edition prints only an adjacent band "
                             "and this one prints the band asked. It is marked (older edition).")
        if default_window and newest:
            # The recent window also applies to the newest edition of each report: one whose newest
            # edition is more than EDITION_WINDOW_YEARS before the newest on file (any publisher) is
            # left out, and named. The newest family always stays, so the window is never empty.
            cutoff = max(e[0] for e in newest.values()) - EDITION_WINDOW_YEARS
            old_fams = {f for f, e in newest.items() if 0 < e[0] < cutoff}
            if old_fams:
                gone = sorted({(r["report"], r["report_year"]) for r in rows if _family(r) in old_fams},
                              key=lambda t: (-_year_num(t[1]), t[0]))
                rows = [r for r in rows if _family(r) not in old_fams]
                if gone:
                    notes.append("Older editions outside the recent window were left out: "
                                 + "; ".join(f"{n} ({y})" for n, y in gone)
                                 + ". Ask \"since <year>\" or \"historically\" for them.")
        if older:
            notes.append("Older editions exist and were left out: "
                         + "; ".join(f"{n} ({y})" for n, y in older)
                         + ". Ask for all editions to see change over time.")
        rep = {r["report_slug"]: r for r in lib.list_benchmark_reports()}
        for fam, e in newest.items():
            later = [x for x in rep.values() if _family(x) == fam and _edition_order(x)[:2] > e[:2]]
            if later:
                later.sort(key=_edition_order, reverse=True)
                notes.append(f"The newest {later[0]['report'] or fam[1]} on file ({later[0]['report_year']}) "
                             f"has no figure for this; the {e[0]} edition is the newest that does.")

    elif all_editions and (recent_window or from_year):
        rows, window_note = apply_edition_window(rows, from_year)
        if window_note:
            notes.append(window_note)

    # Republished figures: one series with the source they cite, never a second source.
    rep_meta = {r["report_slug"]: r for r in lib.list_benchmark_reports()}
    if any(m.get("cited_source") for m in rep_meta.values()):
        rows, rep_notes = collapse_republished(rows, rep_meta)
        notes += rep_notes

    # The recency window (opt-in, a plain lookup only): after the band, basis, segment and non-size-band
    # filters, so a dropped row can never set the anchor, and before the sort and every cap, so old rows cannot
    # crowd newer ones out. Off when history, a named year or all editions was asked.
    period_info = None
    long_run_out = 0
    if period_window and not all_editions and not (year is not None and str(year).strip()):
        # A multi-year scorecard is not current data: out of a default lookup (and counted), back in when history,
        # a year or every edition is asked.
        n0 = len(rows)
        rows = [r for r in rows if not is_long_run(r)]
        long_run_out = n0 - len(rows)
        rows, period_info = apply_period_window(rows)
        fb = older_fallback_rows(_fallback_pool, rows, band)
        if fb:
            rows = rows + fb
            names = sorted({f"{r['report']} (data year {r['older_data_year']})" for r in fb})
            notes.append("Older data shown because no report inside the recent window prints this band: " + "; ".join(names) + ".")
            if period_info:
                period_info["left_out"] = max(period_info.get("left_out", 0) - len(fb), 0)

    # Newest edition first, always: when a cap cuts rows it cuts the oldest.
    wants = statistic_wants(f"{metric} {basis_hint}")
    mark_period_gap(rows)
    rows.sort(key=lambda r: (r["basis_rank"], r.get("asked_pop") is None,     # a group the question named before all-company rows
                             bool(r.get("older_fallback")), _MATCH_RANK[r["match"]], r["band_context"],
                             is_estimate(r),        # an actual before a plan or expectation, whatever their periods (a plan never takes an actual's slot)
                             is_company_row(r),     # a single company's rows after the group's aggregate rows
                             r["period_gap"],       # within a report, the newest data period first (FY2025 before FY2024)
                             statistic_rank(stat_of(r), wants),   # median first, extremes last (a cap cuts the last)
                             -period_year(r["data_period"]),            # newest data period first across reports
                             _has_sample_size(r),   # then a survey that states its sample before a guide that does not
                             -_year_num(r["report_year"]),
                             _lc(r["segment"]) if is_company_row(r) else "",     # a company's rows: newest edition first, then by name
                             r["source"], r["report"], r["band_basis"],
                             (parse_band(r["band"]) or {"lo": 0})["lo"], r["statistic"]))
    ctx_rows = [r for r in rows if r["band_context"]]
    # Round 18, item 3: the cap counts CELLS (one report, period, segment, band and metric), not rows. A cell's weak, typical and good
    # figures are one figure's three ends; cutting by row kept the medians and the weak-end quartile and dropped the other quartile of
    # the same group (turn 327's CAC ratio block lost its Weak column). Rows come sorted, so the first ALL_SIZES_CAP cells are kept whole.
    cell_of = lambda r: (r.get("report_slug"), _lc(r.get("data_period")), _lc(r.get("segment")), _lc(r.get("band")), _lc(r.get("metric")))
    cells: list = []
    for r in ctx_rows:
        c = cell_of(r)
        if c not in cells:
            cells.append(c)
    if len(cells) > ALL_SIZES_CAP:
        keep = set(cells[:ALL_SIZES_CAP])
        drop = {id(r) for r in ctx_rows if cell_of(r) not in keep}
        rows = [r for r in rows if id(r) not in drop]
        notes.append(f"{len(drop)} further all-sizes figure(s) were not sent (cap {ALL_SIZES_CAP}).")
    total = len(rows)
    truncated = total > limit
    if truncated:
        notes.append(f"{total} figures match; showing the first {limit}"
                     + (" (newest first; the oldest are left out)" if all_editions else "")
                     + ". Narrow the request (band, segment, statistic, year).")
        if family_mode and len(groups_out) > 1:
            # Keep both bases in view: each group gets an equal share of the cap first.
            share = max(limit // len(groups_out), 1)
            by_g: dict[str, list[dict]] = {}
            for r in rows:
                by_g.setdefault(r["basis_group"], []).append(r)
            keep = {g: v[:share] for g, v in by_g.items()}
            spare = limit - sum(len(v) for v in keep.values())
            for g, v in by_g.items():
                extra = v[share:share + max(spare, 0)]
                keep[g] += extra
                spare -= len(extra)
            rows = [r for r in rows if r in keep[r["basis_group"]]]
        else:
            rows = rows[:limit]
    if distribution_rows and not all_editions and not (year is not None and str(year).strip()):
        ed_d = report_editions(distribution_rows)
        top_d: dict = {}
        for r in distribution_rows:
            f, e = _family(r), ed_d[r.get("report_slug") or r.get("report")]
            top_d[f] = max(top_d.get(f, e), e)
        distribution_rows = [r for r in distribution_rows if ed_d[r.get("report_slug") or r.get("report")] == top_d[_family(r)]]
    for r in rows + distribution_rows:
        r["family_key"] = family_label(_family(r))      # the publisher family (the "Same series as" override where set)
        r.pop("series_override", None)
    return {"rows": rows, "distribution_rows": distribution_rows, "resolution": resolution, "notes": notes, "groups": groups_out, "total_matching": total,
            "returned": len(rows), "truncated": truncated, "unplaced_bands": unplaced, "variants_asked": asked_variants,
            "illustrative_left_out": illustrative_left_out, "illustrative_ids": illustrative_ids,
            "period_window": period_info, "std_duplicates": std_dups, "population_left_out": pop_out, "asked_missing": asked_miss,
            "long_run_left_out": long_run_out}


# --- coverage ------------------------------------------------------------------

def coverage(lib, metric: str | None = None) -> dict:
    """What can be asked for: reports (with year, link status), bands, bases,
    segments, statistics and denominators present, optionally for one metric."""
    landings = resolve_landings(lib)
    where, args = "", ()
    resolution: list[dict] = []
    if metric:
        idx = _load_metric_index(lib)
        resolution = resolve_metric(lib, metric, idx)
        names = {_lc(metric)}
        for r in resolution:
            names |= _names_for(idx, r["canonical"])
        where = f"WHERE lower(trim(metric)) IN ({','.join('?' for _ in names)})"
        args = tuple(names)
    cur = [dict(r) for r in lib.conn.execute(
        f"""SELECT report_slug, source, report, report_year, band_basis, band, segment,
                   denominator, statistic FROM benchmark_figures {where}""", args)]
    apply_report_overrides(lib, cur)
    reports: dict[str, dict] = {}
    sets = {k: set() for k in ("bands", "band_basis", "segments", "statistics", "denominators")}
    for r in cur:
        d = reports.setdefault(r["report_slug"], {
            "report_slug": r["report_slug"], "source": r["source"], "report": r["report"],
            "report_year": r["report_year"], "figures": 0,
            "link": landings.get(r["report_slug"], {}).get("url", "")})
        d["figures"] += 1
        sets["bands"].add(r["band"])
        sets["band_basis"].add(r["band_basis"])
        sets["segments"].add(r["segment"])
        sets["statistics"].add(r["statistic"])
        sets["denominators"].add(r["denominator"])
    return {"metric": metric, "resolution": resolution,
            "reports": sorted(reports.values(), key=lambda d: (d["source"], d["report_year"], d["report"])),
            **{k: sorted(v, key=lambda s: ((parse_band(s) or {"lo": 1e18})["lo"], s)) if k == "bands" else sorted(v)
               for k, v in sets.items()}}


# --- digests and metric cards -------------------------------------------------

def _article_out(a: dict) -> dict:
    return {"article_id": a["id"], "title": a.get("title") or "", "url": a.get("url") or "",
            "source": a.get("source") or "", "published_at": a.get("published_at") or "",
            "summary": a.get("summary") or "", "text": a.get("content") or ""}


def get_digest(lib, ref) -> dict | None:
    """The FULL stored text of a benchmark digest, by article id or report
    slug. Bypasses the Buddy prompt cut-off. None when nothing matches or the
    article is not a digest."""
    from .db import DIGEST_TAG
    s = str(ref).strip()
    art = None
    if s.isdigit():
        art = lib.get_article(int(s))
    if art is None and s:
        row = lib.conn.execute("SELECT article_id FROM benchmark_reports WHERE report_slug = ?", (s,)).fetchone()
        if row and row["article_id"]:
            art = lib.get_article(row["article_id"])
        if art is None:
            hits = [r["id"] for r in lib.conn.execute("SELECT id, url FROM articles WHERE url LIKE ?", (f"%digest={s}%",))
                    if _digest_slug_of(r["url"]) == s]
            if len(hits) == 1:
                art = lib.get_article(hits[0])
    if not art or DIGEST_TAG not in (art.get("tags") or []):
        return None
    return _article_out(art)


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _lc(name)).strip("-")


def metric_card(lib, canonical: str, card_url: str = "") -> dict | None:
    """The combined metric card (workbook definition) for a canonical metric:
    the Archive article at the registry's card URL, else the digest article
    saas-metric-<name>."""
    art = lib.get_article_by_url(card_url) if card_url else None
    if art is None:
        slug = "saas-metric-" + _slugify(canonical)
        hits = [r["id"] for r in lib.conn.execute("SELECT id, url FROM articles WHERE url LIKE ?", (f"%digest={slug}%",))
                if _digest_slug_of(r["url"]) == slug]
        art = lib.get_article(hits[0]) if len(hits) == 1 else None
    return _article_out(art) if art else None


def metric_definition(lib, name: str) -> dict:
    """The workbook card and alias list for a metric. {"found": False} when
    the name is not in the registry. An alias used by several metrics returns
    every card, flagged ambiguous. `card` is None when the registry knows the
    metric but no card article is stored."""
    idx = _load_metric_index(lib)
    res = resolve_metric(lib, name, idx)
    if not res:
        return {"found": False, "name": name, "metrics": []}
    out = []
    for r in res:
        c = r["canonical"]
        out.append({"canonical_metric": c, "match": r["match"], "aliases": sorted(_names_for(idx, c) - {c.casefold()}),
                    "card_url": idx["card"].get(c, ""), "card": metric_card(lib, c, idx["card"].get(c, ""))})
    return {"found": True, "name": name, "ambiguous": len(res) > 1 and res[0]["match"] == "ambiguous_alias",
            "metrics": out, "precedence": "The workbook card governs; other sources define it differently, newest first."}


# --- cross-report summary ------------------------------------------------------

def summarize(rows: list[dict]) -> dict:
    """Median, min and max over rows, only when every row agrees on basis,
    denominator, band, segment, statistic and unit and has a numeric value.
    Otherwise refuses and says why. Any number returned is labelled
    "derived, not in report"."""
    rows = [r for r in rows]
    if len(rows) < 2:
        return {"refused": True, "reason": "fewer than two figures; nothing to summarize"}
    if any(r.get("value_num") is None for r in rows):
        return {"refused": True, "reason": "at least one figure has a value that is not a plain number"}
    for f in ("band_basis", "denominator", "band", "segment", "statistic", "unit", "canonical_metric"):
        if len({_lc(r.get(f)) for r in rows}) > 1:
            return {"refused": True, "reason": f"the figures differ in {f.replace('_', ' ')}, so a combined number would mix things that are not the same"}
    vals = [float(r["value_num"]) for r in rows]
    return {"refused": False, "label": "derived, not in report", "count": len(vals),
            "median": _stats.median(vals), "min": min(vals), "max": max(vals), "unit": rows[0].get("unit", "")}


# --- metric names found by full-text search (the trigger beyond the registry) --------

_NAME_STOP = set("""the and for are was were what whats how does did can could should would will with that this these
 those our your their from into than then have has had its not but any per about over under between against among
 as of at in on to by an a or is be we us it i you do""".split())
FTS_NAME_MAX = 4
FTS_NAME_POOL = 2000


def _stem(w: str) -> str:
    for suf in ("ies", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


# Spellings of the same expense line, folded to one short token on BOTH sides (the question
# and the stored name) so "sales and marketing", "S&M" and "S&M % of Revenue" meet.
_ABBR_PHRASES = (
    (re.compile(r"sales\s*(?:and|&)\s*marketing"), "sm"),
    (re.compile(r"general\s*(?:and|&)\s*administrative"), "ga"),
    (re.compile(r"research\s*(?:and|&)\s*development"), "rd"),
    (re.compile(r"(?<![a-z0-9])s\s*&\s*m(?![a-z0-9])"), "sm"),
    (re.compile(r"(?<![a-z0-9])g\s*&\s*a(?![a-z0-9])"), "ga"),
    (re.compile(r"(?<![a-z0-9])r\s*(?:&|and)\s*d(?![a-z0-9])"), "rd"),
)
_KEEP_SHORT = {"sm", "ga", "rd"}
# Headcount words that name the same stored metric (Total employees, ...). Deliberately
# small; "ARR per head" is a different metric and is not here.
_TOKEN_SYNONYMS = {"headcount": "employees", "ftes": "employees", "fte": "employees",
                   "staff": "employees", "workforce": "employees", "employees": "employees"}


def _sig_tokens(text: str) -> list[str]:
    t = _lc(text)
    for rx, rep in _ABBR_PHRASES:
        t = rx.sub(f" {rep} ", t)
    out = []
    for w in re.findall(r"[a-z0-9]+", t):
        if (len(w) <= 2 and w not in _KEEP_SHORT) or w in _NAME_STOP:
            continue
        out.append(_stem(_TOKEN_SYNONYMS.get(w, w)))
    return out


# Words that name a company's size or a denominator, not a metric. A stored name made only of
# these ("Annual Revenue ($M)", "Revenue in Year 1", "Annual R&D Spend") is a size field or
# a context phrase; a question that happens to contain the words is not asking for it.
_GENERIC_NAME_WORDS = {"annual", "revenue", "arr", "year", "spend", "spending", "total", "company",
                       "size", "stage", "growth", "cost", "costs", "amount"}
_PAREN = re.compile(r"\([^)]*\)")
_OPTIONAL_NAME_WORDS = {"total", "annual"}
_FAMILY_DROP_WORDS = frozenset({"total"})
# "S&M % of Revenue": the denominator is part of the name but a question asking for S&M
# spend at some revenue size rarely repeats it (and the caller masks the size phrase).
_DENOM_TAIL = re.compile(r"(?:\bas\s+an?\s+)?(?:%|percent(?:age)?)\s+of\s+(?:(?:total|net|annual)\s+)*(?:revenue|arr)\s*$")


def name_key(name: str) -> frozenset:
    """The significant words of a metric name with any parenthetical and symbols removed, and
    without "total": "Gross Margin", "Gross Margin %", "Gross Margin % (LTM)" and "Gross Margin -
    Total" share one key (a family). "Gross Margin - Subscription" is a different one. "Annual" is
    kept: "Annual R&D Spend" is a size field, not a variant of "R&D Spend"."""
    return frozenset(_sig_tokens(_PAREN.sub(" ", name or ""))) - _FAMILY_DROP_WORDS


def _min_span(seq: list[str], need: list[str]) -> int:
    """Smallest window (in significant words) of `seq` that holds every word of `need`; 10**6 if none."""
    pos = {t: [i for i, x in enumerate(seq) if x == t] for t in need}
    if any(not v for v in pos.values()):
        return 10**6
    best = 10**6
    for start in sorted({i for v in pos.values() for i in v}):
        ends = []
        for t in need:
            nxt = [i for i in pos[t] if i >= start]
            if not nxt:
                break
            ends.append(min(nxt))
        else:
            best = min(best, max(ends) - start)
    return best


# Round 3, A3: a stored name made only of count words ("number of companies", "customer companies", "respondents") is a
# sample-size row, not a metric. The word "company" in "a $20M-$50M company" must never reach it; it is detected only when
# the question asks for a count.
_COUNT_NAME_WORDS = {"number", "count", "company", "companie", "customer", "respondent", "firm", "sample", "size", "n",
                     "participant", "survey", "total"}
_COUNT_ASK = re.compile(r"\bhow\s+many\b|\bnumber\s+of\b|\bcount\s+of\b|\bsample\s+size\b|\brespondents?\b|"
                        r"\bparticipants?\b|\bn\s*=|\bhow\s+big\s+(?:is|was)\s+the\s+(?:sample|survey)\b", re.I)


def _is_count_name(tokens: list[str]) -> bool:
    return bool(tokens) and all(t in _COUNT_NAME_WORDS or _stem(t) in _COUNT_NAME_WORDS for t in tokens)


_PRICING_PHRASE = re.compile(r"^(?:usage|consumption|seat|per[- ]seat|subscription|hybrid|outcome|value)[- ]?(?:based)?\s+pricing\b", re.I)


def detect_stored_metric_names(lib, text: str) -> list[str]:
    """Raw metric names in `benchmark_figures` that the question names, for
    metrics not in the registry. Deterministic, no model call.

    Candidates come from full-text search over the metric column using the
    question's words. A stored name counts only when:
    - its base name (a trailing "(full and part-time)" qualifier is ignored) has at least
      two significant words, and EVERY one of them appears in the question;
    - those words sit close together (within the name's length plus 3 significant words),
      so "annual" in one clause and "spend" in another do not make "Annual R&D Spend";
    - at least one of them is not a generic size or denominator word (annual, revenue, arr,
      year, spend, total, ...).
    The caller decides whether the question also carries benchmark context.
    Longest names first, at most FTS_NAME_MAX."""
    seq = _sig_tokens(text)
    toks = list(dict.fromkeys(seq))
    if len(toks) < 2:
        return []
    # The index tokenizes a stored "S&M % of Revenue" as s, m, revenue, so an abbreviation
    # token is searched as its letters too; the exact test below uses the folded tokens.
    pool_toks = []
    for t in toks:
        pool_toks += list(t) if t in _KEEP_SHORT else [t]
    pool_toks += [w for w in _TOKEN_SYNONYMS if _stem(_TOKEN_SYNONYMS[w]) in toks]
    q = "metric : (" + " OR ".join(f'"{t}"' for t in dict.fromkeys(pool_toks)) + ")"
    try:
        names = [r[0] for r in lib.conn.execute(
            """SELECT DISTINCT f.metric FROM benchmark_figures_fts x
               JOIN benchmark_figures f ON f.id = x.rowid
               WHERE benchmark_figures_fts MATCH ? LIMIT ?""", (q, FTS_NAME_POOL))]
    except Exception:
        return []
    have = set(toks)
    hits = []
    for n in names:
        nt = list(dict.fromkeys(_sig_tokens(_PAREN.sub(" ", n))))
        if len(nt) < 2:
            continue
        if _is_count_name(nt) and not _COUNT_ASK.search(text or ""):
            continue
        if _PRICING_PHRASE.match(_PAREN.sub(" ", n).strip()):
            continue            # round 15: "usage based pricing" is a dimension the question names, never a second metric
        # Every word of the name must be in the question, except "total"/"annual", which
        # a question often leaves out ("headcount" for "Total employees").
        missing = [t for t in nt if t not in have]
        tail = _DENOM_TAIL.search(_lc(_PAREN.sub(" ", n)))
        optional = _OPTIONAL_NAME_WORDS | (set(_sig_tokens(tail.group(0))) if tail else set())
        if any(t not in optional for t in missing):
            continue
        # Leaving a qualifier out must not leave a generic word to carry the match
        # ("Annual R&D Spend" with "annual" dropped is "R&D spend", a size-field name).
        if missing and any(t in _GENERIC_NAME_WORDS or _stem(t) in _GENERIC_NAME_WORDS
                           for t in nt if t not in optional):
            continue
        if all(t in _GENERIC_NAME_WORDS or _stem(t) in _GENERIC_NAME_WORDS for t in nt if t in have):
            continue
        present = [t for t in nt if t in have]
        if _min_span(seq, present) > len(present) + 3:
            continue
        hits.append((len(nt), n))
    hits.sort(key=lambda h: (-h[0], h[1].casefold()))
    out: list[str] = []
    seen: set = set()
    for _, n in hits:
        # One name per metric: "Gross Margin", "Gross Margin %" and "Gross Margin % (LTM)" are
        # one, and must not crowd a second real metric out of the cap.
        k = name_key(n) or n.casefold()
        if k not in seen:
            seen.add(k)
            out.append(n)
    return out[:FTS_NAME_MAX]


# --- expense families and basis groups (opex by function, 2026-10) ---------------
#
# A function's spend ("S&M expense", "Sales and marketing", "S&M % of Revenue") is stored
# under many names, and the basis (revenue or ARR) is often only in the `denominator`
# column. Names are matched by RULES, never by a hand-filled list: about 8,600 distinct
# names are stored and a list would go stale with every load. The guard is a strict
# whitelist: after the function words are taken out, every remaining word of the name
# must be an expense or denominator word, so "Marketing Expenses per $ of New Logo ARR",
# "S&M efficiency" and "S&M headcount as % of employees" are a different measure and
# never join a family. A row also needs a percent form (a revenue or ARR denominator, a
# "%" in the name, or a percent unit), so a dollar amount is not a ratio family member.

FAMILY_LABELS = {"sm": "Sales and marketing expense", "rd": "Research and development expense",
                 "ga": "General and administrative expense", "cs": "Customer success expense",
                 "opex": "Total operating expense"}
FUNCTION_FAMILIES = ("sm", "rd", "ga", "cs")
BY_FUNCTION_LABEL = "Operating expenses by function"
# A question that asks for "expense as a percent of revenue" and names no function means every
# spend function and the total where a report prints it. One lookup term, so it takes one of the
# four sub-query slots, not five.
GENERIC_EXPENSE_LABEL = "Expense lines as a percent of revenue (all functions)"
GENERIC_EXPENSE_KEYS = FUNCTION_FAMILIES + ("opex",)
# Reports that print Sales and Marketing as two categories (never an S&M total). They belong to
# an S&M request as two separate lines.
SPLIT_SM_KEYS = ("sales", "mkt")
_SPLIT_SM_WORDS = {"sales": "sales", "marketing": "mkt"}
# When a size is asked, rows whose band cannot be placed against it (printed "All", "total
# population", or a segment such as a financing source) are sent as labelled context, newest
# edition per publisher, at most this many, after the exact and adjacent-band rows.
ALL_SIZES_CAP = 4
_EXPENSE_WORD = re.compile(r"\b(?:expenses?|spend(?:ing)?|opex)\b")
# The generic phrase inside a whole question ("What are operating expenses as a percent of revenue?").
_GENERIC_PHRASE = re.compile(
    r"\b(?:operating\s+)?(?:expenses?|opex|spend(?:ing)?)\s+(?:as\s+an?\s+)?(?:%|percent(?:age)?|pct|ratios?)"
    r"(?:\s+of\s+(?:(?:total|net|annual|gaap)\s+)*(?:revenue|arr))?|\bopex\s+ratios?\b|\bexpense\s+ratios?\b")
_PCT_CUE = re.compile(r"%|percent|pct|\bof\s+(?:revenue|arr)\b|\bratios?\b")

_FAMILY_FOLD = (
    (re.compile(r"customer\s+(?:success|support)"), " cs "),
    (re.compile(r"total\s+operating\s+expenses?|operating\s+expenses?|opex|total\s+expenses?"), " opex "),
)
# Words that may stay in a family name. Anything else (per, new, logo, efficiency, magic,
# cac, payback, headcount, employees, mix, growth, ...) means a different measure.
_FAMILY_WORDS = {"expense", "expenses", "spend", "spending", "cost", "costs", "percent", "pct",
                 "percentage", "revenue", "arr", "gaap", "total", "net", "annual", "ending", "average",
                 "the", "of", "as", "a", "an", "in", "and", "is", "share"}
_REQUEST_EXTRA = {"by", "function", "functions", "functional", "department", "departments", "at",
                  "for", "size", "line", "lines", "operating", "show", "me", "what"}
_PCT_NAME = re.compile(r"%|percent|pct")
_REV_DENOM = re.compile(r"(?:%|percent(?:age)?)\s+of\s+(?:(?:total|net|annual|gaap|ending)\s+)*revenue|\bof\s+revenue\b|%\s*revenue")
_ARR_DENOM = re.compile(r"(?:%|percent(?:age)?)\s+of\s+(?:(?:total|net|annual|gaap|ending|average|ending-period)\s+)*arr\b|\bof\s+(?:ending\s+)?arr\b|annual\s+recurring\s+revenue")

BASIS_LABELS = {"revenue": "as a percent of revenue", "arr": "as a percent of ARR",
                "unstated": "basis not stated"}
_BASIS_RANK_DEFAULT = {"revenue": 0, "arr": 1, "unstated": 2}


def denominator_basis(*texts) -> str:
    """"revenue", "arr" or "" from a denominator (or a name that carries one). ARR is
    checked first: "annual recurring revenue" would otherwise read as revenue."""
    t = _lc(" ".join(str(x or "") for x in texts))
    if _ARR_DENOM.search(t):
        return "arr"
    if _REV_DENOM.search(t):
        return "revenue"
    return ""


def _family_tokens(text: str) -> tuple[list[str], list[str]]:
    """(function keys found, leftover words) for a name or request."""
    t = _PAREN.sub(" ", _lc(text))
    for rx, rep in _ABBR_PHRASES:
        t = rx.sub(f" {rep} ", t)
    for rx, rep in _FAMILY_FOLD:
        t = rx.sub(rep, t)
    words = re.findall(r"[a-z0-9]+", t)
    funcs = [w for w in words if w in _KEEP_SHORT or w in ("cs", "opex")]
    rest = [w for w in words if w not in _KEEP_SHORT and w not in ("cs", "opex")]
    return funcs, rest


def expense_line_of(name: str, denominator: str = "", unit: str = "") -> str:
    """The family key ("sm", "rd", "ga", "cs", "opex") of a stored row, or "" when the
    row is not a percent-form expense line. One function key per name."""
    funcs, rest = _family_tokens(name)
    if not funcs:
        # "Sales" and "Marketing" printed as separate categories: two lines, never an S&M total.
        sm_words = {w for w in rest if w in _SPLIT_SM_WORDS}
        if len(sm_words) != 1 or any(w not in _FAMILY_WORDS and w not in sm_words for w in rest):
            return ""
        funcs = [_SPLIT_SM_WORDS[next(iter(sm_words))]]
        rest = [w for w in rest if w not in sm_words]
    if len(set(funcs)) != 1:
        return ""
    if any(w not in _FAMILY_WORDS for w in rest):
        return ""
    has_pct = bool(_PCT_NAME.search(_lc(name)) or denominator_basis(denominator, name)
                   or _PCT_NAME.search(_lc(unit)))
    if not has_pct:
        return ""
    # A denominator that is stated and is not revenue or ARR (dollars, employees, new logo
    # ARR) is another measure even when the name looks right.
    d = _lc(denominator)
    if d and not denominator_basis(d) and not _PCT_NAME.search(d) and denominator_group(d)[0] not in ("revenue", "arr"):
        return ""          # (round 16: a plain "total revenue" denominator, as Mostly Metrics' November edition prints it, is revenue)
    if d and denominator_basis(d) == "" and _PCT_NAME.search(d):
        return ""      # "percent of employees"
    return funcs[0]


def expense_family_request(text: str) -> list[str]:
    """Family keys a metric phrase asks for, or [] when it is not a family request. Every
    word must be a function, expense or denominator word, so "S&M efficiency" is not one."""
    if text.strip() == GENERIC_EXPENSE_LABEL:
        return list(GENERIC_EXPENSE_KEYS)
    funcs, rest = _family_tokens(text)
    low = _lc(text)
    if not funcs:
        # "expense as a percent of revenue", "spend as a percent of ARR": no function named.
        if (rest and all(w in _FAMILY_WORDS or w in _REQUEST_EXTRA for w in rest)
                and _EXPENSE_WORD.search(low) and _PCT_CUE.search(low)):
            return list(GENERIC_EXPENSE_KEYS)
        return []
    if any(w not in _FAMILY_WORDS and w not in _REQUEST_EXTRA for w in rest):
        return []
    if set(funcs) == {"opex"} and _PCT_CUE.search(low) and not re.search(r"\btotal\b", low):
        # "operating expenses as a percent of revenue" without "total": the spend functions too.
        return list(GENERIC_EXPENSE_KEYS)
    if "opex" in funcs and len(set(funcs)) == 1 and re.search(r"\bby\s+(?:function|department)|functional", low):
        return list(FUNCTION_FAMILIES)
    if set(funcs) == {"opex"} and re.search(r"\bfunction", low):
        return list(FUNCTION_FAMILIES)
    seen: list[str] = []
    for f in funcs:
        if f not in seen:
            seen.append(f)
    return seen


def asked_basis(text: str, denominator: str | None = None) -> str:
    """The basis a request names: "revenue", "arr" or "" (neither, or both)."""
    d = denominator_basis(denominator)
    if d:
        return d
    t = _lc(text)
    arr, rev = bool(_ARR_DENOM.search(t)), bool(_REV_DENOM.search(t))
    if arr and not rev:
        return "arr"
    if rev and not arr:
        return "revenue"
    return ""


def detect_expense_families(text: str) -> list[str]:
    """Metric terms to look up for a question that asks about a function's spend, by rules.
    "Operating expenses by function" is one term; named functions are one term each. A
    question must carry an expense or percent cue, not just the letters S&M."""
    low = _lc(text)
    approved = approved_expense_lines(text)
    if approved:
        return approved + [x for x in _detect_expense_families(text, low) if x not in approved]
    return _detect_expense_families(text, low)


def approved_expense_lines(text: str) -> list[str]:
    """The family lookup labels an approved "expense line" phrase adds to this text, in a fixed order. Empty when none."""
    vals = {v for k, v in approved_hits(text) if k == "expense_line"}
    order = ("sm", "rd", "ga", "cs", "opex")
    out = [FAMILY_LABELS[v] for v in order if v in vals]
    if "by_function" in vals:
        out.append(BY_FUNCTION_LABEL)
    if "all_functions" in vals:
        out.append(GENERIC_EXPENSE_LABEL)
    return out


def _detect_expense_families(text: str, low: str) -> list[str]:
    # Round 3, A2: "opex by function" with up to five words between ("what does opex look like by function") is the same ask.
    if re.search(r"\b(?:opex|operating\s+expenses?|expenses?|spend|spending|costs?)(?:\s+[a-z']+){0,5}?\s+by\s+"
                 r"(?:function|functions|department|departments|line|lines|functional\s+area)\b", low) \
            or re.search(r"\bfunctional\s+(?:spend|opex|expenses?)", low):
        return [BY_FUNCTION_LABEL]
    funcs, _ = _family_tokens(text)
    if not (set(funcs) - {"opex"}) and (expense_family_request(text) == list(GENERIC_EXPENSE_KEYS)
                      or (_GENERIC_PHRASE.search(low) and not re.search(r"\btotal\s+(?:operating\s+)?(?:expenses?|opex)", low))):
        return [GENERIC_EXPENSE_LABEL]
    # Round 4 (turn 205): "Which of S&M, R&D, and G&A is growing fastest?" names the lines and asks which moves most, with no
    # spend word. The splitter dropped S&M and no family was detected; a ranking question over two or more named lines is a
    # request for those lines' spend.
    ranked_lines = bool(ranking_intent(text, need_things=False)) and len(set(funcs) - {"opex"}) >= 2 and not re.search(r"headcount|employees|\bfte|people", low)
    if not funcs or not (ranked_lines or re.search(r"expense|spend|cost|opex|%|percent|budget|ratio|of\s+(?:revenue|arr)", low)):
        return []
    out: list[str] = []
    for f in funcs:
        if f in FAMILY_LABELS and f != "opex" and FAMILY_LABELS[f] not in out:
            out.append(FAMILY_LABELS[f])
    return out


# --- org structure and spend profile shapes (2026-11) ------------------------------
#
# "Org structure" means total FTE plus headcount by function. "Spend profile" means operating
# expenses by function plus cost of revenue (COGS) and gross margin. Each is one lookup term
# (a label, not a stored name) so the four-part cap holds; the rows are found by RULES on the
# stored name, like the expense families, never by a hand-filled list. Cost of revenue is
# returned as printed. Gross margin is its own row. Neither is ever computed from the other.

HEADCOUNT_FAMILY_LABEL = "Headcount by function"
COGS_FAMILY_LABEL = "Cost of revenue and gross margin"
SHAPE_LABELS = (HEADCOUNT_FAMILY_LABEL, COGS_FAMILY_LABEL)

_ORG_PHRASE = re.compile(
    r"\borg(?:aniz[a-z]*)?\s+(?:structure|chart)\b|\bteam\s+structure\b|\bheadcount\s+mix\b"
    r"|\bheadcount\s+by\s+(?:function|department|team)\b")
_SPEND_PHRASE = re.compile(
    r"\bspend\s+profile\b|\bcost\s+structure\b|\bexpense\s+profile\b|\bopex\s+and\s+cogs\b|\bcogs\s+and\s+opex\b")

_HC_FUNCTION_WORDS = {_stem(w) for w in (
    "engineering", "eng", "rd", "product", "sales", "sm", "marketing", "customer", "success", "support", "cs",
    "ga", "finance", "operations", "other", "people", "hr", "services", "professional", "implementation", "admin",
    "design")}
_HC_WORDS = {_stem(w) for w in (
    "employees", "total", "percent", "pct", "percentage", "count", "number", "mix", "function", "functions",
    "department", "departments", "team", "teams", "full", "time", "part", "share", "distribution", "breakdown")}
_COGS_PHRASE = re.compile(r"\bcogs\b|cost\s+of\s+(?:revenue|goods\s+sold|sales|subscription|services?)|\bhosting\b|\bcost\s+of\s+revenues?\b")
_GM_PHRASE = re.compile(r"gross\s+(?:profit\s+)?margin")
_COGS_WORDS = {_stem(w) for w in (
    "subscription", "services", "service", "professional", "support", "customer", "hosting", "percent", "pct",
    "percentage", "revenue", "arr", "total", "gaap", "cost", "costs", "cogs", "goods", "sold", "sales",
    "recurring", "expense", "expenses", "margin", "gross", "profit", "infrastructure", "cloud")}


def detect_shape_terms(text: str) -> list[str]:
    """Lookup terms for the question shapes: "org structure" adds Headcount by function; "spend
    profile" adds operating expenses by function and cost of revenue. Headcount first. Rules only.
    Bare "spend" is not a trigger: a function's spend already has its own family rule."""
    low = _lc(text)
    vals = {v for k, v in approved_hits(text) if k == "expense_line"}
    out: list[str] = []
    if _ORG_PHRASE.search(low) or "headcount_by_function" in vals:
        out.append(HEADCOUNT_FAMILY_LABEL)
    if _SPEND_PHRASE.search(low):
        out += [BY_FUNCTION_LABEL, COGS_FAMILY_LABEL]
    elif "cost_of_revenue" in vals:
        out.append(COGS_FAMILY_LABEL)
    return out


def headcount_family_row(name: str) -> bool:
    """True for a stored name that is a headcount count or mix: total employees, or a function's
    headcount or share of headcount. A ratio (ARR per FTE), a growth or attrition measure, or
    anything with a word outside the whitelist is not."""
    toks = _sig_tokens(_PAREN.sub(" ", name or ""))
    if _stem("employees") not in toks:
        return False
    return all(t in _HC_WORDS or t in _HC_FUNCTION_WORDS for t in toks)


def cogs_family_row(name: str, denominator: str = "", unit: str = "") -> str:
    """"cogs", "gross_margin" or "" for a stored row: a cost-of-revenue line (total, subscription,
    services, hosting) or gross margin, in a percent form."""
    low = _lc(_PAREN.sub(" ", name or ""))
    kind = "gross_margin" if _GM_PHRASE.search(low) else ("cogs" if _COGS_PHRASE.search(low) else "")
    if not kind:
        return ""
    toks = _sig_tokens(low)
    if any(t not in _COGS_WORDS for t in toks):
        return ""
    if not (_PCT_NAME.search(low) or denominator_basis(denominator, name) or _PCT_NAME.search(_lc(unit))):
        return ""
    d = _lc(denominator)
    if d and not denominator_basis(d) and not _PCT_NAME.search(d):
        return ""
    return kind


def shape_candidates(lib, label: str) -> list[dict]:
    """Every stored row that belongs to a shape label."""
    pairs = lib.conn.execute("SELECT DISTINCT metric, denominator, unit FROM benchmark_figures").fetchall()
    if label == HEADCOUNT_FAMILY_LABEL:
        good = [(p[0], p[1], p[2]) for p in pairs if headcount_family_row(p[0])]
    elif label == COGS_FAMILY_LABEL:
        good = [(p[0], p[1], p[2]) for p in pairs if cogs_family_row(p[0], p[1], p[2])]
    else:
        return []
    out: list[dict] = []
    for m, d, u in good:
        for r in lib.conn.execute(
                "SELECT * FROM benchmark_figures WHERE metric = ? AND denominator = ? AND unit = ?", (m, d, u)):
            out.append(dict(r))
    return out


def is_gross_margin_row(row: dict) -> bool:
    return bool(_GM_PHRASE.search(_lc(row.get("metric") or "")))


def basis_group_of(row: dict) -> str:
    return denominator_basis(row.get("denominator"), row.get("metric")) or "unstated"


def family_candidates(lib, keys: list[str]) -> list[dict]:
    """Every stored row whose name and denominator put it in one of the families."""
    keyset = set(keys)
    want = {"sm", "rd", "ga", "cs", "opex"} & keyset
    if "sm" in want:
        want |= set(SPLIT_SM_KEYS)
    if not want:
        return []
    pairs = lib.conn.execute("SELECT DISTINCT metric, denominator, unit FROM benchmark_figures").fetchall()
    good = [(p[0], p[1], p[2]) for p in pairs if expense_line_of(p[0], p[1], p[2]) in want]
    out: list[dict] = []
    for m, d, u in good:
        for r in lib.conn.execute(
                "SELECT * FROM benchmark_figures WHERE metric = ? AND denominator = ? AND unit = ?", (m, d, u)):
            out.append(dict(r))
    return out
