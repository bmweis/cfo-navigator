"""Members-only benchmark reports page (2026-12-31, reports page PR 1; Phase 1 Option B, Brian's pick, list and grid behind
sign-in). Three new benchmark_reports fields (published quarter, type, listed), editable on the per-report edit page and in the
report metadata TSV; /tools/fpa-buddy/reports lists the listed reports newest quarter first; the explainer on the public
how-it-works page gains a section on where benchmark numbers come from. Fixtures are INVENTED in the stored shape."""
import importlib
import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from figures_fixtures import frow, load_report  # noqa: E402

SENTENCE_845 = "After an answer is written, code checks each figure's citation and repairs any flagged sentence."


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    lib = appmod._lib()
    try:
        lib.create_user("member1", "supersecret", role="user")
        load_report(lib, "alpha-2099", [frow(source="Alpha Partners", report="Alpha Benchmarks 2099"), frow()])
        load_report(lib, "beta-2098", [frow(source="Beta Capital", report="Beta Survey 2098", year="2098")])
        load_report(lib, "gamma-2099", [frow(source="Gamma", report="Gamma Index 2099")])
        load_report(lib, "delta-2097", [frow(source="Delta", report="Delta Report 2097", year="2097")])
        lib.set_report_landing_manual("alpha-2099", "https://alpha.example.test/benchmarks")
    finally:
        lib.close()
    yield appmod


def _client(appmod, who=None):
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    if who == "admin":
        c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    elif who == "member":
        c.post("/login", data={"username": "member1", "password": "supersecret"}, follow_redirects=False)
    return c


def _list(appmod, slug, published="", report_type="", listed=True):
    lib = appmod._lib()
    try:
        assert lib.set_report_listing(slug, published=published, report_type=report_type, listed=listed)
    finally:
        lib.close()


def _rows(appmod):
    lib = appmod._lib()
    try:
        return appmod._reports_page_rows(lib)
    finally:
        lib.close()


def _report(appmod, slug):
    lib = appmod._lib()
    try:
        return lib.get_benchmark_report(slug)
    finally:
        lib.close()


# ---- who can see it ----

def test_anonymous_visitors_go_to_login(env):
    r = _client(env).get("/tools/fpa-buddy/reports", follow_redirects=False)
    assert r.status_code in (302, 303) and "/login" in r.headers["location"]


def test_members_and_admin_see_the_page(env):
    _list(env, "alpha-2099", "4Q'99", "Survey")
    for who in ("member", "admin"):
        r = _client(env, who).get("/tools/fpa-buddy/reports")
        assert r.status_code == 200 and "Alpha Benchmarks 2099" in r.text, who


def test_guard_how_it_works_stays_public(env):
    # guard: passes on main too
    assert _client(env).get("/tools/fpa-buddy/how-it-works", follow_redirects=False).status_code == 200


# ---- what it lists ----

def test_only_listed_reports_show_and_the_footnote_counts_the_rest(env):
    _list(env, "alpha-2099", "4Q'99", "Survey")
    _list(env, "beta-2098", "2Q'98", "Index")
    html = _client(env, "member").get("/tools/fpa-buddy/reports").text
    assert "Alpha Benchmarks 2099" in html and "Beta Survey 2098" in html
    assert "Gamma Index 2099" not in html and "Delta Report 2097" not in html
    assert "Some reports are hidden from this list (2 of 4)." in html


def test_a_new_report_is_not_listed_until_an_admin_lists_it(env):
    assert _report(env, "gamma-2099")["listed"] == 0
    rows, n_listed, n_all = _rows(env)
    assert rows == [] and n_listed == 0 and n_all == 4
    assert "No reports are listed yet." in _client(env, "member").get("/tools/fpa-buddy/reports").text


def test_order_is_newest_quarter_then_year_with_blank_quarters_last(env):
    _list(env, "beta-2098", "1Q'99")
    _list(env, "alpha-2099", "4Q'99")
    _list(env, "gamma-2099", "")          # no quarter: sorts by year, below the dated ones
    _list(env, "delta-2097", "")
    assert [r["slug"] for r in _rows(env)[0]] == ["alpha-2099", "beta-2098", "gamma-2099", "delta-2097"]


def test_the_sticker_marks_only_the_newest_quarter_at_most_twice(env):
    for s in ("alpha-2099", "beta-2098", "gamma-2099"):
        _list(env, s, "4Q'99")
    _list(env, "delta-2097", "1Q'99")
    rows = _rows(env)[0]
    assert sum(r["new"] for r in rows) == 2
    assert not [r for r in rows if r["slug"] == "delta-2097"][0]["new"]
    assert _client(env, "member").get("/tools/fpa-buddy/reports").text.count("New this quarter") == 2


def test_no_sticker_when_no_report_has_a_quarter(env):
    _list(env, "alpha-2099", "")
    assert not any(r["new"] for r in _rows(env)[0])


def test_each_name_is_the_display_name_linked_to_the_publisher(env):
    _list(env, "alpha-2099", "4Q'99", "Survey")
    _list(env, "beta-2098", "2Q'98", "Index")
    html = _client(env, "member").get("/tools/fpa-buddy/reports").text
    assert re.search(r'<a class="rp-title" href="https://alpha\.example\.test/benchmarks"[^>]*>Alpha Benchmarks 2099</a>', html)
    assert '<span class="rp-title">Beta Survey 2098</span>' in html       # no landing URL: the name, unlinked
    assert ".pdf" not in html.lower()
    assert "Alpha Partners &middot; Survey &middot; 2 figures" in html


