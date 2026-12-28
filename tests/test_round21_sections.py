"""A page value that is not a page number is a section (2026-12-28). Values are real stored `page` values:
bvp-nasdaq-emerging-cloud-index (figures 8680 "sheet Historic", 7278 "sheet EMCLOUD D7") and
metrics-ref-a16z-metrics-and-kpis (figure 32880 "Using NBA Metrics")."""
from linklib import figures as fg, page_tags as pt, table_render as tr
from webapp import answer_render as ar

SHEET, SHEET_D7, USING = "sheet Historic", "sheet EMCLOUD D7", "Using NBA Metrics"


def test_page_text_sections():
    assert fg.page_text(SHEET) == "sheet Historic"
    assert fg.page_text(USING) == 'section "Using NBA Metrics"'
    assert fg.page_text(SHEET_D7) == "sheet EMCLOUD D7"
    assert fg.page_text("p. 26") == "p. 26" and fg.page_text("47") == "p. 47"


def test_pages_text_lists_pages_then_sections():
    assert fg.pages_text([SHEET]) == "sheet Historic"
    assert fg.pages_text([USING]) == 'section "Using NBA Metrics"'
    assert fg.pages_text([SHEET, "p. 26", "16"]) == "pp. 16 and 26, sheet Historic"
    assert fg.pages_text(["p. 11", USING]) == 'p. 11, section "Using NBA Metrics"'
    assert fg.pages_text(["p. 9", "9"]) == "p. 9"


def test_prefix_strip_never_eats_a_word():
    assert fg.page_clean("pricing sheet") == "pricing sheet"
    assert fg.page_clean("pp. 11-12") == "11-12"


def test_page_cell():
    assert tr.page_cell([{"page": SHEET}], None) == "sheet Historic"
    assert tr.page_cell([{"page": USING}], None) == 'section "Using NBA Metrics"'


def test_section_never_gets_page_anchor():
    assert pt.pdf_page_url("https://x.test/r.pdf", [USING]) == "https://x.test/r.pdf"
    assert pt.pdf_page_url("https://x.test/r.pdf", [SHEET_D7]) == "https://x.test/r.pdf"
    assert pt.pdf_page_url("https://x.test/r.pdf", ["26", SHEET]) == "https://x.test/r.pdf#page=26"


def test_source_entry_lists_pages_then_section_and_anchors_only_the_page():
    c = {"n": 1, "type": "library", "title": "R", "url": "https://x.test/r.pdf", "pages": [SHEET, "p. 26"]}
    html = ar.sources_disclosure_html([c], "t", "[1]")
    assert "p. 26, sheet Historic" in html and "p. sheet" not in html
    assert "r.pdf#page=26" in html
    c2 = dict(c, pages=[USING])
    h2 = ar.sources_disclosure_html([c2], "t", "[1]")
    assert 'section &quot;Using NBA Metrics&quot;' in h2 or 'section "Using NBA Metrics"' in h2
    assert "#page=" not in h2 and "p. Using" not in h2
