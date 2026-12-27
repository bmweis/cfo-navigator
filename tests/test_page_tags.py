"""Page tags on report citations (2026-12, Option A, issue: "find each number in the source report").

A Sources entry for a benchmark report lists the pages of the rows THIS answer used; a table gets a Page column; a sentence keeps
its plain [n]. Fixtures are the real stored rows of production turns 352 (CAC payback, several reports) and 361 (S&M spend, with a
"See the numbers" table), read through the read-only MCP on 2026-12-27: figure keys, values and pages are as stored. Where a row
had no page recorded (or a note naming another page) the fixture says so in a comment. The model is stubbed, never called.

  352: High Alpha 2026 rows 46529/46530/46531 (median 11, p25 8, p75 21 at $20-50M, all "p. 11"); Mostly Metrics May 2026 rows
       34698/34699/34704 ($5-25M median 28, $25-50M median 37 and top quartile 31, all "p. 16"). That report's sample note names
       p. 26 (its department-spend page): no row of this answer is on p. 26, so p. 26 must never appear.
  361: Benchmarkit 2025 rows 4781/4782/4783 ("47"); KeyBanc 2026 row 48422 ("p. 32"); Emergence 2026 row 47815 ("24");
       High Alpha 2026 row 46472 ("p. 11").
"""
import json
import pathlib
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from linklib import figures as fg  # noqa: E402
from linklib import page_tags as pt  # noqa: E402
from linklib import table_render as tr  # noqa: E402
from linklib.benchmark_prestep import _row_identity, table_cite  # noqa: E402
from webapp.answer_render import sources_disclosure_html  # noqa: E402


# --- the helpers ---------------------------------------------------------------------------------------------------------

def test_page_text_prints_p_n_whatever_the_stored_form():
    assert fg.pages_text(["p. 11"]) == "p. 11"
    assert fg.pages_text(["p. 32"]) == "p. 32"
    assert fg.pages_text(["47"]) == "p. 47"
    assert fg.pages_text(["pp. 12-13"]) == "p. 12-13"
    assert fg.pages_text([]) == "" and fg.pages_text(["", None]) == ""


def test_two_pages_three_pages_and_no_cap_ascending_and_deduplicated():
    assert fg.pages_text(["p. 26", "16"]) == "pp. 16 and 26"
    assert fg.pages_text(["p. 26", "16", "10"]) == "pp. 10, 16 and 26"
    assert fg.pages_text(["9", "p. 9", "9"]) == "p. 9"
    many = [str(n) for n in (40, 3, 12, 7, 25, 18, 31, 2)]
    assert fg.pages_text(many) == "pp. 2, 3, 7, 12, 18, 25, 31 and 40"        # numeric order, not text order, and no cap


def test_a_pdf_landing_url_gets_page_n_only_for_exactly_one_page():
    pdf = "https://example.test/files/report.pdf"
    assert pt.pdf_page_url(pdf, ["16"]) == pdf + "#page=16"
    assert pt.pdf_page_url(pdf + "?v=2", ["p. 16"]) == pdf + "?v=2#page=16"
    assert pt.pdf_page_url(pdf, ["16", "26"]) == pdf and pt.pdf_page_url(pdf, []) == pdf
    assert pt.pdf_page_url("https://example.test/report", ["16"]) == "https://example.test/report"
    assert pt.pdf_page_url(pdf + "#page=2", ["16"]) == pdf + "#page=2"


# --- rows, as stored -----------------------------------------------------------------------------------------------------

def row(key, slug, source, report, year, period, band, metric, den, stat, val, page, unit="months", segment="", **kw):
    r = {"figure_key": key, "report_slug": slug, "source": source, "report": report, "report_year": year, "report_named": True,
         "data_period": period, "band": band, "segment": segment, "metric": metric, "denominator": den, "statistic": stat,
         "value": str(val), "value_num": float(val), "unit": unit, "n": "", "page": page, "match": "exact", "basis_group": "",
         "other_basis": False, "band_context": False, "family_key": "series: " + source.lower(), "std": {}}
    r.update(kw)
    return r


