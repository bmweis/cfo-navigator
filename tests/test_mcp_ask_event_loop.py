"""A slow MCP ask must not stall the rest of the site (round 13, B4).

ask_fpa_buddy and ask_matchmaker are `async def` MCP tools that called the blocking run_ask()/run_matchmaker() directly, so one
30 to 90 second benchmark turn held the event loop of the single uvicorn process: /health and every other MCP call waited behind it
(Railway answered 502 on 2026-12-18). Same shape as tests/test_ask_event_loop.py, against a real running server and a real
streamable-HTTP MCP client.

Three requests while one slow MCP ask runs: /health, a second MCP ask, and the first ask itself still finishing with its result."""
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

SLOW_SECONDS = 2.0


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

    def slow_ask(lib, user_id, question, **kw):
        time.sleep(SLOW_SECONDS)
        return {"answer": f"ok {question}", "capped": False}

    def slow_match(lib, kind, user_id, session_id, question, **kw):
        time.sleep(SLOW_SECONDS)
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
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    else:
        pytest.fail("server did not start in time")
    try:
        yield f"http://127.0.0.1:{port}", token
    finally:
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
    t0 = time.monotonic()
    with urllib.request.urlopen(f"{base}/health", timeout=10) as r:
        code = r.status
    return code, time.monotonic() - t0


@pytest.mark.parametrize("tool,args", [
    ("ask_fpa_buddy", {"question": "slow one"}),
    ("ask_matchmaker", {"kind": "tools", "question": "slow one"}),
])
def test_slow_mcp_ask_does_not_stall_health_or_a_second_ask(live, tool, args):
    base, token = live
    first = {}

    def run_first():
        first["r"] = _call(base, token, tool, args)

    t = threading.Thread(target=run_first)
    t.start()
    time.sleep(0.6)                          # the first ask is inside its slow part
    code, health_s = _health(base)
    t2 = time.monotonic()
    second = _call(base, token, tool, dict(args, question="second"))
    second_s = time.monotonic() - t2
    t.join(timeout=15)

    assert code == 200
    # Blocked, /health would wait out the rest of the slow turn (about 1.4s) and the second ask would queue behind the first.
    assert health_s < 0.8, f"/health waited {health_s:.2f}s behind a slow MCP ask"
    assert second_s < SLOW_SECONDS + 1.0, f"a second MCP ask took {second_s:.2f}s: it queued behind the first"
    assert not second.isError and json.loads(second.content[0].text)["answer"] == "ok second"
    assert not first["r"].isError and json.loads(first["r"].content[0].text)["answer"] == "ok slow one"
