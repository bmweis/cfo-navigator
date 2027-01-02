"""Deterministic brand-standards rules + scanner (BRAND.md §8).

Single source of truth for the *visual* rules — palette, fonts, and one placement
rule (coral text under 18px, BRAND.md §2.3) — used by both the QA test
(``tests/test_brand_standards.py``) and the live checks dashboard
(``/admin/checks``). Pure-Python (only ``re``), so it runs anywhere.

The site is rendered from inline strings in ``webapp/app.py`` (CSS, per-page
styles, inline SVG, JS that builds markup), so the check scans that source and
flags anything off-brand.

Most of BRAND.md §2.3 ("where coral goes") is a judgment call — "unavoidable",
"one coral element per viewport" — and doesn't reduce to regex without false
positives, so it isn't automated here. The one sub-rule that *is* mechanical and
unambiguous — coral/coral-deep as a `color:` value inside a `style="..."`
attribute that also sets `font-size` under 18px — is checked, since it's a plain
text-color-vs-size fact, not a design judgment.
"""
from __future__ import annotations

import ast
import re

# A hex color, excluding HTML numeric entities like &#127942; (preceded by '&')
# and an issue/PR reference like "PR #529" or "see issue #318" — a 3-digit
# GitHub reference number (e.g. #529 -> #552299 once padded) reads as a
# perfectly valid, off-palette hex color to this regex, and has tripped this
# exact false positive three times (#465, #318, #529 — see CLAUDE.md/the
# comments this fix let get reworded back to plain prose). Fixed at the
# checker rather than by rewording every future comment around it.
_HEX_RE = re.compile(
    r"(?<!&)(?<!(?i:PR ))(?<!(?i:issue ))(?<!#)#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b"
)
# A font-family / font-shorthand value (CSS or SVG attribute), up to a terminator.
_FONT_RE = re.compile(r"font(?:-family)?\s*[:=]\s*([^;\"}<]+)", re.IGNORECASE)
_QUOTED_RE = re.compile(r"['\"]([A-Za-z0-9 ]+)['\"]")
# style="..." attributes, to scope the coral-text-size check to one element's own
# declarations (not just proximity in the source).
_STYLE_ATTR_RE = re.compile(r'style="([^"]*)"')
# The `color:` property specifically — not `border-color:`/`background-color:`,
# which also contain the substring "color:".
_TEXT_COLOR_CORAL_RE = re.compile(r"(?:^|;)\s*color\s*:\s*var\(--coral(-deep)?\)")
_FONT_SIZE_PX_RE = re.compile(r"font-size\s*:\s*(\d+(?:\.\d+)?)px")
_CORAL_TEXT_MIN_PX = 18

