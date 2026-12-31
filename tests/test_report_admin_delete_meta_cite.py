"""Benchmark report admin: delete one report, load report names in bulk (TSV), cite by display name.
Invented publishers only (tests/figures_fixtures.py)."""
import importlib
import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from figures_fixtures import frow, load_report  # noqa: E402
from linklib import figures as fg  # noqa: E402


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SAVE_TOKEN", "savetok")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    lib = appmod._lib()
    try:
        load_report(lib, "alpha-2023", [frow(source="Example Alpha", report="Alpha SaaS Benchmarks 2023", year="2023"),
                                        frow(source="Example Alpha", report="Alpha SaaS Benchmarks 2023", year="2023", value="90")])
        load_report(lib, "alpha-2024", [frow(source="Example Alpha", report="Alpha Annual Survey", year="2024")])
        load_report(lib, "beta-2024", [frow(source="Example Beta", report="Private Company Survey", year="2024")])
        lib.conn.execute("INSERT INTO slice_map (dimension, raw_lower, std_value, status, report_slug) VALUES ('market','b2b','b2b_saas','safe','alpha-2023')")
        lib.conn.execute("INSERT INTO slice_map (dimension, raw_lower, std_value, status, report_slug) VALUES ('market','all','b2b_saas','safe','')")
        lib.conn.execute("INSERT INTO slice_map (dimension, raw_lower, std_value, status, report_slug) VALUES ('market','b2b','b2b_saas','safe','alpha-2024')")
        lib.conn.commit()
    finally:
        lib.close()
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    yield appmod, c


def _count(appmod, sql, *a):
    lib = appmod._lib()
    try:
        return lib.conn.execute(sql, a).fetchone()[0]
    finally:
        lib.close()


# --- delete ------------------------------------------------------------------------------------------------

def test_delete_confirm_page_lists_what_goes(env):
    appmod, c = env
    r = c.get("/admin/fpa-buddy/figures/alpha-2023/delete")
    assert r.status_code == 200
    assert "2 stored figures" in r.text and "1 slice map row" in r.text
    assert "restoring a backup or reloading the zip" in r.text


def test_delete_removes_figures_and_scoped_slice_rows_not_global_and_records_it(env):
    appmod, c = env
    r = c.post("/admin/fpa-buddy/figures/alpha-2023/delete", data={"typed_slug": "alpha-2023"})
    assert r.status_code == 200 and "Deleted alpha-2023" in r.text
    assert _count(appmod, "SELECT COUNT(*) FROM benchmark_reports WHERE report_slug='alpha-2023'") == 0
    assert _count(appmod, "SELECT COUNT(*) FROM benchmark_figures WHERE report_slug='alpha-2023'") == 0
    assert _count(appmod, "SELECT COUNT(*) FROM slice_map WHERE report_slug='alpha-2023'") == 0
    assert _count(appmod, "SELECT COUNT(*) FROM slice_map WHERE report_slug=''") == 1          # global kept
    assert _count(appmod, "SELECT COUNT(*) FROM slice_map WHERE report_slug='alpha-2024'") == 1  # another report's kept
    assert _count(appmod, "SELECT COUNT(*) FROM benchmark_figures WHERE report_slug='alpha-2024'") == 1
    lib = appmod._lib()
    try:
        rec = lib.list_report_deletes()
    finally:
        lib.close()
    assert len(rec) == 1 and rec[0]["report_slug"] == "alpha-2023" and rec[0]["deleted_by"] == "admin"
    assert rec[0]["figures_removed"] == 2 and rec[0]["slice_rows_removed"] == 1
    assert "Recent deletes" in c.get("/admin/fpa-buddy/figures").text


def test_wrong_slug_deletes_nothing(env):
    appmod, c = env
    r = c.post("/admin/fpa-buddy/figures/alpha-2023/delete", data={"typed_slug": "alpha-2024"})
    assert r.status_code == 400 and "Nothing was deleted" in r.text
    assert _count(appmod, "SELECT COUNT(*) FROM benchmark_reports") == 3
    assert _count(appmod, "SELECT COUNT(*) FROM benchmark_figures") == 4
    assert _count(appmod, "SELECT COUNT(*) FROM benchmark_report_deletes") == 0


