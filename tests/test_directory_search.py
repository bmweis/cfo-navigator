"""Word-by-word directory search (software directory PR, 2027-01).

The public page filters in the browser and the MCP filters in Python, so the
rules exist twice (linklib/directory_search.py). The parity test runs one
query list through both and requires the same ids in the same order.
"""
import json
import os
import shutil
import subprocess
import tempfile

import pytest

from linklib import directory_search as ds
from linklib.db import Library


def _tool(i, name, cats=(), feats=(), summary="", desc="", agent="", promoted=False):
    return {"id": i, "name": name, "categories": list(cats), "feature_names": list(feats), "summary": summary,
            "description": desc, "agent_taxonomy_note": agent, "promoted": promoted}


TOOLS = [
    _tool(1, "Ramp", ["Procurement/Spend"], summary="Corporate cards, accounts payable and ERP sync. Issues virtual cards.",
          desc="Syncs with NetSuite. AP automation."),
    _tool(2, "Digits", ["ERP"], summary="A general ledger that connects to Ramp and BILL."),
    _tool(3, "TaxJar", ["Tax Management"], summary="Automates sales tax, with automated return filing."),
    _tool(4, "NetSuite", ["ERP"], ["Multi-entity consolidation", "Multi-currency support"],
          summary="A cloud ERP suite with a single general ledger."),
    _tool(5, "FreshBooks", ["ERP"], summary="Invoicing for freelancers rather than multi-entity teams.",
          desc="No consolidation."),
    _tool(6, "Metronome", ["Billing Solutions"], summary="Usage-based billing infrastructure."),
    _tool(7, "Capture Apps", ["Procurement/Spend"], summary="Mobile apps to capture receipts.", promoted=True),
    _tool(8, "HubiFi", ["Revenue Recognition"], summary="Revenue recognition for companies billing through Stripe."),
    _tool(9, "BILL", ["Billing Solutions", "Procurement/Spend"], summary="Payables and receivables on one platform."),
    _tool(10, "Clockwork", ["FP&A"], summary="Scenario plans and a cash forecast from QuickBooks."),
]

QUERIES = ["", "   ", "ramp", "sales tax filing", "netsuite ap automation", "usage based billing", "usage-based billing",
           "revenue recognition stripe", "rev rec", "ap", "accounts payable", "AP/AR", "multi-entity consolidation",
           "virtual card", "scenario planning", "forecasting", "billing", "bill", "fp&a", "erp software", "software",
           "general ledger", "gl", "stripe payroll billing", "zzz qqq", "blockchain", "taxes", "the", "c++ (beta)", "caf\u00e9"]


def _ids(query, tools=TOOLS):
    hits, closest = ds.search(tools, query, ds.software_fields)
    return [t["id"] for t in hits], closest


@pytest.mark.parametrize("query,expected", [
    ("sales tax filing", 3), ("netsuite ap automation", 1), ("usage based billing", 6), ("revenue recognition stripe", 8),
])
def test_phrases_the_old_substring_search_missed(query, expected):
    ids, closest = _ids(query)
    assert ids[0] == expected and not closest


def test_ap_is_a_whole_word_and_finds_accounts_payable():
    ids, _ = _ids("ap")
    assert ids == [1]   # not "apps" or "capture"
    assert _ids("accounts payable")[0] == ids


def test_feature_names_are_searched():
    ids, closest = _ids("multi-entity consolidation")
    assert ids[0] == 4 and not closest   # NetSuite: only its mapped feature says so


def test_name_match_comes_first():
    assert _ids("ramp")[0] == [1, 2]
    assert _ids("bill")[0][0] == 9
    assert _ids("billing")[0][0] == 6   # the word, not the vendor BILL


def test_hyphens_and_endings_do_not_matter():
    assert _ids("usage-based billing") == _ids("usage based billing")
    assert 1 in _ids("virtual card")[0] and 10 in _ids("scenario planning")[0]


def test_empty_query_keeps_the_order_given():
    assert _ids("") == ([t["id"] for t in TOOLS], False)


def test_closest_needs_at_least_half_the_words():
    ids, closest = _ids("stripe payroll billing")
    assert closest and ids == [8]
    assert _ids("zzz qqq") == ([], False)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not on PATH in this environment")