# --- Documented non-token colors that are allowed to appear -------------------
# Each must be sanctioned and commented. Adding one here is a deliberate act.
#
# Unlike §7's core tokens (checked value-by-value against BRAND.md, see
# scripts/generate_brand_docs.py), these are NOT individually CI-checked against
# BRAND.md — BRAND.md §8 documents the categories, not each hex. So when you add
# one: don't invent a new hue from scratch. Find the existing color already used
# for a similar purpose below and match its tone/weight (a status red should look
# like the other status reds, not a fresh shade). The categories, each grounded in
# a real, current usage:
#
#   - Neutrals / surfaces — off-token grays/creams close to --ink-soft/--muted,
#     used inline instead of the token. E.g. #5a5248, the feed-card summary text
#     (webapp/app.py, CFO Feed reader).
#   - Data-viz tints — light fills/bands for chart series and tier bands, kin of
#     the seafoam/coral tokens but softened for use as an area fill rather than a
#     line/text color. E.g. #D6EFE8, the GER contribution diagram's prior-revenue
#     bar (webapp/app.py:1777); #E3F2EC/#EDF5F1/#FAF1E1/#F9E8E3, the GER line
#     chart's Elite/Strong/Average/Below-target tier bands (webapp/app.py:1964).
#   - Status / feedback — semantic UI state, not brand: success green, error red,
#     advisory amber. E.g. #d1fae5/#065f46, the "Saved"/"Done" success banner
#     (webapp/app.py:5809); #b91c1c/#fca5a5, the "Delete"/"Reject" button and its
#     hover border (webapp/app.py:5664); #fef3c7/#92400e, the feed paywall badge,
#     "Needs verification" badges, and verify banners — a deliberately distinct
#     advisory tone from --caution (which BRAND.md scopes to the GER calculator
#     readout only), not a near-miss to reconcile.
#   - Benchmark coverage badges (CFO Toolbox) — one fixed color pair per
#     Private/Public/Both tag. E.g. #dbeafe/#1d4ed8 for "Private"
#     (webapp/app.py:5020).
#   - In-progress / info state — admin job progress bars and banners (a distinct
#     blue from the benchmark badges above, reserved for "a background job is
#     running"). E.g. #eff6ff/#bfdbfe/#2563eb, the re-enrichment progress bar
#     (webapp/app.py:11715-11719).
#   - Amber / warning — advisory banners and counts that aren't errors but need
#     attention. E.g. #d97706, the "needs enrichment" stat (webapp/app.py:11762);
#     #fefce8/#fde68a, the queue-sweep advisory banner (webapp/app.py:11992).
#   - Misc — one-off UI accents that don't fit the above. E.g. #b8860b, the
#     Toolbox advisor gold-star marker (webapp/app.py:4639).
#   - "Sail, Don't Row" (/play) — a deliberately realistic sky/water/skyline/boat
#     palette, not brand tokens (see the design/mockups/ spec); the game reads as
#     an actual landscape. E.g. #C9A24B, the State House gold dome
#     (webapp/app.py:2770); #B5553A, the mainsail's coral shading
#     (webapp/app.py:2922).
AUX_COLORS = {
    # Neutrals / surfaces used inline (close kin of the neutral tokens)
    "#888780", "#5f5e5a", "#b4b2a9",   # Buddy answer charts: bar, dot and light-dot grays (BRAND.md, Charts in Buddy answers)
    "#4e6aa8", "#9dadd2", "#e4e8f2",   # Buddy answer stacked bar: two navy tints, and the lighter balance segment (BRAND.md, Charts in Buddy answers)
    "#5a5248",  # feed-card summary text
    "#fdfcfa",  # GER benchmark table alt-row stripe
    "#fbfaf6",  # GER projected-quarter input background
    "#d0cac0",  # reader empty-state input border (warm gray)
    "#c9eadf",  # seafoam-family border on the GER seafoam-wash readout
    "#f3d3c6",  # coral-family border on the brand-guide coral-wash callout
    "#f0ece4",  # reader inline-code background
    "#f4f0e8",  # reader table-header background
    "#b8b1a4",  # GER line-chart break-even reference line
    # Data-viz tints — seafoam / amber / coral families (chart bands & fills)
    "#d6efe8",  # contribution diagram: prior-revenue bar fill
    "#e7f5f0",  # contribution diagram: annualized-growth callout fill
    "#d8d3c8",  # line chart: projection uncertainty band
    "#e3f2ec",  # line chart: Elite tier band
    "#edf5f1",  # line chart: Strong tier band
    "#faf1e1",  # line chart: Average tier band
    "#f9e8e3",  # line chart: Below-target tier band
    # Status / feedback — semantic UI, not brand
    "#d1fae5", "#065f46",            # success toast (bg / text)
    "#b91c1c", "#fee2e2", "#fca5a5",  # danger: delete/error text, hover bg, reject border
    # Glanceable health indicators (sanctioned exception, BRAND.md §2/§6) —
    # today that is only the cookie-status panel. The semantic tokens were
    # tried first: --good is navy, the site's dominant colour, so a healthy
    # cookie read as ordinary text rather than a signal. Red deliberately
    # reuses the destructive #b91c1c above rather than adding a second red.
    "#15803d",                        # indicator: healthy / working
    "#ca8a04",                        # indicator: inconclusive
    "#fef3c7", "#92400e",            # advisory amber (bg / text) — feed paywall badge,
                                      # "Needs verification" badges, and verify banners
    # Benchmark coverage badges (CFO Toolbox)
    "#dbeafe", "#1d4ed8",            # Private
    "#dcfce7", "#16a34a",            # Public
    "#ede9fe", "#7c3aed",            # Both
    # In-progress / info state (admin job progress bars and banners)
    "#eff6ff", "#bfdbfe", "#2563eb",  # blue info bg / border / fill for running jobs
    # Success state border (admin completion banners)
    "#6ee7b7",  # success border green (emerald-300, complements #d1fae5 success bg)
    # Amber / warning tones (admin advisory and needs-enrichment count)
    "#d97706",  # amber text for "needs enrichment" stat (amber-600)
    "#fefce8", "#fde68a",  # amber warning banner bg / border (yellow-50 / yellow-200)
    # Misc
    "#b8860b",  # advisor gold-star marker
    # "Sail, Don't Row" (/play) — deliberately realistic sky/water/skyline/boat/
    # obstacle palette, not brand tokens. Per the design spec (design/mockups/),
    # the game reads as an actual landscape, muted except for the gold State
    # House dome and the coral sail — same rationale as the GER chart tints above.
    "#000000",  # CSS mask-image gradient stop (alpha mask, never a visible color)
    "#eaf0f5", "#dceeea", "#bdebdd",           # sky-to-water gradient
    "#0e5a7a", "#4fa8a0",                       # water mid/deep teal bands
    "#7c93b8", "#3e5fa8",                       # atmospheric skyline / building fill
    "#c9a24b",                                  # State House gold dome (the one color pop)
    "#2a4a82", "#0a2a6b",                       # Hancock Tower / bridge line navy-blue
    "#274e96", "#061a45", "#16418f", "#123a86", "#5fb89e",  # boat hull/waterline/cabin
    "#e0917a", "#b5553a", "#f5e4da", "#8b3f28",             # mainsail coral + fold shading
    "#d8987c", "#96432c",                                    # jib gradient
    "#a8a69c", "#5c5a52", "#7a7869",           # rock (grey stone)
    "#d6d4c8", "#3a3830",                       # rock lit facet / cast-shadow facet
    "#9c7a54", "#5a4128", "#3a2c18",           # buoy (weathered brown wood)
    "#f1eee4", "#d9d4c6",                       # sail gradient: mid stop / leech shadow stop
    "#ffe9a8",                                  # active rank-pill sleeve-stripe highlight
    # Water color progression (river to open ocean) — one tint per checkpoint
    # leg, crossfaded the same way the skyline backdrop is. Kin of the
    # #0e5a7a/#4fa8a0 water bands above, not brand tokens.
    "#4f9e7a",   # Charles River — brackish green
    "#3e7fa0",   # Boston Harbor — open, grayer blue
    "#2fa7b5",   # Cape Cod Bay — clearer turquoise
    "#1d6fa5",   # Martha's Vineyard Sound — deep ocean blue
    "#123e6e",   # Nantucket — deepest indigo ocean
    # Phase 3 checkpoint backdrops (Boston Harbor / Cape Cod / Martha's
    # Vineyard / Nantucket) — dunes, lighthouses, cottages, bluffs.
    "#d9cba3", "#c9b896",                       # dune / bluff sand tones
    "#ede8dd",                                  # lighthouse tower white
    "#8a9b6e",                                  # beach grass
    "#a3b8d8", "#7fa3c9",                       # cottage wall / roof pale blues
    # Phase 7 difficulty pills (gradient-fill, design/mockups/
    # sail-dont-row-v10-boat-and-pills.html) — Choppy/Rough/Storm tiers.
    # Fair Winds reuses existing seafoam-family tokens/aux colors already
    # listed above (#a3e5d4 is a token; #c9a24b already listed).
    "#e4f8f0",                                  # Fair Winds pill light stop
    "#e9d19e",                                  # Choppy Waters pill light stop
    "#e0a57d", "#c97a4a",                       # Rough Seas pill gradient
    "#5a6b7e", "#2c3a48",                       # Storm Warning pill gradient
    # Shark pursuit hazard (Mate+, Martha's Vineyard leg onward) — dark
    # navy-grey body, restrained/realistic like the other wildlife (whale).
    "#3d4650", "#1c2126",                       # shark body gradient
    "#0a0e14",                                   # shark eye
}

# Colors purged in the visual refresh — must never reappear.
BANNED_COLORS = {
    "#3b82f6", "#10b981", "#f4683b",  # old generic data-viz palette
    "#1a4d3c", "#2d6a4f", "#b45309",  # old brand greens / amber
    "#16130f", "#faf7f2", "#e6e0d6", "#eef3f0",  # old ink / bg / line / green wash
}

# Fonts allowed to be named in quotes within a font declaration.
# "Caveat" is an approved dependency exception for the graffiti/street-art
# refresh (BRAND.md §4) — weight 700 only, sticker badges only, never headings
# or body copy. "Permanent Marker" is a second approved exception — weight 400
# only, the sitewide "CFO Navigator"/logo wordmark only, never headings or body
# copy. This check can't enforce those placement rules mechanically; it only
# confirms neither font itself is an off-brand-font regression.
# "Source Serif 4" was retired sitewide (2026-09, standing rule from Brian:
# only Outfit or DM Sans for content/reading typography, ever) — removed
# from this allowlist deliberately, not left in for a font nothing renders
# in any more, so a future reintroduction gets caught as a regression.
ALLOWED_FONTS = {"Outfit", "DM Sans", "Segoe UI", "Caveat", "Permanent Marker"}
# Off-brand fonts that must never be referenced.
BANNED_FONTS = {
    "Inter", "Lora", "Arial", "Helvetica", "Times New Roman",
    "Times", "Roboto", "Verdana", "Tahoma", "Courier", "Georgia Pro",
}

# Tokens that define the system — all three ramps + neutrals + semantic + type.
EXPECTED_TOKENS = [
    "--navy-deep", "--navy", "--navy-light", "--navy-wash",
    "--seafoam-deep", "--seafoam-mid", "--seafoam", "--seafoam-wash",
    "--coral-deep", "--coral", "--coral-light", "--coral-wash",
    "--ink", "--ink-soft", "--muted", "--line", "--line-strong",
    "--good", "--caution", "--alert", "--font-head", "--font-body",
]

# Each brand family must expose a working ramp (not just a single value).
RAMPS = {
    "navy": ["#001b4f", "#002975", "#3f5c9a"],
    "seafoam": ["#1f7a66", "#2e9c86", "#a3e5d4", "#eaf7f2"],
    "coral": ["#b14a30", "#e8704f", "#f4a98f", "#fbeae3"],
}


