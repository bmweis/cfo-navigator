"""A slow MCP ask must not stall the rest of the site (round 13, B4).

ask_fpa_buddy and ask_matchmaker are `async def` MCP tools that called the blocking run_ask()/run_matchmaker() directly, so one
30 to 90 second benchmark turn held the event loop of the single uvicorn process: /health and every other MCP call waited behind it
(Railway answered 502 on 2026-12-18). Same shape as tests/test_ask_event_loop.py, against a real running server and a real
streamable-HTTP MCP client.

Three things while one MCP ask is held inside its slow part: /health answers, a second MCP ask also gets into the slow part (two are
inside at once), and both asks finish with their results. The slow part waits on a threading.Event rather than sleeping a fixed time, so
the test measures concurrency, not how fast a CI runner is: with the loop blocked, nothing else can be reached until the hold times out."""
import asyncio
import json
import os
import socket
import tempfile
import threading
import time
import urllib.request

import pytest

from linklib.db import Library

HOLD_SECONDS = 20.0          # the longest a held ask waits for its release; a blocked loop would sit out the whole of it


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def live(monkeypatch):
    db = tempfile.mktemp(suffix=".db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_PUBLIC_BASE", "https://bmweis.com")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    import importlib
    import webapp.app as appmod
    importlib.reload(appmod)
    import webapp.mcp_qa as qa

    gate = {"entered": threading.Semaphore(0), "release": threading.Event()}

    def slow_ask(lib, user_id, question, **kw):
        gate["entered"].release()
        gate["release"].wait(HOLD_SECONDS)
        return {"answer": f"ok {question}", "capped": False}

    def slow_match(lib, kind, user_id, session_id, question, **kw):
        gate["entered"].release()
        gate["release"].wait(HOLD_SECONDS)
        return {"answer": f"ok {question}", "capped": False}

    monkeypatch.setattr(qa, "run_ask", slow_ask)
    monkeypatch.setattr(qa, "run_matchmaker", slow_match)

    lib = Library(db)
    lib.conn.execute("INSERT INTO users (username, role, active, created_at) VALUES ('m', 'user', 1, '')")
    lib.conn.commit()
    _, token = lib.create_api_token(lib.get_user("m")["id"], label="t")
    lib.close()

    import uvicorn
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(appmod.app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(600):  # 30s ceiling: a slow CI runner can need over 5s
        if server.started:
            break
        time.sleep(0.05)
    else:
        pytest.fail("server did not start in time")
    try:
        yield f"http://127.0.0.1:{port}", token, gate
    finally:
        gate["release"].set()
        server.should_exit = True
        thread.join(timeout=5)
        for ext in ("", "-shm", "-wal"):
            if os.path.exists(db + ext):
                os.remove(db + ext)


def _call(base, token, tool, args):
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async def go():
        async with streamablehttp_client(f"{base}/mcp", headers={"Authorization": f"Bearer {token}"}) as (r, w, _):
            async with ClientSession(r, w) as session:
                await session.initialize()
                return await session.call_tool(tool, args)
    return asyncio.run(go())


def _health(base):
    with urllib.request.urlopen(f"{base}/health", timeout=8) as r:
        return r.status


@pytest.mark.parametrize("tool,args", [
    ("ask_fpa_buddy", {"question": "slow one"}),
    ("ask_matchmaker", {"kind": "tools", "question": "slow one"}),
])
def test_slow_mcp_ask_does_not_stall_health_or_a_second_ask(live, tool, args):
    base, token, gate = live
    out = {}

    def run(name, a):
        out[name] = _call(base, token, tool, a)

    t1 = threading.Thread(target=run, args=("first", args))
    t1.start()
    assert gate["entered"].acquire(timeout=15), "the first ask never reached its slow part"
    # The first ask is held inside its slow part. With the loop blocked, neither of these could be reached before the hold timed out.
    assert _health(base) == 200
    t2 = threading.Thread(target=run, args=("second", dict(args, question="second")))
    t2.start()
    assert gate["entered"].acquire(timeout=8), "a second MCP ask could not start while the first was running: it queued behind it"
    gate["release"].set()
    t1.join(timeout=15)
    t2.join(timeout=15)
    assert not out["second"].isError and json.loads(out["second"].content[0].text)["answer"] == "ok second"
    assert not out["first"].isError and json.loads(out["first"].content[0].text)["answer"] == "ok slow one"