def test_delete_needs_an_admin_session(env):
    appmod, c = env
    from fastapi.testclient import TestClient
    anon = TestClient(appmod.app)
    assert anon.post("/admin/fpa-buddy/figures/alpha-2023/delete", data={"typed_slug": "alpha-2023"}).status_code == 401
    tok = anon.post("/admin/fpa-buddy/figures/alpha-2023/delete", data={"typed_slug": "alpha-2023"}, headers={"X-Save-Token": "savetok"})
    assert tok.status_code == 401
    assert _count(appmod, "SELECT COUNT(*) FROM benchmark_reports") == 3


# --- loader ------------------------------------------------------------------------------------------------

HEAD = "report_slug\tdisplay_name\tseries\tsample_note\tkind\n"


def _plan(appmod, tsv):
    from linklib import report_meta as rm
    rows, errs = rm.parse_meta_tsv(tsv)
    assert not errs
    lib = appmod._lib()
    try:
        return rm.plan_meta(lib, rows)
    finally:
        lib.close()


def test_preview_flags_each_error_type_and_writes_nothing(env):
    appmod, c = env
    tsv = (HEAD + "nope\tX 2025\t\t\t\n"
           "alpha-2023\tAlpha Benchmarks\t\t\t\n"
           "alpha-2024\tAlpha Annual 2024\t\t" + "x" * 201 + "\t\n"
           "beta-2024\tBeta Survey 2024\t\t\tdraft\n")
    plan = _plan(appmod, tsv)
    errs = " ".join(plan["errors"])
    assert "not a loaded report" in errs and "four-digit year" in errs and "limit is 200" in errs and "benchmark or reference" in errs
    assert plan["bad"] == 4
    r = c.post("/admin/fpa-buddy/figures/report-meta-preview", files={"tsv": ("m.tsv", tsv.encode(), "text/tab-separated-values")})
    assert r.status_code == 400 and "Nothing can be loaded" in r.text
    assert all(x["report_override"] == "" and x["series_override"] == "" for x in appmod._lib().list_benchmark_reports())
    assert _count(appmod, "SELECT COUNT(*) FROM benchmark_reports WHERE sample_note IS NOT NULL") == 0


def test_month_and_year_name_is_accepted_and_target_shows_amber(env):
    appmod, _ = env
    plan = _plan(appmod, HEAD + "alpha-2024\tAlpha Pulse May 2026\t\t" + "y" * 150 + "\t\n")
    assert plan["errors"] == [] and plan["rows"][0]["status"] == "changed"
    assert plan["rows"][0]["amber"]


def test_load_writes_only_nonblank_cells_and_dash_clears(env):
    appmod, c = env
    tsv = HEAD + "alpha-2023\tAlpha SaaS Benchmarks 2023\tAlpha SaaS Benchmarks\tPrivate B2B\treference\n" \
                 "alpha-2024\tAlpha SaaS Benchmarks 2024\tAlpha SaaS Benchmarks\t\t\n"
    r = c.post("/admin/fpa-buddy/figures/report-meta-load", data={"tsv_text": tsv})
    assert r.status_code == 200 and "2 changed" in r.text
    reps = {x["report_slug"]: x for x in appmod._lib().list_benchmark_reports()}
    assert reps["alpha-2024"]["report"] == "Alpha SaaS Benchmarks 2024" and reps["alpha-2024"]["report_override"] == "Alpha SaaS Benchmarks 2024"
    assert reps["alpha-2024"]["sample_note"] in (None, "") and reps["alpha-2024"]["kind"] == "benchmark"   # blank left alone
    assert reps["alpha-2023"]["report_override"] == "Alpha SaaS Benchmarks 2023"   # the loaded name given again is a confirmed display name
    assert reps["alpha-2023"]["sample_note"] == "Private B2B" and reps["alpha-2023"]["kind"] == "reference"
    clear = HEAD + "alpha-2024\t-\t-\t\t\nalpha-2023\t\t\t-\t\n"
    c.post("/admin/fpa-buddy/figures/report-meta-load", data={"tsv_text": clear})
    reps = {x["report_slug"]: x for x in appmod._lib().list_benchmark_reports()}
    assert reps["alpha-2024"]["report"] == "Alpha Annual Survey" and reps["alpha-2024"]["series_override"] == ""
    assert not reps["alpha-2023"]["sample_note"] and reps["alpha-2023"]["kind"] == "reference"