HA = ("high-alpha-2026", "High Alpha", "High Alpha SaaS Benchmarks 2026", "2026")
MM = ("mm-benchmarking-1q26", "Mostly Metrics", "Mostly Metrics Benchmarking Club, May 2026", "2026")
BK25 = ("benchmarkit-saas-performance-2025", "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2025", "2025")
KB = ("kbcm-2026", "KeyBanc Capital Markets", "KeyBanc AI x Software Benchmark 2026", "2026")
EM = ("emergence-beyond-benchmarks-2026", "Emergence Capital", "Emergence Beyond Benchmarks 2026", "2026")
MMDEN = "[(LTM S&M + COGS) / new ARR] x 12"
HADEN = "months of subscription gross margin"
ROWS_352 = [
    row(46529, *HA, "Q2 2026", "$20-50M", "CAC payback", HADEN, "median", 11, "p. 11"),
    row(46530, *HA, "Q2 2026", "$20-50M", "CAC payback", HADEN, "p25", 8, "p. 11"),
    row(46531, *HA, "Q2 2026", "$20-50M", "CAC payback", HADEN, "p75", 21, "p. 11"),
    # note: "also printed on p. 12" was added for this test (the stored note is empty): a note is never read for a page
    row(34699, *MM, "LTM through May 2026", "$25M-$50M", "CAC Payback", MMDEN, "median", 37, "p. 16", segment="private",
        note="also printed on p. 12"),
    row(34704, *MM, "LTM through May 2026", "$25M-$50M", "CAC Payback", MMDEN, "top_quartile", 31, "p. 16", segment="private"),
    row(34698, *MM, "LTM through May 2026", "$5M-$25M", "CAC Payback", MMDEN, "median", 28, "p. 16", segment="private"),
]
# a figure whose page was not stored: the report printed it somewhere, we did not keep where
BLANK_PAGE = row(99001, *EM, "Q4 2025", "$20-50M", "CAC payback", "months", "top_quartile", 12, "")
ROWS_361 = [
    row(4782, *BK25, "CY-24", "$50M-$100M", "S&M expense", "percent of GAAP revenue", "median", 37, "47", unit="%"),
    row(4781, *BK25, "CY-24", "$50M-$100M", "S&M expense", "percent of GAAP revenue", "p25", 33, "47", unit="%"),
    row(4783, *BK25, "CY-24", "$50M-$100M", "S&M expense", "percent of GAAP revenue", "p75", 50, "47", unit="%"),
    row(48422, *KB, "2025A", ">$50M", "sales & marketing expense", "percent of revenue", "median", 34, "p. 32", unit="%"),
    row(47815, *EM, "Q4 2025", "$20M-$100M", "S&M expense", "percent of revenue", "median", 41, "24", unit="%"),
    row(46472, *HA, "Q2 2026", "Greater than $50M", "sales and marketing spend", "percent of ending ARR", "median", 32, "p. 11", unit="%"),
]


def _docs(rows):
    """Sent documents, one per report, as agent builds them (identity keys the report's printed source, report and year)."""
    out, seen = [], set()
    for r in rows:
        if r["report_slug"] in seen:
            continue
        seen.add(r["report_slug"])
        out.append({"title": {HA[0]: HA[2], MM[0]: MM[2], BK25[0]: BK25[2], KB[0]: KB[2], EM[0]: EM[2]}[r["report_slug"]],
                    "url": "https://example.test/" + r["report_slug"], "type": "library", "figures": True,
                    "identity": tuple(_row_identity(r)),
                    "label": {"org": "", "work": r["report"], "year": "", "kind": "report"}})
    return out


def _cite(rows):
    cites: list = []
    return cites, table_cite(cites, _docs(rows))


def _entry(cites, needle):
    return next(c for c in cites if needle in c["title"])


# --- tables: the Page column, per row --------------------------------------------------------------------------------------

def test_352_the_table_has_a_page_per_row_and_the_entry_lists_only_used_pages():
    cites, cite = _cite(ROWS_352 + [BLANK_PAGE])
    md, _info = tr.build_spend(ROWS_352 + [BLANK_PAGE], cite)
    lines = [l for l in md.splitlines() if l.startswith("|")]
    assert lines[0].endswith("| Page |")
    assert any(l.endswith("| p. 11 |") for l in lines if "High Alpha" in l)
    assert all(l.endswith("| p. 16 |") for l in lines if "Mostly Metrics" in l)
    assert [l for l in lines if "Emergence" in l][0].endswith("| page not recorded |")
    pt.finalize(cites, "", [], cite)
    assert _entry(cites, "High Alpha").get("pages") == ["11"]
    assert _entry(cites, "Mostly Metrics").get("pages") == ["16"]          # NOT 26 (sample note) and NOT 12 (a row's note)
    assert "pages" not in _entry(cites, "Emergence")


