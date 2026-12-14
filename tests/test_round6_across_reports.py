"""Round 6, B5 (2026-12-14): a group comparison may add ONE block of bars from other reports, labelled as different surveys,
when no single report prints every asked group (gap) or a charted group is thin (n under 10) and another report prints it with
a per-group n of 30 or more (thin). The same-report blocks stay first and unchanged. Fixtures are INVENTED, shaped like KeyBanc
2026 (VC, Bootstrapped, PE / Control) and a second survey."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import figures_fixtures as fx  # noqa: E402
from linklib import benchmark_prestep as bp, chart_render as cr, figures as fg, prose_lint as pl, standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402

SL = ("dimension\traw_name\tstd_value\tstatus\nownership_detail\tVC\tvc\tsafe\nownership_detail\tPE / Control\tpe\tsafe\n"
      "ownership_detail\tPE\tpe\tsafe\nownership\tBootstrapped\tbootstrapped\tsafe\n"
      "ownership_detail\tVenture Capital\tvc\tsafe\nownership_detail\tPrivate Equity\tpe\tsafe\n")
S = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}
Q = "What's typical ARR growth for bootstrapped vs VC-backed vs PE-backed SaaS companies?"


def _g(src, rep, yr, per, seg, v, n, den="percent of prior-year ARR"):
    return fx.frow(source=src, report=rep, year=yr, data_period=per, basis="none", band="", segment=seg, metric="ARR growth",
                   denominator=den, value=v, unit="percent", statistic="median", n=n)


def build(tmp_path, kb, other):
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv("canonical_metric\tcard_url\tcontains\nARR Growth\thttps://c.test/g\tContains: arr growth, growth rate\n")
    lib.seed_metric_registry(reg)
    r, _e = ss.parse_slice_tsv(SL)
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    fx.load_report(lib, "kbcm-2026", kb)
    if other:
        fx.load_report(lib, "bk-2025", other)
    return lib


KB = lambda: [_g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "VC", "25", "30"),
              _g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "Bootstrapped", "24", "41"),
              _g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "PE / Control", "7", "8")]
BK = lambda n, den="percent of prior-year ARR": [_g("Benchmarkit", "Benchmarkit 2025", "2025", "CY-24", "PE", "19", n, den=den)]


def _nosplit():
    raise RuntimeError("no splitter in tests")


def plan(lib):
    return bp.plan_turn(lib, Q, tier="standard", settings=S, model="claude-sonnet-4-6", remaining_usd=None, client_factory=_nosplit)


def test_a_thin_group_gets_a_labelled_bar_from_a_report_with_a_per_group_n_of_30_or_more(tmp_path):
    c = plan(build(tmp_path, KB(), BK("45"))).chart
    assert c["kind"] == "pop" and c["slugs"][0] == "kbcm-2026" and "bk-2025" in c["slugs"]
    (b,) = c["across"]["bars"]
    assert b["base"] == "PE" and b["v"] == 19 and b["why"] == "thin"
    assert "Benchmarkit" in b["label"] and "CY-24" in b["label"] and "n=45" in b["label"]
    assert c["across"]["label"] == cr.ACROSS_HEADING
    assert [r["slug"] for r in c["rows"]] == ["kbcm-2026"]                       # the same-report block is unchanged
    texts = [o[3] for o in c["ops"] if o[0] == "t"]
    assert cr.ACROSS_HEADING.split(":")[0] in " ".join(texts) and any("n=45" in t for t in texts)
    assert "different surveys" in c["key"] and "Same report only" not in c["key"]


def test_the_across_bars_share_the_one_zero_and_scale(tmp_path):
    c = plan(build(tmp_path, KB(), BK("45"))).chart
    rects = [o for o in c["ops"] if o[0] == "r"]
    assert len(rects) == 4 and len({o[1] for o in rects}) == 1
    assert len({round(o[3] / v, 2) for o, v in zip(rects, (24, 25, 7, 19))}) == 1


def test_no_across_block_when_the_other_reports_n_is_under_30(tmp_path):
    c = plan(build(tmp_path, KB(), BK("20"))).chart
    assert "across" not in c and "Same report only" in c["key"]


def test_a_total_respondent_count_is_not_a_per_group_n(tmp_path):
    # every group of the second report carries one identical n: that is the chart's total, so it cannot qualify
    other = [_g("Benchmarkit", "Benchmarkit 2025", "2025", "CY-24", "PE", "19", "149"),
             _g("Benchmarkit", "Benchmarkit 2025", "2025", "CY-24", "Bootstrapped", "30", "149")]
    c = plan(build(tmp_path, KB(), other)).chart
    assert not [b for b in (c.get("across") or {}).get("bars", []) if b["why"] == "thin"]


def test_a_gap_group_is_drawn_from_the_best_other_report_even_with_a_small_n(tmp_path):
    kb = KB()[:2]                                                                   # KeyBanc prints VC and Bootstrapped only
    c = plan(build(tmp_path, kb, BK("12"))).chart
    (b,) = c["across"]["bars"]
    assert b["base"] == "PE" and b["why"] == "gap" and "n=12" in b["label"]


def test_an_ineligible_other_report_adds_nothing(tmp_path):
    c = plan(build(tmp_path, KB(), BK("45", den="percent of revenue"))).chart       # a different denominator group
    assert "across" not in c


def test_no_across_block_when_every_group_is_printed_with_a_n_of_10_or_more(tmp_path):
    kb = KB()
    kb[2] = _g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "PE / Control", "7", "25")
    c = plan(build(tmp_path, kb, BK("45"))).chart
    assert "across" not in c


def test_the_prose_lint_flags_two_reports_set_side_by_side_without_saying_so():
    flagged = pl.cross_report_problems("PE grows 7% [1] and 19% [2] in these data.", {1, 2})
    assert flagged and flagged[0]["phrase"] == "figures from two reports without saying so"
    assert not pl.cross_report_problems("Across reports, PE is 7% [1] and 19% [2].", {1, 2})
    assert not pl.cross_report_problems("KeyBanc has PE at 7% [1] and Benchmarkit has 19% [2].", {1, 2})
    assert not pl.cross_report_problems("PE grows 7% [1] and VC 25% [1].", {1, 2})


def test_the_plan_tells_the_model_how_to_write_about_the_across_block(tmp_path):
    ps = plan(build(tmp_path, KB(), BK("45")))
    assert "Across reports" in ps.plan_text and "never write a difference" in ps.plan_text.lower().replace("never write a", "never write a")


# --- how n is stored in production (read through the MCP on 2026-12-14; fixtures invented in the same shapes) -----------------

def _bk_total(slug, rep, yr, per, n):
    """Benchmarkit 2025 shape: one chart total (n=149) on every ownership row."""
    return [_g("Benchmarkit", rep, yr, per, seg, v, n) for seg, v in (("Bootstrapped", "30"), ("Venture Capital", "28"), ("Private Equity", "19"))]


def test_a_chart_total_on_every_row_is_never_a_per_group_n_benchmarkit_2025_shape(tmp_path):
    kb = [_g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "VC", "25", "20-28"),
          _g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "Bootstrapped", "24", "7-9"),
          _g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "PE / Control", "7", "8")]
    c = plan(build(tmp_path, kb, _bk_total("bk-2025", "Benchmarkit 2025", "2025", "CY-24", "149"))).chart
    assert not [b for b in (c.get("across") or {}).get("bars", []) if b["why"] == "thin"]      # 149 is a total, so 149 >= 30 does not count


def test_keybanc_2024_total_shape_n53_on_every_row_is_a_total_too(tmp_path):
    kb = [_g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "VC", "25", "20-28"),
          _g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "Bootstrapped", "24", "7-9"),
          _g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "PE / Control", "7", "8")]
    other = [_g("KeyBanc", "KeyBanc 2024", "2024", "2023", seg, v, "53") for seg, v in (("Bootstrapped", "20"), ("VC", "22"), ("PE", "18"))]
    c = plan(build(tmp_path, kb, other)).chart
    assert not [b for b in (c.get("across") or {}).get("bars", []) if b["why"] == "thin"]


def test_keybanc_2026_per_group_ranges_are_per_group_n_and_the_lower_bound_decides():
    per = {0: {"n": "20-28"}, 1: {"n": "7-9"}, 2: {"n": "8"}}
    assert cr._cell_n(per) == {0: 20, 1: 7, 2: 8}
    assert [gi for gi, n in cr._cell_n(per).items() if n < cr.THIN_N] == [1, 2]


def test_a_per_group_report_with_n_30_plus_does_qualify_for_the_thin_group(tmp_path):
    kb = [_g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "VC", "25", "20-28"),
          _g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "Bootstrapped", "24", "7-9"),
          _g("KeyBanc", "KeyBanc AI Software 2026", "2026", "2025A", "PE / Control", "7", "8")]
    other = [_g("Benchmarkit", "Benchmarkit 2025", "2025", "CY-24", "PE", "19", "45")]
    c = plan(build(tmp_path, kb, other)).chart
    assert [b["base"] for b in c["across"]["bars"]] == ["PE"] and c["across"]["bars"][0]["why"] == "thin"