# ---- the three fields: edit page, TSV, reload ----

def test_quarters_are_read_in_any_common_shape():
    from linklib.db import Library
    for raw in ("4Q'26", "4q26", "Q4 2026", "Q4'26", "4Q\u201926"):
        assert Library.clean_published(raw) == "4Q'26", raw
    assert Library.clean_published("") == ""
    with pytest.raises(ValueError):
        Library.clean_published("Fall 2026")


def test_the_edit_page_saves_the_three_fields(env):
    c = _client(env, "admin")
    html = c.get("/admin/fpa-buddy/figures/gamma-2099/edit").text
    assert 'name="published"' in html and 'name="report_type"' in html and 'name="listed"' in html
    form = {"source": "Gamma", "report": "Gamma Index 2099", "report_year": "2099", "landing_url": "", "cited_source": "",
            "cited_source_metric": "", "listing_form": "1", "published": "q3 2099", "report_type": "  Index ", "listed": "1"}
    r = c.post("/admin/fpa-buddy/figures/gamma-2099/edit", data=form)
    assert r.status_code == 200 and "Published" in r.text
    rep = _report(env, "gamma-2099")
    assert (rep["published"], rep["report_type"], rep["listed"]) == ("3Q'99", "Index", 1)


def test_a_bad_quarter_on_the_edit_page_saves_nothing(env):
    c = _client(env, "admin")
    form = {"source": "Gamma", "report": "Gamma Index 2099", "report_year": "2099", "landing_url": "", "cited_source": "",
            "cited_source_metric": "", "listing_form": "1", "published": "Fall", "report_type": "Index", "listed": "1"}
    r = c.post("/admin/fpa-buddy/figures/gamma-2099/edit", data=form)
    assert r.status_code == 400 and "quarter like 4Q" in r.text
    rep = _report(env, "gamma-2099")
    assert (rep["published"], rep["report_type"], rep["listed"]) == ("", "", 0)


def test_guard_an_edit_form_without_the_listing_fields_leaves_them_alone(env):
    # guard: a caller that does not send the listing fields never unlists a report
    _list(env, "gamma-2099", "4Q'99", "Index")
    c = _client(env, "admin")
    form = {"source": "Gamma", "report": "Gamma Index 2099", "report_year": "2099", "landing_url": "", "cited_source": "",
            "cited_source_metric": ""}
    assert c.post("/admin/fpa-buddy/figures/gamma-2099/edit", data=form).status_code == 200
    assert _report(env, "gamma-2099")["listed"] == 1


def test_the_metadata_tsv_loads_and_exports_the_three_fields(env):
    from linklib import report_meta as rm
    lib = env._lib()
    try:
        rows, errs = rm.parse_meta_tsv("report_slug\tpublished\treport_type\tlisted\n"
                                       "alpha-2099\tQ4 2099\tSurvey\tyes\nbeta-2098\t-\t\tno\n")
        assert not errs
        plan = rm.plan_meta(lib, rows)
        assert not plan["errors"] and plan["new"] == 1
        lib.apply_report_meta(plan["writes"])
        rep = lib.get_benchmark_report("alpha-2099")
        assert (rep["published"], rep["report_type"], rep["listed"]) == ("4Q'99", "Survey", 1)
        out = rm.export_meta_tsv(lib)
        head = out.splitlines()[0].split("\t")
        line = [ln for ln in out.splitlines() if ln.startswith("alpha-2099\t")][0].split("\t")
        assert line[head.index("published")] == "4Q'99" and line[head.index("listed")] == "yes"
        back = rm.plan_meta(lib, rm.parse_meta_tsv(out)[0])
        assert not back["errors"] and back["new"] == 0          # the export loads back as unchanged
    finally:
        lib.close()


def test_a_bad_tsv_value_blocks_the_load(env):
    from linklib import report_meta as rm
    lib = env._lib()
    try:
        rows, _ = rm.parse_meta_tsv("report_slug\tpublished\tlisted\nalpha-2099\tsoon\tmaybe\n")
        plan = rm.plan_meta(lib, rows)
        assert len(plan["errors"]) == 2 and plan["writes"] == []
    finally:
        lib.close()


def test_a_reload_keeps_the_three_fields(env):
    _list(env, "gamma-2099", "4Q'99", "Index")
    lib = env._lib()
    try:
        load_report(lib, "gamma-2099", [frow(source="Gamma", report="Gamma Index 2099"), frow()])
    finally:
        lib.close()
    rep = _report(env, "gamma-2099")
    assert (rep["published"], rep["report_type"], rep["listed"]) == ("4Q'99", "Index", 1)


# ---- the explainer and the links ----

def test_the_explainer_carries_the_citation_check_sentence_word_for_word(env):
    html = _client(env).get("/tools/fpa-buddy/how-it-works").text
    assert "Where the benchmark numbers come from" in html
    assert SENTENCE_845.replace("'", "&#x27;") in html or SENTENCE_845 in html
    assert html.index("Where the benchmark numbers come from") < html.index("How much effort to spend")
    assert 'href="/tools/fpa-buddy/reports"' in html and "Members can see the reports" in html


def test_the_buddy_page_links_to_the_reports_page_and_public_pages_do_not(env):
    assert 'href="/tools/fpa-buddy/reports"' in _client(env, "member").get("/tools/fpa-buddy").text
    assert 'href="/tools/fpa-buddy/reports"' not in _client(env).get("/current-feed").text
