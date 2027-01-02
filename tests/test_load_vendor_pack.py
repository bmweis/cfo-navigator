"""scripts/load_vendor_pack.py: one command for a whole batch of vendors. The
preview has to prove the real load would work without touching the database."""
from __future__ import annotations

import csv
import json
import os

import pytest

import scripts.load_vendor_pack as pack_mod
from linklib.db import Library
from scripts.load_vendor_profiles import fingerprint

RIVALS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "scripts", "seed_data", "vendor_packs", "2027-01-rivals")


@pytest.fixture()
def db(tmp_path):
    path = str(tmp_path / "t.db")
    lib = Library(path)
    have = {c["name"] for c in lib.list_tool_categories()}
    if "ERP" not in have:
        lib.add_tool_category("ERP")
    cat = {c["name"]: c["id"] for c in lib.list_tool_categories()}["ERP"]
    lib.add_category_feature(cat, "Pack test feature", "d")
    old = lib.add_tool("Acme", "d", "https://acme.example", ["ERP"], approved=1)
    lib.close()
    return path, old


def _pack(tmp_path, old, competitor="Bolt"):
    d = tmp_path / "pack"
    d.mkdir(exist_ok=True)
    (d / "vendors.json").write_text(json.dumps([
        {"new": True, "set": {"name": "Bolt", "url": "https://bolt.example", "primary_category": "ERP",
                              "categories": ["ERP"], "summary": "Bolt is a ledger.", "description": "Bolt keeps books.[1]"},
         "sources": {"description": ["https://bolt.example/about"]}},
        {"id": old, "name": "Acme", "read": {"name": fingerprint("Acme")}, "set": {"name": "Acme (acquired by Cove)"}}]))
    (d / "links.tsv").write_text(
        "tool_id\ttool\tcategory\tfeature_name\tavailability\tai_enabled\tverified_as_of\tsource_url\n"
        "\tBolt\tERP\tPack test feature\tnative\t0\t2027-01-01\thttps://bolt.example/about\n")
    (d / "products.tsv").write_text(
        "tool_id\ttool\tproduct\tcategories\tsold_as\trequires\tsource_url\tverified_as_of\n"
        "\tBolt\tBolt One\tERP\tstandalone\t\thttps://bolt.example/about\t2027-01-01\n")
    (d / "competitors.tsv").write_text(
        f"tool_id\ttool\tcompetitor_id\tcompetitor\n{old}\tAcme\t\t{competitor}\n")
    return str(d)


def _state(path):
    lib = Library(path)
    try:
        return {t["name"]: (t["approved"], t["needs_review"], t["description_needs_verification"],
                            [c["name"] for c in lib.list_tool_competitors(t["id"])],
                            [p["name"] for p in lib.list_tool_products(t["id"])])
                for t in lib.list_tools(approved_only=False)}
    finally:
        lib.close()


def _run(path, pack, *flags):
    return pack_mod.main(["--db", path, "--pack", pack, *flags])


def test_preview_tests_every_step_and_writes_nothing(db, tmp_path, capsys):
    path, old = db
    before = _state(path)
    assert _run(path, _pack(tmp_path, old)) == 0
    out = capsys.readouterr().out
    assert "PREVIEW ONLY" in out and "+ Bolt [ERP]" in out and "Competitor links to add: 1" in out
    assert _state(path) == before


def test_apply_loads_everything_and_a_rerun_changes_nothing(db, tmp_path, monkeypatch):
    path, old = db
    pack = _pack(tmp_path, old)
    monkeypatch.delenv("LOGODEV_API_KEY", raising=False)
    shot = []
    monkeypatch.setattr(pack_mod.capture_tool_screenshots, "capture_homepage", lambda url, dest: shot.append(url) or True)
    monkeypatch.setattr(pack_mod.capture_tool_screenshots.time, "sleep", lambda s: None)
    assert _run(path, pack, "--apply") == 0
    after = _state(path)
    assert after["Bolt"] == (0, 1, 1, ["Acme (acquired by Cove)"], ["Bolt One"])
    assert after["Acme (acquired by Cove)"][3] == []    # Bolt shows here once it's approved
    assert sorted(shot) == ["https://acme.example", "https://bolt.example"]
    assert _run(path, pack, "--apply") == 0
    assert _state(path) == after and len(shot) == 2


def test_publish_puts_new_vendors_live_as_reviewed(db, tmp_path):
    path, old = db
    assert _run(path, _pack(tmp_path, old), "--publish", "--apply", "--no-pictures") == 0
    after = _state(path)
    assert after["Bolt"][:3] == (1, 0, 0) and after["Acme (acquired by Cove)"][3] == ["Bolt"]


def test_a_bad_row_in_the_last_file_leaves_the_database_alone(db, tmp_path, capsys):
    path, old = db
    before = _state(path)
    assert _run(path, _pack(tmp_path, old, competitor="Nobody"), "--apply") == 1
    assert "is not 'Nobody'" in capsys.readouterr().err
    assert _state(path) == before


def test_renaming_closes_the_starter_list_question(db, tmp_path):
    path, old = db
    lib = Library(path)
    lib.add_seed_disagreement_item("tools", old, "name", "Acme", "Acme (acquired by Cove)")
    lib.close()
    assert _run(path, _pack(tmp_path, old), "--apply", "--no-pictures") == 0
    lib = Library(path)
    assert lib.list_voice_review_queue(status="open") == []
    lib.close()


def test_the_rivals_pack_names_match_across_its_files():
    """Every vendor row that has no id names a vendor the same pack adds, and every
    rename matches the starter list, so a restart doesn't ask about it."""
    from linklib.db import normalize_url
    from scripts.seed_tools import TOOLS
    with open(os.path.join(RIVALS, "vendors.json"), encoding="utf-8") as f:
        entries = json.load(f)
    new = {e["set"]["name"] for e in entries if e.get("new")}
    assert len(new) == 30 == len({normalize_url(e["set"]["url"]) for e in entries if e.get("new")})
    for name, cols in [("links.tsv", [("tool_id", "tool")]), ("products.tsv", [("tool_id", "tool")]),
                       ("competitors.tsv", [("tool_id", "tool"), ("competitor_id", "competitor")])]:
        with open(os.path.join(RIVALS, name), newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                assert all(r[i] or r[n] in new for i, n in cols), (name, r)
    renames = {e["name"]: e["set"]["name"] for e in entries if not e.get("new")}
    assert all(v.startswith(k + " (acquired by ") for k, v in renames.items())
    for seeded in (t["name"] for t in TOOLS):
        bare = seeded.split(" (acquired by ")[0]
        assert renames.get(bare, seeded) == seeded
