"""Round 15, section 4 (items 1, 4, 6, 7), on real stored rows (ids in tests/code_lead_rows.py)."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from code_lead_rows import (row, ICONIQ_MED, ICONIQ_HIGH, MM_SMB, MM_MID, MM_ENT, BM_ALL, BM_5090, BM_ICONIQ, BM_MM)
from linklib import answer_shape as sh_, chart_render as cr, corroborate as co


def _cac(key, seg, stat, v, std_stat, level):
    r = row(key, "benchmarkit-saas-performance-2026", "Benchmarkit", "2026", "CY-25", "", seg, "Blended CAC ratio", "CAC ratio",
            "$ S&M per $1 new plus expansion ARR", stat, v, "x", std_stat, level, std_den="")
    r["std"]["statistic_note"] = "quartile_by_default"
    return r


# item 4: Benchmarkit 2026 Blended CAC ratio, Sales-led, ids 46666 (p25 1.20), 46667 (median 1.46), 46668 (p75 1.78)
CAC = [_cac(46666, "Sales-led", "p25", 1.20, "bottom_quartile", "strong"), _cac(46667, "Sales-led", "median", 1.46, "median", "typical"),
       _cac(46668, "Sales-led", "p75", 1.78, "top_quartile", "weak")]


def test_item4_related_metric_block_uses_weak_typical_good_never_quartile_text():
    ps = SimpleNamespace(companions=[{"metric": "CAC ratio", "rows": CAC, "mode": "thin", "population": "", "difference": "A related metric."}],
                         companion_patterns=[])
    out = sh_.companion_md(ps, lambda r: 3)
    assert "| Weak | Typical | Good |" in out and "1.78x" in out and "1.46x" in out and "1.2x" in out
    assert "top quartile" not in out.lower() and "bottom quartile" not in out.lower() and "Statistic" not in out


def test_item6_measured_rows_are_the_main_chart_and_a_heuristic_is_second():
    rows = [ICONIQ_MED, ICONIQ_HIGH, MM_SMB, MM_MID, MM_ENT]
    main = cr.build_chart(rows, "")
    assert main and "planning heuristic" not in main["title"]
    assert [r["label"] for r in main["rows"]] == ["Medium/low AI adopters (AI not fully embedded in GTM)", "High AI adopters (AI fully embedded in GTM)"]
    assert cr.rule_of_thumb_spec(rows)["title"].endswith("planning heuristic by segment")


def test_item7_no_band_asked_draws_the_all_sizes_row_and_labels_it():
    rows = BM_ALL + BM_5090 + [BM_ICONIQ, BM_MM]            # Benchmarkit 2026 prints a total-population row: 47346 / 47347 / 47348
    spec = cr.build_chart(rows, "")
    assert spec and len(spec["rows"]) == 1
    r = spec["rows"][0]
    assert r["label"] == "Benchmarkit · CY-25 · all sizes" and (r["lo"], r["mid"], r["hi"]) == (2.0, 1.0, 0.4)     # weak 2.0, typical 1.0, good 0.4


def test_item7_a_band_asked_gives_every_row_its_band_label():
    spec = cr.build_chart(BM_ALL + BM_5090 + [BM_ICONIQ, BM_MM], "$50-100M")
    assert all(("$" in r["label"]) or ("all sizes" in r["label"]) for r in spec["rows"]), [r["label"] for r in spec["rows"]]
    assert spec["rows"][0]["label"] == "Benchmarkit · CY-25 · $50-100M"


def test_item1_a_move_other_reports_contradict_goes_to_see_the_numbers_in_plain_words():
    sys.path.insert(0, os.path.dirname(__file__))
    import round8_fixtures as r8
    import test_round9 as t9
    import tempfile, pathlib
    lib = r8.lib_with(pathlib.Path(tempfile.mkdtemp()), t9._cac_rows())
    mv_sh, a, b = t9._p25_move(lib)
    mv = co.check_moves(lib, [mv_sh], "")
    mv["moves"][0]["verdict"] = co.VERDICT_BREAKS
    mv["moves"][0]["line"] = "High Alpha's $20-50M best quartile fell from 11 months to 8 months; other reports print different figures: Mostly Metrics (LTM, $25-50M, nearest printed band, 37 months)."
    mv["line"] = mv["moves"][0]["line"]
    ps = SimpleNamespace(table_rows=[a, b], chart=None, subs=[], see_clauses=[], ranking={}, asked_groups=[], drivers={}, extra_charts=[],
                         pop_notes=[], companions=[], companion_patterns=[], corroboration=mv, definition_block="", period_note={}, shifts=[])
    out, _ = sh_.assemble_chart_answer("Median CAC payback is 11 months [1].", ps, [mv_sh], lambda r: 1)
    assert "other reports print different figures" in out
    # with a shift chart the break line used to sit under it, in the body; now it is inside the collapsed "See the numbers" block
    assert out.index("::: See the numbers") < out.index("other reports print different figures")
    assert "breaks from" not in out and "adjacent band" not in out


def test_285_the_ltm_variant_reads_in_plain_words_in_the_line_item_column():
    """Turn 285 (bootstrapped revenue growth): Mostly Metrics' stored "LTM Revenue Growth" (id 34649, $1M-$5M private, 32%) is mapped to
    Revenue growth with the variant "LTM"; the table printed that shorthand as its Line item. Beside SaaS Capital's 48603 (20%)."""
    from linklib import table_render as tr
    mm = row(34649, "mm-benchmarking-1q26", "Mostly Metrics", "2026", "LTM through May 2026", "$1M-$5M", "private", "LTM Revenue Growth",
             "Revenue growth", "year over year", "median", 32, "%", "median", "typical", std_den="pct_prior_revenue", std={"variant": "LTM"})
    sc = row(48603, "saas-capital-growth-benchmarks-2026", "SaaS Capital", "2026", "2025", "", "Bootstrapped", "revenue growth", "Revenue growth",
             "year-over-year revenue growth", "median", 20, "%", "median", "typical", std_den="pct_prior_revenue")
    md, _ = tr.build_metric_table([mm, sc], lambda r: 1)
    assert "trailing 12 months" in md and "| LTM |" not in md
