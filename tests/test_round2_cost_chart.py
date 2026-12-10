"""Round 2, Part A: cost structure against revenue. Invented publishers and figures in the shapes of the 2026-12-09 gallery."""
from linklib import chart_render as cr
from tests.test_answer_redesign import row


def r(slug, src, metric, v, den="percent of revenue", band="$20-50M", period="Q4 2025", note="", stat="median"):
    return row(slug, src, period=period, band=band, stat=stat, value=str(v), metric=metric, denom=den, note=note)


def seg_names(spec, i=0):
    return [(s["name"], s["v"]) for s in spec["rows"][i]["segs"]]


def test_an_iconiq_shaped_turn_runs_past_the_revenue_marker_with_an_operating_loss_labelled_balance():
    rows = [r("ic", "Example Scaling", "Gross margin", 70, band="<$100M", period="2026 through Q2"),
            r("ic", "Example Scaling", "Opex margin", 128, band="<$100M", period="2026 through Q2")]
    spec = cr.cost_spec(rows, "$20-50M")
    assert seg_names(spec) == [("COGS", 30.0), ("Total opex", 128.0)]
    assert spec["rows"][0]["loss"] == 58.0 and spec["rows"][0]["loss_label"] == "Operating loss 58% (balance)"
    texts = [o[3] for o in spec["ops"] if o[0] == "t"]
    assert "Revenue" in texts and "Operating loss 58% (balance)" in texts


def test_derived_department_lines_are_never_segments_and_the_printed_total_is_used():
    rows = [r("ic", "Example Scaling", "Gross margin", 70, band="<$100M"), r("ic", "Example Scaling", "Opex margin", 128, band="<$100M")] + [
        r("ic", "Example Scaling", m, v, band="<$100M", note="derived, not in report")
        for m, v in (("Sales and marketing", 58.9), ("R&D", 42.2), ("G&A", 26.9))]
    spec = cr.cost_spec(rows, "$20-50M")
    assert [n for n, _ in seg_names(spec)] == ["COGS", "Total opex"]
    assert "Example Scaling" in spec["key"] and "derived" in spec["key"]


def test_an_arr_basis_report_is_named_under_the_chart_and_never_drawn():
    rows = [r("em", "Sample Capital", "Gross margin", 68), r("em", "Sample Capital", "Sales and marketing", 41), r("em", "Sample Capital", "R&D", 39),
            r("ha", "Example Alpha", "Sales and marketing", 29, den="percent of ending ARR"), r("ha", "Example Alpha", "R&D", 32, den="percent of ending ARR")]
    spec = cr.cost_spec(rows, "$20-50M")
    assert [x["label"].split(" · ")[0] for x in spec["rows"]] == ["Sample Capital"]
    assert "Stated as a percent of ARR, not drawn: Example Alpha." in spec["key"]


def test_a_department_the_report_does_not_print_is_named_and_never_inferred_and_the_loss_is_at_least():
    rows = [r("em", "Sample Capital", "Gross margin", 68), r("em", "Sample Capital", "Sales and marketing", 41), r("em", "Sample Capital", "R&D", 39)]
    spec = cr.cost_spec(rows, "$20-50M")
    bar = spec["rows"][0]
    assert [n for n, _ in seg_names(spec)] == ["COGS", "S&M", "R&D"]                   # no G&A segment
    assert any("G&A is not printed" in n for n in bar["notes"])
    assert bar["loss_label"] == "Operating loss at least 12% (G&A not printed)"


def test_a_balance_is_drawn_only_when_all_three_departments_or_the_total_are_printed():
    full = [r("a", "Full Co", "Gross margin", 75), r("a", "Full Co", "Sales and marketing", 30), r("a", "Full Co", "R&D", 22), r("a", "Full Co", "G&A", 12)]
    assert cr.cost_spec(full, "$20-50M")["rows"][0]["balance"] == 11.0            # 100 - (25 + 30 + 22 + 12)
    part = [r("b", "Partial Co", "Gross margin", 77), r("b", "Partial Co", "Sales and marketing", 17), r("b", "Partial Co", "G&A", 14)]
    assert "balance" not in cr.cost_spec(part, "$20-50M")["rows"][0]
    total = [r("c", "Total Co", "Gross margin", 70), r("c", "Total Co", "Opex margin", 60)]
    assert cr.cost_spec(total, "$20-50M")["rows"][0]["balance"] == 10.0