def _norm(hex_str: str) -> str:
    h = hex_str.lower().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h


def colors_in(text: str) -> set[str]:
    return {_norm(m.group(0)) for m in _HEX_RE.finditer(text)}


def brand_token_colors(src: str) -> set[str]:
    """Every hex defined inside a :root{...} block — the palette source of truth."""
    colors: set[str] = set()
    for block in re.findall(r":root\{(.*?)\}", src, re.S):
        colors |= colors_in(block)
    return colors


# The `--font-head` declaration is unique to the main design-system :root block
# in `_CSS` (as opposed to `/read`'s smaller, scoped :root), so it disambiguates
# which block is "the" palette when a source file defines more than one.
_MAIN_ROOT_MARKER = "--font-head"


def brand_root_block(src: str) -> str:
    """Raw text of the main design-system `:root{...}` block, `:root{` through
    the matching `}` inclusive — used to regenerate BRAND.md §7 verbatim from
    the live CSS (see `scripts/generate_brand_docs.py`)."""
    for m in re.finditer(r":root\{(.*?)\}", src, re.S):
        if _MAIN_ROOT_MARKER in m.group(1):
            return m.group(0)
    raise ValueError("main :root block (containing --font-head) not found")


_TOKEN_RE = re.compile(r"(--[\w-]+)\s*:\s*([^;]+);")


def brand_tokens(src: str) -> dict[str, str]:
    """Ordered name -> value mapping (hex colors and font stacks alike) from the
    main design-system :root block."""
    return {m.group(1): m.group(2).strip() for m in _TOKEN_RE.finditer(brand_root_block(src))}


def quoted_fonts_used(src: str) -> set[str]:
    names: set[str] = set()
    for m in _FONT_RE.finditer(src):
        for q in _QUOTED_RE.findall(m.group(1)):
            names.add(q.strip())
    return names


def banned_fonts_used(src: str) -> list[str]:
    low = src.lower()
    return sorted(f for f in BANNED_FONTS
                  if f"'{f}'".lower() in low or f'"{f}"'.lower() in low)


def small_coral_text_spans(src: str) -> list[str]:
    """`style="..."` attributes that set coral/coral-deep text color alongside a
    font-size under 18px — BRAND.md §2.3's "never coral" case for small text.
    Returns a short excerpt of each offending style attribute."""
    hits: list[str] = []
    for m in _STYLE_ATTR_RE.finditer(src):
        style = m.group(1)
        if not _TEXT_COLOR_CORAL_RE.search(style):
            continue
        size_m = _FONT_SIZE_PX_RE.search(style)
        if size_m and float(size_m.group(1)) < _CORAL_TEXT_MIN_PX:
            hits.append(style[:80])
    return hits


# Icons with a hardcoded `fill="#...` opt out of the position-based
# seafoam/navy badge-color cycle (_CARD_ICON_STYLES) every plain stroke icon
# gets for free — safe only when that icon's badge index is pinned to
# whichever cycle position actually produces the matching color (see
# _ICON_HALF_CIRCLE's own comment in webapp/app.py, and PR #533's near-miss:
# dropping coral from a 3-color cycle to a 2-color one silently moved this
# icon's badge from seafoam to navy, clashing with its hardcoded seafoam
# fill). This registry is the one place that pin is declared —
# {icon constant name: (href it renders at, required _TOOLBOX_BADGE_INDEX value)}.
ICON_FILL_CONTRACTS = {
    "_ICON_HALF_CIRCLE": ("/tools/fpa-buddy", 0),
}

_ICON_DEF_RE = re.compile(r"^(_ICON_[A-Z_]+)\s*=", re.MULTILINE)
_BADGE_INDEX_ENTRY_RE = re.compile(r'"([^"]+)"\s*:\s*(\d+)')


def icon_fill_contract_problems(src: str) -> list[str]:
    """Flags (a) an `_ICON_*` constant with a hardcoded `fill="#...` that
    has no entry in ICON_FILL_CONTRACTS, and (b) a registered icon whose
    href doesn't resolve to its required index in `_TOOLBOX_BADGE_INDEX` —
    a stale/mistuned pin, not just a missing one."""
    problems: list[str] = []
    starts = list(_ICON_DEF_RE.finditer(src))
    for i, m in enumerate(starts):
        name = m.group(1)
        end = starts[i + 1].start() if i + 1 < len(starts) else min(len(src), m.end() + 2000)
        block = src[m.end():end]
        if 'fill="#' not in block:
            continue
        if name not in ICON_FILL_CONTRACTS:
            problems.append(f"Unregistered fixed-fill icon {name} — add it to ICON_FILL_CONTRACTS")
            continue
        href, required_index = ICON_FILL_CONTRACTS[name]
        badge_map_m = re.search(r"_TOOLBOX_BADGE_INDEX\s*=\s*\{([^}]*)\}", src)
        actual = dict((k, int(v)) for k, v in _BADGE_INDEX_ENTRY_RE.findall(badge_map_m.group(1))) if badge_map_m else {}
        if actual.get(href) != required_index:
            problems.append(
                f"{name} requires badge index {required_index} at {href!r}, "
                f"but _TOOLBOX_BADGE_INDEX has {actual.get(href)!r}"
            )
    return problems


# Every link that leaves bmweis.com opens in a new tab (BRAND.md §3.3). These
# are the hosts that count as "still on the site" — everything else with an
# http(s) href is outbound and needs target="_blank" rel="noopener". A
# relative href (/tools, #anchor) never matches the http(s) test at all, so
# internal links are same-tab for free.
INTERNAL_LINK_HOSTS = {"bmweis.com", "www.bmweis.com", "mcp.bmweis.com"}

# Matches an <a> tag from `<a` to its closing `>`. Deliberately run over raw
# source rather than evaluated string values: an anchor is routinely split
# across adjacent Python string literals (`'<a href="…"' ' target="_blank">'`),
# and since the Python syntax between the fragments contains no `>`, the raw
# scan still sees one whole tag. An AST/value-based scan would see two
# fragments and report a false positive on the half without the attribute.
_ANCHOR_TAG_RE = re.compile(r"<a\s[^>]*>", re.S)
_ANCHOR_HREF_RE = re.compile(r'href="(https?://[^"]*)"')


def _outbound_host(href: str) -> str:
    """Host of an absolute href, lowercased, port stripped. '' if not http(s)."""
    m = re.match(r"https?://([^/?#]+)", href)
    if not m:
        return ""
    return m.group(1).split("@")[-1].split(":")[0].lower()


