"""FP&A Buddy's shared orchestration — cap check, conversation-history
rebuild, the `answer_question()` call, and `ask_questions` recording — used
by both `POST /ask` (webapp/app.py) and the `ask_fpa_buddy` MCP tool
(webapp/mcp_qa.py, MCP Phase 5).

Extracted from `POST /ask` verbatim (same order of operations, same return
shapes, same cap/history/recording logic) rather than rewritten — the two
callers need byte-identical behavior, and `POST /ask`'s own test suite
(tests/test_ask_conversations.py) is the proof: it exercises this code
through the HTTP route with zero changes to its own assertions, so a
regression here would show up as a route-level test failure, not just an
MCP one.

Deliberately decoupled from FastAPI: `run_ask()` takes an already-resolved
`user_id` (an `int | None`), never a `Request` or a session — the caller
(the HTTP route, using its cookie-session lookup; the MCP tool, using its
verified bearer-token lookup) is responsible for resolving identity however
its own transport works. This is what makes the same function callable
from both places: Phase 0's investigation found `answer_question()` itself
already had no FastAPI coupling, but the cap/history/recording orchestration
*around* it was inline in the route and needed extracting before an
in-process, non-HTTP caller could reach it.

Two custom exceptions carry the "unknown"/"foreign" conversation cases
instead of raising `HTTPException` directly — a library-layer module has
no business raising a FastAPI-specific error, and an MCP tool wants to
turn the same condition into a `ToolError`, not a 404/403. Each caller
translates these into whatever its own transport's error convention is.

The "capped" condition is NOT one of these exceptions — matching `/ask`'s
own long-standing design, a capped turn is a normal (HTTP 200) outcome,
not an error, and `run_ask()` returns the same `{"capped": True, ...}`
dict shape a successful call's caller already knows how to handle. The
MCP tool returns this dict verbatim as its JSON result (Step 0 item 3 /
Brian's approval), rather than raising a `ToolError` for it.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time

from linklib.citation_label import label_text
from linklib.db import Library
from linklib.pricing import turn_cost_line
from linklib.stop_reason import stop_reason_of

_log = logging.getLogger(__name__)
# Cloudflare cuts a request at about 100 s; log a turn that gets past 60 s.
SLOW_TURN_MS = 60_000


class UnknownConversationError(Exception):
    """`conversation_id` doesn't match any recorded ask_questions rows."""


class ForbiddenConversationError(Exception):
    """`conversation_id` belongs to a different user than the caller."""


# What a user sees when a turn fails. Plain on purpose: no exception text, no
# model id. The raw detail is logged (linklib.agent) and stored on the failed
# row for an admin only.
FAILED_TURN_MESSAGE = "Couldn't answer that just now. Try again, or pick another depth."

# Shown under an answer whose API stop_reason was "max_tokens" (cut off at the
# length limit). Derived from the stored ask_questions.stop_reason at render
# time, never appended to the stored answer text.
ANSWER_CUTOFF_NOTICE = ("This answer was cut off at the length limit. "
                        "Ask a narrower question, or ask a follow-up to continue.")


def answer_cutoff_notice(stop_reason: str | None) -> str:
    """The cut-off notice for a stored stop_reason, or "" when the answer
    finished (end_turn) or the reason is unknown (rows that predate capture)."""
    return ANSWER_CUTOFF_NOTICE if stop_reason == "max_tokens" else ""


class AskInFlight(Exception):
    """The same request id is already being answered. The caller returns a
    "running" response; the page polls /ask/result/<id> for the stored answer."""


# One id per submit, made by the page. A shape check only; the server never
# trusts it for anything but looking up the caller's own turn.
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def clean_request_id(raw) -> str:
    s = str(raw or "").strip()
    return s if _REQUEST_ID_RE.match(s) else ""


# Requests being answered right now, in this process: (user_id, request_id) -> start.
# In memory on purpose: a restart loses the running turn anyway, and the poll
# then reports "unknown" instead of "running" forever.
_INFLIGHT: dict[tuple[int, str], float] = {}
_INFLIGHT_LOCK = threading.RLock()
# A running entry older than this is treated as gone (a thread that died).
_INFLIGHT_MAX_SECONDS = 600