def test_sales_and_marketing_printed_apart_stay_two_segments():
    rows = [r("mm", "Example Metrics", "Gross margin", 77), r("mm", "Example Metrics", "Sales spend", 17, den="percent of revenue"),
            r("mm", "Example Metrics", "Marketing spend", 10), r("mm", "Example Metrics", "G&A spend", 14)]
    names = [n for n, _ in seg_names(cr.cost_spec(rows, "$20-50M"))]
    assert names == ["COGS", "Sales", "Marketing", "G&A"]


def test_a_subscription_gross_margin_gets_no_cogs_segment_and_says_so():
    rows = [r("os", "Sample Open", "Subscription gross margin", 80), r("os", "Sample Open", "Sales and marketing", 35), r("os", "Sample Open", "R&D", 30)]
    spec = cr.cost_spec(rows, "$20-50M")
    assert spec is None or ("COGS" not in [n for n, _ in seg_names(spec)] and any("subscription gross margin" in n for n in spec["rows"][0]["notes"]))


def test_medians_get_the_indicative_caption_and_means_do_not():
    med = cr.cost_spec([r("a", "A Co", "Gross margin", 70), r("a", "A Co", "Opex margin", 60)], "$20-50M")
    mean = cr.cost_spec([r("a", "A Co", "Gross margin", 70, stat="mean"), r("a", "A Co", "Opex margin", 60, stat="mean")], "$20-50M")
    assert "indicative" in med["key"] and "median" in med["key"]
    assert "indicative" not in mean["key"] and "the parts add" in mean["key"]


def test_no_bar_mixes_two_reports_or_two_editions():
    rows = [r("a", "A Co", "Gross margin", 70, period="2026"), r("b", "B Co", "Opex margin", 60, period="2026"),
            r("a", "A Co", "Opex margin", 55, period="2025")]
    spec = cr.cost_spec(rows, "$20-50M")
    assert spec is None or all(len({x["name"] for x in b["segs"]}) == len(b["segs"]) for b in spec["rows"]) and len(spec["rows"]) <= 1


def test_a_printed_total_that_differs_from_its_parts_is_an_outline_over_the_parts():
    rows = [r("a", "A Co", "Gross margin", 70), r("a", "A Co", "Sales and marketing", 30), r("a", "A Co", "R&D", 20), r("a", "A Co", "G&A", 10),
            r("a", "A Co", "Opex margin", 75)]
    bar = cr.cost_spec(rows, "$20-50M")["rows"][0]
    assert bar["outline"] == {"from": 30.0, "to": 105.0} and any("prints total opex of 75%" in n for n in bar["notes"])


def test_build_chart_picks_the_cost_chart_for_a_cost_structure_turn_and_the_wide_layout_has_the_marker():
    rows = [r("ic", "Example Scaling", "Gross margin", 70, band="<$100M"), r("ic", "Example Scaling", "Opex margin", 128, band="<$100M"),
            r("em", "Sample Capital", "Gross margin", 68), r("em", "Sample Capital", "Sales and marketing", 41), r("em", "Sample Capital", "R&D", 39), r("em", "Sample Capital", "G&A", 20)]
    spec = cr.build_chart(rows, "$20-50M", ("spend",))
    assert spec["kind"] == "cost" and spec["wide"]["ops"]
    assert all(o[4] >= 11 for o in spec["ops"] + spec["wide"]["ops"] if o[0] == "t")
    assert cr.parse_block(cr.block(spec)[len(":::chart\n"):-len("\n:::")]) is not None
