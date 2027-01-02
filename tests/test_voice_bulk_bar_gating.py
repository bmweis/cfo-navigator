"""Item 4 of Brian's PR #595 review feedback — the bulk-action bar rendered
above each rule group on /admin/voice/review-queue must offer ONLY the
actions valid for that group's actual status, never a mismatched action
(e.g. "Accept selected" — meant for an already-`auto_corrected` row — run
against a still-`open` finding, which writes nothing back and records no
exception, so the same violation reopens on the very next reconciler
pass; see webapp.app._voice_review_group_bulk_actions_html's own
docstring for the reopen-loop incident this scoping closes).

This file asserts the exact rendered button set for each of the three
group types by reading the real HTML response, not just the click-handler
logic — a button that renders but is rejected server-side is still a real
UX bug (it invites exactly the click that caused the incident)."""
import os
import pathlib
import sys
import tempfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib.db import Library


@pytest.fixture
def env(monkeypatch):
    db = tempfile.mktemp(suffix=".db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib, webapp.app as appmod
    importlib.reload(appmod)
    yield appmod
    if os.path.exists(db):
        os.remove(db)


def _client(appmod):
    from fastapi.testclient import TestClient
    return TestClient(appmod.app, raise_server_exceptions=True)


def _login_admin(appmod):
    c = _client(appmod)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    return c


# --- Group type 1: a plain `open` group (not bare-ampersand, not --------
# --- seed-disagreement) — only "Allow selected once" -------------------

def test_open_findings_group_shows_allow_once_only(env):
    lib = Library(os.environ["LINKLIB_DB"])
    try:
        tid1 = lib.add_tool("Buzz Tool One", "This is seamless.", "https://buzz-one.example", [], approved=1)
        lib.add_voice_review_item("tools", tid1, "description", "buzzword", "seamless")
        tid2 = lib.add_tool("Buzz Tool Two", "This is robust.", "https://buzz-two.example", [], approved=1)
        lib.add_voice_review_item("tools", tid2, "description", "buzzword", "robust")
    finally:
        lib.close()

    c = _login_admin(env)
    r = c.get("/admin/voice/review-queue")
    assert r.status_code == 200

    assert "Allow selected once" in r.text
    assert "Keep selected fixes" not in r.text
    assert "Undo selected fixes" not in r.text
    assert "Keep mine on all" not in r.text
    # Not the ampersand rule, so no replace-ampersand bulk button either.
    assert "Replace ampersands with and" not in r.text


# --- Group type 2: an `auto_corrected` group — "Keep selected fixes" / -
# --- "Undo selected fixes" only, never "Allow selected once" ---------------

def test_auto_corrected_group_shows_keep_and_undo_only(env):
    lib = Library(os.environ["LINKLIB_DB"])
    try:
        tid1 = lib.add_tool("Corrected Tool One", "Clean copy one.", "https://corrected-one.example", [], approved=1)
        lib.log_voice_correction(
            "tools", tid1, "description",
            before="Copy with a spaced dash -- like this.",
            after="Corrected copy with a fixed dash—like this.",
            source="admin-edit", rule="spaced-em-dash",
        )
        tid2 = lib.add_tool("Corrected Tool Two", "Clean copy two.", "https://corrected-two.example", [], approved=1)
        lib.log_voice_correction(
            "tools", tid2, "description",
            before="Another spaced dash -- example.",
            after="Another corrected dash—example.",
            source="admin-edit", rule="spaced-em-dash",
        )
    finally:
        lib.close()

    c = _login_admin(env)
    r = c.get("/admin/voice/review-queue")
    assert r.status_code == 200

    assert "Keep selected fixes" in r.text
    assert "Undo selected fixes" in r.text
    assert "Allow selected once" not in r.text
    assert "Keep mine on all" not in r.text


# --- Group type 3: starter list conflicts — one card each, plus one -----
# --- "Keep mine on all N" ------------------------------------------------

def test_starter_list_conflicts_are_cards_with_one_safe_bulk_choice(env):
    lib = Library(os.environ["LINKLIB_DB"])
    try:
        tid1 = lib.add_tool("Seed Tool One", "Live description one.", "https://seed-one.example", [], approved=1)
        lib.add_seed_disagreement_item("tools", tid1, "name", "Seed Tool One (live)", "Seed Tool One (seed)")
        tid2 = lib.add_tool("Seed Tool Two", "Live description two.", "https://seed-two.example", [], approved=1)
        lib.add_seed_disagreement_item("tools", tid2, "name", "Seed Tool Two (live)", "Seed Tool Two (seed)")
    finally:
        lib.close()

    c = _login_admin(env)
    r = c.get("/admin/voice/review-queue")
    assert r.status_code == 200

    # Starter list conflicts are cards, not table rows (2027-01). The one bulk
    # choice is the safe one: keep everything as it is.
    assert "Keep mine on all 2</button>" in r.text
    assert r.text.count(">Keep mine</button>") == 2
    assert r.text.count(">Use the starter list</button>") == 2
    assert 'class="voice-item-cb"' not in r.text
    assert "Allow selected once" not in r.text
    assert "Keep selected fixes" not in r.text


# --- Single-item groups get no bulk bar at all (unchanged threshold) ----

def test_a_single_open_finding_shows_no_bulk_bar(env):
    lib = Library(os.environ["LINKLIB_DB"])
    try:
        tid = lib.add_tool("Lone Buzz Tool", "This is seamless.", "https://lone-buzz.example", [], approved=1)
        lib.add_voice_review_item("tools", tid, "description", "buzzword", "seamless")
    finally:
        lib.close()

    c = _login_admin(env)
    r = c.get("/admin/voice/review-queue")
    assert r.status_code == 200
    assert "Select all" not in r.text
    assert "Allow selected once" not in r.text


# --- Part C item 1 (column widths), re-verified against the review's -----
# --- own bar: table.column+id on one line, and a correct floor bucket ----

def test_review_queue_table_uses_named_column_widths_and_xwide_floor(env):
    """"Where" uses the sitewide _COL_WIDTH_NAME (280px), Actions fits three
    92px buttons, and the table's own min-width is the documented Extra-wide
    (960px) exception (see webapp.app._VOICE_TABLE_FLOOR's own comment)."""
    lib = Library(os.environ["LINKLIB_DB"])
    try:
        tid = lib.add_tool("Width Check Tool", "This is seamless.", "https://width-check.example", [], approved=1)
        lib.add_voice_review_item("tools", tid, "description", "buzzword", "seamless")
    finally:
        lib.close()

    c = _login_admin(env)
    r = c.get("/admin/voice/review-queue")
    assert r.status_code == 200
    assert "width:280px" in r.text
    assert "width:312px" in r.text
    assert "min-width:960px;table-layout:fixed" in r.text
    # The field reads as words; the raw path and id are in the tooltip only.
    assert f'title="tools.description · id {tid}"' in r.text
    assert f">tools.description · id {tid}<" not in r.text
    assert ">Description, from a script</div>" in r.text


def test_bulk_bar_gating_module_constants_match_app_module(env):
    """Sanity check that _VOICE_TABLE_FLOOR really resolves to
    _TABLE_FLOOR_XWIDE at the module level, not just in the rendered
    string above — guards against the two drifting if either constant is
    ever redefined."""
    assert env._VOICE_TABLE_FLOOR == env._TABLE_FLOOR_XWIDE == 960
    assert env._VOICE_COL_WIDTH_FIELD == env._COL_WIDTH_NAME == 280


# --- Part C item 2 (page layout): lede matches the sitewide "descriptive --
# --- lede under an h1" pattern, capped at a readable width -----------------

def test_lede_uses_the_standard_admin_lede_treatment(env):
    """The lede's font-size/color/margin already matched the sitewide
    pattern (e.g. /admin/ai-surfaces' own lede) before this fix; PR 4 (2026-12) then removed the max-width: admin ledes run the page's full
    width, so this pins the lede without one."""
    c = _login_admin(env)
    r = c.get("/admin/voice/review-queue")
    assert r.status_code == 200
    assert ('<p style="color:var(--muted);margin:-6px 0 18px;">Words on the site that need a '
            "decision from you.") in r.text
    assert '<a href="/admin/voice">voice guide</a>' in r.text


# --- Part C item 3 (button style): every outline action button is ---------
# --- uniform — no dashed border, no grey text, anywhere on the page --------

def test_no_button_on_the_page_has_a_dashed_border_or_grey_text(env):
    """Confirms the fix is complete, not just applied to "Allow once"
    (renamed from "Allow here")/"Allow selected once" (renamed from
    "Allow selected here") — three more instances
    (the row-level "Keep mine" button, and the Cancel button inside both
    the Allow-everywhere (renamed "Always allow") and Edit reveal panels)
    still carried `color:var(--muted)` before this fix; none of the three
    were named explicitly in the brief's own bullet list, but the brief's
    own opening sentence ("Every action button, row-level and bulk, uses
    the same outlined style...") covers them."""
    lib = Library(os.environ["LINKLIB_DB"])
    try:
        cid1 = lib.add_community("Style Check Co", "https://style-check-1.example",
                                  "", "", [], local_markets="Finance & Operations leaders")
        lib.add_voice_review_item("communities", cid1, "local_markets", "bare-ampersand",
                                   "Finance & Operations leaders")
        tid1 = lib.add_tool("Style Check Tool One", "Live description one.",
                             "https://style-check-seed-1.example", [], approved=1)
        lib.add_seed_disagreement_item("tools", tid1, "name", "Live name", "Seed name")
    finally:
        lib.close()

    c = _login_admin(env)
    r = c.get("/admin/voice/review-queue")
    assert r.status_code == 200
    assert "border:1px dashed var(--line);color:var(--muted)" not in r.text
    # Every row button is the same width and style, with nothing added to one
    # of them (Brian, 2027-01: one button width per page).
    import re
    styles = set(re.findall(r'<button[^>]*class="btn(?: btn-ghost)?" style="([^"]*)"', r.text))
    assert styles == {env._VOICE_ROW_BTN}
    assert ">Keep mine</button>" in r.text
    assert r.text.count(">Cancel</button>") >= 1


def test_only_approve_and_save_edit_are_filled_buttons(env):
    """"The only filled buttons are the confirm steps inside a panel
    (Approve, Save edit)." — before this fix, "Save edit" was still an
    outlined btn-ghost button, not filled, so this asserts both are
    filled (plain class="btn", no "btn-ghost") and nothing else is."""
    lib = Library(os.environ["LINKLIB_DB"])
    try:
        cid = lib.add_community("Filled Button Co", "https://filled-button.example",
                                 "", "", [], local_markets="Finance & Operations leaders")
        lib.add_voice_review_item("communities", cid, "local_markets", "bare-ampersand",
                                   "Finance & Operations leaders")
    finally:
        lib.close()

    c = _login_admin(env)
    r = c.get("/admin/voice/review-queue")
    assert r.status_code == 200
    assert '<button type="submit" class="btn" style="' + env._VOICE_ROW_BTN + '">Approve</button>' in r.text
    assert '<button type="submit" class="btn" style="' + env._VOICE_ROW_BTN + '">Save edit</button>' in r.text
    # No other class="btn" (filled, non-ghost) button appears anywhere —
    # match `class="btn"` NOT immediately followed by another class token
    # (so `class="btn btn-ghost"` is correctly excluded).
    import re
    filled = re.findall(r'class="btn" style="[^"]*">([^<]*)</button>', r.text)
    assert set(filled) <= {"Approve", "Save edit"}
    assert len(filled) == 2


# --- Part C item 4 (labels): the exact wording pair and panel caption -----
#
# Follow-up (label-shortening pass): "Allow here" -> "Allow once" and
# "Allow everywhere" -> "Always allow" — shorter labels, same meaning, so
# the row's Actions column fits Edit/Allow once/Always allow on one line.

def test_allow_everywhere_button_and_caption_use_brians_exact_wording(env):
    lib = Library(os.environ["LINKLIB_DB"])
    try:
        cid = lib.add_community("Label Check Co", "https://label-check.example",
                                 "", "", [], local_markets="Finance & Operations leaders")
        lib.add_voice_review_item("communities", cid, "local_markets", "bare-ampersand",
                                   "Finance & Operations leaders")
    finally:
        lib.close()

    c = _login_admin(env)
    r = c.get("/admin/voice/review-queue")
    assert r.status_code == 200
    assert ">Allow once</button>" in r.text
    assert ">Always allow</button>" in r.text
    assert ">Allow here</button>" not in r.text
    assert ">Allow everywhere</button>" not in r.text
    assert ">Approve term</button>" not in r.text
    assert ("Keep only the exact term, like Dun &amp; Bradstreet. It'll be "
            'allowed everywhere. Remove it anytime on <a href="/admin/voice">'
            "/admin/voice</a>.") in r.text


def test_allow_once_caption_says_it_holds_until_removed(env):
    """"Allow once" can read as "this one time" — the caption under it
    (inside the row's Edit reveal panel, the only place this exemption is
    explained) has to say what the action actually does: it's scoped to
    this one spot, and it holds there until someone removes it, not just
    for a single occurrence."""
    lib = Library(os.environ["LINKLIB_DB"])
    try:
        tid = lib.add_tool("Caption Check Tool", "This is seamless.",
                            "https://caption-check.example", [], approved=1)
        lib.add_voice_review_item("tools", tid, "description", "buzzword", "seamless")
    finally:
        lib.close()

    c = _login_admin(env)
    r = c.get("/admin/voice/review-queue")
    assert r.status_code == 200
    # Checks-page follow-ups (2026-09): the editor's caption now says what
    # Save does ("replaces the whole field"); what Allow once does moved to
    # the Allow once button's own tooltip, next to the action itself.
    assert ("Saving replaces the whole field. To keep the text as it is, "
            "cancel and use Allow once.") in r.text
    assert ('title="Exempts only this one spot, and it holds until someone '
            'removes it. Never global.">Allow once</button>') in r.text
    # The old, ambiguous-sounding caption is gone.
    assert "only exempts THIS one spot, never global, always reversible" not in r.text
