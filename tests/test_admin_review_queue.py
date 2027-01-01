"""Working through the Software and Communities review queues: a pending vendor
row stays short, and a whole selection can be marked reviewed at once."""
import os
import re

import pytest


@pytest.fixture
def admin(monkeypatch, tmp_path):
    db = str(tmp_path / "t.db")
    monkeypatch.setenv("LINKLIB_DB", db)
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import importlib, webapp.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    client = TestClient(appmod.app, raise_server_exceptions=True)
    client.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    return client


def _lib():
    from linklib.db import Library
    return Library(os.environ["LINKLIB_DB"])


def _pending_table(html: str) -> str:
    start = html.index(">Pending submissions</h2>")
    return html[start:html.index("</table>", start)]


def _drafted_tool(lib, name="Acme"):
    tid = lib.add_tool(name, "Does things.[1]", f"https://{name.lower()}.example", ["ERP"], approved=1,
                       description_needs_verification=1)
    lib.update_tool_differentiation(tid, "Best for X.", needs_verification=1, source="script")
    lib.set_tool_agent_taxonomy_draft(tid, "Has one agent.", needs_verification=1, source="script")
    return tid


FLAGS = ("needs_review", "description_needs_verification", "agent_taxonomy_needs_verification",
         "competitive_differentiation_needs_verification")


# --- Pending vendors ----------------------------------------------------------------

def test_pending_vendor_shows_its_summary_and_folds_the_description(admin):
    lib = _lib()
    tid = lib.add_tool("Newco", "A very long profile body.[1]", "https://newco.example", ["ERP"], approved=0,
                       summary="Runs the ledger.")
    slug = lib.get_tool(tid)["slug"]
    lib.close()
    table = _pending_table(admin.get("/admin/tools/software").text)
    assert "Runs the ledger." in table
    # The Columns picker above the table is a <details class=...> that closes first.
    start = table.index("<details>")
    fold = table[start:table.index("</details>", start)]
    assert "A very long profile body" in fold and table.count("A very long profile body") == 1
    assert ">Description</th>" not in table
    assert f"/tools/software/{slug}" not in table   # neither page opens before approval
    assert table.count("<th ") == 5 and len(re.findall(r"<td ", table)) == 5


def test_pending_vendor_without_a_summary_falls_back_to_plain_description(admin):
    lib = _lib()
    lib.add_tool("Newco", "First line.[1]\n\nSecond line.[2]", "https://newco.example", ["ERP"], approved=0)
    lib.close()
    table = _pending_table(admin.get("/admin/tools/software").text)
    assert "First line. Second line." in table and "[1]" not in table


def test_pending_descriptions_are_hidden_until_ticked_under_columns(admin):
    lib = _lib()
    lib.add_tool("Newco", "Body.", "https://newco.example", ["ERP"], approved=0, summary="Runs the ledger.")
    lib.close()
    html = admin.get("/admin/tools/software").text
    table = _pending_table(html)
    assert '<div data-col="software-pending:summary" style="display:none;">' in table
    box = re.search(r'<input[^>]*id="colpick-software-pending-summary"[^>]*>', table).group(0)
    assert not re.search(r"(?<!\.)\bchecked\b", box)
    assert """initColPicker('software-pending', ["summary"], []);""" in html


def test_empty_pending_row_spans_the_table(admin):
    table = _pending_table(admin.get("/admin/tools/software").text)
    assert "colpick-software-pending-summary" not in table   # nothing to show or hide
    assert 'colspan="5"' in table and "No pending submissions." in table


def test_needs_review_count_matches_the_list_it_opens(admin):
    lib = _lib()
    lib.add_tool("Live", "d", "https://live.example", [], approved=1)
    lib.add_tool("Waiting", "d", "https://waiting.example", [], approved=0)
    lib.close()
    assert "1 needs review →" in admin.get("/admin/tools/software").text
    html = admin.get("/admin/tools/software?filter=needs_review").text
    assert html.count('class="software-row-cb"') == 1


