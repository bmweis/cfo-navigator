"""Round 2, E6: gross margin keeps its definition sections. "Percent of revenue" and "percent of GAAP revenue" are stated
total-revenue bases, "percent of subscription GAAP revenue" is its own base, and an unstated denominator is compatible with
either, EVEN WHEN another row in the set carries a stamped std.denominator. Invented publishers, the shape of turn 163."""
from linklib import chart_render as cr
from tests.test_answer_redesign import row


def gm(slug, source, den, band, std_den="", period="2026", **kw):
    r = row(slug, source, period=period, band=band, stat="median", value="75", metric="Gross margin", denom=den, **kw)
    r["std"]["denominator"] = std_den
    r["std"]["metric"] = "Gross Margin"
    return r


def test_total_and_subscription_gross_margin_split_even_with_a_stamped_row_in_the_set():
    live = [gm("mm", "Mostly Metrics", "percent of revenue", "$25-50M"),
            gm("bk26", "Benchmarkit", "percent of subscription GAAP revenue", "$5-20M"),
            gm("ic", "ICONIQ", "percent of revenue (denominator not stated)", "<$100M"),
            gm("bk25", "Benchmarkit", "percent of GAAP revenue", "$20-50M", std_den="pct_revenue", period="CY-24")]
    groups, _ = cr.split_definitions(live)
    keys = {k: sorted(r["report_slug"] for r in rs) for k, rs in groups}
    assert ("sub",) in keys and keys[("sub",)] == ["bk26"]
    total = [v for k, v in keys.items() if k != ("sub",)]
    assert total and "mm" in total[0] and "bk25" in total[0]        # one total-revenue section, the unstated row goes with it
    assert len(groups) == 2


def test_gaap_revenue_and_revenue_are_one_definition():
    live = [gm("a", "A", "percent of revenue", "$20-50M"), gm("b", "B", "percent of GAAP revenue", "$20-50M"),
            gm("c", "C", "percent of revenue", "$20-50M", std_den="pct_revenue")]
    groups, _ = cr.split_definitions(live)
    assert len(groups) == 1 and len(groups[0][1]) == 3


def test_an_unstated_denominator_never_makes_a_section_of_its_own():
    live = [gm("a", "A", "percent of revenue", "$20-50M", std_den="pct_revenue"),
            gm("b", "B", "percent of revenue (denominator not stated)", "<$100M")]
    kept, dropped = cr.one_definition(live)
    assert len(kept) == 2 and not dropped
