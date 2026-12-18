"""Round 13 (2026-12-18): B1 abbreviations in every splitter and no marker after "vs."; B2 the one-line spend chart and the prose rows;
B3 "in the archive" is pipeline vocabulary. Strings and values are the stored ones from turns 253, 256 and 260."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))

from linklib import answer_repair as ar  # noqa: E402
from linklib import answer_strip as ast_  # noqa: E402
from linklib import citation_check as cc  # noqa: E402
from linklib import figure_source as fs  # noqa: E402
from linklib.sentences import SPLITTER  # noqa: E402
from test_round12 import _real_row, _scripted  # noqa: E402

LEAD_253 = ("The reports disagree: ChartMogul SaaS Retention Report 2025 puts other B2B SaaS above AI-native by up to 30.3 points at $1M\u2013$5M ARR "
            "(84.0% vs.[1] 53.7% for 2025)[1], while Emergence Beyond Benchmarks 2025 puts AI-native above other SaaS by 24 points "
            "(132% vs.[2] 108% for CY-24)[2].")


# --- B1 ---------------------------------------------------------------------------------------------------------------------------
def test_b1_every_splitter_keeps_the_turn_253_lead_whole():
    assert len([s for s in SPLITTER.split(LEAD_253) if s.strip()]) == 1
    assert len(cc._SPLIT.split(LEAD_253)) == 1
    assert len(ar._SPLIT.split(LEAD_253)) == 1
    assert len(ast_._SENT.split(LEAD_253)) == 1
    assert len(fs._sentences(LEAD_253)) == 1


def test_b1_trim_lead_does_not_move_the_back_half_of_a_sentence():
    text = LEAD_253 + "\n\nSecond paragraph."
    out, rec = ast_.trim_lead(text)
    assert out == text and not rec


def test_b1_no_marker_is_left_after_vs():
    out, rec = ast_.fix_abbrev_markers(LEAD_253)
    assert not re.search(r"vs\.\s?\[\d", out)
    assert "53.7% for 2025)[1]" in out and "108% for CY-24)[2]" in out
    assert [r["pattern"] for r in rec] == ["marker after an abbreviation"] * 2


def test_b1_a_marker_with_nowhere_to_stay_moves_to_the_clause_end():
    out, _ = ast_.fix_abbrev_markers("Medians run 125% vs.[3] 115% for peers (CY-24).")
    assert "vs. 115%" in out and "(CY-24)[3]." in out


def _nrr_lib(tmp_path):
    import figures_fixtures as fx
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    cm = lambda seg, v: _real_row("cm", "ChartMogul", "ChartMogul SaaS Retention Report 2025", "2025", "2025", "$1M-$5M", "ARR", seg, "Net revenue retention",
                                  "beginning ARR", "median", v)
    em = lambda seg, v: _real_row("em", "Emergence", "Emergence Beyond Benchmarks 2025", "2025", "CY-24", "$20-100M", "ARR", seg, "Net revenue retention",
                                  "beginning ARR", "median", v)
    fx.load_report(lib, "chartmogul-2025", [cm("Other B2B SaaS", "84.0"), cm("AI-native", "53.7")])
    fx.load_report(lib, "emergence-2025", [em("AI-native", "132"), em("Other SaaS", "108")])
    return lib


def test_b1_end_to_end_the_lead_stays_one_paragraph_and_the_chart_follows_it(monkeypatch, tmp_path):
    from linklib import agent
    lib = _nrr_lib(tmp_path)
    first = LEAD_253 + "\n\nMostly Metrics prints no AI split."
    _scripted(monkeypatch, first, None)
    ans = agent.answer_question(lib, "Is net revenue retention higher for AI-native companies than other SaaS?", effort="standard",
                                use_library=True, use_feed=False, use_web=False)
    assert not ans.failed, ans.error
    text = ans.text
    assert not re.search(r"vs\.\s?\[\d", text)
    paras = text.split("\n\n")
    lead = next(p for p in paras if p.startswith("The reports disagree"))
    assert lead.rstrip().endswith("CY-24)[2].") or lead.rstrip().endswith("CY-24).[2]") or "108% for CY-24" in lead
    assert not any(p.lstrip().startswith("108%") for p in paras)
    if ":::chart" in text:
        assert text.index(":::chart") > text.index("108% for CY-24")


# --- B3 ---------------------------------------------------------------------------------------------------------------------------
def test_b3_in_the_archive_becomes_on_file():
    s = "The VC-above-PE pattern holds in all five reports in the archive where both groups appear."
    out, rec = ast_.strip_pipeline_vocab(s)
    assert out == "The VC-above-PE pattern holds in all five reports on file where both groups appear."
    assert rec and rec[0]["pattern"] == "pipeline vocabulary"


def test_b3_other_uses_of_archive_are_left_alone():
    s = "Saved in the Curated archive feed and an archive article."
    assert ast_.strip_pipeline_vocab(s)[0] == s


# --- B2 ---------------------------------------------------------------------------------------------------------------------------
def _spend_lib(tmp_path):
    import figures_fixtures as fx
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    kb = lambda metric, v: _real_row("kbcm-2026", "KeyBanc Capital Markets", "KeyBanc AI x Software Benchmark 2026", "2026", "2025A", ">$50M", "ARR", "",
                                     metric, "percent of revenue", "median", v, "14")
    fx.load_report(lib, "kbcm-2026", [kb("sales & marketing expense", "34"), kb("research & development expense", "23")])         # 48422, 48426
    em = lambda metric, v, st: _real_row("em26", "Emergence", "Emergence Beyond Benchmarks 2026", "2026", "CY-25", "$20-100M", "ARR", "", metric,
                                         "percent of revenue", st, v)
    fx.load_report(lib, "em26", [em("S&M expense", v, st) for v, st in (("23", "p25"), ("41", "median"), ("60", "p75"))]
                   + [em("R&D expense", v, st) for v, st in (("23", "p25"), ("39", "median"), ("66", "p75"))])
    bk = lambda v, st: _real_row("bk25", "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2025", "2025", "CY-24", "$50-100M", "ARR", "", "S&M expense",
                                 "percent of revenue", st, v)
    fx.load_report(lib, "bk25", [bk("33", "p25"), bk("37", "median"), bk("50", "p75")])
    fx.load_report(lib, "bk26", [_real_row("bk26", "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2026", "2026", "CY-25", "$20-50M", "ARR", "",
                                           "S&M expense", "percent of revenue", "median", "30")])
    return lib


def _inject_rd(monkeypatch):
    """Turn 260's prose carried R&D medians, so its lookup handed the model R&D rows for an S&M question. Invented rows cannot show why;
    this makes the lookup return the R&D rows beside the S&M ones, as production did."""
    from linklib import benchmark_prestep as bp
    real = bp.fg.find_figures

    def wrapped(lib, metric, *a, **kw):
        res = real(lib, metric, *a, **kw)
        if "marketing" in str(metric).lower() or "s&m" in str(metric).lower():
            rd = real(lib, "research & development expense", *a, **kw)
            have = {(r["report_slug"], r["figure_key"]) for r in res["rows"]}
            res["rows"] = list(res["rows"]) + [r for r in rd["rows"] if (r["report_slug"], r["figure_key"]) not in have]
        return res
    monkeypatch.setattr(bp.fg, "find_figures", wrapped)


Q260 = "What's typical S&M spend as a percent of revenue for a $50M-$100M company?"


def test_b2_end_to_end_chart_older_edition_and_prose_rows_are_the_asked_line_only(monkeypatch, tmp_path):
    from linklib import agent
    lib = _spend_lib(tmp_path)
    _inject_rd(monkeypatch)
    first = "Median S&M spend for a $50M-$100M ARR company runs about 34% to 41% of revenue.[1]\n\n{{table:spend}}"
    calls = _scripted(monkeypatch, first, None)
    ans = agent.answer_question(lib, Q260, effort="standard", use_library=True, use_feed=False, use_web=False)
    assert not ans.failed, ans.error
    assert ":::chart" in ans.text, (ans.prestep.get("tables") or {}).get("chart_reason")
    chart = ans.text.split(":::chart\n", 1)[1].split("\n:::", 1)[0]
    assert "Benchmarkit" in chart and "(older edition)" in chart and '"lo":33.0' in chart and '"hi":50.0' in chart
    assert "Research" not in chart and "R&D" not in chart
    sent = [c for c in calls if c.get("max_tokens") != 200 and not str(c.get("system", "")).startswith("You repair")]
    prompt = str(sent[0]["messages"])
    assert "S&M expense" in prompt
    assert "R&D expense" not in prompt and "research & development" not in prompt.lower()


def test_b2_the_other_lines_stay_in_see_the_numbers(monkeypatch, tmp_path):
    from linklib import agent
    lib = _spend_lib(tmp_path)
    _inject_rd(monkeypatch)
    _scripted(monkeypatch, "Median S&M spend runs about 34% to 41% of revenue.[1]\n\n{{table:spend}}", None)
    ans = agent.answer_question(lib, Q260, effort="standard", use_library=True, use_feed=False, use_web=False)
    assert not ans.failed, ans.error
    see = ans.text.split("::: See the numbers", 1)[1]
    assert "R&D" in see and "S&M" in see




# --- B2, the real cause of turn 260's missing chart ---------------------------------------------------------------------------------
REG_260 = ("canonical_metric\tcard_url\tcontains\n"
           "Expenses as a % of Revenue\thttps://cards.example.test/exp\tContains: spend as a percent of revenue, expense as a percent of revenue\n")


def _registry_lib(tmp_path):
    from linklib import figures as fg
    lib = _spend_lib(tmp_path)
    rows, errs = fg.parse_registry_tsv(REG_260)
    assert not errs
    lib.seed_metric_registry(rows)
    return lib


def test_b2_one_named_expense_line_is_one_metric_through_real_detection(tmp_path):
    """Production recorded detected = ['Expenses as a % of Revenue', 'Sales and marketing expense'] for turn 260: the family parent matched
    on 'spend as a percent of revenue' beside the named line, so the turn took the several-metrics path and drew no chart."""
    from linklib import benchmark_prestep as bp, figures as fg
    lib = _registry_lib(tmp_path)
    d = bp._detect(lib, Q260, fg._load_metric_index(lib))
    assert d["terms"] == ["Sales and marketing expense"] and d["n_metrics"] == 1


def test_b2_family_parent_is_kept_when_no_single_line_is_named(tmp_path):
    from linklib import benchmark_prestep as bp, figures as fg
    lib = _registry_lib(tmp_path)
    d = bp._detect(lib, "What's typical spend as a percent of revenue for a $50M-$100M company?", fg._load_metric_index(lib))
    assert "Expenses as a % of Revenue" in d["metrics"]


def test_b2_turn_260_question_draws_the_sm_range_chart_end_to_end(monkeypatch, tmp_path):
    from linklib import agent
    lib = _registry_lib(tmp_path)
    _inject_rd(monkeypatch)
    _scripted(monkeypatch, "Median S&M spend runs about 34% to 41% of revenue.[1]\n\n{{table:spend}}", None)
    ans = agent.answer_question(lib, Q260, effort="standard", use_library=True, use_feed=False, use_web=False)
    assert not ans.failed, ans.error
    assert ":::chart" in ans.text, (ans.prestep.get("tables") or {}).get("chart_reason")
    chart = ans.text.split(":::chart\n", 1)[1].split("\n:::", 1)[0]
    assert "Benchmarkit" in chart and "(older edition)" in chart and "R&D" not in chart
    assert (ans.prestep.get("detected") or [])[:2] != ["Expenses as a % of Revenue", "Sales and marketing expense"]
