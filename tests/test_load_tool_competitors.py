"""scripts/load_tool_competitors.py: checks every row, only adds, safe to re-run."""
import pytest

from linklib.db import Library
from scripts import load_tool_competitors as loader


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "c.db")
    lib = Library(path)
    ids = [lib.add_tool(n, "d", f"https://{n.lower()}.example", [], approved=1) for n in ("Acme", "Bolt", "Cove")]
    lib.close()
    return path, ids


def _run(db, tmp_path, *rows, apply=False):
    f = tmp_path / "pairs.tsv"
    f.write_text("tool_id\ttool\tcompetitor_id\tcompetitor\n" + "".join("\t".join(map(str, r)) + "\n" for r in rows))
    return loader.main(["--db", db, "--pairs", str(f)] + (["--apply"] if apply else []))


def _names(db, tool_id):
    lib = Library(db)
    try:
        return [t["name"] for t in lib.list_tool_competitors(tool_id)]
    finally:
        lib.close()


def test_preview_writes_nothing_and_apply_links_both_ways(db, tmp_path, capsys):
    path, (a, b, c) = db
    rows = [(b, "Bolt", a, "acme"), (a, "Acme", c, "Cove")]
    assert _run(path, tmp_path, *rows) == 0
    assert "PREVIEW ONLY" in capsys.readouterr().out and _names(path, a) == []
    assert _run(path, tmp_path, *rows, apply=True) == 0
    assert _names(path, a) == ["Bolt", "Cove"] and _names(path, b) == ["Acme"]
    capsys.readouterr()
    assert _run(path, tmp_path, *rows, apply=True) == 0
    assert "links to add: 0" in capsys.readouterr().out


def test_any_problem_stops_the_whole_file(db, tmp_path, capsys):
    path, (a, b, c) = db
    good = (a, "Acme", b, "Bolt")
    for bad, words in [((a, "Wrong", c, "Cove"), "is not 'Wrong'"), ((999, "Acme", c, "Cove"), "vendor 999"),
                       ((a, "Acme", a, "Acme"), "linked to itself"), ((b, "Bolt", a, "Acme"), "listed twice")]:
        assert _run(path, tmp_path, good, bad, apply=True) == 1
        assert words in capsys.readouterr().err
        assert _names(path, a) == []
