"""Digests list and delete on /admin/fpa-buddy/digests, and report quarters suggested from digests' published dates
(2027-01-01, the build plan's "digests list and delete" item; Brian: the quarters were captured when each report was
added, and he shouldn't have to enter them again). Fixtures are INVENTED."""
import importlib
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from figures_fixtures import frow, load_report  # noqa: E402

from linklib.db import Article, DIGEST_TAG  # noqa: E402

LAND = "https://www.example-bench.test/report-2099/"


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    return appmod


def _report(lib, slug, *, landing=LAND, year="2099", source="Example Bench", title=None):
    load_report(lib, slug, [frow(source=source, report=title or f"{source} Benchmarks {year}", year=year)])
    if landing:
        lib.set_report_landing_manual(slug, landing)


def _digest(lib, url, published, *, title="Example Bench Benchmarks 2099 (digest: growth)", tags=(DIGEST_TAG,)):
    return lib.upsert(Article(url=url, title=title, source="Example Bench (digest)", summary="s",
                              content="Digest text. " * 20, tags=list(tags), published_at=published))


def _with(app, fn):
    lib = app._lib()
    try:
        return fn(lib)
    finally:
        lib.close()


def _admin(app):
    from fastapi.testclient import TestClient
    c = TestClient(app.app)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    return c


def test_signed_out_visitors_cannot_list_or_delete(app):
    from fastapi.testclient import TestClient
    aid = _with(app, lambda lib: _digest(lib, "https://example-bench.test/report-2099?digest=growth", "2099-05-01T00:00:00+00:00"))
    c = TestClient(app.app)
    assert c.get("/admin/fpa-buddy/digests", follow_redirects=False).status_code in (302, 303)
    assert c.post(f"/admin/fpa-buddy/digests/{aid}/delete").status_code == 401
    assert _with(app, lambda lib: lib.get_article(aid)) is not None


def test_the_page_lists_each_digest_with_its_report_month_and_a_delete_link(app):
    def setup(lib):
        _report(lib, "bench-2099")
        return _digest(lib, "https://example-bench.test/report-2099?digest=growth", "2099-05-01T00:00:00+00:00")
    aid = _with(app, setup)
    html = _admin(app).get("/admin/fpa-buddy/digests").text
    assert "Stored digests (1)" in html
    assert "Example Bench Benchmarks 2099 (digest: growth)" in html
    assert "May 2099" in html
    assert f'href="/admin/fpa-buddy/digests/{aid}/delete"' in html
    assert "No loaded report" not in html


def test_a_digest_whose_report_is_gone_is_flagged(app):
    _with(app, lambda lib: _digest(lib, "https://gone.test/old-report?digest=x", "2098-03-01T00:00:00+00:00"))
    html = _admin(app).get("/admin/fpa-buddy/digests").text
    assert "No loaded report" in html and "1 digest match no loaded report" in html


def test_delete_asks_first_then_removes_only_that_digest(app):
    def setup(lib):
        a = _digest(lib, "https://example-bench.test/report-2099?digest=a", "2099-05-01T00:00:00+00:00", title="Digest A")
        b = _digest(lib, "https://example-bench.test/report-2099?digest=b", "2099-05-01T00:00:00+00:00", title="Digest B")
        return a, b
    a, b = _with(app, setup)
    c = _admin(app)
    confirm = c.get(f"/admin/fpa-buddy/digests/{a}/delete").text
    assert "Delete this digest?" in confirm and "Digest A" in confirm
    assert _with(app, lambda lib: lib.get_article(a)) is not None      # the confirm page writes nothing
    done = c.post(f"/admin/fpa-buddy/digests/{a}/delete")
    assert done.status_code == 200 and "Deleted digest" in done.text
    assert _with(app, lambda lib: lib.get_article(a)) is None
    assert _with(app, lambda lib: lib.get_article(b)) is not None


def test_guard_an_ordinary_article_is_never_deleted_here(app):
    aid = _with(app, lambda lib: _digest(lib, "https://blog.test/post", "2099-05-01T00:00:00+00:00", tags=("finance",)))
    c = _admin(app)
    r = c.post(f"/admin/fpa-buddy/digests/{aid}/delete")
    assert r.status_code == 404 and "not a stored digest" in r.text
    assert _with(app, lambda lib: lib.get_article(aid)) is not None


