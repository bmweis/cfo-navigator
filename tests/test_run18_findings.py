"""Test run 18 (2027-01-01), two findings.

1. Benchmarkit B2B Marketing 2025 prints pipeline coverage as the share of companies in each coverage bucket (p101). The #907 aliases
   are live, but find_figures dropped the 15 bucket rows as "banded by something other than company size" before any chart saw
   them. They are now set aside as a distribution, drawn as their own chart under the answer, and printed in "See the numbers".
   They never join the metric's own table, because a bucket's share is not a typical pipeline coverage value.
2. ChartMogul Billing 2025 prints ARR growth for Under $1M ARR only (split by billing mix), and those rows rode into a $10M-$20M
   growth answer labelled "adjacent band". A printed band is adjacent only when it is near the asked one.

Report names and shapes follow the real rows; the ICONIQ and other figures are invented where a real one is not needed."""
import json
import pathlib
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from figures_fixtures import frow, load_report, seed_registry  # noqa: E402

from linklib import agent, answer_shape as sh, chart_render as cr, figures as fg  # noqa: E402
from linklib import benchmark_prestep as bp  # noqa: E402
from linklib.db import Library  # noqa: E402

BUCKETS = (("<2.5x", "23"), ("2.5x-3x", "16"), ("3x-3.5x", "27"), ("3.5x-4x", "9"), ("4x-5x", "14"), (">5x", "11"))
BM = "Benchmarkit B2B Marketing Benchmarks 2025"


def bucket(band, v, metric="Pipeline Coverage Ratio - Last Twelve Months"):
    return frow(source="Benchmarkit", report=BM, year="2025", data_period="last twelve months", basis="other", band=band,
                segment="pipeline coverage bucket", metric=metric, denominator="percent of companies", statistic="share",
                value=v, unit="%", n="56", page="101")


def iconiq(seg, v):
    return frow(source="ICONIQ", report="ICONIQ State of Go-to-Market 2026", year="2026", data_period="2026 survey", basis="none",
                band="", segment=seg, metric="Pipeline coverage ratio", denominator="pipeline to quota or target (not defined)",
                statistic="mean", value=v, unit="x", n="", page="30")


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "r18.db"))
    db.seed_voice_prompts()
    seed_registry(db)
    db.seed_pipeline_metrics()
    db.seed_benchmarkit_aliases()
    return db


def seed_coverage(db):
    load_report(db, "benchmarkit-b2b-marketing-2025", [bucket(b, v) for b, v in BUCKETS])
    load_report(db, "iconiq-state-of-gtm-2026", [iconiq("Medium/low AI adopters", "3.6"), iconiq("High AI adopters", "3.9")])


# --- finding 1: the coverage buckets -------------------------------------------------------------------------------

def test_a_no_band_lookup_sets_the_buckets_aside_as_a_distribution(lib):
    seed_coverage(lib)
    res = fg.find_figures(lib, "Pipeline Coverage", population_text="What's typical pipeline coverage?")
    assert {r["report_slug"] for r in res["rows"]} == {"iconiq-state-of-gtm-2026"}          # never in the metric's table
    dist = res.get("distribution_rows") or []
    assert sorted(r["band"] for r in dist) == sorted(b for b, _ in BUCKETS)
    assert not any("banded by something other than company size" in n for n in res["notes"])
    assert any("share of companies" in n and BM in n for n in res["notes"])


def test_a_band_that_is_not_a_distribution_is_still_left_out_with_its_note(lib):
    seed_coverage(lib)
    load_report(lib, "acv-example-2025", [frow(source="ACV Example", report="ACV Example 2025", year="2025", basis="ACV",
                                               band="$50K-$100K", segment="", metric="Pipeline coverage ratio", value="3.1",
                                               unit="x", statistic="median")])
    res = fg.find_figures(lib, "Pipeline Coverage", population_text="What's typical pipeline coverage?")
    assert "acv-example-2025" not in {r["report_slug"] for r in res["rows"] + res["distribution_rows"]}
    assert any("banded by something other than company size" in n and "$50K-$100K" in n for n in res["notes"])


def test_the_share_distribution_test_reads_the_stored_shape():
    assert fg.is_share_distribution(bucket("<2.5x", "23"))
    assert not fg.is_share_distribution(iconiq("High AI adopters", "3.9"))                  # size-comparable basis ("none")
    assert not fg.is_share_distribution(dict(bucket("<2.5x", "23"), unit="x", statistic="median", denominator="pipeline / quota"))


