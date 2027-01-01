"""Test run 19 (2027-01-01, after #911): the pipeline coverage answer drew Benchmarkit's last-quarter distribution (p102) but not its
last-twelve-months one (p101). The p101 rows include the report's own total "pipeline coverage above 4x" (25% = 14 + 11), stored with
its own segment label. That one row made the group's segments differ, so every bucket was labelled "pipeline coverage bucket", the
buckets collapsed into one label and the bar was dropped; the table printed "pipeline coverage bucket" six times. Shapes and values
are the stored rows."""
import pathlib
import sys
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from linklib import answer_shape as sh, chart_render as cr  # noqa: E402

LTM = (("<2.5x", "23"), ("2.5x-3x", "16"), ("3x-3.5x", "27"), ("3.5x-4x", "9"), ("4x-5x", "14"), (">5x", "11"))
LQ = (("<2.5x", "20"), ("2.5x-3x", "20"), ("3x-3.5x", "30"), ("3.5x-4x", "13"), ("4x-5x", "7"), (">5x", "11"))
_k = [100]


def row(band, v, period="last twelve months", seg="pipeline coverage bucket", page="101", note=""):
    _k[0] += 1
    metric = "Pipeline Coverage Ratio - " + ("Last Twelve Months" if period == "last twelve months" else "Last Quarter")
    return {"figure_key": _k[0], "report_slug": "benchmarkit-b2b-marketing-2025", "source": "Benchmarkit",
            "report": "Benchmarkit B2B Marketing Benchmarks 2025", "report_year": "2025", "data_period": period,
            "band_basis": "other", "band": band, "segment": seg, "metric": metric, "canonical_metric": "Pipeline Coverage",
            "denominator": "percent of companies", "statistic": "share", "value": v, "value_num": float(v), "unit": "%",
            "n": "56", "page": page, "read_from": "CHART", "note": note, "match": "exact", "short_name": "Benchmarkit",
            "report_named": True, "link": "", "link_note": "", "gaps": [], "series": "Benchmarkit",
            "std": {"metric": "Pipeline Coverage"}}


def stored_rows():
    rows = [row(b, v) for b, v in LTM]
    rows.append(row(">4x", "25", seg="pipeline coverage above 4x", note="text 25%; equals 14 + 11"))
    rows += [row(b, v, period="last quarter", page="102") for b, v in LQ]
    return rows


def test_both_periods_draw_when_one_carries_the_reports_own_total():
    spec = cr.distribution_spec(stored_rows())
    assert spec and len(spec["rows"]) == 2
    by_label = {r["label"]: [s["name"] for s in r["segs"]] for r in spec["rows"]}
    assert by_label["Benchmarkit · last twelve months"] == [b for b, _ in LTM]      # six buckets, no ">4x" total
    assert by_label["Benchmarkit · last quarter"] == [b for b, _ in LQ]


def test_the_table_labels_every_bucket_and_leaves_the_total_out():
    rows = stored_rows()
    md = sh.distribution_table(rows, lambda r: 4)
    assert "pipeline coverage bucket" not in md and "above 4x" not in md
    assert md.count("| 3x-3.5x |") == 2 and "| 3x-3.5x | 27% | p. 101 |" in md


def test_buckets_printed_as_segments_still_draw():
    segs = (("Under 2x", "30"), ("2x to 3x", "40"), ("Over 3x", "30"))
    rows = [row("", v, seg=s) for s, v in segs]
    spec = cr.distribution_spec(rows)
    assert spec and [s["name"] for s in spec["rows"][0]["segs"]] == ["Under 2x", "2x to 3x", "Over 3x"]


def test_the_answer_draws_one_chart_with_both_bars():
    rows = stored_rows()
    ps = SimpleNamespace(table_rows=[], chart=None, see_clauses=[], subs=[], shifts=[], extra_charts=[],
                         distribution_chart=cr.distribution_spec(rows), distribution_rows=rows)
    out, info = sh.assemble_chart_answer("Benchmarkit prints the spread [1].", ps, [], lambda r: 1, note="")
    assert info.get("distribution_chart") is True and out.count(":::chart\n") == 1
    assert out.count("**Pipeline coverage, share of companies**") == 2
    assert '"label":"Benchmarkit · last twelve months"' in out and '"label":"Benchmarkit · last quarter"' in out