def outbound_link_problems(src: str) -> list[str]:
    """Anchors in `src` that leave bmweis.com without `target="_blank"`.

    The mechanical half of BRAND.md §3.3's "outbound links open in a new
    tab" rule, in the same spirit as voice_review.typography_findings():
    a deterministic scan over hand-written source, not a judgment call.

    **Scanned:** `<a>` tags written literally into Python source (which is
    where every hand-authored anchor on this site lives, since all HTML is
    inline in webapp/app.py).

    **Deliberately NOT scanned, and each for a real reason — a clean result
    here is not a claim that every rendered anchor site-wide complies:**

    * **Links built dynamically in JavaScript** (`'<a href="' + url + '">'`).
      The href isn't a literal in the source at all, so there's nothing for
      a static scan to classify as outbound; a rendered-DOM scan couldn't
      see them either unless the JS had actually run.
    * **Links inside stored database content** — `original_content.body_md`,
      AI-drafted tool/community fields, user-submitted text. These aren't
      source, they're data, and they're edited through the admin UI rather
      than in a PR, so a source lint can't reach them and shouldn't try to
      rewrite them. (The /how-this-is-built copy is the one body of prose
      that is BOTH source-resident and admin-editable: the defaults here are
      scanned, but an admin's saved override is not.)
    * **Markdown links in that same prose** (`[text](https://…)`). Markdown
      has no syntax for `target`, so a markdown link is a latent violation
      by construction — which is exactly why the /how-this-is-built copy
      writes its outbound links as raw `<a>` tags instead.
    """
    problems: list[str] = []
    for m in _ANCHOR_TAG_RE.finditer(src):
        tag = m.group(0)
        href_m = _ANCHOR_HREF_RE.search(tag)
        if not href_m:
            continue
        href = href_m.group(1)
        host = _outbound_host(href)
        if not host or host in INTERNAL_LINK_HOSTS:
            continue
        if 'target="_blank"' in tag:
            continue
        line = src.count("\n", 0, m.start()) + 1
        problems.append(f"line {line}: {href} (missing target=\"_blank\")")
    return problems


# --- Reading-column rule (BRAND.md section 5) -------------------------------
_COLUMN_TAG_RE = re.compile(r"<(/?)(div|table|ul|section)\b([^<>]{0,1500})>", re.I)
_PROSE_CLASS_RE = re.compile(r"\btool-prose\b")


def _literal_segments(src: str):
    """(first line number, text) of every top-level string literal in `src`
    (an f-string counts once, not once per fragment). Segments are sliced
    from the source text by position: ast.get_source_segment re-splits the
    whole file on every call, which is minutes on a 2 MB module."""
    tree = ast.parse(src)
    data = src.encode()
    offs = [0]
    for line in data.split(b"\n"):
        offs.append(offs[-1] + len(line) + 1)
    nested: set[int] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            for child in ast.walk(n):
                if child is not n:
                    nested.add(id(child))
    for n in ast.walk(tree):
        if id(n) in nested:
            continue
        if isinstance(n, ast.Constant) and not isinstance(n.value, str):
            continue
        if not isinstance(n, (ast.Constant, ast.JoinedStr)):
            continue
        text = data[offs[n.lineno - 1] + n.col_offset: offs[n.end_lineno - 1] + n.end_col_offset].decode()
        yield n.lineno, text


def reading_column_problems(src: str) -> list[str]:
    """A table or grid that sits NEXT TO a `.tool-prose` reading column
    instead of inside it (BRAND.md section 5, "A table or grid on a content
    page belongs inside the reading column"). A sibling renders at the full
    page-tier width and breaks the column; this broke /how-this-is-built and
    /tools/fpa-buddy/how-it-works.

    A source scan, not a rendered one: rendering every page from inside
    run_all() re-enters run_all() across threadpool threads.

    **Flagged:** a `<table>`, or an element with `display:grid` /
    `grid-template-columns`, written in the same string literal as a
    `.tool-prose` div and (a) a direct child of a container that also
    directly holds a `.tool-prose`, or (b) inside an `overflow-x` wrapper
    div (the site's table-wrapper idiom) that is such a direct child.

    **Not caught, so a clean result is not a claim about every page:**
    * blocks interpolated into the page (`{cards}`, a helper that returns a
      table) or assembled across separate string literals, and a
      `.tool-prose` opened in one literal and closed in another;
    * blocks built in JavaScript or stored in the database;
    * a table or grid reached through any other wrapper (a styled card, a
      plain `<div>`): a deliberate full-width card next to prose is allowed
      (the Growth Engine Ratio calculator), and telling it apart from an
      accidental one needs a rendered measurement, not a scan.
    """
    problems: list[str] = []
    for first_line, text in _literal_segments(src):
        if "tool-prose" not in text:
            continue
        root = {"kind": "root", "children": []}
        stack = [root]
        for m in _COLUMN_TAG_RE.finditer(text):
            closing, name, attrs = m.group(1), m.group(2).lower(), m.group(3)
            if closing:
                if name == "div" and len(stack) > 1:
                    stack.pop()
                continue
            grid = "display:grid" in attrs.replace(" ", "") or "grid-template-columns" in attrs
            if name == "div":
                if _PROSE_CLASS_RE.search(attrs):
                    kind = "prose"
                elif "overflow-x" in attrs.replace(" ", ""):
                    kind = "wrapper"
                else:
                    kind = "grid" if grid else "box"
                node = {"kind": kind, "children": [], "pos": m.start()}
                stack[-1]["children"].append(node)
                stack.append(node)
            elif name == "table" or grid:
                stack[-1]["children"].append(
                    {"kind": "table" if name == "table" else "grid", "children": [], "pos": m.start()})

        def visit(container: dict) -> None:
            has_prose = any(c["kind"] == "prose" for c in container["children"])
            for c in container["children"]:
                if has_prose and c["kind"] in ("table", "grid"):
                    _flag(c)
                if has_prose and c["kind"] == "wrapper":
                    for g in c["children"]:
                        if g["kind"] in ("table", "grid"):
                            _flag(g)
                if c["kind"] != "prose":
                    visit(c)

        def _flag(block: dict) -> None:
            line = first_line + text.count("\n", 0, block["pos"])
            problems.append(f"line {line}: {block['kind']} sits beside a .tool-prose reading column, not inside it")

        visit(root)
    return sorted(set(problems))


def findings(src: str) -> list[str]:
    """All brand-standards violations in `src`, as human-readable strings. Empty = clean."""
    problems: list[str] = []
    tokens = brand_token_colors(src)
    used = colors_in(src)

    off = sorted(used - tokens - AUX_COLORS)
    if off:
        problems.append("Off-palette color(s): " + ", ".join(off))
    legacy = sorted(used & BANNED_COLORS)
    if legacy:
        problems.append("Legacy color(s) reintroduced: " + ", ".join(legacy))
    bad_fonts = banned_fonts_used(src)
    if bad_fonts:
        problems.append("Off-brand font(s) referenced: " + ", ".join(bad_fonts))
    off_fonts = sorted(quoted_fonts_used(src) - ALLOWED_FONTS)
    if off_fonts:
        problems.append("Non-brand font name(s): " + ", ".join(off_fonts))
    small_coral = small_coral_text_spans(src)
    if small_coral:
        problems.append(
            "Coral text under 18px (BRAND.md §2.3 — use --navy or --alert instead): "
            + "; ".join(small_coral)
        )
    missing_tokens = [t for t in EXPECTED_TOKENS if f"{t}:" not in src]
    if missing_tokens:
        problems.append("Missing brand token(s): " + ", ".join(missing_tokens))
    for family, members in RAMPS.items():
        miss = [c for c in members if c not in tokens]
        if miss:
            problems.append(f"{family} ramp missing shades: " + ", ".join(miss))
    icon_fill = icon_fill_contract_problems(src)
    if icon_fill:
        problems.append("Icon fill contract violation(s): " + "; ".join(icon_fill))
    # outbound_link_problems() is deliberately NOT folded in here, unlike
    # icon_fill_contract_problems() above: findings() is the palette/typeface
    # check, and its /admin/checks row describes itself that way. The outbound
    # rule is its own standing rule with its own row (see webapp.checks.run_all).
    return problems


