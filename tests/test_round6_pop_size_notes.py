"""Round 6, B4 (2026-12-14): a group comparison names each group's printed n on its bar, gives the report's own median company
size for every charted group in one cited line, and says plainly when a group is small (n under 10). Nothing is computed.
Fixtures are INVENTED, shaped like KeyBanc 2026's ownership rows (VC, Bootstrapped, PE / Control)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import figures_fixtures as fx  # noqa: E402
from linklib import answer_shape as ash, benchmark_prestep as bp, figures as fg, standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402

SL = ("dimension\traw_name\tstd_value\tstatus\nownership_detail\tVC\tvc\tsafe\nownership_detail\tPE / Control\tpe\tsafe\n"
      "ownership\tBootstrapped\tbootstrapped\tsafe\n")
S = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}
K = "KeyBanc AI Software 2026"
Q = "What's typical ARR growth for bootstrapped vs VC-backed vs PE-backed SaaS companies?"


def _g(seg, v, n, metric="ARR growth", unit="percent", den="percent of prior-year ARR", stat="median"):
    return fx.frow(source="KeyBanc", report=K, year="2026", data_period="2025A", basis="none", band="", segment=seg,
                   metric=metric, denominator=den, value=v, unit=unit, statistic=stat, n=n)


def build(tmp_path, size=True, ns=("30", "41", "8")):
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv("canonical_metric\tcard_url\tcontains\nARR Growth\thttps://c.test/g\tContains: arr growth, growth rate\n")
    lib.seed_metric_registry(reg)
    r, _e = ss.parse_slice_tsv(SL)
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    rows = [_g("VC", "25", ns[0]), _g("Bootstrapped", "24", ns[1]), _g("PE / Control", "7", ns[2])]
    if size:
        rows += [_g("VC", "19", ns[0], metric="ARR", unit="$M", den="", stat="median"),
                 _g("Bootstrapped", "24", ns[1], metric="ARR", unit="$M", den="", stat="median"),
                 _g("PE / Control", "71", ns[2], metric="ARR", unit="$M", den="", stat="median")]
    fx.load_report(lib, "kbcm-2026", rows)
    return lib


def _nosplit():
    raise RuntimeError("no splitter in tests")


def plan(lib, q=Q):
    return bp.plan_turn(lib, q, tier="standard", settings=S, model="claude-sonnet-4-6", remaining_usd=None, client_factory=_nosplit)


def _names(ps):
    return [d["name"] for r in ps.chart["rows"] for d in r["dots"]]


def _md(ps):
    cite = lambda row: 1
    return ash.pop_notes_mod.render(ps.pop_notes, cite, ps.table_rows)


def test_each_bar_label_carries_the_groups_printed_n(tmp_path):
    ps = plan(build(tmp_path))
    assert ps.chart["kind"] == "pop"
    assert set(_names(ps)) == {"VC (n=30)", "Bootstrapped (n=41)", "PE / Control (n=8)"}


def test_a_report_with_no_n_gets_plain_labels_and_no_small_group_line(tmp_path):
    ps = plan(build(tmp_path, ns=("", "", "")))
    assert set(_names(ps)) == {"VC", "Bootstrapped", "PE / Control"}
    assert not any(n["small"] for n in ps.pop_notes)


def test_one_cited_line_gives_the_reports_own_median_size_for_every_group(tmp_path):
    ps = plan(build(tmp_path))
    md = _md(ps)
    assert "Median ARR in this report: Bootstrapped $24M, VC $19M, PE / Control $71M.[1]" in md


def test_a_group_under_ten_gets_one_plain_sentence(tmp_path):
    md = _md(plan(build(tmp_path)))
    assert "PE / Control is a small group in this report (n=8).[1]" in md
    assert "VC is a small group" not in md and "Bootstrapped is a small group" not in md


def test_a_range_n_uses_its_lower_bound(tmp_path):
    md = _md(plan(build(tmp_path, ns=("30", "41", "7-9"))))
    assert "small group in this report (n=7-9)" in md


def test_no_size_line_when_the_report_does_not_print_size_for_every_group(tmp_path):
    ps = plan(build(tmp_path, size=False))
    md = _md(ps)
    assert "Median ARR" not in md and "small group" in md


def test_nothing_is_computed_no_adjusted_figure_no_cause(tmp_path):
    md = _md(plan(build(tmp_path))).lower()
    for w in ("adjust", "because", "ratio", "per dollar", "explain", "larger companies"):
        assert w not in md


def test_the_notes_are_placed_in_see_the_numbers_in_the_final_answer(tmp_path):
    """Round 20 (2026-12-28): they were plain paragraphs under the chart, which the code lead's context filter read as model prose and
    dropped (turns 354, 357, 367, 370). Code wrote them, so they print inside "See the numbers"."""
    ps = plan(build(tmp_path))
    ps.see_clauses = []
    text, _ = ash.assemble_chart_answer("Bootstrapped 24% and VC 25% [1].", ps, [], lambda row: 1)
    i_chart, i_note, i_see = text.index(":::chart"), text.index("Median ARR in this report"), text.index("::: See the numbers")
    assert i_chart < i_see < i_note < text.index("\n:::", i_see)


# --- size-row units as stored in production (read through the MCP on 2026-12-14) ---------------------------------------------

def test_money_text_reads_both_stored_unit_shapes():
    from linklib.pop_notes import money_text
    assert money_text({"value_num": 71.0, "unit": "$M"}) == "$71M"              # KeyBanc 2026: unit "$M", value 71
    assert money_text({"value_num": 19.0, "unit": "$M"}) == "$19M"
    assert money_text({"value_num": 34000000.0, "unit": "$"}) == "$34M"        # KeyBanc 2023 to 2025: plain dollars
    assert money_text({"value_num": 24500000.0, "unit": "$"}) == "$24.5M"
    assert money_text({"value_num": 71.0, "unit": "percent"}) == ""            # not money: never read as a size


def test_a_report_storing_plain_dollars_renders_the_same_line(tmp_path):
    lib = build(tmp_path, size=False)
    rows = [_g("VC", "19000000", "30", metric="ARR", unit="$", den="", stat="median"),
            _g("Bootstrapped", "24000000", "41", metric="ARR", unit="$", den="", stat="median"),
            _g("PE / Control", "71000000", "8", metric="ARR", unit="$", den="", stat="median")]
    base = [_g("VC", "25", "30"), _g("Bootstrapped", "24", "41"), _g("PE / Control", "7", "8")]
    lib.close()
    lib = Library(str(tmp_path / "u.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv("canonical_metric\tcard_url\tcontains\nARR Growth\thttps://c.test/g\tContains: arr growth, growth rate\n")
    lib.seed_metric_registry(reg)
    r, _e = ss.parse_slice_tsv(SL)
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    fx.load_report(lib, "kbcm-2025", base + rows)
    assert "Median ARR in this report: Bootstrapped $24M, VC $19M, PE / Control $71M." in _md(plan(lib))