def test_quarters_come_from_digest_months_matched_by_landing_page(app):
    from linklib import digest_admin as da

    def setup(lib):
        _report(lib, "bench-2099")                                             # www. and a trailing slash
        _digest(lib, "https://example-bench.test/report-2099?digest=growth", "2099-05-01T00:00:00+00:00")
        _digest(lib, "https://example-bench.test/report-2099?digest=retention", "2099-06-15T00:00:00+00:00")
        return da.suggest_published(lib)
    s = _with(app, setup)
    assert s["suggested"] == [{"slug": "bench-2099", "published": "2Q'99", "from": "May 2099"}]


def test_a_year_only_date_or_a_disagreement_is_never_a_quarter(app):
    from linklib import digest_admin as da

    def setup(lib):
        _report(lib, "a-2099", landing="https://a.test/r")
        _report(lib, "b-2099", landing="https://b.test/r", source="Other")
        _report(lib, "c-2099", landing="https://c.test/r", source="Third")
        _digest(lib, "https://a.test/r?digest=x", "2099-01-01T00:00:00+00:00")         # PUBLISHED: 2099
        _digest(lib, "https://b.test/r?digest=x", "2099-02-01T00:00:00+00:00")
        _digest(lib, "https://b.test/r?digest=y", "2099-08-01T00:00:00+00:00")
        return da.suggest_published(lib)
    s = _with(app, setup)
    assert s["suggested"] == []
    assert s["year_only"] == ["a-2099"] and s["disagree"] == ["b-2099"] and s["no_digest"] == ["c-2099"]


def test_two_editions_on_one_landing_page_are_told_apart_by_the_year_in_the_title(app):
    from linklib import digest_admin as da

    def setup(lib):
        _report(lib, "bench-2098", year="2098")
        _report(lib, "bench-2099", year="2099")
        _digest(lib, "https://example-bench.test/report-2099?digest=g98", "2098-04-01T00:00:00+00:00",
                title="Example Bench Benchmarks 2098 (digest: growth)")
        _digest(lib, "https://example-bench.test/report-2099?digest=g99", "2099-10-01T00:00:00+00:00",
                title="Example Bench Benchmarks 2099 (digest: growth)")
        return da.suggest_published(lib)
    got = {x["slug"]: x["published"] for x in _with(app, setup)["suggested"]}
    assert got == {"bench-2098": "2Q'98", "bench-2099": "4Q'99"}


def test_a_report_that_already_has_a_quarter_is_left_alone(app):
    from linklib import digest_admin as da

    def setup(lib):
        _report(lib, "bench-2099")
        lib.set_report_listing("bench-2099", published="1Q'99", report_type="", listed=False)
        _digest(lib, "https://example-bench.test/report-2099?digest=g", "2099-05-01T00:00:00+00:00")
        return da.suggest_published(lib)
    s = _with(app, setup)
    assert s["suggested"] == [] and s["already_set"] == 1


def test_the_suggested_file_loads_through_report_names_and_sets_only_the_quarter(app):
    from linklib import digest_admin as da
    from linklib import report_meta as rm

    def setup(lib):
        _report(lib, "bench-2099")
        _digest(lib, "https://example-bench.test/report-2099?digest=g", "2099-05-01T00:00:00+00:00")
        before = {k: v for k, v in dict(lib.conn.execute(
            "SELECT * FROM benchmark_reports WHERE report_slug='bench-2099'").fetchone()).items()}
        text = da.suggest_published_tsv(lib)
        rows, errs = rm.parse_meta_tsv(text)
        plan = rm.plan_meta(lib, rows)
        assert not errs and not plan["errors"]
        lib.apply_report_meta(plan["writes"])
        after = dict(lib.conn.execute("SELECT * FROM benchmark_reports WHERE report_slug='bench-2099'").fetchone())
        return text, before, after
    text, before, after = _with(app, setup)
    assert text == "report_slug\tpublished\nbench-2099\t2Q'99\n"
    assert after["published"] == "2Q'99"
    assert {k: v for k, v in after.items() if k != "published"} == {k: v for k, v in before.items() if k != "published"}


def test_the_page_offers_the_suggested_file(app):
    def setup(lib):
        _report(lib, "bench-2099")
        _digest(lib, "https://example-bench.test/report-2099?digest=g", "2099-05-01T00:00:00+00:00")
    _with(app, setup)
    c = _admin(app)
    html = c.get("/admin/fpa-buddy/digests").text
    assert "Report quarters from digests" in html and 'href="/admin/fpa-buddy/digests/report-quarters.tsv"' in html
    tsv = c.get("/admin/fpa-buddy/digests/report-quarters.tsv")
    assert tsv.status_code == 200 and tsv.text == "report_slug\tpublished\nbench-2099\t2Q'99\n"