def inflight_now(user_id: int | None, request_id: str) -> bool:
    if user_id is None or not request_id:
        return False
    with _INFLIGHT_LOCK:
        t = _INFLIGHT.get((user_id, request_id))
        return t is not None and (time.monotonic() - t) < _INFLIGHT_MAX_SECONDS


def result_for_request(lib: Library, user_id: int | None, request_id: str) -> dict:
    """What the recovery poll returns: {"status": running|done|failed|unknown, ...}.
    `done` carries the same payload POST /ask returned. Only the user who asked
    can read it; another user's id is "unknown", same as an id that never existed."""
    rid = clean_request_id(request_id)
    if not rid or user_id is None:
        return {"status": "unknown"}
    row = lib.get_ask_by_request(user_id, rid)
    if row:
        if row["failed"]:
            return {"status": "failed", "failed": True, "detail": FAILED_TURN_MESSAGE}
        if row["result_json"]:
            try:
                return {"status": "done", **json.loads(row["result_json"])}
            except ValueError:
                pass
        # Recorded but the payload is not there yet (written a moment after the row).
        return {"status": "running"}
    if inflight_now(user_id, rid):
        return {"status": "running"}
    return {"status": "unknown"}


class AskTurnFailed(Exception):
    """The answer call did not produce an answer. The turn was recorded as a
    failed row (so its spend still counts) and is never shown as a question.
    `message` is the plain text safe to show; `usage` is the same
    `{"spent", "cap"}` dict a successful turn returns (None without a user
    id). Each caller turns this into its own error shape: a 502 for
    `POST /ask`, a tool error for the MCP tool."""

    def __init__(self, message: str = FAILED_TURN_MESSAGE, usage: dict | None = None):
        super().__init__(message)
        self.message = message
        self.usage = usage


def _figure_tokens_mode(lib, user_id) -> bool:
    """Figure tokens (linklib.figure_tokens): the admin setting is on and the caller is an admin. The web route and the MCP
    `ask_fpa_buddy` tool both come through here, so they behave the same."""
    from linklib import figure_tokens as ft
    return ft.mode_for(lib, user_id)


def _code_lead_mode(lib, user_id) -> bool:
    """Round 15: the admin setting `buddy_code_lead` is on and the caller is an admin (web and MCP alike)."""
    from linklib import code_lead as cl
    return cl.mode_for(lib, user_id)


def run_ask(
    lib: Library,
    user_id: int | None,
    question: str,
    *,
    model: str = "",
    effort: str = "standard",
    use_library: bool = True,
    use_feed: bool = True,
    use_web: bool = False,
    conversation_id: str = "",
    opml_path: str | None = None,
    is_private: bool = False,
    request_id: str = "",
) -> dict:
    """Answer one FP&A Buddy turn, exactly as `POST /ask` does.

    `question` must already be stripped/validated non-empty — that's a
    payload-shape concern the caller owns (an HTTP 400 for the route, a
    `ToolError` for the MCP tool), not this function's job.

    Raises `UnknownConversationError`/`ForbiddenConversationError` for a
    bad `conversation_id`, and `AskTurnFailed` when the answer call fails
    (after recording the failed turn's spend). Otherwise always returns a dict — either the
    `{"capped": True, ...}` shape (dollar cap or follow-up-count cap hit)
    or the full answer shape (answer/citations/sources/feed_sources/
    web_sources/followups_left/conversation_id/turn_id/usage) — matching
    `POST /ask`'s JSON response contract field-for-field.
    """
    request_id = clean_request_id(request_id)
    if request_id and user_id is not None:
        # A resubmit of the same id never runs or bills a second turn. The check
        # and the claim sit under one lock so two near-simultaneous posts cannot
        # both pass it.
        with _INFLIGHT_LOCK:
            prior = result_for_request(lib, user_id, request_id)
            if prior["status"] == "done":
                prior.pop("status")
                return prior
            if prior["status"] == "failed":
                raise AskTurnFailed(usage=_usage_line(lib, user_id))
            if prior["status"] == "running":
                raise AskInFlight(request_id)
            _INFLIGHT[(user_id, request_id)] = time.monotonic()
        try:
            return _run_ask_turn(lib, user_id, question, model=model, effort=effort,
                                 use_library=use_library, use_feed=use_feed, use_web=use_web,
                                 conversation_id=conversation_id, opml_path=opml_path,
                                 is_private=is_private, request_id=request_id)
        finally:
            with _INFLIGHT_LOCK:
                _INFLIGHT.pop((user_id, request_id), None)
    return _run_ask_turn(lib, user_id, question, model=model, effort=effort,
                         use_library=use_library, use_feed=use_feed, use_web=use_web,
                         conversation_id=conversation_id, opml_path=opml_path,
                         is_private=is_private, request_id="")


