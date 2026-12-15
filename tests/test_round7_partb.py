"""Round 7 (2026-12-14), Part B fixes (B1 to B7). Fixtures are INVENTED, shaped like the sentences and rows of production turns
216 to 220; none is a production row."""
import json

from tests.test_answer_accuracy_repair import VAGUE, repair_calls, run, _ids_for


# --- B3: statistic shorthand reaches the answer through a repair or the full retry ------------------------------------------

def test_b3_a_repair_that_writes_p25_is_rewritten_after_the_splice(monkeypatch, tmp_path):
    def repair(prompt):
        (i,) = _ids_for(prompt, "high 70s")
        return json.dumps({"repairs": [{"id": i, "text": "Gross margin p25 is 74%."}]})
    ans, calls = run(monkeypatch, tmp_path, VAGUE, repair=repair)
    assert repair_calls(calls)
    prose = ans.text.split("{{table")[0]
    assert "p25" not in ans.text and "p75" not in prose
    assert "bottom quartile is 74%" in ans.text


def test_b3_a_full_retry_that_writes_p25_is_rewritten(monkeypatch, tmp_path):
    first = "Sales and marketing spend varies a lot across the reports.\n\n{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}"
    retry = ("Sales and marketing runs a p25 of 30% and a p75 of 38% of revenue at this size.\n\n"
             "{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}")
    ans, calls = run(monkeypatch, tmp_path, first, retry=retry, repair=json.dumps({"repairs": []}))
    assert "p25" not in ans.text and "p75" not in ans.text


def _sh(stat, canonical="CAC Payback", who="High Alpha"):
    end = lambda per, v: {"report_slug": "r", "source": who, "report": "R", "year": "2026", "period": per, "value": v}
    return {"metric": canonical, "canonical": canonical, "band": "$25M-$50M", "segment": "", "statistic": stat, "unit": "months", "short": who,
            "from": end("Q1 2025", "22"), "to": end("Q1 2026", "37"), "line": "x", "delta": 15, "size": 15, "kind": "relative"}


def test_b3_shift_chart_labels_use_level_words_never_p25_or_a_raw_token():
    from linklib import chart_render as cr
    spec = cr.shift_spec([_sh("p25"), _sh("p75"), _sh("bottom_quartile", who="Mostly Metrics")])
    labels = [r["label"] for r in spec["rows"]]
    assert labels[0] == "High Alpha · best quartile cac payback · $25-50M" or "best quartile" in labels[0]
    assert "worst quartile" in labels[1]
    assert "best quartile" in labels[2] and "bottom_quartile" not in " ".join(labels) and "p25" not in " ".join(labels).lower().replace("cac", "")
    hi = cr.shift_spec([_sh("p75", canonical="Net Revenue Retention")])
    assert "top quartile" in hi["rows"][0]["label"]
    assert cr.stat_label("median") == "median" and cr.stat_label("p90", "lower") == "worst decile"


# --- B4: no marker after the admin-written "how they differ" text ---------------------------------------------------------

DIFF = "ARR growth tracks the recurring run rate; revenue growth also counts non-recurring revenue and is recognised over the period."


def test_b4_a_marker_after_the_how_they_differ_text_is_taken_off_or_moved_before_it():
    from linklib.answer_strip import fix_difference_markers
    t, rec = fix_difference_markers(f"Revenue growth, a different measure, runs 31%[1]. {DIFF}[2]", [DIFF])
    assert t.endswith(DIFF) and "[2]" not in t and rec[0]["action"] == "removed"
    t2, rec2 = fix_difference_markers(f"Revenue growth is a different measure at 31%, rising. {DIFF}[2]", [DIFF])
    assert t2 == f"Revenue growth is a different measure at 31%, rising. [2] {DIFF}" and rec2[0]["action"] == "moved before the text"
    assert fix_difference_markers("No such text here[1].", [DIFF]) == ("No such text here[1].", [])
    assert fix_difference_markers("x", [""]) == ("x", [])


# --- B6: the pipeline phrase goes, the sentence stays ----------------------------------------------------------------------

def test_b6_per_the_systems_computed_spread_is_removed_and_the_figures_stay():
    from linklib.answer_strip import strip_pipeline_vocab
    t = "AI-native NRR runs 5 points higher on KeyBanc's basis [1], per the system's computed spread. Other SaaS is 101% [1]."
    out, rec = strip_pipeline_vocab(t)
    assert out == "AI-native NRR runs 5 points higher on KeyBanc's basis [1]. Other SaaS is 101% [1]."
    assert rec and all(r["action"] == "removed_phrase" for r in rec)
    out2, _ = strip_pipeline_vocab("The system's computed spread is 5 points [1].")
    assert out2 == "The spread is 5 points [1]." and "system" not in out2
    keep = "| Report | Value |\n| a | per the system |"
    assert strip_pipeline_vocab(keep)[0] == keep
    from linklib import answer_lint as al
    assert any(f["phrase"] == "pipeline vocabulary" for f in al.lint_answer("The gap is 5 points per the system's computed spread."))


