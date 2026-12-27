"""Server-side renderer for stored FP&A Buddy answers (2026-10).

The live /tools/fpa-buddy page renders an answer in the browser with a small
hand-rolled `mdToHtml`/`mdInline` pair (webapp/app.py). The server-rendered
surfaces (/ask/history, the Buddy past-questions rows, the admin feedback
card) used to show the same stored text as `_esc(text)` inside a `<p>`, so
paragraph breaks, `---` rules, `**bold**` and `##` headings all appeared as
literal characters. This module is the server twin of the live function: same
block rules, same inline rules, same [n] marker contract, so a stored answer
reads in the history the way it did live.

Trust model: an answer is model output, never admin-authored. Everything is
HTML-escaped first and only the fixed tags below are ever emitted. Raw HTML in
an answer stays inert text. Markdown links are NOT turned into anchors here
(the restricted side of the split with `_render_original_content_markdown`);
only a `[n]` marker that resolves inside the turn's own persisted citation
snapshot becomes a link, and only to an http(s) URL.

Not python-markdown: this mirrors the live JS rule for rule so the two cannot
drift in what they accept, and a parity test runs both on the same fixtures.
"""
from __future__ import annotations

import html
import itertools
import re

_HEADING = re.compile(r"^(#{1,4})\s+(.*)$")
_OL = re.compile(r"^\d+\.\s+(.*)$")
_UL = re.compile(r"^[-*]\s+(.*)$")
_HR = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


_SCOPE_COUNTER = itertools.count(1)


def new_scope() -> str:
    """A fresh id prefix for one answer, so [n] markers and source rows of different
    answers on one page never share an id."""
    return f"s{next(_SCOPE_COUNTER)}"


# Round 17: a citation marker never wraps onto a line by itself. A word joiner (U+2060, written as an entity so no invisible character
# sits in the source) goes right before every marker, and the space a writer left before it is dropped, so no break opportunity is left
# between the word or punctuation and its marker. The live page's mdInline does the same.
CITE_JOIN = "&#8288;"


def _inline(s: str, cites: list[dict], scope: str = "") -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"__([^_]+)__", r"<strong>\1</strong>", s)
    s = re.sub(r"(^|[^*])\*([^*\n]+)\*(?!\*)", r"\1<em>\2</em>", s)
    s = re.sub(r"(^|[^_])_([^_\n]+)_(?!_)", r"\1<em>\2</em>", s)

    def _cite(m: re.Match) -> str:
        i = int(m.group(1))
        if 1 <= i <= len(cites):
            c = cites[i - 1]
            url = str(c.get("url") or "")
            if scope:
                # Sources list (2026-10): a marker jumps to its row in the answer's own
                # "Sources (N)" disclosure and opens it. The row carries the link out.
                rid = f"src-{scope}-{i}"
                return (f'{CITE_JOIN}<sup class="cite"><a href="#{rid}" data-cite="{rid}" '
                        f'title="{_esc(c.get("title") or "")}">[{i}]</a></sup>')
            if re.match(r"https?://", url, re.I):
                return (f'{CITE_JOIN}<sup class="cite"><a href="{_esc(url)}" target="_blank" '
                        f'rel="noopener" title="{_esc(c.get("title") or "")}">[{i}]</a></sup>')
        return m.group(0)

    # Last, so injected markup is never re-processed; a literal [2026] stays text.
    return re.sub(r"[ \t]*\[(\d{1,2})\](?!\()", _cite, s)


_TABLE_ROW = re.compile(r"^\|.*\|$")
# A citation marker written after a row's closing pipe ("| 72% | FY2025 |[1]") would make the row
# plain text. The marker is moved into the row's last cell, so the row stays a row.
_MARKER_AFTER_ROW = re.compile(r"^(\|.*?)\s*\|\s*((?:\[\d{1,2}\]\s*)+)$")
# A line holding only invisible characters is a blank line, never an empty paragraph.
_INVISIBLE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u00a0]")


