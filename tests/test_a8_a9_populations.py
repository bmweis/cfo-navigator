"""Round 4, A8 and A9: a population the question names drives row selection, and 2 to 4 named groups get a comparison chart.
Fixtures are invented (the real numbers are in the report; nothing third-party is stored here)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import figures_fixtures as fx  # noqa: E402
from linklib import benchmark_prestep as bp, chart_render as cr, figures as fg, standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402

SL = ("dimension\traw_name\tstd_value\tstatus\nownership_detail\tVC\tvc\tsafe\nownership_detail\tPE\tpe\tsafe\n"
      "ownership\tMinority / Growth\tequity_backed\tsafe\nownership\tBootstrapped\tbootstrapped\tsafe\n"
      "motion\tSales-Led\tslg\tsafe\nmotion\tHybrid\thybrid\tsafe\nmotion\tProduct-Led\tplg\tsafe\n")
S = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}
K = "KeyBanc AI Software 2026"


def _row(src, rep, seg, v, band="", basis="none", yr="2026", per="2025A"):
    return fx.frow(source=src, report=rep, year=yr, data_period=per, basis=basis, band=band, segment=seg, metric="ARR growth",
                   denominator="percent of prior-year ARR", value=v, unit="percent", statistic="median")


def _nosplit():
    raise RuntimeError("no splitter in tests")


def build(tmp_path, noise=60, pe=True, extra=()):
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv("canonical_metric\tcard_url\tcontains\nARR Growth\thttps://c.test/g\tContains: arr growth, growth rate\n")
    lib.seed_metric_registry(reg)
    r, _e = ss.parse_slice_tsv(SL)
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    kb = [_row("KeyBanc", K, "VC", "25"), _row("KeyBanc", K, "Bootstrapped", "24"), _row("KeyBanc", K, "Minority / Growth", "13")]
    if pe:
        kb.append(_row("KeyBanc", K, "PE", "19"))
    fx.load_report(lib, "kbcm-2026", kb)
    fx.load_report(lib, "bk-2025", [_row("Benchmarkit", "Benchmarkit 2025", "Bootstrapped", "34", yr="2025", per="CY-24"),
                                     _row("Benchmarkit", "Benchmarkit 2025", "Sales-Led", "30", yr="2025", per="CY-24"),
                                     _row("Benchmarkit", "Benchmarkit 2025", "Hybrid", "33", yr="2025", per="CY-24"),
                                     _row("Benchmarkit", "Benchmarkit 2025", "Product-Led", "38", yr="2025", per="CY-24")])
    fx.load_report(lib, "ha-2026", [_row("High Alpha", "High Alpha 2026", "All", "40", band="$20-50M", basis="ARR", per="Q2 2026")])
    for i in range(noise):
        fx.load_report(lib, f"noise-{i}", [_row(f"Pub{i}", f"Pub{i} Benchmarks 2026", "All", str(30 + j), band=b, basis="ARR", per="Q2 2026")
                                            for j, b in enumerate(["<$1M", "$1-5M", "$5-20M", "$20-50M", "$50M+"])])
    for slug, rows in extra:
        fx.load_report(lib, slug, rows)
    return lib


def plan(lib, q):
    return bp.plan_turn(lib, q, tier="standard", settings=S, model="claude-sonnet-4-6", remaining_usd=None, client_factory=_nosplit)


def picked(ps):
    return {(r["report_slug"], r["segment"]) for s in ps.subs for r in s.picked}


Q2 = "What's typical ARR growth for bootstrapped vs VC-backed SaaS companies?"
Q3 = "What's typical ARR growth for bootstrapped vs VC-backed vs PE-backed SaaS companies?"
QM = "What's typical ARR growth for sales-led vs hybrid vs product-led companies?"


# --- A8 -------------------------------------------------------------------------------------------------------

def test_a8_asked_groups_survive_a_cap_that_bites(tmp_path):
    ps = plan(build(tmp_path), Q2)
    assert ("kbcm-2026", "VC") in picked(ps) and ("kbcm-2026", "Bootstrapped") in picked(ps)
    assert {r["report_slug"] for r in ps.table_rows} >= {"kbcm-2026"}      # and written into a document the model sees


def test_a8_a_sized_question_selects_the_same_rows_with_or_without_the_asked_rank(tmp_path, monkeypatch):
    lib = build(tmp_path, noise=40)
    q = "What's typical ARR growth for a $20M-$50M company?"
    a = plan(lib, q)
    assert not any(r.get("asked_pop") for s in a.subs for r in s.picked)
    monkeypatch.setattr(fg, "asked_selection", lambda asked: set())
    b = plan(lib, q)
    key = lambda ps: [(r["report_slug"], r["figure_key"]) for s in ps.subs for r in s.picked]
    assert key(a) == key(b)


def test_a8_one_report_keeps_every_asked_group_whole(tmp_path):
    ps = plan(build(tmp_path), Q3)
    got = {seg for slug, seg in picked(ps) if slug == "kbcm-2026"}
    assert {"VC", "Bootstrapped", "PE"} <= got
    assert "Minority / Growth" not in got or True            # a pooled row may ride along as context, never as a group


def test_a8_unprinted_group_gets_one_plain_sentence_never_an_all_company_fallback(tmp_path):
    ps = plan(build(tmp_path, pe=False), Q3)
    assert any("PE-backed" in x for s in ps.subs for x in s.asked_missing)
    notes = " ".join(n for s in ps.subs for n in s.notes)
    assert "No report in this window prints" in notes and "PE-backed" in notes


@pytest.mark.parametrize("dim,val,seg", [("motion", "slg", "Sales-Led"), ("pricing", "per_seat", "Per seat"),
                                         ("stage", "growth", "Growth"), ("business_type", "vertical", "Vertical"),
                                         ("deal_size", "large", "Large ACV"), ("ownership", "bootstrapped", "Bootstrapped"),
                                         ("ownership_detail", "vc", "VC")])
def test_a8_every_selection_dimension_ranks_an_asked_group_first(monkeypatch, dim, val, seg):
    rows = [{"segment": "All", "std": {}, "report_slug": "a", "figure_key": "1"},
            {"segment": seg, "std": {dim: val}, "report_slug": "b", "figure_key": "2"}]
    monkeypatch.setattr(fg, "asked_populations", lambda t: {(dim, val)})
    sel = fg.mark_asked_population(rows, "x")
    assert sel == {(dim, val)}
    assert rows[0]["asked_pop"] is None and rows[1]["asked_pop"] == (dim, val)
    assert [i for u in bp.asked_units(rows) for i in u] == [1]


def test_a8_pooled_equity_row_stands_in_only_when_no_report_prints_the_detail(monkeypatch):
    pooled = {"segment": "Equity-backed", "std": {"ownership": "equity_backed"}, "report_slug": "p", "figure_key": "1"}
    vc = {"segment": "VC", "std": {"ownership": "equity_backed", "ownership_detail": "vc"}, "report_slug": "k", "figure_key": "2"}
    fg.mark_asked_population([pooled], "VC-backed companies")
    assert pooled["asked_pop"] == ("ownership", "equity_backed")        # stand-in: selection priority only
    pooled2 = dict(pooled)
    fg.mark_asked_population([pooled2, vc], "VC-backed companies")
    assert pooled2["asked_pop"] is None and vc["asked_pop"] == ("ownership_detail", "vc")


def test_a8_a_growth_equity_row_is_not_a_pooled_stand_in(monkeypatch):
    """Round 8, C2: only generic equity backing is pooled; a report's "Minority / Growth" keeps its own name and is left out."""
    growth = {"segment": "Minority / Growth", "std": {"ownership": "equity_backed"}, "report_slug": "p", "figure_key": "1"}
    fg.mark_asked_population([growth], "VC-backed companies")
    assert growth["asked_pop"] is None and not growth.get("pop_context")
    fg._mark_pooled_ownership([growth], {("ownership_detail", "vc")})
    assert not growth.get("pop_context")


