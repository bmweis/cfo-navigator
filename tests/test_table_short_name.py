"""Run 19 nit (2027-01-01): charts named KeyBanc by its short name ("KeyBanc") while the See the numbers tables printed
the stored source ("KeyBanc Capital Markets 2026"). Tables now name a report's publisher by its short name when one is
set, the same name the chart rows use, and fall back to the source. Publishers and figures are invented except the two
KeyBanc names, which are the production ones."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import figures as fg  # noqa: E402
from linklib import table_render as tr  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402


def mrow(key=1, source="KeyBanc Capital Markets", short="KeyBanc", **kw):
    r = {"figure_key": key, "report_slug": f"kb-{key}", "source": source, "short_name": short,
         "report": "KeyBanc AI x Software Benchmark 2026", "report_year": "2026", "data_period": "2025A",
         "band": "$10M-$25M", "metric": "ARR growth", "canonical_metric": "ARR growth", "denominator": "percent",
         "unit": "%", "statistic": "median", "value": "25", "value_num": 25.0, "match": "exact", "gaps": [],
         "segment": "", "series": source, "cited_source": "", "note": "", "band_basis": "ARR",
         "std": {"metric": "ARR growth", "variant": "", "form": "", "statistic": "median", "level": "typical"}}
    r.update(kw)
    return r


def test_metric_table_names_the_report_by_its_short_name():
    md = tr.build_metric_table([mrow()], lambda r: 3)[0]
    assert "KeyBanc 2026, 2025A [3]" in md
    assert "KeyBanc Capital Markets" not in md


def test_metric_table_falls_back_to_the_source_without_a_short_name():
    md = tr.build_metric_table([mrow(source="Alpha Partners", short="")], lambda r: 1)[0]
    assert "Alpha Partners 2026, 2025A [1]" in md


def test_publisher_text_prefers_short_name_then_source():
    assert tr.publisher_text({"source": "KeyBanc Capital Markets", "short_name": "KeyBanc"}) == "KeyBanc"
    assert tr.publisher_text({"source": "KeyBanc Capital Markets", "short_name": "  "}) == "KeyBanc Capital Markets"
    assert tr.publisher_text({"source": "Alpha"}) == "Alpha"


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "lib.db"))
    fx.seed_registry(lb)
    yield lb
    lb.close()


def test_stored_short_name_reaches_the_table(lib):
    fx.load_report(lib, "kbcm-2099", [fx.frow(metric="ARR growth", band="$10M-$25M", segment="", data_period="2098A",
                                              value="25", unit="%", source="KeyBanc Capital Markets",
                                              report="KeyBanc AI x Software Benchmark 2099", year="2099",
                                              denominator="percent", statistic="median")])
    assert lib.set_report_short_name("kbcm-2099", "KeyBanc")
    rows = [dict(r) for r in lib.conn.execute("SELECT * FROM benchmark_figures WHERE report_slug = 'kbcm-2099'")]
    fg.apply_report_overrides(lib, rows)
    assert rows and rows[0]["short_name"] == "KeyBanc"
    rows[0].update({"match": "exact", "gaps": [], "std": {"metric": "ARR growth", "statistic": "median"}})
    md = tr.build_metric_table(rows, lambda r: 2)[0]
    assert "KeyBanc 2099" in md and "KeyBanc Capital Markets" not in md
