"""Round 16: Mostly Metrics' department spend is one series across four editions, the intermediate-edition guard, and the rule for adding
Sales and Marketing. The rows are the stored ones, read through the MCP on 2026-12-20, each under its real figure id:
  Sales      35208 (Jul 2025, 40)  35905 (Nov 2025, 38)  36337 (Feb 2026, 38)  34598 (May 2026, 14)
  Marketing  35213 (Jul 2025, 20)                        36341 (Feb 2026, 19)  34599 (May 2026, 10)
all Mostly Metrics, private, $50M+, percent of revenue, statistic "other" (page 26)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import pytest

import figures_fixtures as fx
from linklib import figures as fg
from linklib.db import Library

MM = {
    "mm-benchmarking-2q25": ("Benchmarking Club July 2025 edition", "2025", "LTM, submitted July 2025", "percent of revenue", "26",
                             [(35208, "Spend as % of revenue: Sales", 40), (35213, "Spend as % of revenue: Marketing", 20)]),
    "mm-benchmarking-3q25": ("Benchmarking Club November 2025 edition", "2025", "LTM to Nov 2025", "total revenue", "26",
                             [(35905, "spend as % of revenue, Sales", 38)]),
    "mm-benchmarking-4q25": ("Benchmarking Club February 2026 edition", "2026", "LTM to Jan-Feb 2026 submission (about CY2025)", "percent of revenue", "p. 26",
                             [(36337, "spend: Sales", 38), (36341, "spend: Marketing", 19)]),
    "mm-benchmarking-1q26": ("Mostly Metrics Benchmarking Club May 2026 edition", "2026", "LTM through May 2026", "percent of revenue", "p. 26",
                             [(34598, "Spend as % of Revenue: Sales", 14), (34599, "Spend as % of Revenue: Marketing", 10)]),
}


def _load(lib, spec=MM, statistic="other"):
    for slug, (rep, yr, per, den, page, rows) in spec.items():
        fr = [fx.frow(source="Mostly Metrics", report=rep, year=yr, data_period=per, basis="ARR", band="$50M+", segment="private", metric=m,
                      denominator=den, value=str(v), unit="%", statistic=statistic, n="", page=page) for _, m, v in rows]
        fx.load_report(lib, slug, fr)
        for i, (k, _, _) in enumerate(rows, start=1):
            lib.conn.execute("UPDATE benchmark_figures SET id=? WHERE report_slug=? AND row_no=?", (k, slug, i))
    lib.conn.commit()


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "t.db"))
    lb.seed_voice_prompts()
    _load(lb)
    yield lb
    lb.close()


def _rows(lib, q="S&M"):
    res = fg.find_figures(lib, q, band="$50M+", all_editions=True, recent_window=True, limit=100)
    for r in res["rows"]:
        r["shift_window"] = (2025, 2026)           # the recency window the turn's shift lookup tags (turn 288's shape)
    return res["rows"]


SALES_GUARD = "Mostly Metrics' May 2026 edition prints 14% for sales spend at $50M+, against 38% to 40% in its three earlier editions."
MKT_GUARD = "Mostly Metrics' May 2026 edition prints 10% for marketing spend at $50M+, against 19% to 20% in its two earlier editions."


# --- 2a: one series across editions ---------------------------------------------------------------------------------------------------
def test_2a_every_edition_pairs_on_one_key_per_department(lib):
    rows = _rows(lib)
    keys = {}
    for r in rows:
        keys.setdefault("sales" if "Sales" in r["metric"] else "marketing", set()).add(fg.pair_key(r))
    assert {r["figure_key"] for r in rows} == {35208, 35213, 35905, 36337, 36341, 34598, 34599}      # Nov's Sales row is retrieved too
    assert len(keys["sales"]) == 1 and len(keys["marketing"]) == 1


def test_2a_the_department_names_all_resolve():
    for n, d in (("Spend as % of revenue: Sales", "sales"), ("spend as % of revenue, Sales", "sales"), ("spend: Sales", "sales"),
                 ("spend: Marketing", "marketing"), ("Spend as % of Revenue: Support", "support"), ("spend: Product", "product"),
                 ("spend: Engineering", "engineering"), ("spend: G&A", "ga"), ("spend: S&M", "sm")):
        assert fg.dept_spend_key(n) == d, n
    assert fg.dept_spend_key("Gross margin") == "" and fg.dept_spend_key("S&M expense") == ""      # other names keep the word-set key


# --- 2b: the intermediate-edition guard -----------------------------------------------------------------------------------------------
def test_2b_a_move_made_entirely_in_the_last_edition_is_blocked_and_named(lib):
    out = fg.compute_shifts(_rows(lib), lib.shift_rules())
    assert not out["shifts"]                                           # was "down 26 points ... a 1-year span" (turn 288)
    assert {g["line"] for g in out["guards"]} == {SALES_GUARD, MKT_GUARD}
    sales = next(g for g in out["guards"] if "sales" in g["line"])
    assert (sales["n"], sales["lo"], sales["hi"], sales["edition"]) == (3, 38.0, 40.0, "May 2026")
    assert [e["figure_key"] for e in sales["earlier"]] == [35208, 35905, 36337]
    assert "cause" not in sales["line"] and "because" not in sales["line"]


def test_2b_a_move_that_began_before_the_last_step_still_prints(tmp_path):
    lb = Library(str(tmp_path / "g.db"))
    lb.seed_voice_prompts()
    spec = {k: v for k, v in MM.items()}
    rep, yr, per, den, page, _ = spec["mm-benchmarking-4q25"]
    spec["mm-benchmarking-4q25"] = (rep, yr, per, den, page, [(36337, "spend: Sales", 27)])      # February already moved: a real trend
    _load(lb, spec)
    out = fg.compute_shifts(_rows(lb), lb.shift_rules())
    assert any("Sales" in s["line"] for s in out["shifts"]) and not out["guards"]
    lb.close()


def test_2b_the_guard_line_goes_in_see_the_numbers_and_the_record(lib):
    from types import SimpleNamespace
    from linklib import answer_shape as sh_
    out = fg.compute_shifts(_rows(lib), lib.shift_rules())
    ps = SimpleNamespace(table_rows=[], chart=None, subs=[], see_clauses=[], ranking={}, asked_groups=[], drivers={}, extra_charts=[],
                         pop_notes=[], companions=[], companion_patterns=[], corroboration={}, definition_block="", period_note={}, shifts=[],
                         shift_guards=out["guards"])
    text, _ = sh_.assemble_chart_answer("Sales spend is on file.", ps, out["shifts"], lambda r: 3)
    assert text.index("::: See the numbers") < text.index(SALES_GUARD) and SALES_GUARD + " [3]" in text
    assert "down 26 points" not in text


# --- 2d: the rule for adding sales and marketing ---------------------------------------------------------------------------------------
def _mean_spec(stat="mean", s=14, m=10):
    return {"mm-x": ("Example Benchmarks 2099", "2099", "LTM 2099", "percent of revenue", "5",
                     [(90001, "Spend as % of revenue: Sales", s), (90002, "Spend as % of revenue: Marketing", m)])}


def test_2d_two_means_from_one_report_band_and_period_are_added_and_labelled_ours(tmp_path):
    from linklib import sm_sum
    lb = Library(str(tmp_path / "m.db"))
    _load(lb, _mean_spec(), statistic="mean")
    rows = fg.find_figures(lb, "S&M", band="$50M+", all_editions=True, limit=50)["rows"]
    ps = sm_sum.pairs(rows)
    assert len(ps) == 1 and ps[0]["added"] and ps[0]["value"] == 24.0
    assert ps[0]["line"].startswith("Sales plus marketing, added from two lines ") and "prints separately: 24%" in ps[0]["line"]
    assert "our sum, not a figure the report prints" in ps[0]["line"]
    lb.close()


@pytest.mark.parametrize("stat,word", [("median", "medians"), ("p75", "figures"), ("other", "figures"), ("top quartile", "figures")])
def test_2d_anything_but_means_is_never_summed(tmp_path, stat, word):
    from linklib import sm_sum
    lb = Library(str(tmp_path / "n.db"))
    _load(lb, _mean_spec(), statistic=stat)
    rows = fg.find_figures(lb, "S&M", band="$50M+", all_editions=True, limit=50)["rows"]
    got = sm_sum.pairs(rows)
    assert got and not got[0]["added"] and got[0]["value"] is None
    assert sm_sum.see_lines(rows) == [f"Sales and marketing are printed separately; their {word} can't be added."]
    lb.close()


def test_2d_a_mean_and_a_median_are_not_added_and_the_stored_mostly_metrics_lines_are_not_added(lib):
    from linklib import sm_sum
    rows = [r for r in _rows(lib) if r["figure_key"] in (34598, 34599)]
    assert sm_sum.see_lines(rows) == [sm_sum.NOT_ADDED]          # statistic "other": "figures", never "medians"
    mixed = [dict(rows[0], std=dict(rows[0].get("std") or {}, statistic="mean")), rows[1]]
    assert sm_sum.see_lines(mixed) == [sm_sum.NOT_ADDED]


def test_2d_different_periods_or_bands_are_never_added(tmp_path):
    from linklib import sm_sum
    lb = Library(str(tmp_path / "p.db"))
    spec = {"mm-x": ("Example Benchmarks 2099", "2099", "LTM 2099", "percent of revenue", "5", [(90001, "Spend as % of revenue: Sales", 14)]),
            "mm-y": ("Example Benchmarks 2098", "2098", "LTM 2098", "percent of revenue", "5", [(90002, "Spend as % of revenue: Marketing", 10)])}
    _load(lb, spec, statistic="mean")
    rows = fg.find_figures(lb, "S&M", band="$50M+", all_editions=True, limit=50)["rows"]
    assert sm_sum.pairs(rows) == []
    lb.close()


def test_2b_the_record_carries_the_guard_with_editions_and_values(lib):
    from linklib import benchmark_prestep as bp
    out = fg.compute_shifts(_rows(lib), lib.shift_rules())
    ps = bp.Prestep(active=True)
    ps.shift_guards = out["guards"]
    rec = ps.log()["shift_guards"]
    sales = next(g for g in rec if "sales" in g["line"])
    assert sales["n"] == 3 and (sales["lo"], sales["hi"]) == (38.0, 40.0) and sales["edition"] == "May 2026"
    assert [(e["period"], e["value"]) for e in sales["earlier"]] == [("LTM, submitted July 2025", "40"), ("LTM to Nov 2025", "38"),
                                                                     ("LTM to Jan-Feb 2026 submission (about CY2025)", "38")]