# ---------------------------------------------------------------------------
# One table format (2026-09)
# ---------------------------------------------------------------------------
# Every table on the site takes its look from ONE !important block in
# webapp/app.py's _CSS: light-blue header, white rows, a line between rows,
# a rounded --table-border (navy-light) frame, and the secondary format for
# subheading bands. Inline styles can't override !important, so the ways
# the standard can quietly break are: the block loses a rule, the scope
# grows a new exclusion, the border token changes, or some other CSS rule
# fights the block with its own !important. These two functions catch all
# four from source text; no rendering needed.

TABLE_SCOPE = ".site-main table:not(.tp-competitor-table):not(.rr-reader-body table)"

# The only tables left out of the standard, each for a reason Brian signed
# off on. Adding one here is a design decision, not a code fix.
TABLE_SCOPE_EXCLUSIONS = {
    ".tp-competitor-table": "the profile page's Competitors logo list inside a card; a frame would box in a box",
    ".rr-reader-body table": "other sites' article HTML in the Reader; newsletters use tables for layout",
}

# What the block must declare, in the words a failure message uses.
_TABLE_STANDARD_RULES = (
    ("rounded frame", f"{TABLE_SCOPE}{{border-collapse:separate!important;"),
    ("frame color", "border:1px solid var(--table-border)!important"),
    ("frame radius", "border-radius:12px!important"),
    ("light-blue header", "background:var(--accent-light)!important;color:var(--ink)!important"),
    ("white rows", f"{TABLE_SCOPE} tr{{background:var(--surface);}}"),
    ("line between rows", f"{TABLE_SCOPE} td{{border-top:1px solid var(--line)!important"),
    ("subheading band (secondary format)",
     f"{TABLE_SCOPE} td.cc-section{{background:var(--table-border)!important;color:#fff!important;}}"),
    ("white label column (secondary format)",
     f"{TABLE_SCOPE}>tbody td.cc-label{{background:var(--surface)!important;}}"),
    ("sticky-table wrapper frame", ".site-main .table-frame{"),
    ("navy-light border token", "--table-border:var(--navy-light);"),
)

# Other !important table rules that exist to SUPPORT the standard, not fight
# it. Keyed by selector, with the reason.
TABLE_OVERRIDE_ALLOWLIST = {
    ".oc-body tbody tr": "resets row stripes stored inline in article HTML to the standard's white rows",
    ".oc-body .ger-table-wrap,.oc-body .ns-table-wrap":
        "removes the frame stored on article table wrappers so the table's own frame is the only one",
    ".admin-table-responsive tr": "mobile card layout, where a table's rows become stacked cards",
    ".bk-stack td": "mobile card layout for the history table and Drive list on /admin/library-backup",
    ".fg-reports": "mobile card layout for the report list on /admin/fpa-buddy/figures (table floor reset)",
    ".fg-reports td": "mobile card layout for the report list on /admin/fpa-buddy/figures (stacked, labelled cells)",
    # Refs 655, B1. The generic td border rule is !important, so the rule that
    # drops cell borders in a stacked card has to be too; the earlier
    # non-lifted version never applied (see _CSS). Two entries, one per card
    # breakpoint.
    ".site-main.site-main table.admin-table-responsive.admin-table-responsive td, "
    ".site-main.site-main table.bk-stack.bk-stack td":
        "mobile card layout: cells carry no top border (replaces the specificity-losing rule below)",
    ".site-main.site-main .table-frame.ask-table table td":
        "mobile card layout for answer tables on /tools/fpa-buddy and the history pages: cells carry no top border",
    ".site-main.site-main table.rp-cards.rp-cards td":
        "mobile card layout for the FP&A Buddy report (cards up to 1100px, so landscape phones keep them): cells carry no top border",
    ".site-main.site-main table.ff-table.ff-table td, .site-main.site-main table.fs-table.fs-table td":
        "mobile card layout for the feeds tables: cells carry no top border",
}

_CSS_RULE_RE = re.compile(r"([^{}]{1,400})\{([^{}]{0,800})\}")
_TABLE_TOKEN_RE = re.compile(r"(?<![\w-])(?:table|thead|tbody|tr|th|td)(?![\w-])|\.cc-section|\.cc-label|\.table-frame")
_IMPORTANT_FRAME_RE = re.compile(r"(?:background|border)[\w-]*\s*:[^;]*!\s*important")


_ROW_HEIGHT_RULE_RE = re.compile(r"[^{}]{1,600}\{(?:\s*(?:padding-top|padding-bottom|line-height)\s*:[^;{}]*;?)+\s*\}")


def _last_selector(raw: str) -> str:
    """The selector text a CSS rule starts with, stripped of whatever Python
    or CSS came before it in the source (a comment, a string quote)."""
    for sep in ("*/", "'", '"', "}"):
        if sep in raw:
            raw = raw.rsplit(sep, 1)[1]
    return " ".join(raw.split())


def table_standard_problems(css: str) -> list[str]:
    """The one-table-format block in the live _CSS is whole and its scope
    excludes only the approved tables."""
    problems = [f"table standard is missing its {label} rule"
                for label, needle in _TABLE_STANDARD_RULES if needle not in css]
    # A rule that sets only row height (padding, line-height) may leave out the tables that turn into cards on a
    # phone: a stacked card has its own spacing. It can't touch the frame or colors, which is what this guards.
    css = _ROW_HEIGHT_RULE_RE.sub("", css)
    scopes = set(re.findall(r"\.site-main table((?::not\([^)]*\))+)", css))
    for scope in scopes:
        excluded = set(re.findall(r":not\(([^)]*)\)", scope))
        for extra in sorted(excluded - set(TABLE_SCOPE_EXCLUSIONS)):
            problems.append(f"table standard excludes {extra!r}, which isn't an approved exception "
                            "(TABLE_SCOPE_EXCLUSIONS in linklib/brand_check.py)")
    return problems


def table_override_problems(src: str) -> list[str]:
    """No CSS rule outside the standard block sets a table's background or
    border with !important. That's the one way a later rule could beat the
    standard, since the standard itself is !important."""
    norm = src.replace("{{", "{").replace("}}", "}")
    problems = []
    for m in _CSS_RULE_RE.finditer(norm):
        decl = m.group(2)
        if not _IMPORTANT_FRAME_RE.search(decl):
            continue
        selector = _last_selector(m.group(1))
        if not _TABLE_TOKEN_RE.search(selector):
            continue
        in_block = selector.startswith((TABLE_SCOPE, ".site-main .table-frame"))
        if in_block or selector in TABLE_OVERRIDE_ALLOWLIST:
            continue
        line = norm.count("\n", 0, m.start(2)) + 1
        problems.append(f"line {line}: {selector[:90]!r} overrides the table standard with !important. "
                        "Drop the !important, or add the selector to TABLE_OVERRIDE_ALLOWLIST with a reason")
    return problems


# --- Actions column heading (Refs 655, table-frame mobile polish) -----------
# Rule: any table whose last column holds row buttons (Delete, Edit, Approve,
# Save) heads that column "Actions". A blank header cell is also an
# accessibility defect (a screen reader reads an unnamed column). Both are
# source scans over string literals, never a rendered route, so this can sit in
# run_all() without re-entering it.

