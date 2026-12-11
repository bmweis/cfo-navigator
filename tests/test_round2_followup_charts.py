"""Round 2 follow-up: definition sections drawn on the AI-spread chart, one pricing/business-type label style, overlapping
pair dots nudged apart. Invented publishers and figures; the denominators are the real stamps (ChartMogul's NRR is annualised
from monthly MRR, pct_prior_mrr; the others are beginning-ARR, pct_prior_arr)."""
import copy
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import chart_render as cr, drivers as dv  # noqa: E402
from tests.test_answer_redesign import NRR, _narrow  # noqa: E402
from tests.test_drivers import drow  # noqa: E402


def nrr_with_denominators():
    rows = copy.deepcopy(NRR)
    for r in rows:
        r.setdefault("std", {})
        if r["report_slug"] == "cm":
            r["std"]["denominator"], r["denominator"] = "pct_prior_mrr", "annualized from monthly MRR"
        else:
            r["std"]["denominator"], r["denominator"] = "pct_prior_arr", "percent of beginning ARR"
    return rows


def _texts(svg):
    return re.findall(r'<text [^>]*>([^<]*)</text>', _narrow(svg))


def _circles(svg):
    return [(float(x), float(y)) for x, y in re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)"', _narrow(svg))]


# 1. definition sections
def test_two_definitions_are_two_labelled_sections_on_one_scale():
    spec = cr.ai_spec(nrr_with_denominators())
    secs = [r.get("sec") for r in spec["rows"]]
    assert len(set(secs)) == 2 and all(secs)
    svg = cr.svg(spec)
    heads = [t for t in _texts(svg) if "Net revenue retention" in t]
    assert len(heads) == 2, heads            # the two section headings are DRAWN, not only carried in the data
    assert any("mrr" in h.lower() or "annualized" in h.lower() or "pct_prior_mrr" in h for h in heads)
    assert any("arr" in h.lower() for h in heads)


def test_one_definition_draws_no_section_heading():
    rows = nrr_with_denominators()
    for r in rows:
        r["std"]["denominator"], r["denominator"] = "pct_prior_arr", "percent of beginning ARR"
    svg = cr.svg(cr.ai_spec(rows))
    assert not [t for t in _texts(svg) if "Net revenue retention" in t]


# 2. driver labels
def test_every_pricing_label_drops_the_trailing_word_pricing():
    for printed in ("Subscription pricing model", "Per-seat pricing", "Hybrid pricing", "Usage-based pricing", "Outcome pricing"):
        assert not dv.pricing_term(printed).lower().endswith("pricing")
    rows = []
    for k, seg, v in [("subscription", "Subscription pricing model", 30), ("per_seat", "Per-seat pricing", 28), ("hybrid", "Hybrid pricing", 25),
                      ("usage", "Usage-based pricing", 20), ("outcome", "Outcome pricing", 18)]:
        r = drow("hb", "High Alpha", v, "pricing", k, segment=seg)
        r["std"]["pricing_src"] = "segment"
        rows.append(r)
    sp = dv.find_split(rows, "pricing", set())
    assert [dv.label_of(r, "pricing", v) for v, r in sp["rows"]] == ["Subscription", "Per-seat", "Hybrid", "Usage-based", "Outcome"]


def test_lowercase_business_type_values_are_sentence_cased():
    r = drow("hb", "High Alpha", 70, "business_type", "saas")
    assert dv.label_of(r, "business_type", "saas") == "SaaS"
    assert dv.label_of(r, "business_type", "marketplace") == "Marketplace"
    assert dv.label_of(r, "business_type", "hardware") == "Hardware"
    assert dv.label_of(r, "business_type", "fintech") == "Fintech and payments"      # a mapped label is untouched


# 3. overlapping dots
def test_close_dots_are_nudged_apart_vertically_and_x_stays_exact():
    spec = cr.ai_spec(nrr_with_denominators())
    kb = next(r for r in spec["rows"] if r["label"].startswith("KeyBanc"))
    assert (kb["a"]["v"], kb["b"]["v"]) == (100.0, 102.0)                              # the values stay as printed
    for svg in (cr.svg(spec), cr.svg({**spec, "ops": spec["wide"]["ops"], "h": spec["wide"]["h"], "w": 660}) if spec.get("wide") else cr.svg(spec)):
        cs = _circles(svg)
        close = [(p, q) for i, p in enumerate(cs) for q in cs[i + 1:] if abs(p[0] - q[0]) < 16 and abs(p[1] - q[1]) < 40]
        assert close, "no near pair found"
        for p, q in close:
            assert ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5 >= 14, (p, q)       # no two dots overlap (radius 7)