def test_browser_copy_matches_python():
    script = ds.DIRECTORY_SEARCH_JS + """
    var input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
    var W = input.weights;
    function fields(t) {
      return [[W.name, t.name], [W.categories, t.categories.join(' ')], [W.features, t.feature_names.join(' | ')],
              [W.summary, t.summary], [W.description, t.description], [W.agent, t.agent_taxonomy_note]]
        .map(function (f) { return [f[0], dsNormalize(f[1])]; });
    }
    console.log(JSON.stringify(input.queries.map(function (q) {
      var r = directorySearch(input.tools, q, fields);
      return [r.items.map(function (t) { return t.id; }), r.closest];
    })));"""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(script)
    try:
        out = subprocess.run(["node", f.name], capture_output=True, text=True, timeout=30, check=True,
                             input=json.dumps({"weights": ds.SOFTWARE_WEIGHTS, "queries": QUERIES, "tools": TOOLS}))
    finally:
        os.remove(f.name)
    for query, (ids, closest) in zip(QUERIES, json.loads(out.stdout), strict=True):
        assert (ids, closest) == _ids(query), query


def _seed(db):
    """Two vendors, one of them mapped to a live and a retired feature."""
    lib = Library(db)
    try:
        lib.conn.execute("INSERT OR IGNORE INTO tool_categories (name) VALUES ('ERP')")
        cat = lib.conn.execute("SELECT id FROM tool_categories WHERE name='ERP'").fetchone()[0]
        mapped = lib.add_tool("Mapped Co", "A ledger.", "https://mapped.example.com", ["ERP"], approved=1)
        lib.add_tool("Aardvark Co", "Talks about consolidation.", "https://aard.example.com", ["ERP"], approved=1)
        live = lib.add_category_feature(cat, "Intercompany eliminations")
        retired = lib.add_category_feature(cat, "Telepathy")
        for fid in (live, retired):
            lib.conn.execute("INSERT INTO tool_feature_links (tool_id, feature_id, availability, created_at) "
                             "VALUES (?, ?, 'native', '')", (mapped, fid))
        lib.conn.execute("UPDATE category_features SET retired_at='2027-01-01' WHERE id=?", (retired,))
        lib.conn.commit()
        return mapped
    finally:
        lib.close()


def test_feature_names_by_tool_skips_retired(tmp_path):
    db = str(tmp_path / "t.db")
    mapped = _seed(db)
    lib = Library(db)
    try:
        assert lib.feature_names_by_tool() == {mapped: ["Intercompany eliminations"]}
    finally:
        lib.close()


@pytest.fixture
def page_html(monkeypatch, tmp_path):
    db = str(tmp_path / "p.db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib
    import webapp.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    client = TestClient(appmod.app)
    client.get("/tools/software")
    _seed(db)
    return client.get("/tools/software").text


def test_page_ships_the_matcher_and_feature_names(page_html):
    assert "function directorySearch(" in page_html
    assert '"feature_names": ["Intercompany eliminations"]' in page_html
    assert "Telepathy" not in page_html


@pytest.mark.parametrize("size", [(1280, 900), (390, 844), (844, 390)])
def test_typing_filters_ranks_and_says_when_it_is_closest(page_html, size):
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        pytest.skip("no Playwright available")
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception:
            pytest.skip("no Chromium available")
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        page.set_content(page_html, wait_until="domcontentloaded")
        page.wait_for_selector(".tool-card")

        def names():
            return [e.inner_text() for e in page.query_selector_all(".tool-name")]

        assert names() == ["Aardvark Co", "Mapped Co"]
        page.fill("#tool-search", "intercompany elimination")
        assert names() == ["Mapped Co"]
        assert page.inner_text("#tool-count") == "1 tool"
        page.fill("#tool-search", "intercompany telepathy")
        assert names() == ["Mapped Co"]
        assert page.inner_text("#tool-count") == "No exact match. Closest: 1 tool"
        page.fill("#tool-search", "blockchain")
        assert names() == [] and page.is_visible("#tool-empty")
        page.fill("#tool-search", "")
        assert names() == ["Aardvark Co", "Mapped Co"]
        assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        browser.close()
