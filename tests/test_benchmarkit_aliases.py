"""Benchmarkit B2B Marketing 2025's win rate and pipeline coverage rows are loaded and match the PDF, but their printed names
resolved to no standard metric, so no question about win rate or pipeline coverage ever reached them (checked 2027-01-01). A seed
adds three aliases once, and the pipeline coverage distribution (the share of companies in each coverage bucket, with one segment
label on every bucket) now draws as a distribution instead of collapsing into one bucket."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib import chart_render as cr
from linklib import figures as fg
from linklib.db import Library

WIN = "Deal Conversion Rate (win rate)"
NAMES = {"win rate for new opportunities": WIN,
         "pipeline coverage ratio - last twelve months": "Pipeline Coverage",
         "pipeline coverage ratio - last quarter": "Pipeline Coverage"}


def _lib(tmp_path, win_in_registry=True):
    lb = Library(str(tmp_path / "a.db"))
    lb.seed_pipeline_metrics()
    if win_in_registry:
        lb.conn.execute("INSERT OR IGNORE INTO metric_registry (canonical_metric) VALUES (?)", (WIN,))
        lb.conn.commit()
    return lb


def test_the_printed_names_resolve_after_the_seed(tmp_path):
    lb = _lib(tmp_path)
    for name in NAMES:
        assert fg.resolve_metric(lb, name) == []          # what production did before
    out = lb.seed_benchmarkit_aliases()
    assert out == {"seeded": True, "aliases_added": 3}
    for name, canon in NAMES.items():
        assert fg.resolve_metric(lb, name) == [{"canonical": canon, "match": "alias"}]
    lb.close()


def test_the_seed_runs_once_and_never_overwrites_an_alias(tmp_path):
    lb = _lib(tmp_path)
    lb.conn.execute("INSERT INTO metric_aliases (alias, canonical_metric, edited) VALUES ('win rate for new opportunities', 'Pipeline Coverage', 1)")
    lb.conn.commit()
    assert lb.seed_benchmarkit_aliases() == {"seeded": True, "aliases_added": 2}
    assert lb.conn.execute("SELECT canonical_metric FROM metric_aliases WHERE alias = 'win rate for new opportunities'").fetchone()[0] == "Pipeline Coverage"
    lb.conn.execute("DELETE FROM metric_aliases WHERE alias = 'pipeline coverage ratio - last quarter'")
    lb.conn.commit()
    assert lb.seed_benchmarkit_aliases()["seeded"] is False                       # a deliberate delete stays deleted
    assert not lb.conn.execute("SELECT 1 FROM metric_aliases WHERE alias = 'pipeline coverage ratio - last quarter'").fetchone()
    lb.close()


def test_an_alias_waits_for_its_metric_to_be_in_the_registry(tmp_path):
    lb = _lib(tmp_path, win_in_registry=False)
    assert lb.seed_benchmarkit_aliases() == {"seeded": True, "aliases_added": 2}
    assert fg.resolve_metric(lb, "win rate for new opportunities") == []
    lb.close()


def _bucket(band, v):
    return {"report_slug": "benchmarkit-b2b-marketing-2025", "source": "Benchmarkit", "report": "Benchmarkit B2B Marketing Benchmarks 2025",
            "report_year": "2025", "data_period": "last twelve months", "band_basis": "other", "band": band,
            "segment": "pipeline coverage bucket", "metric": "Pipeline Coverage Ratio - Last Twelve Months",
            "canonical_metric": "Pipeline Coverage", "denominator": "percent of companies", "statistic": "share",
            "value": v, "value_num": float(v), "unit": "%", "n": "56", "page": "101", "read_from": "CHART", "note": "",
            "match": "exact", "short_name": "Benchmarkit"}


def test_the_stored_coverage_buckets_draw_as_one_distribution():
    rows = [_bucket(b, v) for b, v in (("<2.5x", "23"), ("2.5x-3x", "16"), ("3x-3.5x", "27"), ("3.5x-4x", "9"),
                                       ("4x-5x", "14"), (">5x", "11"))]
    spec = cr.distribution_spec(rows)
    assert spec and spec["kind"] == "stack"
    assert [s["name"] for s in spec["rows"][0]["segs"]] == ["<2.5x", "2.5x-3x", "3x-3.5x", "3.5x-4x", "4x-5x", ">5x"]
    assert sum(s["v"] for s in spec["rows"][0]["segs"]) == 100


def test_the_stored_sum_row_is_not_a_bucket():
    rows = [_bucket(b, v) for b, v in (("<2.5x", "23"), ("2.5x-3x", "16"), ("3x-3.5x", "27"), ("3.5x-4x", "9"),
                                       ("4x-5x", "14"), (">5x", "11"))]
    rows.append(_bucket("all buckets", "100") | {"segment": "sum of buckets", "statistic": "other", "note": "derived sum"})
    spec = cr.distribution_spec(rows)
    assert spec and len(spec["rows"][0]["segs"]) == 6


def test_a_printed_segment_per_bucket_still_labels_the_bucket():
    rows = [_bucket("", v) | {"segment": s, "band_basis": "none"} for s, v in (("Under 10%", "30"), ("10-20%", "40"), ("Over 20%", "30"))]
    spec = cr.distribution_spec(rows)
    assert [s["name"] for s in spec["rows"][0]["segs"]] == ["Under 10%", "10-20%", "Over 20%"]
