"""A10: rows a report-scoped name-map row renames to metric M are found under M. Invented data only."""
import pytest

from linklib import figures as fg
from linklib.db import Library
from tests import figures_fixtures as fx

REG = (fx.REGISTRY + "Magic Number\thttps://cards.example.test/mn\tContains: sales magic number\n")


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "t.db"))
    rows, errors = fg.parse_registry_tsv(REG)
    assert not errors
    lb.seed_metric_registry(rows)
    fx.load_report(lb, "kb-a", [fx.frow(report="KB Example 2099", source="KB Example", metric="Gross Magic Number",
                                        band="$25M-$50M", statistic="median", value="0.7", unit="x")])
    fx.load_report(lb, "kb-b", [fx.frow(report="KB Example 2098", year="2098", source="KB Example",
                                        metric="Magic Number", band="$25M-$50M", value="0.9", unit="x")])
    fx.load_report(lb, "other", [fx.frow(report="Other 2099", source="Other", metric="Gross Magic Number",
                                         band="$25M-$50M", value="1.1", unit="x")])
    yield lb
    lb.close()


def _map(lb, raw, canon, slug):
    lb.conn.execute("INSERT INTO metric_name_map (raw_name_lower, canonical_metric, status, report_slug) "
                    "VALUES (?, ?, 'safe', ?)", (raw, canon, slug))
    lb.conn.commit()


def _vals(res):
    return sorted(r["value"] for r in res["rows"])


def test_scoped_rename_is_found_under_the_new_name(lib):
    before = fg.find_figures(lib, "magic number", band="$25M-$50M", all_editions=True)
    assert _vals(before) == ["0.9"]                        # what main returns: the renamed row is missing
    _map(lib, "gross magic number", "Magic Number", "kb-a")
    after = fg.find_figures(lib, "magic number", band="$25M-$50M", all_editions=True)
    assert _vals(after) == ["0.7", "0.9"]
    mapped = [r for r in after["rows"] if r["value"] == "0.7"][0]
    assert mapped["std"]["metric"] == "Magic Number" and mapped["std"]["resolved_by"] == "name_map"


def test_scope_is_one_report_only(lib):
    _map(lib, "gross magic number", "Magic Number", "kb-a")
    res = fg.find_figures(lib, "magic number", band="$25M-$50M", all_editions=True)
    assert "1.1" not in _vals(res)                         # the same raw name in another report stays out


def test_a_row_mapped_away_does_not_come_back(lib):
    # "Magic Number" in kb-b is renamed to Burn multiple by a scoped row: it must leave Magic Number.
    _map(lib, "magic number", "Burn multiple", "kb-b")
    res = fg.find_figures(lib, "magic number", band="$25M-$50M", all_editions=True)
    assert "0.9" not in _vals(res)
    burn = fg.find_figures(lib, "burn multiple", band="$25M-$50M", all_editions=True)
    assert "0.9" in _vals(burn)


def test_resolution_of_a_name_is_unchanged(lib):
    _map(lib, "gross magic number", "Magic Number", "kb-a")
    assert fg.resolve_metric(lib, "gross magic number") == []     # scoped rows never change how a name resolves