_ACTIONS_HELPER_RE = re.compile(r"\{_actions_th\((?:[^()]|\([^()]*\))*\)\}")
_ACTIONS_TABLE_RE = re.compile(r"<table\b.*?</table>", re.S)
_ACTIONS_THEAD_RE = re.compile(r"<thead\b.*?</thead>", re.S)
_ACTIONS_TH_RE = re.compile(r"<th\b([^>]*)>(.*?)</th>", re.S)
_ACTIONS_TR_RE = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.S)
_ACTIONS_TD_RE = re.compile(r"<td\b[^>]*>(.*?)</td>", re.S)

# Tables whose last column holds buttons but is deliberately NOT headed
# "Actions", keyed by the heading text, each with the reason. Adding one is a
# design call, not a code fix. Empty today: the six tables that carried a
# blank or differently named header were all renamed.
ACTIONS_HEADER_ALLOWLIST: dict[str, str] = {}


def _plain_header_text(html: str) -> str:
    return re.sub(r"<[^>]+>|\{[^}]*\}", "", html).strip()


# Two arrow indicators, one size (BRAND.md section 5): a disclosure triangle (east closed, south open) for
# anything that expands and collapses, and a dropdown chevron (always down) for selects and the Buddy
# Depth and Sources buttons, both drawn from webapp/app.py's _CSS at --indicator-size. Each allowlist entry
# needs a reason. Keys: a glyph escape such as "u25b2" (lowercase), a CSS selector, or "inline:select".
SELECT_CARET_ALLOWLIST: dict[str, str] = {
    "u25b2": "Sort direction in the Reader feeds table header (ascending). It marks a sorted column, "
             "not an expandable box or a dropdown, so neither shared shape fits.",
    "u25bc": "Sort direction in the Reader feeds table header (descending). Same reason as u25b2.",
}

_SEL_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_SEL_RULE_RE = re.compile(r"([^{};]+)\{([^{}]*)\}")
_SEL_WORD_RE = re.compile(r"(?<![\w-])select(?![\w-])", re.I)
_SEL_CARET_PROP_RE = re.compile(r"appearance\s*:|background-image\s*:|background(?:-image)?\s*:[^;]*url\(", re.I)
_SEL_TAG_RE = re.compile(r"<select\b[^>]*>", re.I)
_SEL_STYLE_RE = re.compile(r'style\s*=\s*"([^"]*)"|style\s*=\s*\'([^\']*)\'', re.I)
# Text glyphs that draw a triangle or chevron: entities (decimal) and unicode / escaped code points.
_IND_ENTITY_RE = re.compile(r"&#(9650|9651|9652|9653|9654|9655|9656|9657|9658|9659|9660|9661|9662|9663|9664|9665|9666|9667|9668|9669);")
_IND_ESCAPE_RE = re.compile(r"\\+u(25(?:[bB][2-9a-fA-F]|[cC][0-5]))")
_IND_CSS_ESCAPE_RE = re.compile(r"content\s*:\s*['\"]\\+(25(?:[bB][2-9a-fA-F]|[cC][0-5]))")
_IND_CHAR_RE = re.compile("[\u25b2-\u25bf\u25c0-\u25c5\u2304\u02c5\u02c4]")
# SVG chevrons drawn by hand (the common shapes), anywhere in a page.
_IND_SVG_RE = re.compile(
    r'points="(?:6 9 12 15 18 9|6 15 12 9 18 15|9 6 15 12 9 18|15 6 9 12 15 18)"|M6 9l6 6 6-6|M19 9l-7 7-7-7|M9 18l6-6-6-6', re.I)
_IND_CARET_CLASS_RE = re.compile(r'class="(?:disclosure-caret|ask-pq-rc|ask-pq-caret)"([^>]*)>([^<]*)</span>')
_IND_CARET_SELECTORS = ("disclosure-caret", "ask-pq-rc", "ask-pq-caret", "rr-cat-chev", "ask-dd-caret")


def select_caret_problems(src: str) -> list[str]:
    """Anything that draws a dropdown or disclosure indicator outside the shared rules.

    **Dropdown family (selects and the Buddy buttons):** a CSS rule naming `select` that sets `appearance`,
    `background-image` or a `url(...)` background, other than the one shared rule; an inline `<select style>`
    carrying those; a rule on `.ask-dd-caret` that rotates it (a dropdown chevron is always down).
    **Disclosure family:** a text glyph triangle or chevron (entity, unicode character or `\\uXXXX` escape);
    a CSS-border triangle (`width:0;height:0` with borders) or a border chevron (border plus
    `rotate(45deg)`); a hand-drawn SVG chevron; a rule on a caret class that sets its own `font-size`,
    `width` or `height`, or rotates by anything but 90 degrees; a caret span with text or an inline font size.
    **Required:** the shared `select{...}` rule, the shared disclosure rule, and the `--indicator-size` and
    triangle image tokens. Entries in `SELECT_CARET_ALLOWLIST` (each with a reason) are skipped.

    **Not caught:** an indicator built by JavaScript from pieces that never put the markup in one string, an
    image file or icon font, an SVG chevron of a shape not listed above, and controls that are not `<select>`
    elements. The text arrows `&rarr;` and `&larr;` inside link labels, the Reader expand and collapse icons
    and the up/down buttons that reorder feeds are not indicators of either kind and are not scanned.
    """
    problems: list[str] = []
    # f-string literals double their braces; fold them so CSS inside an f-string scans like plain CSS.
    text = src.replace("{{", "{").replace("}}", "}")
    css = _SEL_CSS_COMMENT_RE.sub("", text)
    shared_select = shared_disc = False
    for m in _SEL_RULE_RE.finditer(css):
        # A selector never contains a tag; drop HTML lines that run into the rule from the text above it.
        sel = " ".join(l.strip() for l in m.group(1).split("\n") if l.strip() and "<" not in l).strip()
        body = m.group(2)
        line = css[:m.start()].count("\n") + 1
        if _SEL_WORD_RE.search(sel) and _SEL_CARET_PROP_RE.search(body):
            if sel in ("select", "select:disabled") and "--indicator-chevron-img" in body:
                if sel == "select":
                    shared_select = True
            elif sel not in SELECT_CARET_ALLOWLIST:
                problems.append(f"rule '...{sel[-50:]}' draws its own select arrow (near line {line})")
        compact = re.sub(r"\s+", "", body)
        if (re.search(r"width:0(?:px)?;", compact) and re.search(r"height:0(?:px)?;", compact)
                and "border" in compact and sel not in SELECT_CARET_ALLOWLIST):
            problems.append(f"rule '...{sel[-50:]}' draws a CSS-border triangle (near line {line})")
        if re.search(r"border-(?:right|bottom|top|left)\s*:", body) and re.search(r"rotate\(\s*-?45deg", body) \
                and sel not in SELECT_CARET_ALLOWLIST:
            problems.append(f"rule '...{sel[-50:]}' draws a border chevron (near line {line})")
        if sel in SELECT_CARET_ALLOWLIST:
            continue
        if any(c in sel for c in _IND_CARET_SELECTORS) or "summary::before" in sel:
            if "--indicator-disclosure-img" in body and "--indicator-size" in body:
                if sel.startswith(".disclosure-caret"):
                    shared_disc = True
                continue
            if "--indicator-chevron-img" in body and "ask-dd-caret" in sel:
                continue
            for rm in re.finditer(r"rotate\(\s*(-?[\d.]+)deg", body):
                if "ask-dd-caret" in sel or float(rm.group(1)) != 90:
                    problems.append(f"rule '...{sel[-50:]}' rotates an indicator by {rm.group(1)}deg "
                                    f"(only the disclosure triangle turns, by 90deg) (near line {line})")
            if re.search(r"(?<![\w-])(?:font-size|width|height)\s*:", body):
                problems.append(f"rule '...{sel[-50:]}' sets its own indicator size (near line {line})")
    if not shared_select:
        problems.append("the shared `select{...}` chevron rule is missing")
    if not shared_disc:
        problems.append("the shared disclosure triangle rule is missing")
    if "--indicator-size:" not in css:
        problems.append("the --indicator-size token is missing")
    for m in _SEL_TAG_RE.finditer(text):
        for sm in _SEL_STYLE_RE.finditer(m.group(0)):
            style = sm.group(1) or sm.group(2) or ""
            if _SEL_CARET_PROP_RE.search(style) and "inline:select" not in SELECT_CARET_ALLOWLIST:
                line = text[:m.start()].count("\n") + 1
                problems.append(f"inline <select> style draws its own arrow (line {line})")
    for m in _IND_SVG_RE.finditer(text):
        line = text[:m.start()].count("\n") + 1
        problems.append(f"hand-drawn SVG chevron (line {line})")
    for m in _IND_CARET_CLASS_RE.finditer(text):
        line = text[:m.start()].count("\n") + 1
        if m.group(2).strip():
            problems.append(f"indicator span carries text instead of the shared shape (line {line})")
        if "font-size" in m.group(1):
            problems.append(f"indicator span sets its own size (line {line})")
    # Glyphs: scan code lines only (not Python comments); CSS comments are already gone from `css`.
    for i, l in enumerate(css.split("\n"), 1):
        if l.lstrip().startswith("#"):
            continue
        hits = [("&#%s;" % e).lower() for e in _IND_ENTITY_RE.findall(l)]
        hits += ["u" + e.lower() for e in _IND_ESCAPE_RE.findall(l)]
        hits += ["u" + e.lower() for e in _IND_CSS_ESCAPE_RE.findall(l)]
        hits += ["u%04x" % ord(c) for c in _IND_CHAR_RE.findall(l)]
        for h in hits:
            if h not in SELECT_CARET_ALLOWLIST:
                problems.append(f"text glyph indicator {h} (near line {i}); use the shared triangle or chevron")
    return problems



