"""Was a follow-up a correction of the turn before it ("asked again")?

Two signals and no model call (vocabulary loop, PR 2): the follow-up opens with a correction, or it closely repeats the
question before it (the token-set Dice matcher of similar-question suggestions, at its own stricter threshold, so that
swapping one word such as the population is not a repeat). Deliberately
conservative: "however", "but", "continue", "so would it" and "how does that change" are not openers."""
from __future__ import annotations

import re

from . import similar_questions as sq

# Words that open a correction. Each must be followed by a space, punctuation or the end of the text.
CORRECTION_OPENERS = ("no", "nope", "not that", "i meant", "i mean", "actually", "sorry", "wrong", "that's not")

# A repeat needs a near-identical question. Not sq.THRESHOLD (0.7): "...for product-led companies?" followed by
# "...for sales-led companies?" scores 0.75 and is a new question.
REPEAT_THRESHOLD = 0.9

OPENER = "opener"
REPEAT = "repeat"

_OPENER_RX = re.compile(r"^\s*(?:" + "|".join(re.escape(o) for o in sorted(CORRECTION_OPENERS, key=len, reverse=True))
                        + r")(?![a-z0-9'])", re.IGNORECASE)
_AFTER_OPENER_RX = re.compile(r"^[\s,.;:!?\-–—]+")


def _flat(text: str) -> str:
    return (text or "").replace("’", "'")


def classify(question: str, previous: str) -> str:
    """"opener", "repeat" or "" for a follow-up `question` and the question before it."""
    q = _flat(question)
    if _OPENER_RX.match(q):
        return OPENER
    if previous and sq.dice(sq.tokens(q), sq.tokens(_flat(previous))) >= REPEAT_THRESHOLD:
        return REPEAT
    return ""


def correction_words(question: str) -> str:
    """The correction minus its opener(s) ("Sorry, subscription only" -> "subscription only"), for prefilling the
    Phrase to teach box. "" when it does not open with a correction."""
    text = (question or "").strip()
    flat = _flat(text)
    start = 0
    while True:
        m = _OPENER_RX.match(flat[start:])
        if not m:
            break
        start += m.end()
        sep = _AFTER_OPENER_RX.match(flat[start:])
        start += sep.end() if sep else 0
    if not start:
        return ""
    return text[start:].strip().rstrip("?.! ").strip()
