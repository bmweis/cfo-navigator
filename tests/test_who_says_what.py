"""The members-only "who says what" grid (reports page PR 2, 2026-12-31): each report's own figure for one metric, side by
side, with agreement or a split named only under the consensus rule (same definition, band, period and statistic). Behind
sign-in because it prints paid-report figures (Brian, 2026-12-31). Fixtures are INVENTED in the stored shape."""
import importlib
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from figures_fixtures import frow, load_report, seed_registry  # noqa: E402

NRR = "Net revenue retention"
BAND = "$10M-$20M"


def _r(source, value, *, period="FY2098", band=BAND, den="percent of beginning ARR", stat="median", page="14"):
    return frow(source=source, report=f"{source} Benchmarks 2099", band=band, metric=NRR, denominator=den, statistic=stat,
                value=str(value), data_period=period, page=page)


@pytest.fixture
def make(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)

    def build(reports):
        lib = appmod._lib()
        try:
            seed_registry(lib)
            lib.create_user("member1", "supersecret", role="user")
            for slug, rows in reports.items():
                load_report(lib, slug, rows)
        finally:
            lib.close()
        return appmod
    return build


def _grid(appmod, metric=NRR, band=BAND):
    from linklib import who_says_what as wsw
    lib = appmod._lib()
    try:
        return wsw.grid(lib, metric, band)
    finally:
        lib.close()


def _client(appmod, who=None):
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    if who == "member":
        c.post("/login", data={"username": "member1", "password": "supersecret"}, follow_redirects=False)
    return c


def test_anonymous_visitors_go_to_login(make):
    appmod = make({"a-2099": [_r("Alpha", 101)]})
    r = _client(appmod).get(f"/tools/fpa-buddy/reports/compare?metric={NRR}", follow_redirects=False)
    assert r.status_code in (302, 303) and "/login" in r.headers["location"]


def test_one_row_per_report_with_its_own_figure_band_period_definition_and_page(make):
    appmod = make({"a-2099": [_r("Alpha", 101, page="14"), _r("Alpha", 95, stat="p25")], "b-2099": [_r("Beta", 104, page="9")]})
    g = _grid(appmod)
    rows = {r["report"]: r for r in g["rows"]}
    assert len(g["rows"]) == 2
    a = [v for k, v in rows.items() if k.startswith("Alpha")][0]
    assert (a["figure"], a["statistic"], a["band"], a["period"], a["page"]) == ("101%", "median", "$10-20M", "fiscal 2098", "14")
    assert a["definition"] == "percent of beginning ARR"


def test_two_reports_that_measure_it_the_same_way_and_match_agree(make):
    appmod = make({"a-2099": [_r("Alpha", 101)], "b-2099": [_r("Beta", 101)]})
    lines = _grid(appmod)["lines"]
    assert len(lines) == 1 and "agree: 101%" in lines[0]


def test_same_definition_band_period_and_statistic_with_different_figures_is_a_split(make):
    appmod = make({"a-2099": [_r("Alpha", 101)], "b-2099": [_r("Beta", 108)]})
    lines = _grid(appmod)["lines"]
    assert len(lines) == 1 and "print different figures" in lines[0] and "101%" in lines[0] and "108%" in lines[0]


def test_a_different_period_or_definition_is_neither_agreement_nor_split(make):
    from linklib import who_says_what as wsw
    appmod = make({"a-2099": [_r("Alpha", 101)], "b-2099": [_r("Beta", 101, period="FY2097")],
                   "c-2099": [_r("Gamma", 101, den="percent of ARR a year earlier")]})
    assert _grid(appmod)["lines"] == [wsw.NO_TWO]


def test_a_blank_statistic_reads_statistic_not_printed_and_never_joins_a_group(make):
    from linklib import who_says_what as wsw
    appmod = make({"a-2099": [_r("Alpha", 101)], "b-2099": [_r("Beta", 101, stat="")]})
    g = _grid(appmod)
    beta = [r for r in g["rows"] if r["report"].startswith("Beta")][0]
    assert beta["statistic"] == "statistic not printed"
    assert g["lines"] == [wsw.NO_TWO]


def test_a_member_sees_the_grid_and_the_line(make):
    appmod = make({"a-2099": [_r("Alpha", 101)], "b-2099": [_r("Beta", 108)]})
    html = _client(appmod, "member").get("/tools/fpa-buddy/reports/compare", params={"metric": NRR, "band": BAND}).text
    assert "Who says what: Net revenue retention at $10M-$20M" in html
    assert "101%" in html and "108%" in html and "print different figures" in html


def test_guard_nothing_is_averaged_or_blended(make):
    # guard: the page never computes a figure of its own
    appmod = make({"a-2099": [_r("Alpha", 100)], "b-2099": [_r("Beta", 110)]})
    html = _client(appmod, "member").get("/tools/fpa-buddy/reports/compare", params={"metric": NRR, "band": BAND}).text
    low = html.lower()
    assert "105%" not in html and "average" not in low.replace("nothing here is averaged", "") and "blended" not in low


def test_no_metric_picked_shows_the_picker(make):
    appmod = make({"a-2099": [_r("Alpha", 101)]})
    html = _client(appmod, "member").get("/tools/fpa-buddy/reports/compare").text
    assert "Pick a metric" in html and f'<option value="{NRR}"' in html


def test_the_reports_list_links_to_the_grid(make):
    appmod = make({"a-2099": [_r("Alpha", 101)]})
    assert 'href="/tools/fpa-buddy/reports/compare"' in _client(appmod, "member").get("/tools/fpa-buddy/reports").text