_DISC_TOKEN_RE = re.compile(r"--indicator-disclosure-img\s*:\s*url\(([^)]*)\)")
_DISC_TRIANGLE_RE = re.compile(r"<polygon|%3Cpolygon|<path[^>]*fill=['\"]?(?!none)", re.I)
_DISC_MARKER_RE = re.compile(r"::marker|list-style(?:-type)?\s*:\s*(?!none\b)[a-z-]+", re.I)


def disclosure_indicator_problems(src: str) -> list[str]:
    """Every expandable box draws the one shared chevron (BRAND.md section 5, "Disclosure indicator").

    Flags: the shared `--indicator-disclosure-img` token missing or drawn as a filled shape (a polygon, or a
    path with a fill) instead of a stroked chevron; a three-point inline SVG polygon (a triangle) anywhere in page markup;
    a `::marker` rule or a `list-style` other than `none` on a `<summary>` or `details` rule (the browser's
    native filled triangle); a text-glyph triangle (entity, character or `\\uXXXX` escape) not in
    `SELECT_CARET_ALLOWLIST`; and a missing global `details > summary{list-style:none}` that hides the native
    marker. The border-drawn and select-caret shapes are `select_caret_problems()`'s job.

    **Not caught:** an indicator made by JavaScript from pieces that never sit in one string, an image file or
    icon font, and a text label that opens a box ("Details", "More"), which is not an indicator.
    """
    problems: list[str] = []
    text = src.replace("{{", "{").replace("}}", "}")
    css = _SEL_CSS_COMMENT_RE.sub("", text)
    m = _DISC_TOKEN_RE.search(css)
    if not m:
        problems.append("the shared --indicator-disclosure-img token is missing")
    elif _DISC_TRIANGLE_RE.search(m.group(1)):
        problems.append("the shared disclosure image is a filled shape; it must be a stroked chevron")
    for pm in re.finditer(r"<polygon\b[^>]*points=['\"]\s*-?[\d.]+[, ]-?[\d.]+\s+-?[\d.]+[, ]-?[\d.]+\s+-?[\d.]+[, ]-?[\d.]+\s*['\"]", css, re.I):
        line = css[:pm.start()].count("\n") + 1
        problems.append(f"inline SVG polygon triangle (line {line}); use the shared chevron")
    if not re.search(r"details\s*>\s*summary\s*\{\s*list-style\s*:\s*none", css):
        problems.append("the global rule that hides the native summary marker is missing")
    for rm in _SEL_RULE_RE.finditer(css):
        sel = " ".join(l.strip() for l in rm.group(1).split("\n") if l.strip() and "<" not in l).strip()
        if ("summary" in sel or "details" in sel) and _DISC_MARKER_RE.search(rm.group(1) + "{" + rm.group(2)):
            line = css[:rm.start()].count("\n") + 1
            problems.append(f"rule '...{sel[-50:]}' shows the browser's own marker (near line {line})")
    for i, l in enumerate(css.split("\n"), 1):
        if l.lstrip().startswith("#"):
            continue
        hits = [("&#%s;" % e).lower() for e in _IND_ENTITY_RE.findall(l)]
        hits += ["u" + e.lower() for e in _IND_ESCAPE_RE.findall(l)]
        hits += ["u" + e.lower() for e in _IND_CSS_ESCAPE_RE.findall(l)]
        hits += ["u%04x" % ord(c) for c in _IND_CHAR_RE.findall(l)]
        for h in hits:
            if h not in SELECT_CARET_ALLOWLIST:
                problems.append(f"text glyph triangle {h} (near line {i}); use the shared chevron")
    return problems


# One button height (BRAND.md section 5, "One button height"): every button-like control renders at --control-h,
# set by one shared rule in webapp/app.py's _CSS. This scan fails on anything that fights that rule. Each
# allowlist entry needs a reason; keys are a class name (no dot) or "inline:<class>".
BUTTON_HEIGHT_ALLOWLIST: dict[str, str] = {
    "nav-toggle": "The phone menu button in the site header. It is header chrome sized by the header bar, not a "
                  "button in page content, and it is icon-only with its own 40px hit area.",
    "sw": "The on/off switch (role=switch). It is a 38x22 track with a knob, not a labelled button.",
    "sdr-rank-pill": "Sail, Don't Row (the /play game) rank selector. Game interface with its own pill sizing, "
                     "not a site button.",
    "sdr-boat-pill": "Sail, Don't Row (the /play game) boat selector. Game interface with its own pill sizing, "
                     "not a site button.",
    "tl-col-item-toggle": "A 14px disclosure chevron inside a list row. It marks an expandable row, like the "
                          "disclosure triangle, and is sized by the shared indicator rule.",
}
# Classes whose elements are buttons for this rule. A new button class goes here and in the shared rule.
BUTTON_HEIGHT_CLASSES = ("btn", "btn-ghost", "admin-only", "admin-only-page", "ask-ctl", "ask-ctl-sm", "ask-ctl-w",
                         "ask-dd-btn", "fu-send", "tcat-btn", "ccat-btn", "ger-mode", "ctl", "fs-remove", "fs-remove-off",
                         "ask-ex-toggle", "admin-header-add-btn")
