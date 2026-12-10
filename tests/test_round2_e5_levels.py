"""Round 2, E5: percentile levels follow the metric's direction. For a lower-is-better metric (CAC payback, sales cycle,
churn) a printed p25 is the GOOD end and a printed p75 the WEAK end. Quartiles a report prints in words ("top quartile")
keep their performance meaning. Invented data (tests/figures_fixtures.py)."""
import pytest

from linklib import figures as fg
from linklib import table_render as tr
from linklib.db import Library
from linklib.standard_view import standard_view
from tests import figures_fixtures as fx


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "t.db"))
    fx.seed_registry(lb)
    yield lb
    lb.close()


def _stamped(lib, **kw):
    idx = fg._load_metric_index(lib)
    row = fx.frow(unit="months", **kw)
    row["std"] = standard_view(row, idx)
    return row


def test_a_printed_p25_on_a_lower_is_better_metric_is_the_good_end(lib):
    r = _stamped(lib, metric="CAC payback", statistic="p25", value="8")
    assert r["std"]["statistic_note"] == "quartile_by_default"
    assert r["std"]["level"] == "strong"            # was "weak"
    assert tr.level_of(r)[0] == 2                    # the Good column, was 0 (Weak)


def test_a_printed_p75_on_a_lower_is_better_metric_is_the_weak_end(lib):
    r = _stamped(lib, metric="CAC payback", statistic="p75", value="21")
    assert r["std"]["level"] == "weak"
    assert tr.level_of(r)[0] == 0


def test_a_higher_is_better_metric_keeps_its_reading(lib):
    r = _stamped(lib, metric="Net revenue retention", statistic="p25", value="96")
    assert r["std"]["level"] == "weak" and tr.level_of(r)[0] == 0


def test_quartiles_printed_in_words_are_not_mirrored(lib):
    r = _stamped(lib, metric="CAC payback", statistic="top quartile", value="31")
    assert r["std"]["statistic_note"] == "" and r["std"]["level"] == "strong"
    assert tr.level_of(r)[0] == 2


def test_the_high_alpha_2026_row_shape_reads_weak_typical_good_in_the_right_order(lib):
    rows = [_stamped(lib, metric="CAC payback", statistic=s, value=v, band="$20M-$50M")
            for s, v in (("p25", "8"), ("median", "11"), ("p75", "21"))]
    got = {tr.level_of(r)[0]: r["value"] for r in rows}
    assert got == {2: "8", 1: "11", 0: "21"}        # Weak 21, Typical 11, Good 8 (months)
