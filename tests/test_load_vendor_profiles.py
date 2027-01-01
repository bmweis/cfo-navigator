"""scripts/load_vendor_profiles.py: reviewed text, tags and new vendors."""
import json

import pytest

from linklib.db import Library
from scripts import load_feature_map, load_vendor_profiles as loader

fp = loader.fingerprint


@pytest.fixture
def lib(tmp_path):
    lib = Library(str(tmp_path / "v.db"))
    for c in ("Billing", "Close", "ERP"):
        lib.add_tool_category(c)
    lib.add_tool("Acme", "Old text.", "https://acme.example", ["Billing"], approved=1, promoted=1,
                 vendor_email="pat@acme.example", summary="Old summary.", primary_category="Billing", needs_review=0)
    yield lib
    lib.close()


def _acme(lib):
    return next(t for t in lib.list_tools(approved_only=False) if t["url"] == "https://acme.example")


def _run(lib, tmp_path, entries, *flags):
    path = tmp_path / "vendors.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return loader.main(["--db", lib.path, "--file", str(path), *flags])


def _entry(t, new, **kw):
    return {"id": t["id"], "name": t["name"], "read": {k: fp(t[k]) for k in new}, "set": new, **kw}


NEW = {"name": "Newco", "url": "https://newco.example", "summary": "S.", "description": "Does ERP [1].",
       "categories": ["ERP"], "primary_category": "ERP"}


def test_updates_only_what_is_listed_and_keeps_the_rest(lib, tmp_path, capsys):
    t = _acme(lib)
    e = _entry(t, {"name": "Acme Two", "description": "New text — with a source [1].",
                   "categories": ["Close", "Billing"], "primary_category": "Close"},
               sources={"description": ["https://acme.example/product"]})
    assert _run(lib, tmp_path, [e]) == 0
    assert "PREVIEW ONLY" in capsys.readouterr().out
    assert _acme(lib)["name"] == "Acme"
    assert _run(lib, tmp_path, [e], "--apply") == 0
    got = _acme(lib)
    assert (got["name"], got["summary"], got["promoted"], got["approved"]) == ("Acme Two", "Old summary.", 1, 1)
    assert got["vendor_email"] == "pat@acme.example"
    assert (got["primary_category"], sorted(got["categories"])) == ("Close", ["Billing", "Close"])
    assert got["description_needs_verification"] == 1 and got["needs_review"] == 1
    cites = lib.get_entity_citations("tool", t["id"], "description")
    assert cites == [{"n": 1, "title": "", "url": "https://acme.example/product"}]
    capsys.readouterr()
    assert _run(lib, tmp_path, [e], "--apply") == 0          # safe to re-run, rename included
    assert "Vendors to update: 0" in capsys.readouterr().out


def test_reviewed_text_lands_verified_and_tags_alone_never_flag(lib, tmp_path):
    t = _acme(lib)
    tags = {"categories": ["ERP"], "primary_category": "ERP"}
    assert _run(lib, tmp_path, [_entry(t, tags)], "--apply") == 0
    assert _acme(lib)["needs_review"] == 0
    new = {"summary": "New.", "competitive_differentiation": "Best for X.", "agent_taxonomy_note": "No agents."}
    assert _run(lib, tmp_path, [_entry(_acme(lib), new)], "--apply", "--reviewed") == 0
    got = _acme(lib)
    assert got["competitive_differentiation"] == "Best for X." and got["agent_taxonomy_note"] == "No agents."
    assert not any(got[k] for k in ("needs_review", "description_needs_verification",
                                    "competitive_differentiation_needs_verification",
                                    "agent_taxonomy_needs_verification"))


def test_a_vendor_edited_since_the_draft_is_skipped(lib, tmp_path, capsys):
    e = _entry(_acme(lib), {"summary": "Draft."})
    lib.conn.execute("UPDATE tools SET summary='By hand.'")
    lib.conn.commit()
    assert _run(lib, tmp_path, [e], "--apply") == 0
    assert "! Acme: summary" in capsys.readouterr().out
    assert _acme(lib)["summary"] == "By hand."