_BH_RULE_RE = re.compile(r"([^{};]+)\{([^{}]*)\}")
_BH_HEIGHT_PROP_RE = re.compile(r"(?<![\w-])(?:height|min-height|max-height)\s*:", re.I)
_BH_PADDING_RE = re.compile(r"(?<![\w-])padding(-top|-bottom|-block(?:-start|-end)?)?\s*:\s*([^;]+)", re.I)
_BH_TAG_RE = re.compile(r"<(?:button|a|input)\b[^>]*>", re.I)


def _bh_selector_is_button(sel: str) -> bool:
    """True when the subject of any comma part (its last compound, after a descendant or child combinator)
    carries a button class. `.fu-send svg` styles an icon inside a button, not the button."""
    for part in sel.split(","):
        toks = re.split(r"\s*[\s>+~]\s*", part.strip())
        subject = toks[-1] if toks else ""
        for c in BUTTON_HEIGHT_CLASSES:
            if re.search(r"\.%s(?![\w-])" % re.escape(c), subject):
                return True
    return False


def _bh_vertical_padding_nonzero(prop_suffix: str | None, value: str) -> bool:
    toks = value.replace("!important", "").split()
    if not toks:
        return False
    if prop_suffix:   # padding-top / padding-bottom / padding-block...
        return toks[0] not in ("0", "0px")
    return toks[0] not in ("0", "0px")   # shorthand: the first value is the vertical one


def button_height_problems(src: str) -> list[str]:
    """Anything that gives a button-like control its own height, outside the one shared rule.

    **Fails on:** a CSS rule for a button class (`BUTTON_HEIGHT_CLASSES`) that sets `height`, `min-height` or
    `max-height`, or a non-zero vertical `padding`, other than the shared rule that uses `--control-h`; an inline
    `style` on a `<button>`, a submit or button input, or an element carrying a button class that sets
    `height`, `min-height` or `max-height`. **Required:** the `--control-h` token and the shared rule that sets
    `height:var(--control-h)!important`. An element whose class is in `BUTTON_HEIGHT_ALLOWLIST` is skipped.

    **Not caught:** an inline vertical `padding` or `font-size` on a button (the shared rule forces the height
    and vertical padding with `!important`, so they cannot change the rendered height; the rendered-height
    test in tests/test_button_height.py measures that), a button drawn by JavaScript from pieces that never
    put the markup in one string, a button with a class not listed in `BUTTON_HEIGHT_CLASSES`, and the 44px
    touch target (an invisible `::after`, not a height).
    """
    problems: list[str] = []
    text = src.replace("{{", "{").replace("}}", "}")
    css = _SEL_CSS_COMMENT_RE.sub("", text)
    shared = False
    for m in _BH_RULE_RE.finditer(css):
        sel = " ".join(l.strip() for l in m.group(1).split("\n") if l.strip() and "<" not in l).strip()
        body = m.group(2)
        if not _bh_selector_is_button(sel):
            continue
        compact = re.sub(r"\s+", "", body)
        if "height:var(--control-h)!important" in compact:
            shared = True
            continue
        line = css[:m.start()].count("\n") + 1
        if any(a in sel for a in BUTTON_HEIGHT_ALLOWLIST if not a.startswith("inline:")):
            continue
        if _BH_HEIGHT_PROP_RE.search(body):
            problems.append(f"rule '...{sel[-50:]}' sets its own button height (near line {line})")
        for pm in _BH_PADDING_RE.finditer(body):
            if _bh_vertical_padding_nonzero(pm.group(1), pm.group(2)):
                problems.append(f"rule '...{sel[-50:]}' sets vertical padding on a button (near line {line})")
                break
    for m in _BH_TAG_RE.finditer(text):
        tag = m.group(0)
        if tag.lower().startswith("<input") and not re.search(r'type\s*=\s*["\'](?:submit|button)', tag, re.I):
            continue
        cm = re.search(r'class\s*=\s*"([^"]*)"', tag)
        classes = cm.group(1).split() if cm else []
        is_button = tag.lower().startswith(("<button", "<input")) or any(c in BUTTON_HEIGHT_CLASSES for c in classes)
        if not is_button or any(c in BUTTON_HEIGHT_ALLOWLIST for c in classes) \
                or re.search(r'role\s*=\s*["\']switch', tag, re.I):
            continue   # a role=switch is the on/off switch (allowlist key "sw"), not a labelled button
        for sm in _SEL_STYLE_RE.finditer(tag):
            style = sm.group(1) or sm.group(2) or ""
            if _BH_HEIGHT_PROP_RE.search(style):
                line = text[:m.start()].count("\n") + 1
                problems.append(f"inline style on a button sets its own height (line {line})")
    if "--control-h:" not in css:
        problems.append("the --control-h token is missing")
    if not shared:
        problems.append("the shared button-height rule is missing")
    return problems


def actions_header_problems(src: str) -> list[str]:
    """Table headers that break the "Actions" rule.

    **Flagged:** (1) a header cell with no text, no `aria-label` and no form
    control inside it (the checkbox select-all header is fine); (2) a table
    whose last column holds a `<button>` or `<form>` in its first body row but
    whose last heading is not "Actions" and not in
    `ACTIONS_HEADER_ALLOWLIST`.

    A literal using the shared `_actions_th()` helper counts as "Actions".

    **Not caught, so a clean result is not a claim about every table:** a
    table whose body rows are built in a different string literal than its
    header (the common shape: `rows` assembled in a loop, then dropped into the
    page), so rule 2 cannot see the buttons there, while rule 1 still sees
    the empty header; tables assembled by JavaScript or stored in the database.
    """
    problems: list[str] = []
    for first_line, seg in _literal_segments(src):
        if "<th" not in seg and "_actions_th" not in seg:
            continue
        for tm in _ACTIONS_TABLE_RE.finditer(seg):
            table = _ACTIONS_HELPER_RE.sub("<th>Actions</th>", tm.group(0))
            head = _ACTIONS_THEAD_RE.search(table)
            if not head:
                continue
            ths = _ACTIONS_TH_RE.findall(head.group(0))
            if not ths:
                continue
            line = first_line + seg[:tm.start()].count("\n")
            for attrs, inner in ths:
                if (not _plain_header_text(inner) and "aria-label" not in attrs
                        and "<input" not in inner and "<select" not in inner):
                    problems.append(f"empty table header at line {line}")
            last_text = _plain_header_text(ths[-1][1])
            if last_text == "Actions" or last_text in ACTIONS_HEADER_ALLOWLIST:
                continue
            body = table[head.end():]
            rows = [r for r in _ACTIONS_TR_RE.findall(body) if "<td" in r]
            if rows:
                cells = _ACTIONS_TD_RE.findall(rows[0])
                if cells and re.search(r"<button|<form", cells[-1]):
                    problems.append(
                        f"last column holds buttons but is headed {last_text!r}, "
                        f"not 'Actions', at line {line}")
    return problems