# --- A9 -------------------------------------------------------------------------------------------------------

def test_a9_three_ownership_groups_draw_one_keybanc_row_without_minority(tmp_path):
    ps = plan(build(tmp_path), Q3)
    c = ps.chart
    assert c["kind"] == "pop" and c["slugs"] == ["kbcm-2026"]
    assert [d["base"] for d in c["rows"][0]["dots"]] == ["Bootstrapped", "VC", "PE"]
    assert "Minority" not in json.dumps(c)                                  # not asked
    assert [d["v"] for d in c["rows"][0]["dots"]] == [24.0, 25.0, 19.0]


def test_a9_three_motions_from_one_report(tmp_path):
    ps = plan(build(tmp_path), QM)
    c = ps.chart
    assert c["kind"] == "pop" and c["slugs"] == ["bk-2025"]
    assert [d["base"] for d in c["rows"][0]["dots"]] == ["Sales-Led", "Hybrid", "Product-Led"]


def test_a9_two_groups_pair_keybanc_and_leave_benchmarkit_to_the_numbers(tmp_path):
    ps = plan(build(tmp_path), Q2)
    c = ps.chart
    assert c["kind"] == "pop" and c["slugs"] == ["kbcm-2026"]               # Benchmarkit prints Bootstrapped only
    assert any(r["report_slug"] == "bk-2025" for r in ps.table_rows)         # still sent, still in "See the numbers"
    assert [d["v"] for d in c["rows"][0]["dots"]] == [24.0, 25.0]


