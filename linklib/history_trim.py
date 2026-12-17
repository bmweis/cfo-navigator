"""Bound the earlier turns of a conversation carried into the prompt, one whole turn at a time (round 10, E3, issue #790).

The old trim walked messages newest first and stopped when the character budget ran out, so it could keep an answer and cut the
question it answered: a follow-up on a long first answer was then answered without the question it referred to. Messages are
grouped into turns (a user question and the assistant answer that follows it); a turn is kept whole or dropped whole, newest
first, and the newest turn is always kept so a follow-up never loses the thread it continues.
"""
from __future__ import annotations


def trim_history(history, max_chars: int, max_turns: int) -> list[dict]:
    """Well-formed user/assistant messages from the most recent turns, oldest first, within `max_chars` in total.

    Never splits a turn: no kept answer lacks its question and no kept question lacks the answer that followed it. The newest
    turn is kept even when it alone is over the budget. An assistant message with no question before it is malformed and dropped.
    """
    if not history:
        return []
    clean: list[dict] = []
    for m in history:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = m.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            clean.append({"role": role, "content": content.strip()})
    turns: list[list[dict]] = []
    for m in clean:
        if m["role"] == "user":
            turns.append([m])
        elif turns and len(turns[-1]) == 1:
            turns[-1].append(m)
        # an assistant message with no question before it, or a second answer to one question, is dropped
    kept: list[list[dict]] = []
    total = 0
    for t in reversed(turns[-max_turns:] if max_turns > 0 else turns):
        size = sum(len(x["content"]) for x in t)
        if kept and total + size > max_chars:
            break
        total += size
        kept.append(t)
    return [m for t in reversed(kept) for m in t]