# --- B7: a percent change the model worked out -----------------------------------------------------------------------------

def test_b7_a_percent_change_no_computed_line_carries_is_taken_off_and_the_sentence_stays():
    from linklib.answer_strip import strip_model_percent_change
    sh = [{"kind": "points", "size": 9, "metric": "CAC payback"}]
    t = "High Alpha's median CAC payback fell from 20 months to 11 months, a 45 percent drop in one year [1]."
    out, rec = strip_model_percent_change(t, sh)
    assert out == "High Alpha's median CAC payback fell from 20 months to 11 months [1]." and rec[0]["action"] == "removed_phrase"
    # carried: a relative computed line for the SAME metric has this size
    assert strip_model_percent_change(t, [{"kind": "relative", "size": 45, "metric": "CAC payback"}])[0] == t
    # a size that only equals ANOTHER metric's computed size is not carried
    assert strip_model_percent_change(t, [{"kind": "relative", "size": 45, "metric": "Net revenue retention"}])[0] != t
    from linklib import prose_lint as pl
    assert pl.percent_change_problems(t, [{"kind": "relative", "size": 45, "metric": "Net revenue retention"}])
    assert not pl.percent_change_problems(t, [{"kind": "relative", "size": 45, "metric": "CAC payback"}])
    tbl = "| Metric | Change |\n| CAC | a 45 percent drop |"
    assert strip_model_percent_change(tbl, sh)[0] == tbl


# --- B5: a question that names one population charts only that population's shifts ------------------------------------------
from tests.test_round7_corroborate import lib_with, plan  # noqa: E402
import figures_fixtures as fx  # noqa: E402

QBOOT = "What's typical revenue growth for bootstrapped SaaS companies?"


def _rg(src, rep, yr, per, seg, v, band="", stat="median"):
    return fx.frow(source=src, report=rep, year=yr, data_period=per, basis="ARR", band=band, segment=seg, metric="Revenue growth",
                   denominator="percent of prior-year revenue", value=v, unit="percent", statistic=stat, n="40")


def _b5_reports():
    return {"sc-2025": [_rg("SaaS Capital", "SaaS Capital Growth Benchmarks 2025", "2025", "2025", "Bootstrapped", "31", band="All sizes"),
                        _rg("SaaS Capital", "SaaS Capital Growth Benchmarks 2025", "2025", "2024", "Bootstrapped", "20", band="All sizes")],
            "bk-2025": [_rg("Benchmarkit", "Benchmarkit 2025", "2025", "2025", "Bootstrapped", "28", band="All sizes")],
            "mx-2025": [_rg("Maxio", "Maxio 2025", "2025", "2025", "Transportation, Logistics, and Supply Chain", "20", stat="mean", band="All sizes"),
                        _rg("Maxio", "Maxio 2025", "2025", "2024", "Transportation, Logistics, and Supply Chain", "45", stat="mean", band="All sizes")],
            "mm-may": [_rg("Mostly Metrics", "Mostly Metrics May 2026", "2026", "Q1 2025", "private", "44", band="All sizes"),
                       _rg("Mostly Metrics", "Mostly Metrics May 2026", "2026", "Q1 2024", "private", "30", band="All sizes")]}


def test_b5_the_shift_chart_and_the_model_lines_keep_only_the_asked_population(tmp_path):
    from linklib import chart_render as cr
    ps = plan(lib_with(tmp_path, _b5_reports()), QBOOT)
    assert ps.asked_groups == [("ownership", "bootstrapped")]
    segs = {(s.get("segment") or "").lower() for s in ps.shifts}
    assert "bootstrapped" in segs and any("transportation" in x for x in segs) and "private" in segs      # all computed, none dropped from the list
    assert ps.chart and ps.chart["kind"] == "range" and ps.chart["title"].endswith("\u00b7 bootstrapped")     # a named population draws its own chart
    spec = cr.shift_spec(ps.shifts, main=ps.chart, asked=ps.asked_groups)
    labels = " ".join(r["label"] for r in (spec or {"rows": []})["rows"])
    assert "Transportation" not in labels and "private" not in labels and "Mostly Metrics" not in labels
    assert spec and "SaaS Capital" in labels
    assert "not about the population asked" in " ".join(ps.shifts_skipped)
    assert "Transportation" not in ps.plan_text and "Mostly Metrics" not in ps.plan_text.split("CORROBORATION")[0].split("COMPUTED SHIFTS")[-1]


def test_b5_a_question_that_names_no_population_keeps_every_shift(tmp_path):
    from linklib import chart_render as cr
    ps = plan(lib_with(tmp_path, _b5_reports()), "What's typical revenue growth for SaaS companies?")
    assert ps.asked_groups == []
    spec = cr.shift_spec(ps.shifts, main=ps.chart, asked=ps.asked_groups)
    labels = " ".join(r["label"] for r in spec["rows"])
    assert "Transportation" in labels and "private" in labels