def move_row_markers(line: str) -> str:
    t = line.strip()
    if not t.startswith("|"):
        return line
    m = _MARKER_AFTER_ROW.match(t)
    if not m:
        return line
    return f"{m.group(1)} {m.group(2).strip()} |"
_TABLE_SEP_CELL = re.compile(r"^:?-{1,}:?$")


def _table_cells(t: str) -> list[str]:
    """Cells of one `| a | b |` row. A backslash-pipe is a literal pipe in a cell."""
    body = t[1:-1].replace("\\|", "\x00")
    return [c.strip().replace("\x00", "|") for c in body.split("|")]


NIL_CELL = "\u2014"
NIL_ATTR = ' class="ask-nil"'
SEE_TITLE = "See the numbers"
_BLOCK_OPEN = re.compile(r"^:::([A-Za-z][\w-]*)$")   # ":::chart", ":::srcline" or a kind a newer server may add
ABOUT_OPEN = re.compile(r"^:::\s+(\S.*)$")      # "::: About these reports (3)" opens a collapsed block, a line ":::" closes it


def _try_table(lines: list[str], i: int, cites: list[dict], scope: str = "") -> tuple[str, int] | None:
    """A markdown table starting at lines[i], or None. A table is a header row,
    a separator row (`|---|---|`) with the same number of cells, then body rows
    with the same number of cells. Anything else (no separator, ragged rows)
    returns None, so the caller renders the lines as ordinary text and nothing
    is dropped or thrown."""
    head = lines[i].strip()
    if i + 1 >= len(lines) or not _TABLE_ROW.match(head):
        return None
    sep = lines[i + 1].strip()
    if not _TABLE_ROW.match(sep):
        return None
    heads, seps = _table_cells(head), _table_cells(sep)
    n = len(heads)
    if n < 2 or len(seps) != n or not all(_TABLE_SEP_CELL.match(c) for c in seps):
        return None
    body: list[list[str]] = []
    j = i + 2
    while j < len(lines) and _TABLE_ROW.match(lines[j].strip()):
        row = _table_cells(lines[j].strip())
        if len(row) != n:
            return None
        body.append(row)
        j += 1
    out = ['<div class="table-frame ask-table" style="overflow-x:auto;overflow-y:hidden;"><table><thead><tr>']
    out += [f"<th>{_inline(c, cites, scope)}</th>" for c in heads]
    out.append("</tr></thead><tbody>")
    for row in body:
        # data-label carries the column name for the stacked phone layout (CSS ::before).
        # A cell that is exactly "—" (no figure for that level) carries ask-nil, so the stacked phone layout can hide it.
        # A Page cell never wraps ("pp. 15 and 21" broke over three lines at 1767px): the Page column, and the Page row of a mix table.
        page_row = row[0].strip() == "Page"
        def _cls(k, c):
            cl = (["ask-nil"] if c.strip() == NIL_CELL else []) + (["ask-pg"] if (heads[k].strip() == "Page" or (page_row and k)) else [])
            return f' class="{" ".join(cl)}"' if cl else ""
        out.append("<tr>" + "".join(f'<td data-label="{_esc(heads[k])}"{_cls(k, c)}>{_inline(c, cites, scope)}</td>'
                                    for k, c in enumerate(row)) + "</tr>")
    out.append("</tbody></table></div>")
    return "".join(out), j


