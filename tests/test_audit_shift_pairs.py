"""scripts/audit_shift_pairs.py (SV4): read-only, gained / lost / unchanged pairs between the old printed-name key and the
standard-view key. Invented data; the metric names are the real High Alpha shape from ask_questions id 115."""
import csv
import hashlib
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from scripts import audit_shift_pairs as audit  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402
from tests.test_sv4_standard_shifts import G, REG, g, load_name_map  # noqa: E402


@pytest.fixture
def db_path(tmp_path):
    p = str(tmp_path / "lib.db")
    lib = Library(p)
    rows, err = fg.parse_registry_tsv(REG)
    assert not err
    lib.seed_metric_registry(rows)
    load_name_map(lib, f"raw_name\tcanonical_metric\tstatus\nyear-over-year ARR growth\t{G}\tsafe\n")
    fx.load_report(lib, "ha24", [g("High Alpha 2024", 2024, "Q2 2024", 30)])
    fx.load_report(lib, "ha25", [g("High Alpha 2025", 2025, "Q2 2025", 31, name="year-over-year ARR growth")])
    fx.load_report(lib, "ha26", [g("High Alpha 2026", 2026, "Q2 2026", 40)])
    fx.load_report(lib, "dup", [g("Dup 2026", 2026, "Q2 2026", 50, src="Dup"), g("Dup 2026", 2026, "Q2 2026", 51, src="Dup")])
    lib.close()
    return p


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_it_reports_gained_lost_and_unchanged_and_writes_nothing_to_the_database(db_path, tmp_path, capsys):
    before = _sha(db_path)
    out = tmp_path / "audit"
    assert audit.main(["--db", db_path, "--out-dir", str(out)]) == 0
    assert _sha(db_path) == before                       # read-only: not one byte of the database moved
    rows = list(csv.DictReader(open(out / "shift_pairs.csv", encoding="utf-8")))
    by_change = {}
    for r in rows:
        by_change.setdefault(r["change"], []).append(r)
    assert len(by_change.get("gained", [])) >= 1 and len(by_change.get("lost", [])) >= 1
    gained = by_change["gained"][0]
    assert (gained["from_value"], gained["to_value"], gained["level"]) == ("31", "40", "typical")
    lost = by_change["lost"][0]
    assert (lost["from_value"], lost["to_value"]) == ("30", "40")      # the 2-year pair that skipped the renamed edition
    text = (out / "summary.txt").read_text()
    assert "Pairs gained under the new key: 1" in text and "Pairs lost under the new key: 1" in text
    assert "same-cell conflict" in text and "typical: gained 1" in text
    assert text in capsys.readouterr().out
    assert (out / "unpaired.csv").exists()


def test_it_counts_the_cells_a_same_cell_conflict_blocks(db_path, tmp_path):
    out = tmp_path / "audit"
    audit.main(["--db", db_path, "--out-dir", str(out)])
    text = (out / "summary.txt").read_text()
    assert "Cells a same-cell conflict blocks" in text
    line = next(x for x in text.splitlines() if x.startswith("Cells a same-cell"))
    assert line.endswith("1 with the new key, 1 with the old key") or "1 with the new key" in line


def test_it_refuses_a_relative_db_a_missing_db_and_a_used_out_dir(db_path, tmp_path):
    assert audit.main(["--db", "lib.db", "--out-dir", str(tmp_path / "o1")]) == 2
    assert audit.main(["--db", str(tmp_path / "nope.db"), "--out-dir", str(tmp_path / "o2")]) == 2
    assert not (tmp_path / "nope.db").exists() and not (tmp_path / "o2").exists()
    used = tmp_path / "used"
    used.mkdir()
    (used / "x").write_text("x")
    assert audit.main(["--db", db_path, "--out-dir", str(used)]) == 2


def test_it_never_constructs_the_library_class():
    src = open(audit.__file__, encoding="utf-8").read()
    assert "Library(" not in src.replace("Library.effective_report", "").replace("Library.list_benchmark_reports", "").replace("Library.shift_rules", "")