def test_a_table_row_made_from_two_pages_prints_both_ascending():
    rows = [row(1, *MM, "LTM through May 2026", "$25M-$50M", "CAC Payback", MMDEN, "median", 37, "p. 26", segment="private"),
            row(2, *MM, "LTM through May 2026", "$25M-$50M", "CAC Payback", MMDEN, "top_quartile", 31, "p. 16", segment="private")]
    cites, cite = _cite(rows)
    md, _ = tr.build_spend(rows, cite)
    assert [l for l in md.splitlines() if "Mostly Metrics" in l][0].endswith("| pp. 16 and 26 |")
    pt.finalize(cites, "", [], cite)
    assert cites[0]["pages"] == ["16", "26"]


def test_361_the_table_and_entries_use_the_stored_pages():
    cites, cite = _cite(ROWS_361)
    md, _ = tr.build_spend(ROWS_361, cite)
    page_of = lambda needle: next(l for l in md.splitlines() if needle in l).rstrip().split("|")[-2].strip()
    assert page_of("Benchmarkit 2025") == "p. 47"                          # stored as "47"
    assert page_of("KeyBanc") == "p. 32" and page_of("Emergence") == "p. 24"
    pt.finalize(cites, "", [], cite)
    assert {c["title"]: c.get("pages") for c in cites} == {
        BK25[2]: ["47"], KB[2]: ["32"], EM[2]: ["24"], HA[2]: ["11"]}


# --- sentences: only a sentence that cites the report AND states the row's value counts ------------------------------------------

def test_a_prose_sentence_adds_the_page_of_the_row_it_states_and_no_other():
    cites, cite = _cite(ROWS_352)
    n_ha, n_mm = cite(ROWS_352[0]), cite(ROWS_352[3])
    text = (f"High Alpha's median CAC payback at $20-50M was 11 months in Q2 2026, with the top quartile at 8 months.[{n_ha}] "
            f"Mostly Metrics puts the median at 37 months for $25-50M companies.[{n_mm}]\n\n"
            f"::: See the numbers\nA table row says 99 months [{n_mm}].\n:::")
    pt.finalize(cites, text, ROWS_352, cite)
    assert _entry(cites, "High Alpha")["pages"] == ["11"]
    assert _entry(cites, "Mostly Metrics")["pages"] == ["16"]
    # a value the sentence does not state, or a sentence with no marker for the report, adds nothing
    cites2, cite2 = _cite(ROWS_352)
    cite2(ROWS_352[0]); cite2(ROWS_352[3])
    pt.finalize(cites2, "The median was 99 months.[1] Mostly Metrics says 37 months.", ROWS_352, cite2)
    assert all("pages" not in c for c in cites2)


def test_a_chart_or_table_block_is_not_prose():
    cites, cite = _cite(ROWS_352)
    n = cite(ROWS_352[0])
    pt.finalize(cites, f":::chart\n{{\"t\": \"11 months [{n}]\"}}\n:::\n\nNothing else.", ROWS_352, cite)
    assert "pages" not in cites[0]


# --- the renderers -------------------------------------------------------------------------------------------------------------

def _c(n, title, url, pages=None, **kw):
    c = {"n": n, "title": title, "url": url, "type": "library", "figures": True,
         "label": {"org": "", "work": title, "year": "", "kind": "report"}}
    if pages is not None:
        c["pages"] = pages
    c.update(kw)
    return c


def test_the_page_sits_outside_the_link_and_the_link_text_is_the_name_only():
    html = sources_disclosure_html([_c(1, "High Alpha SaaS Benchmarks 2026", "https://example.test/ha", ["11"])], "s")
    assert '<a href="https://example.test/ha" target="_blank" rel="noopener"><i>High Alpha SaaS Benchmarks 2026</i></a>' in html
    assert '</a><span class="ask-src-pg">, p. 11</span>' in html
    assert re.search(r"<a [^>]*>[^<]*<i>[^<]*</i>[^<]*</a>", html) and "p. 11</i>" not in html and ", p. 11</a>" not in html