def render_answer_markdown(text: str, cites: list[dict] | None = None, scope: str = "") -> str:
    cites = cites or []
    out: list[str] = []
    para: list[str] = []
    list_type: str | None = None

    def close_list() -> None:
        nonlocal list_type
        if list_type:
            out.append(f"</{list_type}>")
            list_type = None

    def flush_para() -> None:
        nonlocal para
        if para:
            out.append("<p>" + "<br>".join(para) + "</p>")
            para = []

    lines = [move_row_markers(x) for x in (text or "").split("\n")]
    i = 0
    shaped = False
    newer = False
    while i < len(lines):
        t = _INVISIBLE.sub("", lines[i]).strip() if not lines[i].strip().startswith("|") else lines[i].strip()
        tbl = _try_table(lines, i, cites, scope) if t.startswith("|") else None
        if tbl:
            flush_para(); close_list()
            out.append(tbl[0])
            i = tbl[1]
            continue
        bk = _BLOCK_OPEN.match(t)
        if bk:
            k = i + 1
            while k < len(lines) and lines[k].strip() != ":::":
                k += 1
            if k < len(lines):
                body = "\n".join(lines[i + 1:k])
                from linklib import chart_render as _cr
                if bk.group(1) == "srcline":
                    # Round 4 (2026-12-13): the sources line is gone; "Sources (n)" below the answer is the one list. An answer stored
                    # before this still carries the block: it is dropped here, quietly.
                    flush_para(); close_list()
                else:
                    # One block that cannot be drawn (an unknown kind, a format newer than this page) becomes one note;
                    # every other block and the prose render as usual.
                    spec = _cr.parse_block(body) if bk.group(1) == "chart" else None
                    flush_para(); close_list()
                    if spec:
                        out.append(_cr.chart_html(spec))
                        if isinstance(spec.get("v"), int) and spec["v"] > _cr.BLOCK_VERSION:
                            newer = True
                    else:
                        out.append(_cr.reload_note_html())
                    shaped = True
                i = k + 1
                continue
        ab = ABOUT_OPEN.match(t)
        if ab:
            k = i + 1
            while k < len(lines) and lines[k].strip() != ":::":
                k += 1
            if k < len(lines):        # no closing line: ordinary text, nothing dropped
                flush_para(); close_list()
                inner = render_answer_markdown("\n".join(lines[i + 1:k]), cites, scope)
                out.append(f'<details class="ask-src-disc ask-about"><summary>{_esc(ab.group(1))}</summary>{inner}</details>')
                if ab.group(1).startswith(SEE_TITLE):
                    shaped = True
                i = k + 1
                continue
        i += 1
        h, ol, ul = _HEADING.match(t), _OL.match(t), _UL.match(t)
        if _HR.match(t):
            flush_para(); close_list()
            out.append("<hr>")
        elif h:
            flush_para(); close_list()
            lvl = min(len(h.group(1)) + 2, 6)
            out.append(f"<h{lvl}>{_inline(h.group(2), cites, scope)}</h{lvl}>")
        elif ol:
            flush_para()
            if list_type != "ol":
                close_list(); out.append("<ol>"); list_type = "ol"
            out.append(f"<li>{_inline(ol.group(1), cites, scope)}</li>")
        elif ul:
            flush_para()
            if list_type != "ul":
                close_list(); out.append("<ul>"); list_type = "ul"
            out.append(f"<li>{_inline(ul.group(1), cites, scope)}</li>")
        elif t == "":
            flush_para(); close_list()
        else:
            close_list()
            para.append(_inline(t, cites, scope))
    flush_para(); close_list()
    if shaped:
        # The new answer shape (a chart or a "See the numbers" block): the first paragraph is the bottom line, and the
        # whole answer sits in .ask-sh so the shape's sizes apply to it and to no older answer.
        k = next((n for n, h in enumerate(out) if h.startswith("<p>")), None)
        if k is not None:
            out[k] = '<p class="ask-bl">' + out[k][3:]
        top = ""
        if newer:
            from linklib import chart_render as _cr
            top = _cr.reload_note_html(top=True)
        return '<div class="ask-sh">' + top + "".join(out) + "</div>"
    return "".join(out)


# --- "Sources (N)" disclosure (2026-10) ----------------------------------------
# One list under every answer, collapsed, one source per row with the same structure:
# [n], a fixed-width type icon, then the label with a hanging indent. The JS twin is
# srcListHtml() on the live page; webapp/app.py holds the CSS (.ask-src-*).
SOURCE_ICONS = {"library": "&#128218;", "feed": "&#128240;", "web": "&#127760;"}


FIGURES_BLOCK = re.compile(r"^:::\s+See the numbers\s*$", re.M)
_MARKER_N = re.compile(r"\[(\d{1,3})\]")
SOURCES_TOGGLE = "Go deeper: sources"


