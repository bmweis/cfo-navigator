"""When two saved articles are the same article. Same host and same normalized title is necessary but not enough (Medium's
page chrome saved five different articles under "Sitemap" and "Sign up"): the two must also share the URL's last path
segment, or the first 500 characters of their content. The Buddy retrieval collapse and the duplicate audit both use this."""
from __future__ import annotations

import re
from urllib.parse import urlparse

CONTENT_HEAD = 500


def host_of(url) -> str:
    host = (urlparse(url or "").netloc or "").lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def title_key(title) -> str:
    return re.sub(r"\s+", " ", str(title or "")).strip().lower()


def last_segment(url) -> str:
    """The URL's last non-empty path segment, lower case, without query or fragment ("" for a bare host)."""
    segs = [p for p in (urlparse(url or "").path or "").split("/") if p]
    return segs[-1].lower() if segs else ""


def content_head(content) -> str:
    return re.sub(r"\s+", " ", str(content or "")).strip().lower()[:CONTENT_HEAD]


def same_article(a: dict, b: dict) -> bool:
    """a and b are {title, url, content}. Same host, same title, and the same last path segment or the same first 500
    characters of content. An untitled article is never a duplicate."""
    if not title_key(a.get("title")) or title_key(a.get("title")) != title_key(b.get("title")):
        return False
    if host_of(a.get("url")) != host_of(b.get("url")):
        return False
    sa, sb = last_segment(a.get("url")), last_segment(b.get("url"))
    if sa and sa == sb:
        return True
    ha, hb = content_head(a.get("content")), content_head(b.get("content"))
    return bool(ha) and ha == hb


def clusters(items: list[dict]) -> list[list[int]]:
    """Index groups of `items` that are the same article (connected pairs of same_article), singletons included."""
    groups: dict = {}
    for i, it in enumerate(items):
        groups.setdefault((title_key(it.get("title")), host_of(it.get("url"))), []).append(i)
    out: list[list[int]] = []
    for idx in groups.values():
        parent = {i: i for i in idx}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for n, i in enumerate(idx):
            for j in idx[n + 1:]:
                if same_article(items[i], items[j]):
                    parent[find(j)] = find(i)
        comp: dict = {}
        for i in idx:
            comp.setdefault(find(i), []).append(i)
        out.extend(comp.values())
    return out