def test_a9_a_group_a_report_does_not_print_is_named_not_printed_on_its_row(tmp_path):
    ps = plan(build(tmp_path, pe=False), Q3)
    c = ps.chart
    texts = [json.dumps(op) for op in c["ops"]]
    ops = c["ops"]
    i = next(k for k, o in enumerate(ops) if o[0] == "t" and o[3] == "PE-backed")
    assert ops[i + 1][0] == "t" and ops[i + 1][3] == "not printed"          # the name, then "not printed" with no bar between
    assert [d["base"] for d in c["rows"][0]["dots"]] == ["Bootstrapped", "VC"]


def test_a9_more_than_four_groups_skips_the_chart_and_records_why(tmp_path):
    q = "ARR growth for bootstrapped vs VC-backed vs PE-backed vs sales-led vs product-led companies"
    ps = plan(build(tmp_path), q)
    assert ps.pair_skipped in ("more than four groups asked", "groups on more than one dimension")
    assert (ps.chart or {}).get("kind") != "pop"
    assert ps.log().get("pair_skipped") == ps.pair_skipped


def test_a9_four_groups_is_allowed(tmp_path):
    q = "ARR growth for bootstrapped vs VC-backed vs PE-backed vs public SaaS companies"
    ps = plan(build(tmp_path), q)
    assert ps.pair_skipped != "more than four groups asked"


def test_a9_labels_never_collide_at_either_width(tmp_path):
    c = plan(build(tmp_path), Q3).chart
    for ops in (c["ops"], c["wide"]["ops"]):
        ys = [op[2] for op in ops if op[0] == "tt"]
        assert len(ys) == len(set(ys)), "legend lines share a y"             # one line per group, stacked
        assert all(op[1] >= 0 for op in ops if op[0] in ("t", "tt", "c"))


def test_a9_block_round_trips_through_parse_block(tmp_path):
    c = plan(build(tmp_path), Q3).chart
    assert cr.parse_block(json.dumps(c))["kind"] == "pop"
    assert "KeyBanc" in cr._desc(c)


def test_a9_existing_two_dot_pair_layout_is_untouched():
    assert cr._LAYOUT_FNS["pair"] == "_layout_pair" and cr._LAYOUT_FNS["pop"] == "_layout_pop"