def test_two_pages_three_pages_and_none():
    cs = [_c(1, "A report", "https://example.test/a", ["16", "26"]), _c(2, "B report", "https://example.test/b", ["10", "16", "26"]),
          _c(3, "C report", "https://example.test/c"), _c(4, "D report", "https://example.test/d", [])]
    html = sources_disclosure_html(cs, "s")
    assert ", pp. 16 and 26<" in html and ", pp. 10, 16 and 26<" in html
    assert html.count("ask-src-pg") == 2                                       # a report with no recorded pages just omits them


def test_no_landing_url_keeps_no_link_on_file_and_still_shows_pages():
    html = sources_disclosure_html([_c(1, "No landing", "", ["5"])], "s")
    assert "no link on file" in html and ", p. 5</span>" in html and "<a " not in html


def test_pdf_landing_gets_page_n_on_the_link_only_when_there_is_one_page():
    one = sources_disclosure_html([_c(1, "P", "https://example.test/x.pdf", ["16"])], "s")
    two = sources_disclosure_html([_c(1, "P", "https://example.test/x.pdf", ["16", "26"])], "s")
    web = sources_disclosure_html([_c(1, "P", "https://example.test/x", ["16"])], "s")
    assert 'href="https://example.test/x.pdf#page=16"' in one
    assert 'href="https://example.test/x.pdf"' in two and "#page=" not in two and "#page=" not in web


def test_an_old_answer_without_pages_renders_exactly_as_before():
    old = [_c(1, "High Alpha SaaS Benchmarks 2026", "https://example.test/ha")]
    assert "ask-src-pg" not in sources_disclosure_html(old, "s")


NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node not available")
def test_live_js_twin_matches_the_server_list_with_pages(tmp_path):
    import webapp.app as appmod
    cs = [_c(1, "High Alpha SaaS Benchmarks 2026", "https://example.test/ha", ["p. 11"]),
          _c(2, "Mostly Metrics Benchmarking Club, May 2026", "https://example.test/mm", ["16", "26"]),
          _c(3, "Three pages", "https://example.test/three", ["26", "10", "16"]),
          _c(4, "A PDF report", "https://example.test/r.pdf", ["16"]),
          _c(5, "A PDF with two", "https://example.test/s.pdf", ["16", "26"]),
          _c(6, "No landing", "", ["5"]),
          _c(7, "No pages", "https://example.test/np")]
    src = pathlib.Path(appmod.__file__).read_text()
    i = src.index("function escapeHtml(s) {{")
    j = src.index("// Below-answer list")
    k = src.index("function citeDomain(u) {{")
    l = src.index("// What this question cost")
    m = src.index("function srcEntryHtml(c) {{")
    n = src.index("// Per-answer feedback: one tap records")
    js = (src[i:j] + src[k:l] + src[m:n]).replace("{{", "{").replace("}}", "}").replace("\\\\", "\\").replace(
        "{_ASK_CHART_JS}", __import__("linklib.chart_render", fromlist=["CHART_JS"]).CHART_JS)
    script = tmp_path / "src.js"
    script.write_text("var CITES=[];var CITE_SCOPE='t';\n" + js + "\nprocess.stdout.write(srcListHtml({citations: " + json.dumps(cs) + "}));")
    live = subprocess.run([NODE, str(script)], capture_output=True, text=True, check=True).stdout
    norm = lambda s: s.replace("&#x27;", "&#39;").replace("&quot;", '"').replace("&#39;", "'")
    server = sources_disclosure_html(cs, "t")
    assert norm(live).startswith(norm(server))
    assert "ask-src-pg" in live and "pp. 10, 16 and 26" in live and "r.pdf#page=16" in live and "s.pdf#page=" not in live


# --- end to end: a newly composed answer ----------------------------------------------------------------------------------------

