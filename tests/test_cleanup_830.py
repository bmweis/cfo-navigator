"""Buddy benchmark cleanup after #829: display names that stick, a shorter basis note, reprint articles out of retrieval,
no model-written tables, context rows that are all-company. Invented publishers and figures only."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import figures_fixtures as fx  # noqa: E402
from test_report_admin_delete_meta_cite import env, HEAD, _plan  # noqa: E402,F401
from linklib import agent, answer_lint, answer_strip, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402

NAME = "Alpha SaaS Benchmarks 2023"


@pytest.fixture
def lib(tmp_path):
    db = Library(str(tmp_path / "t.db"))
    db.seed_voice_prompts()
    yield db
    db.close()


def _rep(appmod, slug):
    lib = appmod._lib()
    try:
        return lib.get_benchmark_report(slug)
    finally:
        lib.close()


# --- 1. a display name equal to the loaded name sticks ---------------------------------------------------------

def test_the_loaded_name_given_as_display_name_is_stored_and_the_report_is_cited_by_name_alone(env):
    appmod, c = env
    assert _rep(appmod, "alpha-2023")["report_override"] == ""
    plan = _plan(appmod, HEAD + f"alpha-2023\t{NAME}\t\t\t\n")
    assert plan["errors"] == [] and plan["rows"][0]["status"] == "changed"
    assert plan["rows"][0]["changes"][0][0] == "Display name confirmed"
    c.post("/admin/fpa-buddy/figures/report-meta-load", data={"tsv_text": HEAD + f"alpha-2023\t{NAME}\t\t\t\n"})
    assert _rep(appmod, "alpha-2023")["report_override"] == NAME
    lib = appmod._lib()
    try:
        row = next(r for r in fg.find_figures(lib, "Net revenue retention", all_editions=True)["rows"] if r["report_slug"] == "alpha-2023")
    finally:
        lib.close()
    assert row["report_named"] and fg.report_cite_name(row) == NAME


def test_a_confirmed_name_exports_loads_back_unchanged_and_dash_clears_it(env):
    appmod, c = env
    c.post("/admin/fpa-buddy/figures/report-meta-load", data={"tsv_text": HEAD + f"alpha-2023\t{NAME}\t\t\t\n"})
    tsv = c.get("/admin/fpa-buddy/figures/report-meta-export").text
    plan = _plan(appmod, tsv)
    assert plan["errors"] == [] and plan["new"] == 0, plan["rows"]
    c.post("/admin/fpa-buddy/figures/report-meta-load", data={"tsv_text": HEAD + "alpha-2023\t-\t\t\t\n"})
    assert _rep(appmod, "alpha-2023")["report_override"] == ""


def test_the_edit_page_can_confirm_the_loaded_title_and_another_edit_keeps_it(env):
    appmod, c = env
    form = {"source": "Example Alpha", "report": NAME, "report_year": "2023", "landing_url": "", "cited_source": "",
            "cited_source_metric": "", "series_override": "", "kind": "benchmark", "sample_note": "",
            "confirm_name_form": "1", "confirm_name": "1"}
    r = c.post("/admin/fpa-buddy/figures/alpha-2023/edit", data=form)
    assert r.status_code == 200 and "Display name confirmed" in r.text
    assert _rep(appmod, "alpha-2023")["report_override"] == NAME
    lib = appmod._lib()
    try:
        lib.bulk_set_report_field(["alpha-2023"], "landing_url", "https://x.example.test/a")
    finally:
        lib.close()
    assert _rep(appmod, "alpha-2023")["report_override"] == NAME      # an edit of another field never undoes it
    c.post("/admin/fpa-buddy/figures/alpha-2023/edit", data=dict(form, confirm_name=""))
    assert _rep(appmod, "alpha-2023")["report_override"] == ""        # unticked: cleared


# --- 2. the basis note names the two wordings once -------------------------------------------------------------

def test_the_basis_note_does_not_repeat_the_endpoints(lib):
    def row(y, den, dp):
        return fx.frow(source="High Alpha", report=f"High Alpha SaaS Benchmarks {y}", year=str(y), metric="Gross margin",
                       band="$20M-$50M", value="70" if y == 2025 else "76", unit="percent", denominator=den, data_period=dp)
    fx.load_report(lib, "ha-2025", [row(2025, "revenue", "Q2 2024 to Q2 2025")])
    fx.load_report(lib, "ha-2026", [row(2026, "gaap revenue", "Q2 2026")])
    res = fg.find_figures(lib, "Gross margin", band="$30M", all_editions=True, recent_window=True, limit=500)
    out = fg.compute_shifts(res["rows"], lib.shift_rules())
    assert out["shifts"], out.get("unpaired_groups")
    line = out["shifts"][0]["line"]
    assert "basis worded differently: 'revenue' (Q2 2024 to Q2 2025), 'gaap revenue' (Q2 2026)" in line
    assert "stated basis" not in line
    assert line.count("High Alpha SaaS Benchmarks 2025") <= 1 and line.count("High Alpha SaaS Benchmarks 2026") <= 1


# --- 3. reprints of a loaded report leave retrieval ------------------------------------------------------------

def _seed_reprint(lib, with_urls):
    fx.load_report(lib, "cm-2025", [fx.frow(source="Chart Co", report="Chart Co Retention 2025", year="2025")])
    fx.add_digest(lib, "other-2025", text="quokka zebra retention churn wave", title="The churn wave",
                  url="https://newsletter.example.test/p/the-churn-wave")
    if with_urls:
        lib.apply_report_meta([{"slug": "cm-2025", "reprint_urls": "http://www.newsletter.example.test/p/the-churn-wave/"}])


def test_an_article_listed_as_a_reprint_is_not_retrieved(lib):
    _seed_reprint(lib, with_urls=True)
    hits, _, _ = agent.retrieve(lib, "quokka zebra retention churn", embedded=None, exclude_reprints=True)
    assert "The churn wave" not in {h["title"] for h in hits}
    assert len(fg.reprint_article_ids(lib)) == 1


def test_without_reprint_urls_the_same_article_is_retrieved(lib):
    _seed_reprint(lib, with_urls=False)
    hits, _, _ = agent.retrieve(lib, "quokka zebra retention churn", embedded=None)
    assert "The churn wave" in {h["title"] for h in hits}


def test_the_loader_reads_and_validates_reprint_urls(env):
    appmod, c = env
    head = HEAD.strip() + "\treprint_urls\n"
    bad = _plan(appmod, head + "alpha-2023\t\t\t\t\tnot a url\n")
    assert bad["bad"] == 1 and "reprint_urls" in " ".join(bad["errors"])
    c.post("/admin/fpa-buddy/figures/report-meta-load", data={"tsv_text": head + "alpha-2023\t\t\t\t\thttps://a.example.test/x|https://b.example.test/y\n"})
    assert _rep(appmod, "alpha-2023")["reprint_urls"] == "https://a.example.test/x|https://b.example.test/y"
    assert "a.example.test/x" in c.get("/admin/fpa-buddy/figures/alpha-2023/edit").text
    c.post("/admin/fpa-buddy/figures/report-meta-load", data={"tsv_text": head + "alpha-2023\t\t\t\t\t-\n"})
    assert _rep(appmod, "alpha-2023")["reprint_urls"] == ""


# --- 4. no model-written tables --------------------------------------------------------------------------------

ARR_ANSWER = ("Median ARR growth was 31% [1].\n\n| Report | Median |\n|---|---|\n| Example 2025 | 31% |\n| Plan 2026E | 24% |\n\n"
              "{{table:spend}}\n\nThat is the picture.")


def test_a_table_the_model_wrote_is_stripped_and_recorded():
    clean, rec = answer_strip.strip_model_tables(ARR_ANSWER)
    assert "| Report |" not in clean and "{{table:spend}}" in clean and "Median ARR growth was 31%" in clean
    assert rec and rec[0]["pattern"] == "table written by the model" and rec[0]["action"] == "removed"
    assert answer_strip.strip_model_tables("No table here.\n| lone pipe line")[1] == []


def test_the_rules_say_never_write_a_table_and_lead_with_actuals():
    from linklib import answer_rules as ar
    assert "Never write a table" in ar.HARD_RULES
    assert "Lead with the newest actual figure" in ar.ANSWER_RULES


def test_a_lead_that_quotes_only_a_plan_value_is_flagged():
    rows = [{"value": "24", "value_num": 24.0, "data_period": "2026E", "metric": "ARR growth", "statistic": "median"},
            {"value": "31", "value_num": 31.0, "data_period": "CY-25", "metric": "ARR growth", "statistic": "median"}]
    bad = "Growth is a p75 of 24% estimated for 2025.\n\nMore."
    assert [f["phrase"] for f in answer_lint.plan_in_lead_problems(bad, rows)] == ["lead quotes a plan or estimate figure"]
    assert answer_lint.plan_in_lead_problems("Median growth was 31% for 2025.", rows) == []
    assert any(f["phrase"].startswith("lead quotes") for f in answer_lint.lint_answer(bad, rows=rows))


# --- 5. context rows are all-company rows ----------------------------------------------------------------------

def _kb(lib):
    p = dict(source="KeyBanc", report="KBCM 2026", year="2026", data_period="CY-25", metric="ARR growth")
    fx.load_report(lib, "kb-2026", [fx.frow(band="$10M-$20M", segment="All", value="30", **p),
                                    fx.frow(band="All", segment="Independent", value="25", **p)])


def test_an_unasked_segment_row_is_not_context(lib):
    _kb(lib)
    res = fg.find_figures(lib, "ARR growth", band="$10M-$20M", default_window=True, period_window=True,
                          population_text="What is typical ARR growth for a $10M-$20M company?")
    assert {r["segment"] for r in res["rows"]} == {"All"}
    assert res["population_left_out"]["counts"] == {"ownership": 1}  # "Independent" now belongs to the ownership group
    assert "left out: 1" in fg.population_clause(res["population_left_out"]["counts"])


def test_the_segment_row_is_kept_when_the_question_names_it(lib):
    _kb(lib)
    res = fg.find_figures(lib, "ARR growth", band="$10M-$20M", default_window=True, period_window=True,
                          population_text="Typical ARR growth for independent companies at $10M-$20M?")
    assert "Independent" in {r["segment"] for r in res["rows"]}


def test_an_all_company_row_still_frames_the_band(lib):
    p = dict(source="KeyBanc", report="KBCM 2026", year="2026", data_period="CY-25", metric="ARR growth")
    fx.load_report(lib, "kb-2026", [fx.frow(band="$10M-$20M", segment="All", value="30", **p),
                                    fx.frow(band="All", segment="All", value="22", **p)])
    res = fg.find_figures(lib, "ARR growth", band="$10M-$20M", default_window=True, period_window=True,
                          population_text="What is typical ARR growth for a $10M-$20M company?")
    assert any(r["band_context"] for r in res["rows"])


def test_reprint_is_left_out_only_when_buddy_asks_for_it_and_search_archive_still_finds_it(lib):
    """The reprint is a real saved article: only Buddy's retrieval on a figures-layer turn skips it."""
    _seed_reprint(lib, with_urls=True)
    # what Buddy passes on a turn where the benchmark figures layer ran (prestep.active)
    buddy, _, _ = agent.retrieve(lib, "quokka zebra retention churn", embedded=None, exclude_reprints=True)
    assert "The churn wave" not in {h["title"] for h in buddy}
    # MCP search_archive calls retrieve() with no flag, and /read and the other searches never filter reprints
    archive, _, _ = agent.retrieve(lib, "quokka zebra retention churn", embedded=None)
    assert "The churn wave" in {h["title"] for h in archive}
    assert "The churn wave" in {h["title"] for h in lib.search("quokka zebra")}
    assert fg.reference_article_ids(lib) == set()          # reprints are not "reference" articles
    assert len(fg.reprint_article_ids(lib)) == 1


