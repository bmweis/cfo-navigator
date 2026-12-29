"""Every user gets the code-written answer (Brian, 2026-12-29).

`buddy_code_lead` and `buddy_figure_tokens` used to apply to admin turns only, so every clean test run went down a path members
never got. Now the setting alone decides. The model is stubbed, the stored rows are real ones (`real_stored_rows`), and the same
question is asked by an admin and by a member through the web `/ask` route and through the MCP `ask_fpa_buddy` tool."""
import asyncio
import importlib
import json
import os
import socket
import sys
import threading
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import real_stored_rows as rr  # noqa: E402

# (stored rows, question, the model's stubbed draft, a sentence of that draft). The second case cites its sources out of order, so
# the answer path renumbers them and `source_order` is not empty.
CASES = {
    "cac": ("T279", "What's a typical CAC payback for a $20M-$50M company?",
            "High Alpha's median CAC payback at $20M\u2013$50M was 11 months for Q2 2026.[2] The reports diverge: Emergence Beyond "
            "Benchmarks puts the top-quartile threshold at 12 months for CY-24 at the same band.[1]", "The reports diverge"),
    "sm": ("T288", "What's typical S&M spend as a percent of revenue for a $50M-$100M company?",
           "Some context here.[2] More context.[1]\n\n{{table:spend}}", "Some context here"),
}
PW = "pw-long-enough-1"


def _world(monkeypatch, tmp_path, setting_on, case):
    from linklib import agent, code_lead as cl, figure_tokens as ft
    rows, _q, draft, _marker = CASES[case]
    lib = rr.load(tmp_path, getattr(rr, rows))
    ids = {"admin": lib.create_user("boss", PW, role="admin"), "member": lib.create_user("pal", PW, role="member")}
    tokens = {k: lib.create_api_token(v, label="t")[1] for k, v in ids.items()}
    for key in (cl.SETTING_KEY, ft.SETTING_KEY):
        lib.set_setting(key, "1" if setting_on else "0")
    lib.close()
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    monkeypatch.setenv("LINKLIB_PUBLIC_BASE", "https://bmweis.com")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    def create(**kw):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=draft, citations=None)], usage=usage, stop_reason="end_turn")
    import webapp.app as appmod
    importlib.reload(appmod)
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    return appmod, ids, tokens


def _stored(tmp_path, turn_id):
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    try:
        row = lib.conn.execute("SELECT prestep_json FROM ask_questions WHERE id=?", (turn_id,)).fetchone()
        return json.loads(row["prestep_json"])
    finally:
        lib.close()


def _web(appmod, username, question):
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    assert c.post("/login", data={"username": username, "password": PW}, follow_redirects=False).status_code == 303
    r = c.post("/ask", json={"question": question, "sources": ["library"]})
    assert r.status_code == 200, r.text
    return r.json()


def _both_web(appmod, question):
    return _web(appmod, "boss", question), _web(appmod, "pal", question)


def _both_mcp(appmod, tokens, question):
    import uvicorn
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamablehttp_client
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(appmod.app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)

    async def call(token):
        async with streamablehttp_client(f"http://127.0.0.1:{port}/mcp", headers={"Authorization": f"Bearer {token}"}) as (r, w, _):
            async with ClientSession(r, w) as session:
                await session.initialize()
                res = await session.call_tool("ask_fpa_buddy", {"question": question, "sources": ["library"]})
        assert not res.isError, res.content[0].text
        return json.loads(res.content[0].text)
    try:
        return asyncio.run(call(tokens["admin"])), asyncio.run(call(tokens["member"]))
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _run(path, appmod, tokens, case):
    q = CASES[case][1]
    return _both_web(appmod, q) if path == "web" else _both_mcp(appmod, tokens, q)


@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("path", ["web", "mcp"])
def test_an_admin_and_a_member_get_the_same_code_written_answer(monkeypatch, tmp_path, path, case):
    appmod, _ids, tokens = _world(monkeypatch, tmp_path, True, case)
    admin, member = _run(path, appmod, tokens, case)
    pa, pm = _stored(tmp_path, admin["turn_id"]), _stored(tmp_path, member["turn_id"])
    assert pa["code_lead"]["composed"] and pa["tokens"]["mode"] == "on"
    assert member["answer"] == admin["answer"]
    assert member["citations"] == admin["citations"] and admin["citations"]
    assert pm.get("source_order") == pa.get("source_order")
    if case == "sm":
        assert pa["source_order"]                    # this case really was renumbered
    assert pm["code_lead"] == pa["code_lead"] and pm["tokens"]["mode"] == "on"


@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("path", ["web", "mcp"])
def test_guard_with_the_settings_off_both_get_the_old_path(monkeypatch, tmp_path, path, case):
    """A guard, not a fail-first test: it passes before and after the change."""
    appmod, _ids, tokens = _world(monkeypatch, tmp_path, False, case)
    admin, member = _run(path, appmod, tokens, case)
    for turn in (admin, member):
        stored = _stored(tmp_path, turn["turn_id"])
        assert not (stored.get("code_lead") or {}).get("composed")
        assert stored["tokens"] == {"mode": "off"}
    assert member["answer"] == admin["answer"] and member["citations"] == admin["citations"]
    assert CASES[case][3] in admin["answer"]


def test_code_lead_mode_follows_the_setting_alone(tmp_path):
    from linklib import code_lead as cl
    from linklib.db import Library
    lib = Library(str(tmp_path / "m.db"))
    admin = lib.create_user("boss", PW, role="admin")
    member = lib.create_user("pal", PW, role="member")
    who = (admin, member, None)                                   # None: token-only or open local dev, no users row
    assert not any(cl.mode_for(lib, u) for u in who)              # off by default
    lib.set_setting(cl.SETTING_KEY, "1")
    assert all(cl.mode_for(lib, u) for u in who)
    lib.set_setting(cl.SETTING_KEY, "0")
    assert not any(cl.mode_for(lib, u) for u in who)


def test_the_admin_cards_no_longer_say_admin_turns(monkeypatch, tmp_path):
    appmod, _ids, _tokens = _world(monkeypatch, tmp_path, False, "cac")
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    assert c.post("/login", data={"username": "boss", "password": PW}, follow_redirects=False).status_code == 303
    page = c.get("/admin/system/ai").text
    assert "for admin turns" not in page and "turns asked by an admin" not in page
    assert page.count("It applies to every user's turns, on the web and over MCP.") == 2
