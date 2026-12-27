"""One disclosure chevron sitewide: the shared image is a stroked chevron, nothing draws a filled triangle,
and the /admin/checks row catches the ways one could come back."""
import re
from linklib import brand_check

SRC = open("webapp/app.py").read()
GOOD = ("""<style>:root{--indicator-size:14px;--indicator-disclosure-img:url("data:image/svg+xml,%3Csvg%3E%3Cpath d='M4.5 1.75L9.75 7L4.5 12.25'/%3E%3C/svg%3E");}
details > summary{list-style:none;}</style>""")


def test_the_live_source_passes():
    assert brand_check.disclosure_indicator_problems(SRC) == []


def test_good_fixture_passes():
    assert brand_check.disclosure_indicator_problems(GOOD) == []


def test_the_old_filled_triangle_token_fails():
    old = GOOD.replace("%3Cpath", "%3Cpolygon points='1.5,0.5 13,7 1.5,13.5' fill='%23002975'/%3E%3Cpath")
    assert any("filled shape" in p for p in brand_check.disclosure_indicator_problems(old))


def test_missing_token_and_missing_marker_hider_fail():
    ps = brand_check.disclosure_indicator_problems("<style>a{color:red}</style>")
    assert any("token is missing" in p for p in ps) and any("native summary marker" in p for p in ps)


def test_native_marker_rule_fails():
    for extra in ("details>summary::marker{color:red}", "details.x>summary{list-style:disclosure-closed}"):
        assert brand_check.disclosure_indicator_problems(GOOD + "\n" + extra + "\n"), extra


def test_a_glyph_triangle_and_an_inline_polygon_fail():
    assert brand_check.disclosure_indicator_problems(GOOD + "\n<span>&#9654;</span>")
    assert brand_check.disclosure_indicator_problems(GOOD + '\n<svg><polygon points="0,0 10,5 0,10"/></svg>')


def test_the_answer_disclosures_use_the_shared_image_not_a_border():
    css = SRC
    assert ".ask-src-disc>summary::before,.ask-sh details.ask-about>summary::before{" in css
    assert "border-right:1.5px solid var(--navy);border-bottom:1.5px solid var(--navy)" not in css


def test_the_row_is_on_admin_checks(tmp_path, monkeypatch):
    from webapp import checks
    rows = [r for r in checks.run_all() if r["name"] == "Disclosure indicator is the shared chevron"]
    assert rows and rows[0]["ok"]
