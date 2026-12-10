"""Round 2, E7: when the newest edition prints only an ADJACENT band and the prior edition (within 24 months) prints the band
asked, the prior edition's exact row is kept and marked "(older edition)", on the chart and in the lookup. Invented data."""
import pytest

from linklib import chart_render as cr
from linklib import figures as fg
from linklib.db import Library
from tests import figures_fixtures as fx


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "t.db"))
    fx.seed_registry(lb)
    yield lb
    lb.close()


def _gm(report, year, band, value, period):
    return fx.frow(report=report, year=year, source="Example Benchmarks", band=band, metric="Net revenue retention",
                   denominator="percent of revenue", value=value, unit="percent", data_period=period)


def _load(lib):
    fx.load_report(lib, "eb-2099", [_gm("Example Benchmarks 2099", "2099", "$5M-$10M", "80", "CY-2098"),
                                    _gm("Example Benchmarks 2099", "2099", "$50M-$100M", "84", "CY-2098")])
    fx.load_report(lib, "eb-2098", [_gm("Example Benchmarks 2098", "2098", "$20M-$50M", "79", "CY-2097")])


def test_the_prior_editions_exact_band_is_kept_and_marked(lib):
    _load(lib)
    out = fg.find_figures(lib, "Net revenue retention", band="$20M-$50M")
    rows = out["rows"]
    kept = [r for r in rows if r.get("older_edition")]
    assert [r["report_slug"] for r in kept] == ["eb-2098"] and kept[0]["match"] == "exact"
    assert any(r["report_slug"] == "eb-2099" and r["match"] == "adjacent_band" for r in rows)
    assert any("older edition" in g for g in kept[0]["gaps"])
    assert any("older edition" in n for n in out["notes"])


def test_it_is_not_kept_when_the_newest_edition_prints_the_band(lib):
    fx.load_report(lib, "eb-2099", [_gm("Example Benchmarks 2099", "2099", "$20M-$50M", "81", "CY-2098")])
    fx.load_report(lib, "eb-2098", [_gm("Example Benchmarks 2098", "2098", "$20M-$50M", "79", "CY-2097")])
    rows = fg.find_figures(lib, "Net revenue retention", band="$20M-$50M")["rows"]
    assert [r["report_slug"] for r in rows] == ["eb-2099"] and not any(r.get("older_edition") for r in rows)


def test_it_is_not_kept_beyond_the_24_month_grace(lib):
    fx.load_report(lib, "eb-2099", [_gm("Example Benchmarks 2099", "2099", "$5M-$10M", "80", "CY-2098")])
    fx.load_report(lib, "eb-2096", [_gm("Example Benchmarks 2096", "2096", "$20M-$50M", "79", "CY-2095")])
    rows = fg.find_figures(lib, "Net revenue retention", band="$20M-$50M")["rows"]
    assert not any(r.get("older_edition") for r in rows)


def test_the_chart_draws_the_older_editions_exact_row_first_and_labels_it(lib):
    _load(lib)
    rows = fg.find_figures(lib, "Net revenue retention", band="$20M-$50M")["rows"]
    for r in rows:
        r["unit"] = "percent"
    spec = cr.range_spec(rows, "$20M-$50M")
    assert spec and spec["rows"][0]["label"].endswith("(older edition)")


# --- the lint: a prose figure no sent row carries --------------------------------------------------------------------

def test_a_prose_figure_that_no_sent_row_carries_is_flagged():
    from linklib import answer_lint as al
    from tests.test_answer_redesign import row
    rows = [row("bk26", "Example Benchmarks", band="$5-20M", value="80", metric="Gross margin", denom="percent of revenue")]
    text = "Benchmarkit's 2025 edition puts the median at 79% for the band.[1] The $5-20M median is 80%.[2]"
    flags = al.prose_figure_problems(text, rows)
    assert len(flags) == 1 and "79%" in flags[0]["snippet"]


def test_a_figure_a_sent_row_or_a_computed_shift_carries_is_not_flagged():
    from linklib import answer_lint as al
    from tests.test_answer_redesign import row
    rows = [row("a", "Ex", value="77", metric="Gross margin")]
    shifts = [{"size": 9.0, "from": {"value": "20"}, "to": {"value": "11"}}]
    assert not al.prose_figure_problems("The median is 77%. It fell from 20 months to 11 months, down 9%.", rows, shifts)
    assert al.lint_answer("The median is 79%.", rows=rows) and any(
        f["phrase"] == "figure in the prose that no sent row carries" for f in al.lint_answer("The median is 79%.", rows=rows))
