"""One sentence splitter for the answer lints (2026-12-12, after turns 190 and 191).

The lints used `(?<=[.!?])\\s+`, which does not split at "...(Benchmarkit 2026).[8] High Alpha's ..." because a citation
marker sits between the period and the space. A whole paragraph then read as one sentence, so a lint that looks for a change
claim matched text from one sentence against figures from another, and a repair was asked to rewrite a paragraph (it returned
the same text and was charged anyway). This splitter ends a sentence at . ! ? with any markers after it, and always at a
newline. `SPLITTER.split(text)` is a drop-in for the compiled regexes it replaces.
"""
from __future__ import annotations

import re

_RAW = re.compile(r"((?<=[.!?\]])\s+|\n+)")
_END = re.compile(r"""[.!?]["'”’)]*(?:\[\d{1,3}\])*$""")
# Round 13 (B1): a period after one of these is not a sentence end, with or without a marker after it ("vs.[1] 53.7%").
# The one definition; every splitter in the answer path uses it.
ABBREV = re.compile(r"\b(?:vs|e\.g|i\.e|approx|incl|est)\.(?:\[\d{1,3}\])*\s*$", re.I)


class _Splitter:
    def split(self, text: str) -> list[str]:
        parts = _RAW.split(text or "")
        out: list[str] = []
        cur = parts[0] if parts else ""
        for i in range(1, len(parts), 2):
            sep, nxt = parts[i], parts[i + 1] if i + 1 < len(parts) else ""
            if "\n" not in sep and cur and (not _END.search(cur.rstrip()) or ABBREV.search(cur)):
                cur = cur + sep + nxt           # a "]" that was not the end of a sentence ("Q2 [1] and ...")
                continue
            out.append(cur)
            cur = nxt
        out.append(cur)
        return out


SPLITTER = _Splitter()
