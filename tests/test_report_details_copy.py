"""The Benchmark figures admin's report file is "Report details", not "Report names" (Brian, 2027-01-01: make it clear
the upload can update any of its columns). Only report_slug plus the columns being changed are needed, which the
loader already allowed; the page used to say five columns were required. Fixtures are INVENTED."""
import importlib
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from figures_fixtures import frow, load_report  # noqa: E402


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    lib = appmod._lib()
    try:
        load_report(lib, "bench-2099", [frow()])
    finally:
        lib.close()
    return appmod


def _admin(app):
    from fastapi.testclient import TestClient
    c = TestClient(app.app)
    c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    return c


def test_the_section_is_called_report_details_and_names_every_column(app):
    html = _admin(app).get("/admin/fpa-buddy/figures").text
    assert '<h2 id="report-names"' in html                       # the anchor stays, so old links still land
    assert ">Report details</h2>" in html and "Report details (TSV)" in html
    assert "Export report details as TSV" in html
    for col in ("display_name", "series", "sample_note", "kind", "reprint_urls", "short_name",
                "published", "report_type", "listed"):
        assert f"<code>{col}</code>" in html, col


def test_the_page_no_longer_says_five_columns_are_required(app):
    html = _admin(app).get("/admin/fpa-buddy/figures").text
    assert "Header line required: <code>report_slug</code>, <code>display_name</code>" not in html
    assert "only the columns you want to change" in html


def test_a_file_of_slug_and_one_column_previews_and_loads(app):
    c = _admin(app)
    tsv = b"report_slug\treport_type\nbench-2099\tGTM\n"
    prev = c.post("/admin/fpa-buddy/figures/report-meta-preview", files={"tsv": ("t.tsv", tsv, "text/tab-separated-values")})
    assert prev.status_code == 200 and "Preview report details" in prev.text and "GTM" in prev.text
    done = c.post("/admin/fpa-buddy/figures/report-meta-load", data={"tsv_text": tsv.decode()})
    assert done.status_code == 200 and "Report details loaded: 1 changed" in done.text
    lib = app._lib()
    try:
        row = lib.conn.execute("SELECT report_type, report_override, kind FROM benchmark_reports WHERE report_slug='bench-2099'").fetchone()
    finally:
        lib.close()
    assert (row["report_type"], row["report_override"], row["kind"]) == ("GTM", "", "benchmark")


def test_a_header_with_no_loadable_column_names_every_column(app):
    from linklib import report_meta as rm
    _rows, errs = rm.parse_meta_tsv("report_slug\tnotes\nbench-2099\tx\n")
    assert errs and all(c in errs[0] for c in ("published", "report_type", "listed", "short_name"))


def test_the_export_file_is_named_report_details(app):
    r = _admin(app).get("/admin/fpa-buddy/figures/report-meta-export")
    assert r.status_code == 200 and 'filename="report-details-' in r.headers["content-disposition"]


def test_the_hub_card_describes_the_reports_page_fields(app):
    html = _admin(app).get("/admin").text
    assert "Report details" in html and "publish quarter" in html


# --- the Buddy page links to the members-only reports list (Brian, 2027-01-01: "there's no link to it from the buddy page")

def test_the_buddy_page_links_to_the_reports_list_next_to_how_it_works(app):
    html = _admin(app).get("/tools/fpa-buddy").text
    i = html.index('class="ask-teaser"')
    teaser = html[i:html.index("</p>", i)]
    assert 'href="/tools/fpa-buddy/how-it-works"' in teaser
    assert 'href="/tools/fpa-buddy/reports"' in teaser and "Benchmark reports" in teaser


def test_guard_signed_out_visitors_still_go_to_sign_in_for_both_pages(app):
    from fastapi.testclient import TestClient
    c = TestClient(app.app)
    for path in ("/tools/fpa-buddy", "/tools/fpa-buddy/reports"):
        r = c.get(path, follow_redirects=False)
        assert r.status_code in (302, 303) and "/login" in r.headers["location"], path
