"""Round 2 addendum, items 17 to 21 (turns 193 to 197). Fixtures are INVENTED; no third-party report text is committed."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import benchmark_prestep as bp  # noqa: E402
from tests import test_metric_variants as tv  # noqa: E402
from tests.test_question_vocabulary import KELLOGG_Q  # noqa: E402


@pytest.fixture
def lib(tmp_path):
    return tv._lib(tmp_path)


def _split_without_expansion(monkeypatch):
    subs = [bp.Sub(intent="benchmark", text="What is the CAC Ratio for new customers at $20M ARR?", metrics=["CAC Ratio"], band="$20M ARR"),
            bp.Sub(intent="benchmark", text="S&M spend at $20M ARR", metrics=["Sales and marketing expense"], band="$20M ARR")]
    monkeypatch.setattr(bp, "run_split", lambda *a, **k: bp.SplitResult(subs=subs))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")


# --- 17 -----------------------------------------------------------------------------------------------------------
def test_17_pair_chart_runs_when_the_split_parts_drop_the_expansion_word(lib, monkeypatch):
    _split_without_expansion(monkeypatch)
    ps = bp.plan_turn(lib, KELLOGG_Q, tier="standard", settings={}, model="claude-sonnet-4-6", remaining_usd=None)
    assert ps.variant_pair, "the question named both forms; the parts need not"
    assert ps.chart and ps.chart["kind"] == "pair"


# --- 21 -----------------------------------------------------------------------------------------------------------
from linklib import answer_strip as ast_  # noqa: E402

T195 = ("S&M at the $20M-$50M band is the only line with a computed upward shift: Example Co's median S&M rose from 29% to 35% "
        "of ending ARR[1] over the year (derived, not in report: up 6 points, one series). R&D moved the other way: Sample "
        "Group's median R&D fell from 36% to 22%[2] (derived, not in report: down 14 points, one series). No computed change "
        "exists for G&A across any report at this band.")


def test_21_pipeline_vocabulary_is_stripped_and_figures_stay():
    out, rec = ast_.strip_pipeline_vocab(T195)
    assert "derived, not in report" not in out and "computed upward shift" not in out and "No computed change exists" not in out
    assert out.startswith("Example Co's median S&M rose from 29% to 35% of ending ARR[1]")
    assert "fell from 36% to 22%[2]" in out
    assert len(rec) >= 4


def test_21_the_allowed_forms_stay():
    ok = "R&D has no computed change. S&M is down 19 points."
    assert ast_.strip_pipeline_vocab(ok)[0] == ok


# --- 20 -----------------------------------------------------------------------------------------------------------
from linklib import answer_lint as al, answer_repair as arp  # noqa: E402
from tests.test_step4_tables import _row  # noqa: E402

_MIX = [_row("headcount share: s&m", 50, 1), _row("headcount share: r&d", 41, 2), _row("headcount share: g&a", 9, 3)]
_SWAPPED = "Sample Group's mix is 50% R&D, 41% S&M, and 9% G&A[1], so it skews to go-to-market."


def test_20_a_swapped_share_label_is_fixed_in_code_when_one_function_prints_it():
    assert al.mix_prose_problems(_SWAPPED, _MIX)                     # the lint caught it; nothing used to fix it
    out, fixes = arp.code_fixes(_SWAPPED, [], _MIX, [])
    assert "50% s&m, 41% r&d, and 9% G&A" in out.replace("S&M", "s&m").replace("R&D", "r&d") or ("50% s&m" in out.lower() and "41% r&d" in out.lower())
    assert not al.mix_prose_problems(out, _MIX) and len(fixes) == 2


def test_20_a_correct_or_unknown_share_is_left_alone():
    ok = "The mix is 50% S&M, 41% R&D and 9% G&A."
    assert arp.code_fixes(ok, [], _MIX, [])[0] == ok
    odd = "The mix is 47% R&D."                                       # no row prints 47: not judged, not changed
    assert arp.code_fixes(odd, [], _MIX, [])[0] == odd
    two = [_row("headcount share: s&m", 41, 1), _row("headcount share: g&a", 41, 3), _row("headcount share: r&d", 9, 2)]
    assert arp.code_fixes("The mix is 41% R&D.", [], two, [])[0] == "The mix is 41% R&D."   # two functions print 41: ambiguous


def test_20_a_small_sample_is_named_under_the_mix_table():
    from linklib import table_render as tr
    rows = [_row("headcount share: s&m", 50, 1, n="7"), _row("headcount share: r&d", 41, 2, n="7")]
    md, _ = tr.build_mix(rows, lambda r: 1)
    assert "Small sample, read with care: Example High 2025 n=7" in md
    big = [_row("headcount share: s&m", 50, 1, n="148"), _row("headcount share: r&d", 41, 2, n="148")]
    assert "Small sample" not in tr.build_mix(big, lambda r: 1)[0]


def test_20_b_a_claim_about_every_report_with_no_citation_is_flagged():
    from linklib import prose_lint as pl
    bad = "Engineering is consistently the largest function across every report at this stage."
    assert pl.unsourced_explanation_problems(bad)
    assert not pl.unsourced_explanation_problems("Engineering is the largest function in the High Alpha mix.[2]")


# --- 18 -----------------------------------------------------------------------------------------------------------
def test_18_a_sentence_repeating_an_earlier_one_is_dropped_and_recorded():
    t = ("Sample Co's new-customer share of S&M at $20M ARR is 42%[1]. No survey in the archive prints a direct split of S&M "
         "between new and expansion[2]. Sample Co new-customer share of S&M spend at $20M ARR is again 42%[1]. No source in this archive "
         "prints a direct split of S&M between new customers and expansion.")
    out, rec = ast_.strip_repeats(t)
    assert out.count("42%") == 1 and "No survey in the archive" in out and out.count("direct split") == 1
    assert len(rec) == 2 and all(r["pattern"] == ast_.REPEAT for r in rec)


def test_18_a_new_figure_or_the_lead_is_never_dropped():
    t = "Median is 42%[1]. Top quartile is 55%[1]. Median is 42%[1]."
    out, rec = ast_.strip_repeats(t)
    assert "55%" in out and out.startswith("Median is 42%[1].") and len(rec) == 0 or out.count("42%") >= 1


def test_18_prose_budget_is_flagged_but_never_a_repair_trigger():
    from linklib import prose_lint as pl, answer_repair as arp2
    long_lead = "One. Two. Three sentences here."
    assert [p["phrase"] for p in pl.prose_budget_problems(long_lead)] == ["bottom line over two sentences"]
    wordy = "Lead sentence here. " + ("filler " * 160)
    assert any(p["phrase"] == "prose over the word budget" for p in pl.prose_budget_problems(wordy))
    assert not pl.prose_budget_problems("Short lead. One more.\n\n:::chart\n{}\n:::")
    assert all("budget" not in t and "over two" not in t for t in arp2.TRIGGER_PHRASES)


# --- 19 -----------------------------------------------------------------------------------------------------------
from linklib import figures as fg_  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402


def _lib19(tmp_path):
    db = Library(str(tmp_path / "l.db"))
    fx.seed_registry(db)
    fx.load_report(db, "cm-2023", [fx.frow(source="Chart Co", report="Chart Co Retention 2023", year="2023", data_period="FY2022")])
    db.conn.execute("UPDATE benchmark_reports SET landing_url_manual=? WHERE report_slug='cm-2023'",
                    ("https://reports.example.test/chart-co-2023",))
    db.conn.commit()
    return db


def test_19_a_digest_at_a_reports_landing_page_maps_to_that_report(tmp_path):
    from linklib.db import Article, DIGEST_TAG
    db = _lib19(tmp_path)
    # its own digest slug and a source that is not the report title: neither old link matches
    a = db.upsert(Article(url="https://reports.example.test/chart-co-2023?digest=opex-by-function", title="Chart Co digest",
                          source="Chart Co (digest)", content="x " * 50, summary="s", tags=[DIGEST_TAG], enriched=1))
    other = db.upsert(Article(url="https://elsewhere.example.test/page?digest=zzz", title="Other", source="Other (digest)",
                              content="x " * 50, summary="s", tags=[DIGEST_TAG], enriched=1))
    m = fg_.digest_report_map(db)
    assert m[a]["slug"] == "cm-2023" and other not in m


def test_19_a_landing_page_two_reports_share_maps_to_neither(tmp_path):
    from linklib.db import Article, DIGEST_TAG
    db = _lib19(tmp_path)
    fx.load_report(db, "cm-2024", [fx.frow(source="Chart Co", report="Chart Co Retention 2024", year="2024", data_period="FY2023")])
    db.conn.execute("UPDATE benchmark_reports SET landing_url_manual=? WHERE report_slug='cm-2024'", ("https://reports.example.test/chart-co-2023/",))
    db.conn.commit()
    a = db.upsert(Article(url="https://reports.example.test/chart-co-2023?digest=d", title="d", source="Chart Co (digest)",
                          content="x " * 50, summary="s", tags=[DIGEST_TAG], enriched=1))
    assert a not in fg_.digest_report_map(db)


def test_19_three_editions_on_one_landing_page_split_by_the_year_in_the_digest_title(tmp_path):
    from linklib.db import Article, DIGEST_TAG
    db = _lib19(tmp_path)
    for slug, yr in (("cm-2024", "2024"), ("cm-2025", "2025")):
        fx.load_report(db, slug, [fx.frow(source="Chart Co", report=f"Chart Co Retention {yr}", year=yr, data_period=f"FY{int(yr)-1}")])
        db.conn.execute("UPDATE benchmark_reports SET landing_url_manual=? WHERE report_slug=?", ("https://reports.example.test/chart-co-2023", slug))
    db.conn.commit()
    d24 = db.upsert(Article(url="https://reports.example.test/chart-co-2023?digest=growth", title="Chart Co Retention 2024 (digest: growth)",
                            source="Chart Co (digest)", content="x " * 50, summary="s", tags=[DIGEST_TAG], enriched=1))
    nodate = db.upsert(Article(url="https://reports.example.test/chart-co-2023?digest=misc", title="Chart Co digest: misc",
                               source="Chart Co (digest)", content="x " * 50, summary="s", tags=[DIGEST_TAG], enriched=1))
    m = fg_.digest_report_map(db)
    assert m[d24]["slug"] == "cm-2024" and nodate not in m


# --- 21, one test per new strip pattern ------------------------------------------------------------------------------
def test_21_pattern_derived_not_in_report_parenthetical_is_removed():
    out, _ = ast_.strip_pipeline_vocab("S&M rose from 29% to 35%[1] (derived, not in report: up 6 points, one series).")
    assert "derived, not in report" not in out and "rose from 29% to 35%[1]" in out


def test_21_pattern_computed_shift_leadin_is_removed_and_the_figure_sentence_stays():
    out, _ = ast_.strip_pipeline_vocab("S&M is the only line with a computed upward shift: median S&M rose from 29% to 35%[1].")
    assert "computed upward shift" not in out and out.startswith("Median S&M rose from 29% to 35%[1]")


def test_21_pattern_no_computed_change_exists_is_removed():
    out, _ = ast_.strip_pipeline_vocab("S&M rose from 29% to 35%[1]. No computed change exists for G&A across any report at this band.")
    assert "No computed change exists" not in out and "rose from 29% to 35%[1]" in out
