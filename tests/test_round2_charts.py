"""Round 2 chart polish (2026-12-10): E1 label placement, E2 lone figures, E3 two layouts and titles, E4 change between
editions (label sides, change line, band filter), E8 pair labels, E10 shift chart populations. Invented data."""
import re

import pytest

from linklib import chart_render as cr
from tests.test_answer_redesign import _ai, _narrow, NRR, row
from tests.test_charts_everywhere import R, _range, cac


def _texts(svg):
    return re.findall(r'<text x="([\d.]+)" y="([\d.]+)" text-anchor="(\w+)" font-size="(\d+)"[^>]*>([^<]*)</text>', svg)


# --- E1: typical above its dot, ends below, never a new line ---------------------------------------------------------

def test_the_typical_label_is_above_its_dot_and_the_end_labels_are_below_on_one_line():
    spec = _range([R("High Alpha · Q2 2026", 21, 11, 8, hl=True)], direction="lower", unit=" mo")
    dot = next(o for o in spec["ops"] if o[0] == "c")
    texts = {o[3]: o for o in spec["ops"] if o[0] == "t" and o[3] in ("11 mo", "8 mo", "21 mo")}
    assert texts["11 mo"][2] < dot[2]                                   # the median label sits above the dot line
    assert texts["8 mo"][2] > dot[2] and texts["21 mo"][2] == texts["8 mo"][2]       # both ends below, on the same line


def test_two_end_labels_that_would_collide_are_nudged_sideways_not_moved_to_a_new_line():
    spec = _range([R("a", 30, 31, 32)], unit="%")
    ends = [o for o in spec["ops"] if o[0] == "t" and o[3] in ("30%", "32%")]
    assert len(ends) == 2 and ends[0][2] == ends[1][2]
    lo, hi = sorted(ends, key=lambda o: o[1])
    assert hi[1] - lo[1] >= (cr.tw("30%", 11) + cr.tw("32%", 11)) / 2          # no overlap
    assert spec["h"] == 68


# --- E2: lone figures -------------------------------------------------------------------------------------------------

def test_a_lone_good_end_names_its_level_and_statistic_and_never_says_good_end():
    rows = cac("ha", "High Alpha", "Q2 2026", 8, 11, 21) + cac("em", "Emergence", "CY-24", None, None, 12, stats=("p25", "median", "top_quartile"))
    spec = cr.range_spec(rows, "$20-50M")
    em = next(r for r in spec["rows"] if r["label"].startswith("Emergence"))
    assert em["lone_label"] == "Good (top quartile)"
    texts = [o[3] for o in spec["ops"] if o[0] == "t"]
    assert "12 mo · Good (top quartile)" in texts and not any("good end" in t for t in texts)
    assert "An open dot is a single printed figure, not a median." in spec["key"]


def test_the_key_names_only_what_applies_to_the_chart_in_hand():
    rows = cac("ha", "High Alpha", "Q2 2026", 8, 11, 21) + cac("mm", "Mostly Metrics", "May 2026", 21, 30, 40, band="$20-50M")
    spec = cr.range_spec(rows, "$20-50M")
    assert "open dot" not in spec["key"].lower() and "Each section" not in spec["key"] and "Navy:" not in spec["key"]


def test_the_key_explains_navy_and_grey_when_both_appear():
    rows = cac("ha", "High Alpha", "Q2 2026", 8, 11, 21) + cac("ic", "ICONIQ", "2026", 9, 12, 18, band="<$100M")
    spec = cr.range_spec(rows, "$20-50M")
    assert [bool(r.get("hl")) for r in spec["rows"]] == [True, False]
    assert "Navy: your band or a band inside it. Grey: a nearby or wider band." in spec["key"]


# --- E3: two layouts, title and subtitle, one separator ---------------------------------------------------------------

def test_every_chart_carries_a_wide_layout_and_both_are_in_the_markup():
    spec = _range([R("a · b · c", 21, 11, 8, hl=True)], direction="lower", unit=" mo")
    assert spec["wide"]["w"] == cr.WIDE_W == 660 and spec["wide"]["ops"]
    html = cr.chart_html(spec)
    assert '<div class="ask-chart-n">' in html and '<div class="ask-chart-w">' in html
    assert "min-width:481px" in cr.CSS