def visible_marker_numbers(text: str) -> set[int]:
    """The [n] markers an answer shows, outside the chart blocks (their JSON is not prose)."""
    t = re.sub(r"^:::chart\n.*?^:::\s*$", "", text or "", flags=re.M | re.S)
    return {int(m) for m in _MARKER_N.findall(t)}


def entry_html(c: dict) -> str:
    """One Sources entry's name. A digest of a stored report shows that report's display name and the digest's topic
    ("High Alpha SaaS Benchmarks 2025: headcount by function"); anything else its Chicago-style label."""
    from linklib.citation_label import label_html
    if c.get("display_name"):
        topic = str(c.get("display_topic") or "").strip()
        return f"<i>{_esc(str(c['display_name']))}</i>" + (f": {_esc(topic)}" if topic else "")
    return label_html(c) or _esc(c.get("url") or "")


def _entry_key(c: dict) -> str:
    return re.sub(r"<[^>]+>", "", entry_html(c)).strip().lower()


def sources_disclosure_html(cites: list[dict] | None, scope: str, text: str = "") -> str:
    """The one sources list under an answer (round 4): collapsed, one source per row, every [n] the entry carries. On a figures
    answer (it has a "See the numbers" block) only the sources the answer actually shows a marker for are listed."""
    cites = [c for c in (cites or []) if isinstance(c, dict)]
    if text and FIGURES_BLOCK.search(text):
        shown = visible_marker_numbers(text)
        if shown:
            cites = [c for c in cites if c.get("n") in shown or str(c.get("n")) in {str(x) for x in shown}]
    if not cites:
        return ""
    groups: dict[str, list[dict]] = {}
    for c in cites:
        groups.setdefault(_entry_key(c), []).append(c)
    rows = []
    for grp in groups.values():
        c = grp[0]
        nums = [str(g.get("n")) if g.get("n") is not None else "" for g in grp]
        label = entry_html(c)
        url = str(c.get("url") or "")
        tags = ""
        try:
            if c.get("article_id") is not None:
                tags += f'<span class="ask-src-own">archive #{int(c["article_id"])}</span>'
        except (TypeError, ValueError):
            pass
        if c.get("own_content"):
            tags += '<span class="ask-src-own">(own writing)</span>'
        if c.get("type") == "web" and c.get("trusted") is False:
            tags += '<span class="ask-src-open">Open web</span>'
        # Page tags: the pages this answer used from the report (every citation of the row's group), after the name and outside
        # the link. A PDF landing page with exactly one page gets #page=N on the link only. None recorded: nothing shown.
        from linklib import figures as _fg, page_tags as _pt
        pages = _fg.pages_list([p for g in grp for p in (g.get("pages") or [])])
        pg = f'<span class="ask-src-pg">, {_esc(_fg.pages_text(pages))}</span>' if pages else ""
        if re.match(r"https?://", url, re.I):
            body = f'<a href="{_esc(_pt.pdf_page_url(url, pages))}" target="_blank" rel="noopener">{label}</a>{pg}'
        else:
            body = f'<span>{label}</span>{pg}'
            tags += '<span class="ask-src-open">no link on file</span>'
        anchors = "".join(f'<span id="src-{scope}-{_esc(n)}"></span>' for n in nums[1:])
        rows.append(
            f'<li id="src-{scope}-{_esc(nums[0])}" class="ask-src-row" tabindex="-1">'
            f'<span class="ask-src-n">{" ".join("[" + _esc(n) + "]" for n in nums)}</span>{anchors}'
            f'<span class="ask-src-ic" aria-hidden="true">{SOURCE_ICONS.get(c.get("type"), "")}</span>'
            f'<span class="ask-src-body">{body}{tags}</span></li>')
    return (f'<details class="ask-src-disc"><summary>{SOURCES_TOGGLE} ({len(groups)})</summary>'
            f'<ul class="ask-src-list">{"".join(rows)}</ul></details>')