def _usage_line(lib: Library, user_id: int | None) -> dict | None:
    if user_id is None:
        return None
    return {"spent": round(lib.ask_cost_this_month(user_id), 2),
            "cap": round(lib.get_effective_ask_cap(user_id), 2)}


def _run_ask_turn(lib, user_id, question, *, model, effort, use_library, use_feed, use_web,
                  conversation_id, opml_path, is_private, request_id) -> dict:
    from linklib.agent import answer_question, MAX_FOLLOWUPS

    # Follow-up turn: rebuild history from the conversation's recorded rows
    # (the server-side source of truth) — never from anything the caller
    # supplies directly, so a fabricated history is impossible. Token-only
    # / break-glass access (user_id None) never has recorded turns, so it
    # can't continue any conversation — each of its questions is one-shot.
    history: list[dict] = []
    prior_questions = 0
    prior_context: dict = {}
    if conversation_id:
        turns = lib.list_conversation_turns(conversation_id)
        if not turns:
            raise UnknownConversationError(conversation_id)
        if user_id is None or turns[0]["user_id"] != user_id:
            raise ForbiddenConversationError(conversation_id)
        # The follow-up cap counts recorded rows, never client-supplied
        # turns (invisible cost guard) — a capped conversation never
        # reaches the API.
        prior_questions = len(turns)
        # A follow-up always inherits the conversation's privacy; only the
        # first turn takes the caller's choice.
        is_private = bool(turns[0].get("is_private"))
        if prior_questions >= 1 + MAX_FOLLOWUPS:
            return {
                "capped": True,
                "answer": "We've reached the limit for this conversation. "
                          "Start a new conversation to keep going.",
                "sources": [], "feed_sources": [], "web_sources": [],
            }
        from linklib import period_note as _pn
        from linklib.agent import prior_turn_context
        # What the last turn's benchmark lookup covered, so "those lines" in a
        # follow-up keeps its metrics and size band (read from stored prestep_json).
        prior_context = prior_turn_context(turns)
        for t in turns:
            history.append({"role": "user", "content": t["question"]})
            # The 2020-2022 site note is appended by code and is never shown
            # to the model, replayed history included.
            # Round 10 (E2, #853): the blocks code built (chart JSON, "See the numbers", "About these reports") are not replayed;
            # the prose and its markers are what a follow-up needs.
            from linklib.answer_strip import strip_code_blocks
            history.append({"role": "assistant",
                            "content": strip_code_blocks(_pn.strip_note(t["answer"], lib))})

    # Dollar-based rate limit — real spend this calendar month vs. the
    # user's effective cap (per-user override, else the global default).
    # Skipped for token-only access and the break-glass admin login with
    # no matching `users` row (no user_id to attribute cost to), matching
    # today's unrestricted behavior for those cases.
    budget_left: float | None = None
    if user_id is not None:
        cap = lib.get_effective_ask_cap(user_id)
        spent = lib.ask_cost_this_month(user_id)
        budget_left = max(0.0, cap - spent)   # the benchmark pre-step sizes itself to this
        if spent >= cap:
            return {
                "capped": True,
                "answer": (f"You've used ${spent:.2f} of your ${cap:.2f} FP&A Buddy budget "
                           "for this month. It resets at the start of next month."),
                "sources": [], "feed_sources": [], "web_sources": [],
            }

    from linklib.agent import EFFORT_SETTINGS as _TIERS
    if not model and effort in _TIERS:
        model = lib.get_role_model(f"buddy_{effort}")   # the tier's admin-chosen model; same as EFFORT_SETTINGS until changed
    _t0 = time.monotonic()
    ans = answer_question(
        lib, question,
        model=model,
        effort=effort,
        use_library=use_library,
        use_feed=use_feed,
        use_web=use_web,
        opml_path=opml_path if (use_feed or use_web) else None,
        history=history,
        budget_usd=budget_left,
        **({"prior_context": prior_context} if prior_context else {}),
        **({"figure_tokens": True} if _figure_tokens_mode(lib, user_id) else {}),
        **({"code_lead": True} if _code_lead_mode(lib, user_id) else {}),
    )
    duration_ms = int((time.monotonic() - _t0) * 1000)
    if duration_ms >= SLOW_TURN_MS:
        _log.warning("slow Buddy turn: %d ms effort=%s model=%s failed=%s",
                     duration_ms, effort, getattr(ans, "model", ""), getattr(ans, "failed", False))

    if getattr(ans, "failed", False):
        # Record the spend (rewrite, embedding, Exa, any partial usage) on a
        # failed row so the dollar cap and admin usage stay honest; the row is
        # excluded from every question view. Nothing is returned as an answer.
        usage_line = None
        if user_id is not None:
            lib.record_ask_question(
                user_id, question, "", ans.model, effort,
                use_library, use_feed, use_web,
                conversation_id=conversation_id, turn_index=prior_questions,
                input_tokens=ans.input_tokens, output_tokens=ans.output_tokens,
                cache_creation_tokens=ans.cache_creation_tokens,
                cache_read_tokens=ans.cache_read_tokens,
                cost_usd=ans.cost_usd,
                rewrite_input_tokens=ans.rewrite_input_tokens,
                rewrite_output_tokens=ans.rewrite_output_tokens,
                rewrite_cost_usd=ans.rewrite_cost_usd,
                embed_input_tokens=ans.embed_input_tokens,
                embed_cost_usd=ans.embed_cost_usd,
                exa_result_count=ans.exa_result_count,
                exa_cost_usd=ans.exa_cost_usd,
                is_private=is_private,
                web_scope=getattr(ans, "web_scope", ""),
                failed=True, error=ans.error,
                prestep=getattr(ans, "prestep", None), prestep_cost_usd=getattr(ans, "prestep_cost_usd", 0.0),
                duration_ms=duration_ms, request_id=request_id,
                rewrite_text=getattr(ans, "rewrite_text", ""),
            )
            usage_line = {"spent": round(lib.ask_cost_this_month(user_id), 2),
                          "cap": round(lib.get_effective_ask_cap(user_id), 2)}
        raise AskTurnFailed(usage=usage_line)

    # None for token-only / break-glass access: nothing was recorded, so
    # there is no conversation to continue (the guards above already
    # reject any conversation_id those callers send).
    new_conversation_id = None
    usage_line = None
    turn_id = None
    if user_id is not None:
        row_id = lib.record_ask_question(
            # ans.model is the resolved canonical model actually used —
            # not the raw request field, which can be an alias or blank.
            user_id, question, ans.text, ans.model, effort,
            use_library, use_feed, use_web,
            conversation_id=conversation_id, turn_index=prior_questions,
            input_tokens=ans.input_tokens, output_tokens=ans.output_tokens,
            cache_creation_tokens=ans.cache_creation_tokens,
            cache_read_tokens=ans.cache_read_tokens,
            # ans.cost_usd is the turn total (answer + follow-up query
            # rewrite + query-time embedding for hybrid retrieval + any Exa
            # web-search call), so the monthly-cap SUM sees all of it.
            cost_usd=ans.cost_usd,
            rewrite_input_tokens=ans.rewrite_input_tokens,
            rewrite_output_tokens=ans.rewrite_output_tokens,
            rewrite_cost_usd=ans.rewrite_cost_usd,
            embed_input_tokens=ans.embed_input_tokens,
            embed_cost_usd=ans.embed_cost_usd,
            # Exa cost tracking, pre-dashboard foundation (2026-09):
            # previously computed on Answer but never passed through here —
            # ans.exa_cost_usd is already inside ans.cost_usd above, same as
            # embed_cost_usd/rewrite_cost_usd; this just makes its own share
            # visible on the row.
            exa_result_count=ans.exa_result_count,
            exa_cost_usd=ans.exa_cost_usd,
            # Persisted snapshot of what this answer actually cited, so a
            # later feedback flag stays inspectable with its sources.
            citations=ans.citations,
            stop_reason=stop_reason_of(ans),
            is_private=is_private,
            web_scope=getattr(ans, "web_scope", ""),
            prestep=getattr(ans, "prestep", None), prestep_cost_usd=getattr(ans, "prestep_cost_usd", 0.0),
            duration_ms=duration_ms, request_id=request_id,
            lint_flags=getattr(ans, "lint_flags", None),
            stripped=getattr(ans, "stripped", None),
            rewrite_text=getattr(ans, "rewrite_text", ""),
        )
        new_conversation_id = conversation_id or str(row_id)
        turn_id = row_id
        # Round 7: a figure the corroboration check could not confirm in another report goes on the admin "Figures to recheck" list.
        try:
            corr = (getattr(ans, "prestep", None) or {}).get("corroboration") or {}
            figs = list(corr.get("figures") or []) + list((corr.get("move") or {}).get("figures") or [])
            if figs:
                lib.record_figure_rechecks(figs, row_id)
        except Exception:
            _log.exception("figure recheck list could not be written; the turn is unaffected")
        cap = lib.get_effective_ask_cap(user_id)
        spent = lib.ask_cost_this_month(user_id)
        usage_line = {"spent": round(spent, 2), "cap": round(cap, 2)}

    followups_left = max(0, MAX_FOLLOWUPS - prior_questions)
    payload = {
        "answer": ans.text,
        # API-verified citations only — what the answer's [n] markers map
        # to. own_content (when present) rides through unmodified.
        # `label_text` is the Chicago-style line (organization, title, year; a report title
        # in *asterisks*, an article title quoted) for callers that print a plain list.
        "citations": [dict(c, label_text=label_text(c, markdown=True)) for c in (ans.citations or [])],
        "sources":      [{"title": s["title"], "url": s["url"]} for s in ans.sources],
        "feed_sources": [{"title": s["title"], "url": s["url"]} for s in ans.feed_sources],
        "web_sources":  [{"title": s["title"], "url": s["url"]} for s in ans.web_sources],
        "followups_left": followups_left,
        "conversation_id": new_conversation_id,
        # The recorded ask_questions row id for this turn — what the
        # feedback controls rate. None when the turn wasn't recorded
        # (token-only or break-glass access with no users row).
        "turn_id": turn_id,
        "usage": usage_line,
        # The metered total for this turn (ask_questions.cost_usd: answer call,
        # pre-step split, query embedding, any search, any follow-up rewrite) and
        # the one-line sentence shown under the answer. None / "" when the turn
        # was not recorded, so nothing is shown that the cap does not count.
        "cost_usd": round(ans.cost_usd, 6) if turn_id is not None else None,
        "cost_line": turn_cost_line(ans.cost_usd) if turn_id is not None else "",
        "duration_ms": duration_ms,
        "is_private": bool(is_private),
        # "" unless the answer was cut off at the length limit; the web page
        # and MCP callers show it under the answer.
        # Also a plain sentence when a split question was cut back to fit the
        # user's remaining monthly budget (benchmark pre-step).
        "notice": " ".join(x for x in (answer_cutoff_notice(stop_reason_of(ans)),
                                       getattr(ans, "prestep_notice", "")) if x),
    }
    if turn_id is not None and request_id:
        # What the recovery poll hands back if this response never reaches the page.
        lib.set_ask_result(turn_id, payload)
    return payload
