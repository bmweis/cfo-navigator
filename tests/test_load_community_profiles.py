"""scripts/load_community_profiles.py: reviewed community text and its sources."""
import json

import pytest

from linklib.db import Library
from scripts import load_community_profiles as loader

fp = loader.fingerprint
URL = "https://guild.example"


@pytest.fixture
def lib(tmp_path):
    lib = Library(str(tmp_path / "c.db"))
    lib.add_community_category("Treasury", "")
    cid = lib.add_community("Guild", URL, "CFOs", "Free", ["Treasury"], approved=1)
    lib.upsert_community_profile(cid, ideal_member="Old fit [1].", value_prop="Old value.", cpe_eligible="Yes",
                                 founded_year=1999, confidence={"value_prop": 1}, needs_review=0)
    lib.set_entity_citations("community", cid, "community_profile", [{"url": URL, "title": "Guild"}])
    yield lib
    lib.close()


def _profile(lib):
    return lib.get_community_profile(1)


def _run(lib, tmp_path, entries, *flags):
    path = tmp_path / "communities.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return loader.main(["--db", lib.path, "--file", str(path), *flags])


def _entry(lib, new, **kw):
    return {"id": 1, "url": URL, "read": {k: fp(_profile(lib)[k]) for k in new if k in _profile(lib)},
            "set": new, "sources": [URL], **kw}


def test_updates_only_what_is_listed_and_keeps_the_rest(lib, tmp_path, capsys):
    e = _entry(lib, {"ideal_member": "New fit [1][2]."}, sources=[URL, "https://guild.example/events"])
    assert _run(lib, tmp_path, [e]) == 0
    assert "PREVIEW ONLY" in capsys.readouterr().out and _profile(lib)["ideal_member"] == "Old fit [1]."
    assert _run(lib, tmp_path, [e], "--apply") == 0
    got = _profile(lib)
    assert (got["ideal_member"], got["value_prop"], got["cpe_eligible"]) == ("New fit [1][2].", "Old value.", "Yes")
    assert (got["founded_year"], got["value_prop_ai_confident"], got["needs_review"]) == (1999, 1, 1)
    assert loader._sources(lib, 1) == [URL, "https://guild.example/events"]
    capsys.readouterr()
    assert _run(lib, tmp_path, [e], "--apply") == 0                # safe to re-run
    assert "Communities to update: 0" in capsys.readouterr().out


def test_reviewed_text_is_not_flagged_and_lost_sources_come_back(lib, tmp_path, capsys):
    e = _entry(lib, {"value_prop": "New value [1]."})
    assert _run(lib, tmp_path, [e], "--apply", "--reviewed") == 0
    assert _profile(lib)["needs_review"] == 0
    lib.clear_entity_citations("community", 1, "community_profile")
    before = _profile(lib)
    capsys.readouterr()
    assert _run(lib, tmp_path, [e], "--apply") == 0
    assert "~ Guild: sources" in capsys.readouterr().out
    assert _profile(lib) == before and loader._sources(lib, 1) == [URL]


def test_a_profile_edited_since_the_draft_is_skipped(lib, tmp_path, capsys):
    e = _entry(lib, {"value_prop": "Draft."})
    lib.conn.execute("UPDATE community_profiles SET value_prop='By hand.'")
    lib.conn.commit()
    assert _run(lib, tmp_path, [e], "--apply") == 0
    assert "! Guild: value_prop" in capsys.readouterr().out
    assert _profile(lib)["value_prop"] == "By hand."


def test_delete_removes_the_named_community_once(lib, tmp_path, capsys):
    lib.add_community("Keeper", "https://keeper.example", "CFOs", "Free", ["Treasury"], approved=1)
    e = {"id": 1, "url": URL, "delete": True}
    assert _run(lib, tmp_path, [e]) == 0
    assert "DELETE for good: 1\n  - Guild" in capsys.readouterr().out and _profile(lib)
    assert _run(lib, tmp_path, [{**e, "url": "https://other.example"}], "--apply") == 1 and _profile(lib)
    assert _run(lib, tmp_path, [{**e, "set": {"value_prop": "New."}}], "--apply") == 1 and _profile(lib)
    assert _run(lib, tmp_path, [e], "--apply") == 0
    assert lib.get_community(1) is None and _profile(lib) is None and loader._sources(lib, 1) == []
    assert lib.get_community(2)["name"] == "Keeper"
    capsys.readouterr()
    assert _run(lib, tmp_path, [e], "--apply") == 0                # safe to re-run
    assert "Already as listed: 1" in capsys.readouterr().out


NEW = {"new": True, "url": "https://club.example", "sources": ["https://club.example"],
       "listing": {"name": "Club", "categories": ["Treasury"], "cost_band": "Free", "sponsorship_type": "Independent",
                   "sponsor_name": "", "access": "Application", "format": "Slack", "reach": "National"},
       "set": {"verdict_summary": "Best for treasurers.", "value_prop": "Peers [1].", "cpe_eligible": "Unclear"}}


def test_new_community_lands_unapproved_with_its_profile(lib, tmp_path, capsys):
    assert _run(lib, tmp_path, [NEW], "--apply") == 0
    assert "  + Club" in capsys.readouterr().out
    got = next(c for c in lib.list_communities(approved_only=False) if c["name"] == "Club")
    assert (got["approved"], got["format"], got["categories"]) == (0, "Slack", ["Treasury"])
    p = lib.get_community_profile(got["id"])
    assert (p["value_prop"], p["needs_review"], p["ideal_member"]) == ("Peers [1].", 1, "")
    assert loader._sources(lib, got["id"]) == ["https://club.example"]
    assert _run(lib, tmp_path, [NEW], "--apply") == 0
    assert "Already as listed: 1" in capsys.readouterr().out


@pytest.mark.parametrize("change,words", [
    ({"listing": {"name": "Club"}}, "listing needs exactly"),
    ({"listing": {**NEW["listing"], "categories": ["Nope"]}}, "from the site's list"),
    ({"set": {"value_prop": "Peers [1]."}}, "needs a verdict_summary"),
    ({"sources": []}, "lists 0 source(s)"),
])
def test_a_bad_new_community_writes_nothing(lib, tmp_path, capsys, change, words):
    assert _run(lib, tmp_path, [{**NEW, **change}], "--apply") == 1
    assert words in capsys.readouterr().err
    assert len(lib.list_communities(approved_only=False)) == 1


@pytest.mark.parametrize("new,change,words", [
    ({"value_prop": "x" * 801}, {}, "limit is 800"),
    ({"slug": "x"}, {}, "unknown field"),
    ({"cpe_eligible": "Maybe"}, {}, "cpe_eligible must be"),
    ({"value_prop": "Claim [3]."}, {}, "cites [1, 3]"),
    ({"value_prop": "New."}, {"sources": []}, "lists 0 source(s)"),
    ({"value_prop": "New."}, {"sources": ["http://guild.example"]}, "https"),
    ({"value_prop": "New."}, {"url": "https://other.example"}, "has no profile"),
    ({"value_prop": "New."}, {"id": 99}, "has no profile"),
])
def test_any_problem_writes_nothing(lib, tmp_path, capsys, new, change, words):
    assert _run(lib, tmp_path, [{**_entry(lib, new), **change}], "--apply") == 1
    assert words in capsys.readouterr().err
    assert _profile(lib)["value_prop"] == "Old value."
