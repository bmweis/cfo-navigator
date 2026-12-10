"""Round 2, Parts B and C: the pipeline registry seeds, formula metrics (pipeline velocity) and their input charts, the
related_metric exclusion, weeks as a charted unit and the as-printed sales cycle. Invented publishers and figures; the shapes
are the ones stored in production."""
import json

import pytest

from linklib import benchmark_prestep as bp
from linklib import chart_render as cr
from linklib import figures as fg
from linklib import table_render as tr
from linklib.db import Library
from tests.test_answer_redesign import row


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "t.db"))
    rows, errors = fg.parse_registry_tsv(
        "canonical_metric\tcard_url\tcontains\n"
        "Deal Conversion Rate (win rate)\t\tContains: win rate, close rate\n"
        "Sales Cycle\t\tContains: sales cycle, sales cycle length\n"
        "ACV (annual contract value)\t\tContains: ACV, annual contract value\n")
    assert not errors
    lb.seed_metric_registry(rows)
    yield lb
    lb.close()


# --- the seed ---------------------------------------------------------------------------------------------------------

def test_the_seed_adds_the_two_rows_once_and_never_overwrites(lib):
    lib.conn.execute("INSERT INTO metric_registry (canonical_metric, card_url, aliases_line) VALUES ('Pipeline Coverage', 'x', 'Contains: my own alias')")
    lib.conn.commit()
    out = lib.seed_pipeline_metrics()
    assert out["seeded"] and out["metrics_added"] == 1                                  # only Pipeline Velocity was new
    kept = lib.conn.execute("SELECT card_url, aliases_line, formula_inputs FROM metric_registry WHERE canonical_metric='Pipeline Coverage'").fetchone()
    assert (kept["card_url"], kept["aliases_line"], kept["formula_inputs"]) == ("x", "Contains: my own alias", "")
    assert lib.seed_pipeline_metrics() == {"seeded": False, "metrics_added": 0, "aliases_added": 0}
    assert fg.formula_for(lib, "Pipeline Velocity")["inputs"] == ["opportunities", "win rate", "ACV", "sales cycle"]
    assert fg.formula_for(lib, "Pipeline Coverage") is None


def test_the_seeded_names_resolve(lib):
    lib.seed_pipeline_metrics()
    assert fg.resolve_metric(lib, "pipeline coverage ratio")[0]["canonical"] == "Pipeline Coverage"
    assert fg.resolve_metric(lib, "sales velocity")[0]["canonical"] == "Pipeline Velocity"


# --- formula metrics ----------------------------------------------------------------------------------------------------

def test_a_velocity_question_looks_up_its_inputs_and_carries_the_formula_note(lib):
    lib.seed_pipeline_metrics()
    sig = bp.detect(lib, "What's a good pipeline velocity, and what drives it?")
    assert [f["canonical"] for f in sig["formulas"]] == ["Pipeline Velocity"]
    assert {"Deal Conversion Rate (win rate)", "Sales Cycle", "ACV (annual contract value)"} <= set(sig["metrics"])
    assert not sig["needs_split"]                                                       # four inputs are one lookup, not a split
    note = bp.formula_note(sig["formulas"][0])
    assert "opportunities, win rate, ACV, sales cycle" in note and "never multiply inputs" in note and "offering to compute" in note


def test_a_non_formula_metric_has_no_formula(lib):
    assert bp.detect(lib, "What is a typical win rate?")["formulas"] == []


# --- related_metric rows are text for the model, never a chart or table row ----------------------------------------------

def _share(match):
    r = row("jp", "Example Survey", band="", period="2026", stat="share", value="8", metric="Top AI ROI metrics: Pipeline or deal velocity improvement",
            denom="share of respondents (multi-select)", match=match)
    r["std"]["metric"] = ""
    return r


def test_a_related_metric_row_never_reaches_a_chart_or_a_table():
    rel = _share("related_metric")
    real = [row("a", "A Co", band="$20-50M", period="2026", stat="median", value="30", metric="Win rate", denom="x"),
            row("b", "B Co", band="$20-50M", period="2026", stat="median", value="25", metric="Win rate", denom="x")]
    spec = cr.range_spec(real + [rel], "$20-50M")
    assert spec and all("Example Survey" not in r["label"] for r in spec["rows"]) and "jp" not in spec["slugs"]
    assert cr.range_spec([rel], "") is None
    md, _ = tr.render_tables("", [rel], lambda r: 1)
    assert "8%" not in md and "Pipeline" not in md


def test_the_exclusion_is_only_for_the_related_metric_tag():
    ok = _share("exact")
    assert cr._chartable([ok]) == [ok] or cr._chartable([ok]) != []


# --- weeks, and a report's own two figures as printed ----------------------------------------------------------------------

def test_weeks_are_a_unit_the_charts_draw():
    assert cr.unit_suffix("weeks") == " wk" and cr.unit_suffix("week") == " wk"


def _cycle(period, v, stat="mean"):
    return row("ic", "Example GTM", year="2026", band="", period=period, stat=stat, value=str(v), metric="Sales Cycle", denom="weeks", unit="weeks")


def test_the_sales_cycle_inside_one_report_is_drawn_as_printed_not_as_a_computed_shift():
    rows = [_cycle("H1 2025", 25), _cycle("H2 2025", 19), _cycle("2024", 23)]
    for r in rows:
        r["std"]["metric"] = "Sales Cycle"
    spec = cr.printed_change_spec(rows, "Sales cycle", "x")
    assert len(spec["rows"]) == 1
    r0 = spec["rows"][0]
    assert (r0["a"]["v"], r0["b"]["v"]) == (25.0, 19.0) and r0["change"] == "6 wk shorter · better · as printed by Example GTM"
    assert "not a change worked out here" in spec["key"]
    assert fg.MIN_SHIFT_SPAN_MONTHS == 9                                               # the floor for computed shifts is unchanged


def _win(seg, period, v):
    r = row("ic", "Example GTM", year="2026", band="", period=period, stat="mean", value=str(v), metric="Win rate", denom="closed-won / (closed-won + lost)", segment=seg)
    r["std"]["metric"] = "Deal Conversion Rate (win rate)"
    return r


def test_win_rate_by_source_is_open_older_filled_newer_and_a_source_with_one_survey_has_no_row():
    rows = [_win("Sales-sourced", "2025 survey", 38), _win("Sales-sourced", "2026 survey", 43),
            _win("Partner-sourced", "2025 survey", 35), _win("Partner-sourced", "2026 survey", 39),
            _win("Customer success-sourced", "2026 survey", 52)]
    spec = cr.printed_change_spec(rows, "Win rate by opportunity source", "x")
    labels = [r["label"] for r in spec["rows"]]
    assert len(labels) == 2 and not any("customer success" in l for l in labels)
    s = next(r for r in spec["rows"] if "sales-sourced" in r["label"])
    assert s["a"]["v"] == 38.0 and s["b"]["v"] == 43.0 and s["change"].startswith("+5 pts · better · as printed by Example GTM")


def test_a_velocity_turn_draws_at_most_two_input_charts_and_never_a_computed_velocity():
    win = [_win("Sales-sourced", "2025 survey", 38), _win("Sales-sourced", "2026 survey", 43)]
    cyc = [_cycle("H1 2025", 25), _cycle("H2 2025", 19)]
    for r in cyc:
        r["std"]["metric"] = "Sales Cycle"
    charts = cr.formula_charts(win + cyc)
    assert [c["title"] for c in charts] == ["Win rate by opportunity source", "Sales cycle"]
    blob = json.dumps(charts)
    assert "velocity" not in blob.lower()