def test_the_prestep_draws_the_distribution_and_the_answer_prints_its_buckets(lib, monkeypatch):
    seed_coverage(lib)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    split = {"subqueries": [{"intent": "benchmark", "metric": "Pipeline Coverage", "band": "", "segment": "", "year": "",
                             "text": "What's typical pipeline coverage?"}], "rest_of_question": ""}

    def create(**kw):
        if kw.get("max_tokens") == bp.SPLIT_MAX_TOKENS:
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(split))],
                                   usage=SimpleNamespace(input_tokens=300, output_tokens=200))
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="ICONIQ puts mean coverage at 3.6x to 3.9x.", citations=None)],
                               usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_creation_input_tokens=0,
                                                     cache_read_input_tokens=0), stop_reason="end_turn")

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    monkeypatch.setattr(agent, "_get_client", lambda: client)
    orig = bp.run_split
    monkeypatch.setattr(bp, "run_split", lambda qq, c, m, client_factory=None: orig(qq, c, m, client_factory=lambda: client))
    ans = agent.answer_question(lib, "What's typical pipeline coverage?", effort="standard", use_library=True, use_feed=False,
                                use_web=False)
    assert not ans.failed, ans.error
    specs = [json.loads(b.split("\n:::")[0]) for b in ans.text.split(":::chart\n")[1:]]
    dist = [s for s in specs if s.get("kind") == "stack" and "share of companies" in s.get("title", "")]
    assert len(dist) == 1 and specs[0] is not dist[0]                                          # its own chart, never the main one
    assert [x["name"] for x in dist[0]["rows"][0]["segs"]] == [b for b, _ in BUCKETS]
    see = ans.text[ans.text.index("::: See the numbers"):]
    assert "| Bucket | Share of companies | Page |" in see and "| 3x-3.5x | 27% |" in see
    # the buckets are printed once, in their own table: no bucket sits in the metric's own table
    main_tables = see.split("share of companies**")[0]
    assert "2.5x-3x" not in main_tables


def test_the_answer_shape_prints_the_distribution_after_the_other_charts():
    rows = [dict(r, report_slug="iconiq", figure_key=i, match="exact", canonical_metric="Pipeline Coverage", report_named=True,
                 link="", link_note="", gaps=[], series="ICONIQ") for i, r in enumerate([iconiq("High AI adopters", "3.9")])]
    buckets = [dict(bucket(b, v), report_slug="bm", figure_key=10 + i, match="exact", canonical_metric="Pipeline Coverage",
                    report_named=True, link="", link_note="", gaps=[], series="Benchmarkit", std={"metric": "Pipeline Coverage"}) for i, (b, v) in enumerate(BUCKETS)]
    ps = SimpleNamespace(table_rows=rows, chart=None, see_clauses=[], subs=[], shifts=[], extra_charts=[],
                         distribution_chart=cr.distribution_spec(buckets), distribution_rows=buckets)
    order = {"iconiq": 1, "bm": 2}
    out, info = sh.assemble_chart_answer("ICONIQ puts it at 3.9x [1].", ps, [], lambda r: order.get(r.get("report_slug")), note="")
    assert info.get("distribution_chart") is True
    assert out.count(":::chart\n") == 1
    assert "**Pipeline coverage, share of companies**" in out and "[2]" in out
    assert out.index(":::chart") < out.index("::: See the numbers")


# --- finding 2: a far band is not an adjacent band ------------------------------------------------------------------

def growth(source, report, slug_year, band, v, seg="All", stat="median"):
    return frow(source=source, report=report, year=slug_year, data_period="2024", basis="ARR", band=band, segment=seg,
                metric="ARR growth rate", denominator="percent of prior-year ARR", statistic=stat, value=v, unit="%")


def seed_growth(db, with_near=True):
    seed_registry(db)
    db.conn.execute("INSERT OR IGNORE INTO metric_registry (canonical_metric) VALUES ('ARR growth')")
    db.conn.execute("INSERT OR IGNORE INTO metric_aliases (alias, canonical_metric) VALUES ('arr growth rate', 'ARR growth')")
    db.conn.commit()
    cm = "ChartMogul SaaS Billing Report 2025"
    load_report(db, "chartmogul-billing-2025", [
        growth("ChartMogul", cm, "2025", "Under $1M ARR", "131", seg="Over 75% of ARR from monthly plans", stat="top_quartile"),
        growth("ChartMogul", cm, "2025", "Under $1M ARR", "15", seg="50-75% of ARR from annual plans"),
        growth("ChartMogul", cm, "2025", "Under $1M ARR", "18", seg="75% or more of ARR from annual plans")])
    if with_near:
        load_report(db, "high-alpha-2025", [growth("High Alpha", "High Alpha SaaS Benchmarks 2025", "2025", "$10M-$20M", "40")])
        load_report(db, "near-2025", [growth("Near Capital", "Near Capital Growth 2025", "2025", "$5M-$10M", "35")])


def test_under_1m_is_not_adjacent_to_10_to_20m(tmp_path):
    db = Library(str(tmp_path / "g.db"))
    seed_growth(db)
    res = fg.find_figures(db, "ARR growth", band="$10M-$20M")
    slugs = {r["report_slug"] for r in res["rows"]}
    assert "chartmogul-billing-2025" not in slugs
    assert {"high-alpha-2025", "near-2025"} <= slugs
    near = next(r for r in res["rows"] if r["report_slug"] == "near-2025")
    assert near["match"] == "adjacent_band"                                                    # a near band still is one
    assert any("far from the size you asked" in n and "Under $1M ARR" in n for n in res["notes"])


def test_a_far_band_stays_flagged_when_nothing_else_is_on_file(tmp_path):
    db = Library(str(tmp_path / "g2.db"))
    seed_growth(db, with_near=False)
    res = fg.find_figures(db, "ARR growth", band="$10M-$20M")
    assert {r["report_slug"] for r in res["rows"]} == {"chartmogul-billing-2025"}
    assert all(r["match"] == "adjacent_band" for r in res["rows"])


@pytest.mark.parametrize("printed,near", [("Under $1M ARR", False), ("$1M-$5M", True), ("$5M-$10M", True),
                                          ("$20M-$50M", True), ("$50M+", True), ("$100M+", False)])
def test_band_nearness_against_10_to_20m(printed, near):
    assert fg.band_is_near(fg.parse_band(printed), fg.parse_band("$10M-$20M")) is near