# --- Bulk Review status: Software -----------------------------------------------------

def test_bulk_reviewed_clears_every_flag_and_logs_each(admin):
    lib = _lib()
    a, b, other = _drafted_tool(lib, "A"), _drafted_tool(lib, "B"), _drafted_tool(lib, "Other")
    lib.close()
    r = admin.post("/admin/tools/software/bulk-edit",
                   json={"ids": [a, b], "field": "review_status", "value": "Reviewed, all text verified"})
    assert r.status_code == 200 and r.json() == {"ok": True}
    lib = _lib()
    for tid in (a, b):
        t = lib.get_tool(tid)
        assert [t[f] for f in FLAGS] == [0, 0, 0, 0]
        assert t["description"] == "Does things.[1]" and t["competitive_differentiation"] == "Best for X."
        for field in ("description", "agent_taxonomy", "differentiation", "profile"):
            assert lib.get_latest_narrative_review("tool", field, tid), field
    assert [lib.get_tool(other)[f] for f in FLAGS] == [1, 1, 1, 1]
    lib.close()


def test_bulk_reviewed_leaves_an_earlier_verification_alone(admin):
    lib = _lib()
    tid = _drafted_tool(lib)
    lib.mark_tool_description_verified(tid)
    lib.record_narrative_review(None, "tool", "description", tid, detail="first read")
    lib.close()
    admin.post("/admin/tools/software/bulk-edit",
               json={"ids": [tid], "field": "review_status", "value": "Reviewed, all text verified"})
    lib = _lib()
    assert lib.get_latest_narrative_review("tool", "description", tid)["detail"] == "first read"
    lib.close()


def test_bulk_needs_review_flags_again_and_a_bad_value_is_refused(admin):
    lib = _lib()
    tid = lib.add_tool("Acme", "d", "https://acme.example", [], approved=1, needs_review=0)
    lib.close()
    bad = admin.post("/admin/tools/software/bulk-edit",
                     json={"ids": [tid], "field": "review_status", "value": "1"})
    assert bad.status_code == 400
    lib = _lib()
    assert lib.get_tool(tid)["needs_review"] == 0
    lib.close()
    assert admin.post("/admin/tools/software/bulk-edit",
                      json={"ids": [tid], "field": "review_status", "value": "Needs review"}).status_code == 200
    lib = _lib()
    assert lib.get_tool(tid)["needs_review"] == 1
    lib.close()


# --- Bulk Review status: Communities --------------------------------------------------

def test_bulk_review_status_for_communities(admin):
    lib = _lib()
    cid = lib.add_community("Club", "https://club.example", "CFOs", "Free", [], approved=1)
    bare = lib.add_community("Bare", "https://bare.example", "CFOs", "Free", [], approved=1)
    lib.upsert_community_profile(cid, verdict_summary="Best for peers.", needs_review=1)
    lib.close()

    def post(value):
        return admin.post("/admin/tools/communities/bulk-edit",
                          json={"ids": [cid, bare], "field": "review_status", "value": value}).status_code

    assert post("Reviewed") == 200
    lib = _lib()
    assert not lib.get_community_profile(cid)["needs_review"]
    assert lib.get_latest_narrative_review("community", "community_profile", cid)["detail"] == "Best for peers."
    assert lib.get_latest_narrative_review("community", "community_profile", bare) is None
    lib.close()
    assert post("Needs review") == 200
    lib = _lib()
    assert lib.get_community_profile(cid)["needs_review"]
    lib.close()
    assert post("nonsense") == 400


@pytest.mark.parametrize("page", ["software", "communities"])
def test_review_status_leads_the_bulk_panel_only_on_the_review_list(admin, page):
    def first(query):
        html = admin.get(f"/admin/tools/{page}{query}").text
        panel = html[html.index(f'id="{page}-bulk-panel"'):]
        return re.findall(r'<option value="([^"]+)"', panel[:panel.index("</select>")])
    assert first("?filter=needs_review")[0] == "review_status"
    assert first("")[0] != "review_status" and "review_status" in first("")