def _db(tmp_path, rows, sample_notes=None):
    import figures_fixtures as fx
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    by_slug: dict = {}
    for r in rows:
        by_slug.setdefault(r["report_slug"], []).append(r)
    for slug, rs in by_slug.items():
        frows = [fx.frow(source=r["source"], report=r["report"], year=r["report_year"], data_period=r["data_period"], basis="ARR",
                         band=r["band"], segment=r["segment"], metric=r["metric"], denominator=r["denominator"], value=str(r["value"]),
                         unit=("percent" if r["unit"] == "%" else r["unit"]), statistic=r["statistic"], n="", page=r["page"],
                         note=r.get("note", "")) for r in rs]
        fx.load_report(lib, slug, frows)
        for i, r in enumerate(rs, start=1):
            lib.conn.execute("UPDATE benchmark_figures SET id=? WHERE report_slug=? AND row_no=?", (r["figure_key"], slug, i))
    for slug, note in (sample_notes or {}).items():
        lib.conn.execute("UPDATE benchmark_reports SET sample_note=? WHERE report_slug=?", (note, slug))
    lib.conn.commit()
    return lib


def _model(monkeypatch, text):
    from linklib import agent
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def create(**kw):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text, citations=None)], usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))


def _compose(lib, question):
    from linklib import agent
    return agent.answer_question(lib, question, effort="standard", use_library=True, use_feed=False, use_web=False, figure_tokens=True)


def test_end_to_end_352_pages_come_from_the_rows_the_answer_used(monkeypatch, tmp_path):
    lib = _db(tmp_path, ROWS_352 + [BLANK_PAGE],
              sample_notes={MM[0]: "317 companies, about half public. Department spend: the population is bimodal (p. 26)."})
    _model(monkeypatch, "{{stat:46529}} {{m:46529}} at {{band:46529}} was {{f:46529}} in {{rep:46529}}, with the top quartile at "
                        "{{f:46530}}.\n\nMostly Metrics puts the median at {{f:34699}}.\n\n{{table:spend}}")
    ans = _compose(lib, "What's a typical CAC payback for a $20M-$50M company?")
    assert not ans.failed, ans.error
    by = {c["title"]: c for c in ans.citations if c.get("figures")}
    ha = next(c for t, c in by.items() if "High Alpha" in t)
    mm = next(c for t, c in by.items() if "Mostly Metrics" in t)
    assert ha["pages"] == ["11"], ans.citations
    assert mm["pages"] == ["16"], ans.citations                           # not 26 (the sample note), not 12 (a row's note)
    assert not any("_pg" in c for c in ans.citations)                      # scratch never reaches the stored citations
    # the table: a Page column, "page not recorded" for the row with no stored page, and a plain [n] in the sentences
    assert re.search(r"\| Page \|", ans.text) and "page not recorded" in ans.text
    assert not re.search(r"\[\d+, p\.", ans.text)
    # rendered the way a past answer is: the page outside the link, the name alone inside it
    import webapp.app as appmod
    html, sources = appmod._render_cited_answer(ans.text, json.dumps(ans.citations))
    assert '<span class="ask-src-pg">, p. 11</span>' in sources and '<span class="ask-src-pg">, p. 16</span>' in sources
    assert "p. 26" not in sources and "p. 26" not in html.split("About these reports")[0]


def test_end_to_end_361_each_entry_lists_its_own_page(monkeypatch, tmp_path):
    lib = _db(tmp_path, ROWS_361)
    _model(monkeypatch, "Median {{m:4782}} was {{f:4782}} at {{band:4782}} in {{rep:4782}}.\n\nMedian {{m:48422}} was {{f:48422}} in "
                        "{{rep:48422}}.\n\n{{table:spend}}")
    ans = _compose(lib, "What's typical S&M spend as a percent of revenue for a $50M-$100M company?")
    assert not ans.failed, ans.error
    pages = {c["title"]: c.get("pages") for c in ans.citations if c.get("figures")}
    page_of = lambda needle: next(p for t, p in pages.items() if needle in t)
    assert page_of("Benchmarkit SaaS Performance Benchmarks 2025") == ["47"] and page_of("KeyBanc") == ["32"], pages
    # the table rows count too: Emergence and High Alpha are only in the table, never in a sentence
    assert page_of("Emergence") == ["24"] and page_of("High Alpha") == ["11"], pages