def test_delete_removes_the_named_vendor_and_its_sources_once(lib, tmp_path, capsys):
    t = _acme(lib)
    lib.set_entity_citations("tool", t["id"], "description", [{"url": "https://acme.example", "title": ""}])
    lib.add_tool("Keeper", "Text.", "https://keeper.example", ["ERP"], approved=1)
    e = {"id": t["id"], "name": "Acme", "delete": True}
    assert _run(lib, tmp_path, [e]) == 0
    assert "DELETE for good: 1\n  - Acme" in capsys.readouterr().out and _acme(lib)
    assert _run(lib, tmp_path, [{**e, "name": "Other"}], "--apply") == 1 and _acme(lib)
    assert _run(lib, tmp_path, [e], "--apply") == 0
    assert [x["name"] for x in lib.list_tools(approved_only=False)] == ["Keeper"]
    assert lib.get_entity_citations("tool", t["id"], "description") == []
    capsys.readouterr()
    assert _run(lib, tmp_path, [e], "--apply") == 0          # safe to re-run
    assert "Already as listed: 1" in capsys.readouterr().out


def test_sources_stored_without_numbers_read_back_numbered(lib):
    """The first load stored url and title only, and pages printed "[None]"."""
    t = _acme(lib)
    stored = [{"url": "https://a.example", "title": ""}, {"url": "https://b.example", "title": "B"}]
    lib.set_entity_citations("tool", t["id"], "description", stored)
    got = lib.get_entity_citations("tool", t["id"], "description")
    assert [(c["n"], c["url"]) for c in got] == [(1, "https://a.example"), (2, "https://b.example")]
    numbered = [{"n": 4, "url": "https://a.example", "title": "A"}]
    lib.set_entity_citations("tool", t["id"], "description", numbered)
    assert lib.get_entity_citations("tool", t["id"], "description") == numbered


def test_lost_sources_come_back_without_touching_the_text(lib, tmp_path, capsys):
    t = _acme(lib)
    e = _entry(t, {"description": "New text [1]."}, sources={"description": ["https://acme.example/product"]})
    assert _run(lib, tmp_path, [e], "--apply", "--reviewed") == 0
    lib.clear_entity_citations("tool", t["id"], "description")     # what a hand edit on the site does
    before = _acme(lib)
    capsys.readouterr()
    assert _run(lib, tmp_path, [e], "--apply") == 0
    assert "~ Acme: sources for description" in capsys.readouterr().out
    assert _acme(lib) == before
    assert lib.get_entity_citations("tool", t["id"], "description")[0]["url"] == "https://acme.example/product"
    assert _run(lib, tmp_path, [e], "--apply") == 0
    assert "Vendors to update: 0" in capsys.readouterr().out


@pytest.mark.parametrize("change,words", [
    ({"set": {"summary": ""}}, "can't be blank"),
    ({"set": {"summary": "x" * 801}}, "limit is 800"),
    ({"set": {"slug": "x"}}, "unknown field"),
    ({"set": {"categories": ["Nope"], "primary_category": "Nope"}}, "unknown category"),
    ({"set": {"categories": ["ERP"]}}, "together"),
    ({"set": {"categories": ["ERP"], "primary_category": "Close"}}, "one of categories"),
    ({"set": {"description": "Claim [1][2]."}, "sources": {"description": ["https://a.example"]}}, "cites"),
    ({"set": {"description": "Claim [1]."}, "sources": {"description": ["http://a.example"]}}, "https"),
    ({"name": "Other"}, "is not 'Other'"),
    ({"delete": True}, "not both"),
])
def test_any_problem_writes_nothing(lib, tmp_path, capsys, change, words):
    t = _acme(lib)
    good = {"new": True, "set": NEW, "sources": {"description": ["https://newco.example/erp"]}}
    bad = {**_entry(t, {"summary": "New."}), **change}
    assert _run(lib, tmp_path, [good, bad], "--apply") == 1
    assert words in capsys.readouterr().err
    assert len(lib.list_tools(approved_only=False)) == 1


def test_new_vendor_lands_unapproved_and_can_take_feature_links(lib, tmp_path, capsys):
    e = {"new": True, "set": NEW, "sources": {"description": ["https://newco.example/erp"]}}
    assert _run(lib, tmp_path, [e], "--apply") == 0
    got = next(t for t in lib.list_tools(approved_only=False) if t["name"] == "Newco")
    assert (got["approved"], got["needs_review"], got["primary_category"]) == (0, 1, "ERP")
    assert _run(lib, tmp_path, [e], "--apply") == 0
    assert "Already as listed: 1" in capsys.readouterr().out
    lib.add_category_feature(lib.get_tool_category_id("ERP"), "Real-time ledger")
    links = tmp_path / "links.tsv"
    links.write_text("tool_id\ttool\tcategory\tfeature_name\tavailability\tai_enabled\tverified_as_of\n"
                     "\tNewco\tERP\tReal-time ledger\tnative\t0\t2027-01-01\n", encoding="utf-8")
    assert load_feature_map.main(["--db", lib.path, "--links", str(links), "--apply"]) == 0
    assert len(lib.list_tool_feature_links(got["id"])) == 1