def test_series_split_warning_names_the_editions_left_behind(env):
    appmod, c = env
    # Both Alpha reports share the derived series only after 2024 is renamed to match; renaming 2023 alone to a new
    # series leaves nothing behind, but moving only the 2024 edition out of a joined series splits it.
    tsv = HEAD + "alpha-2023\tAlpha SaaS Benchmarks 2023\tAlpha SaaS Benchmarks\t\t\nalpha-2024\tAlpha SaaS Benchmarks 2024\tAlpha SaaS Benchmarks\t\t\n"
    c.post("/admin/fpa-buddy/figures/report-meta-load", data={"tsv_text": tsv})
    plan = _plan(appmod, HEAD + "alpha-2024\t\tAlpha Annual\t\t\n")
    assert plan["errors"] == [] and len(plan["warnings"]) == 1
    w = plan["warnings"][0]
    assert "would split" in w and "Alpha SaaS Benchmarks 2023" in w and "Alpha SaaS Benchmarks 2024" in w
    r = c.post("/admin/fpa-buddy/figures/report-meta-preview", files={"tsv": ("m.tsv", (HEAD + "alpha-2024\t\tAlpha Annual\t\t\n").encode(), "text/plain")})
    assert r.status_code == 200 and "would split" in r.text and "Load 1 change" in r.text   # a warning, not an error


def test_export_round_trips_as_all_unchanged(env):
    appmod, c = env
    tsv = c.get("/admin/fpa-buddy/figures/report-meta-export").text
    assert tsv.splitlines()[0] == HEAD.strip() + "\treprint_urls\tshort_name\tpublished\treport_type\tlisted\tcurrent_name"
    assert "Private Company Survey" in tsv                    # a legacy name with no year still shows (current_name) and round-trips
    plan = _plan(appmod, tsv)
    assert plan["errors"] == [] and plan["new"] == 0 and plan["unchanged"] == 3


# --- citations ---------------------------------------------------------------------------------------------

def _row(**kw):
    base = {"report_slug": "x", "source": "Example Alpha", "report": "Alpha SaaS Benchmarks 2025", "report_year": "2025",
            "link": "", "report_named": True}
    base.update(kw)
    return base


def test_citation_shows_display_name_with_no_source_prefix():
    from linklib import benchmark_prestep as bp
    assert bp._doc_title(_row()) == "Alpha SaaS Benchmarks 2025"
    lab = fg.report_cite_label(_row())
    from linklib.citation_label import label_text
    assert label_text({"label": lab}) == "Alpha SaaS Benchmarks 2025"


def test_unnamed_report_keeps_the_source_prefix():
    from linklib import benchmark_prestep as bp
    r = _row(report="2026 Startup Benchmarks Report", report_named=False)
    assert bp._doc_title(r) == "Example Alpha, 2026 Startup Benchmarks Report (2025)"


def test_find_figures_marks_a_report_with_an_admin_name_as_named(env):
    appmod, c = env
    c.post("/admin/fpa-buddy/figures/report-meta-load", data={"tsv_text": HEAD + "alpha-2024\tAlpha SaaS Benchmarks 2024\t\t\t\n"})
    lib = appmod._lib()
    try:
        res = fg.find_figures(lib, "Net revenue retention")
    finally:
        lib.close()
    by = {r["report_slug"]: r for r in res["rows"]}
    assert by["alpha-2024"]["report_named"] is True and by["beta-2024"]["report_named"] is False