# --- B1: the related-measure block follows the asked population ------------------------------------------------------------

def _ag(src, rep, yr, per, seg, v, band="", n="40"):
    return fx.frow(source=src, report=rep, year=yr, data_period=per, basis="none", band=band, segment=seg, metric="ARR growth",
                   denominator="percent of prior-year ARR", value=v, unit="percent", statistic="median", n=n)


def _b1_reports():
    return {"sc-2025": [_rg("SaaS Capital", "SaaS Capital Growth Benchmarks 2025", "2025", "2025", "Bootstrapped", "31", band="All sizes"),
                        _rg("SaaS Capital", "SaaS Capital Growth Benchmarks 2025", "2025", "2024", "Bootstrapped", "20", band="All sizes")],
            "bk-2025": [_rg("Benchmarkit", "Benchmarkit 2025", "2025", "2025", "Bootstrapped", "28", band="All sizes")],
            "ha-2026": [_ag("High Alpha", "High Alpha 2026", "2026", "Q2 2026", "All", "51", band="$1-5M"),
                        _ag("High Alpha", "High Alpha 2026", "2026", "Q2 2026", "All", "40", band="$5-20M")],
            "cm-2026": [_ag("ChartMogul", "ChartMogul 2026", "2026", "2025", "All", "35", band="All sizes")],
            "bm-2026": [_ag("Benchmarkit", "Benchmarkit 2026", "2026", "2025", "All", "33", band="All sizes")],
            "kbcm-2026": [_ag("KeyBanc", "KeyBanc Private SaaS Survey 2026", "2026", "2025A", "Bootstrapped", "24", band="")]}


def test_b1_the_related_block_prefers_the_report_that_prints_the_asked_population(tmp_path):
    ps = plan(lib_with(tmp_path, _b1_reports()), QBOOT)
    (c,) = [c for c in ps.companions if c["metric"] == "ARR Growth"]
    assert {r["report_slug"] for r in c["rows"]} == {"kbcm-2026"} and all(r.get("asked_pop") for r in c["rows"])
    assert c["population"] == "asked"


def test_b1_with_no_report_printing_the_asked_population_the_block_says_all_companies(tmp_path):
    reps = _b1_reports()
    del reps["kbcm-2026"]
    ps = plan(lib_with(tmp_path, reps), QBOOT)
    (c,) = [c for c in ps.companions if c["metric"] == "ARR Growth"]
    assert c["rows"] and c["population"] == "all companies"
    from linklib import answer_shape as shape
    md = shape.companion_md(ps, lambda r: 1)
    assert "All companies" in md


# --- B2: a figure with a band its row does not carry -------------------------------------------------------------------------

def test_b2_a_figure_quoted_with_another_reports_band_is_flagged():
    from linklib import answer_lint as al
    rows = [_ag("High Alpha", "High Alpha 2026", "2026", "Q2 2026", "All", "51", band="$1-5M"),
            _ag("High Alpha", "High Alpha 2026", "2026", "Q2 2026", "All", "40", band="$5-20M"),
            _rg("SaaS Capital", "SaaS Capital Growth Benchmarks 2025", "2025", "2024", "Equity-backed", "50", band="Less than $1 Million")]
    rows = [dict(r, value_num=float(r["value"])) for r in rows]
    bad = "ARR growth medians of 51% at Less than $1 Million ARR and 40% at Less than $1 Million ARR [1]."
    good = "ARR growth medians are 51% at $1-5M ARR and 40% at $5-20M ARR [1]."
    assert [f for f in al.lint_answer(bad, rows=rows) if f["phrase"] == al.band_label_problems(bad, rows)[0]["phrase"]]
    assert not al.band_label_problems(good, rows)
    from linklib import answer_repair as ar
    assert "figure quoted with a band its row does not carry" in ar.TRIGGER_PHRASES


def test_b5_a_saas_capital_all_size_bootstrapped_median_now_draws_a_main_chart_titled_with_the_population(tmp_path):
    """The shape of turn 218's figure 48603 (SaaS Capital 2026, Bootstrapped, all sizes, median 20%) beside another report that prints
    bootstrapped growth: the chart is drawn and says which population it is."""
    reps = {"sc-2026": [_rg("SaaS Capital", "SaaS Capital Growth Benchmarks 2026", "2026", "2025", "Bootstrapped", "20", band="All sizes"),
                        _rg("SaaS Capital", "SaaS Capital Growth Benchmarks 2026", "2026", "2025", "Bootstrapped", "28", band="$1 - $3 Million")],
            "bk-2025": [_rg("Benchmarkit", "Benchmarkit 2025", "2025", "2025", "Bootstrapped", "34", band="All sizes")]}
    ps = plan(lib_with(tmp_path, reps), QBOOT)
    assert ps.chart and ps.chart["kind"] == "range" and ps.chart["title"].endswith("· bootstrapped")
    assert "sc-2026" in ps.chart["slugs"] and not ps.tables.get("chart_reason")
