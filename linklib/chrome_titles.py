"""Page-chrome titles. A fetched page sometimes hands back the site's own chrome as its title ("Sitemap", "Sign up",
"Just a moment..."), and the article is then saved under it. This finds those strings and, when the content's first line
names the real title (Medium prints "Title | by Author | Publication | Medium"), takes it from there.

Pure functions, no database and no network: the save path (`pipeline.ingest_url`) and `scripts/fix_chrome_titles.py` both call
them, so a stored row and a new save are judged the same way."""
from __future__ import annotations

import re

# Whole-title matches only (case, spacing and trailing punctuation ignored): a real article called "Sitemap Design for SEO"
# is not chrome. Add a string when a real save turns one up.
CHROME_TITLES = frozenset({
    "sitemap", "sign up", "sign in", "log in", "login", "get app", "get the app", "medium", "just a moment", "access denied",
    "attention required", "attention required! | cloudflare", "403 forbidden", "forbidden", "404", "404 not found", "not found",
    "page not found", "error", "an error occurred", "please wait", "loading", "redirecting", "subscribe", "home", "untitled",
    "cookie policy", "verify you are human", "checking your browser", "security check", "one more step", "are you a robot",
    "open in app", "write", "search", "menu",
})

_NORM = re.compile(r"[\s.…!:]+$")


def normalize(title) -> str:
    return _NORM.sub("", re.sub(r"\s+", " ", str(title or "")).strip().lower())


def is_chrome_title(title) -> bool:
    """True when the whole title is a known page-chrome string."""
    t = normalize(title)
    return bool(t) and t in CHROME_TITLES


_MAX_TITLE = 200
_GLUED_MEDIUM = re.compile(r"^Medium(?=[A-Z0-9\"'(\[])")
_ELLIPSIS = re.compile(r"\s*(?:…|\.\.\.)\s*$")
_HEX_TAIL = re.compile(r"-[0-9a-f]{8,14}$")


def clean_title(line) -> str:
    """Tidy a first line taken from page content. Medium prints its own name glued to the front of the title
    ("MediumHow to ...") and, when the page is a card, the subtitle teaser after the title ("Title. Teaser text…"). A leading
    "Medium" glued to a capital is removed; a line that ends in an ellipsis keeps only the part before its first ". ", or, with
    no such split, loses the ellipsis and any colon or dash before it."""
    t = re.sub(r"\s+", " ", str(line or "")).strip()
    t = _GLUED_MEDIUM.sub("", t).strip()
    if _ELLIPSIS.search(t):
        head, sep, _ = t.partition(". ")
        t = head if sep else _ELLIPSIS.sub("", t)
        t = t.rstrip(" :;,-\u2013\u2014").strip()
    return t


def title_from_url(url) -> str:
    """A readable title from the URL's last path segment: Medium's trailing hex id removed, words title-cased. "" when none."""
    path = re.sub(r"[?#].*$", "", str(url or "")).rstrip("/")
    seg = path.rsplit("/", 1)[-1] if "//" in path and path.count("/") > 2 else ""
    seg = _HEX_TAIL.sub("", seg.lower())
    words = [w for w in re.split(r"[-_]+", seg) if w]
    return " ".join(w.capitalize() for w in words) if len(words) >= 2 else ""


def title_from_content(content) -> str:
    """The title the content's first line names, or "". The first non-empty line, markdown heading marks removed; a pipe-
    separated line ("Title | by Author | Publication | Medium") gives its first part, then `clean_title`. "" when the line is
    empty, is itself page chrome, or is too long to be a title."""
    for line in str(content or "").splitlines():
        line = line.strip().lstrip("#").strip()
        if not line:
            continue
        first = line.split(" | ")[0].strip() if " | " in line else line
        first = clean_title(first)
        if not first or len(first) > _MAX_TITLE or is_chrome_title(first):
            return ""
        return first
    return ""


def fix_chrome_title(title, content, url="") -> tuple[str, bool]:
    """(title to store, whether it was substituted). A chrome title is replaced by the content's first line when that line
    names a real title, else by the URL's slug; otherwise the title is returned unchanged."""
    if not is_chrome_title(title):
        return title, False
    new = title_from_content(content) or title_from_url(url)
    return (new, True) if new else (title, False)