def test_search_archive_tool_returns_the_reprint(lib, monkeypatch):
    import inspect
    from webapp import mcp_library
    src = inspect.getsource(mcp_library)
    assert "exclude_reprints" not in src and "reprint_article_ids" not in src      # the MCP search never asks for the exclusion
    _seed_reprint(lib, with_urls=True)
    hits, _, _ = agent.retrieve(lib, "quokka zebra retention churn", max_sources=8, embedded=None)   # the call search_archive makes
    assert "The churn wave" in {h["title"] for h in hits}


def test_answer_question_passes_exclude_reprints_only_when_the_prestep_ran():
    import inspect
    src = inspect.getsource(agent.answer_question)
    assert "exclude_reprints=bool(prestep.active)" in src and "exclude_reprints=prestep.active" in src


# --- 2b. the production High Alpha growth pair, grouped through the slice-map denominator value ----------------

def test_the_production_high_alpha_growth_pair_prints_the_short_basis_note(lib):
    from tests import test_sv41_denominator_span as sv
    rows, err = fg.parse_registry_tsv(sv.REG)
    assert not err
    lib.seed_metric_registry(rows)
    D25, D26 = sv.D25, sv.D26
    assert D25 == "percent of prior-year ARR" and D26 == "percent change in ARR, Q2 2026 vs Q2 2025"
    sv.map_denoms(lib, (D25, "pct_prior_arr"), (D26, "pct_prior_arr"))          # how production groups them
    fx.load_report(lib, "ha25", [sv.g("High Alpha 2025", 2025, "Q2 2024 to Q2 2025", 31, D25)])
    fx.load_report(lib, "ha26", [sv.g("High Alpha 2026", 2026, "Q2 2025 to Q2 2026", 40, D26)])
    out = sv.shifts(lib)
    assert len(out["shifts"]) == 1, out.get("unpaired_groups")
    line = out["shifts"][0]["line"]
    assert (f"basis worded differently: '{D25}' (Q2 2024 to Q2 2025), '{D26}' (Q2 2025 to Q2 2026)" in line), line
    assert "stated basis" not in line
    assert line.count(D25) == 1 and line.count(D26) == 1