def test_the_wide_layout_never_draws_text_under_11px_and_puts_the_row_label_in_a_left_column():
    spec = _range([R("Mostly Metrics · LTM May 2026 · $25-50M", 104, 37, 31, hl=True)], direction="lower", unit=" mo")
    wide = spec["wide"]["ops"]
    assert all(o[4] >= 11 for o in wide if o[0] == "t")
    label = next(o for o in wide if o[0] == "t" and o[3].startswith("Mostly Metrics"))
    dot = next(o for o in wide if o[0] == "c")
    assert label[1] == 0.0 and label[2] == pytest.approx(dot[2] + 4) and dot[1] > cr.LBL_W


def test_the_range_chart_has_a_title_and_a_subtitle():
    rows = cac("ha", "High Alpha", "Q2 2026", 8, 11, 21) + cac("mm", "Mostly Metrics", "May 2026", 21, 30, 40)
    spec = cr.range_spec(rows, "$20-50M")
    assert spec["title"] == "CAC payback at $20-50M" and spec["subtitle"]
    assert '<div class="ask-chart-sub">' in cr.chart_html(spec)


def test_row_labels_use_one_separator_and_no_stacked_parentheses():
    rows = cac("ic", "ICONIQ", "2026 (through Q2)", 9, 12, 18, band="<$100M") + cac("ha", "High Alpha", "Q2 2026", 8, 11, 21)
    spec = cr.range_spec(rows, "$20-50M")
    for r in spec["rows"]:
        assert ") (" not in r["label"] and r["label"].count("(") <= 1 + (1 if "(through" in r["label"] else 0)
    assert any(" · " in r["label"] for r in spec["rows"])


# --- E4: change between editions ---------------------------------------------------------------------------------------

def _shift(metric, band, a, b, pa, pb, who="Mostly Metrics", ai_role="", segment="private"):
    return {"metric": metric, "canonical": metric, "band": band, "segment": segment, "statistic": "median", "unit": "months", "kind": "relative",
            "short": who, "ai_role": ai_role, "size": abs(b - a) / a * 100, "delta": b - a,
            "from": {"report_slug": "x1", "source": who, "period": pa, "value": str(a)}, "to": {"report_slug": "x2", "source": who, "period": pb, "value": str(b)}}


def test_label_sides_follow_the_arrow_in_both_directions():
    left = cr.shift_spec([_shift("CAC payback", "$25-50M", 21, 37, "LTM, submitted July 2025", "LTM through May 2026")])
    right = cr.shift_spec([_shift("CAC payback", "$20-50M", 20, 11, "Q2 2025", "Q2 2026", who="High Alpha")])
    for spec, newer_left in ((left, True), (right, False)):
        ops = spec["ops"]
        open_dot = next(o for o in ops if o[0] == "c" and o[3] == 6)
        filled = next(o for o in ops if o[0] == "c" and o[3] == 7)
        texts = [o for o in ops if o[0] == "t" and re.match(r"\d+ mo$", o[3])]
        old_t, new_t = (next(t for t in texts if abs(t[1] - open_dot[1]) < 20), next(t for t in texts if abs(t[1] - filled[1]) < 20))
        # the older label is on the open dot's OUTER side (away from the filled dot), the newer on the filled dot's outer side
        assert (old_t[1] > open_dot[1]) == (filled[1] < open_dot[1]) and (new_t[1] < filled[1]) == (filled[1] < open_dot[1])


def test_a_change_line_under_each_row_gives_size_sense_and_time_in_words():
    spec = cr.shift_spec([_shift("CAC payback", "$25-50M", 21, 37, "LTM, submitted July 2025", "LTM through May 2026"),
                          _shift("CAC payback", "$20-50M", 20, 11, "Q2 2025", "Q2 2026", who="High Alpha")])
    changes = [r["change"] for r in spec["rows"]]
    assert changes == ["16 mo longer · worse · 1 year", "9 mo shorter · better · 1 year"]
    assert [o[3] for o in spec["ops"] if o[0] == "t" and "·" in o[3] and ("longer" in o[3] or "shorter" in o[3])] == changes
    assert "Each row has its own scale" in spec["key"]


def test_periods_use_one_short_form():
    assert cr.short_period("LTM through May 2026") == "LTM May 2026"
    assert cr.short_period("LTM, submitted July 2025") == "LTM Jul 2025"
    assert cr.short_period("2022", "CY-25") == "CY-22" and cr.short_period("Q2 2025") == "Q2 2025"


def test_row_labels_come_from_the_display_name_in_sentence_case_with_band_and_population():
    spec = cr.shift_spec([_shift("CAC Payback", "$25-50M", 21, 37, "Q2 2025", "Q2 2026")])
    assert spec["rows"][0]["label"] == "Mostly Metrics · median cac payback · $25-50M · private".replace("cac", "CAC")
    spec2 = cr.shift_spec([_shift("Total gross margin", "", 72, 76, "CY-24", "CY-25", who="Benchmarkit", segment="total population")])
    assert spec2["rows"][0]["label"] == "Benchmarkit · median total gross margin · all sizes"


def test_only_rows_for_the_asked_band_or_a_band_the_main_chart_draws_are_charted():
    rows = cac("ha", "High Alpha", "Q2 2026", 8, 11, 21) + cac("mm", "Mostly Metrics", "May 2026", 21, 30, 40, band="$25-50M")
    main = cr.range_spec(rows, "$20-50M")
    assert "$25-50M" in main["bands"]
    shifts = [_shift("CAC payback", "$25-50M", 21, 37, "Q2 2025", "Q2 2026"), _shift("CAC payback", "$50M+", 18, 39, "Q2 2025", "Q2 2026")]
    spec = cr.shift_spec(shifts, main=main, band="$20-50M")
    assert [r["band"] for r in spec["rows"]] == ["$25-50M"]          # the $50M+ row stays in "See the numbers"


# --- E10: the shift chart on an AI-spread turn -------------------------------------------------------------------------

def test_on_an_ai_spread_turn_only_ai_split_shifts_are_charted():
    main = cr.ai_spec(NRR)
    assert main["kind"] == "pair"
    shifts = [_shift("CAC payback", "$20-50M", 20, 11, "Q2 2025", "Q2 2026"), _shift("CAC payback", "$50M+", 18, 39, "Q2 2025", "Q2 2026")]
    assert cr.shift_spec(shifts, main=main) is None
    ai = _shift("Net dollar retention", "$20-50M", 100, 112, "2024", "2025", ai_role="core")
    ai["unit"] = "percent"
    spec = cr.shift_spec(shifts + [ai], main=main)
    assert spec and len(spec["rows"]) == 1


# --- E8: the pair chart's labels ------------------------------------------------------------------------------------------

def test_ai_spread_bars_label_every_bar_with_its_value_and_print_the_name_on_the_left():
    """Round 5 (R1): the AI spread is grouped bars from zero. The value sits at the bar end, the printed group name at the
    left; a report that does not print the statistic is an outlined bar."""
    rows = _ai("kb", "KeyBanc", "2025", "2024", "All sizes", "100", "102") + _ai("em", "Emergence", "2025", "CY-24", "All sizes", "132", "108",
                                                                               stat="other", orole="supporting", note="statistic not printed")
    spec = cr.ai_spec(rows)
    assert spec["bars"] is True
    svg = _narrow(cr.svg(spec))
    for val in ("100%", "102%", "132%", "108%"):
        assert f">{val}</text>" in svg
    texts = [o[3] for o in spec["ops"] if o[0] == "t"]
    assert "AI-native" in texts
    rects = [o for o in spec["ops"] if o[0] == "r"]
    assert len(rects) == 4 and {o[6] for o in rects} == {"#002975"}                    # every bar is navy (fill or outline)
    assert sum(1 for o in rects if o[5] == "#ffffff") == 2                              # the two Emergence bars are outlined
    xs = {o[1] for o in rects}
    assert len(xs) == 1                                                                 # all bars start at the one zero line
