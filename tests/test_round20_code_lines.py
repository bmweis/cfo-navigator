"""Round 20 (2026-12-28, after test run 11): code-built comparison lines are never filtered as model prose, a page is listed only for
a row the final answer prints, and a Page cell never wraps.

Fixtures are the real stored rows of turns 367 and 370, read through the read-only MCP on 2026-12-28: figure keys, values, pages and
the stored `prestep_json` lines are as stored. Where a row was not read (the other reports' ARR growth rows behind turn 370's
"Across 5 reports" line, ChartMogul's >$5M row behind turn 367's "1.8 points the other way") the value is the one the stored line
quotes and the page is the one the stored Sources entry lists; the figure key is a placeholder (90001 and up). The model is stubbed."""
import json
import os
import re
import shutil
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.dirname(__file__))
import figures_fixtures as fx  # noqa: E402
from linklib import agent, figures as fg, page_tags as pt, standard_slices as ss  # noqa: E402
from linklib.benchmark_prestep import _row_identity, table_cite  # noqa: E402
from linklib.db import Library  # noqa: E402
from test_page_tags import row, KB  # noqa: E402

# --- turn 370: ARR growth for bootstrapped vs VC-backed vs PE-backed -------------------------------------------------------------
GD = "(ending ARR - beginning ARR) / beginning ARR"
K = lambda key, seg, metric, den, val, unit, n, page="p. 16": row(
    key, *KB, "2025A", "", metric, den, "median", val, page, unit=unit, segment=seg, n=n)
KB370 = [K(48266, "VC", "ARR growth", GD, 25, "%", "20-28"), K(48269, "Bootstrapped", "ARR growth", GD, 24, "%", "7-9"),
         K(48268, "PE / Control", "ARR growth", GD, 7, "%", "8"),
         K(48098, "Overall", "ARR growth", GD, 24, "%", "47-59", page="p. 12"),          # the all-companies 24%, on p. 12
         K(48263, "VC", "ARR", "ending ARR", 19, "$M", "20-28"), K(48265, "Bootstrapped", "ARR", "ending ARR", 24, "$M", "7-9"),
         K(48264, "PE / Control", "ARR", "ending ARR", 71, "$M", "8")]
BK25 = ("benchmarkit-saas-performance-2025", "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2025", "2025")
KB24 = ("keybanc-private-saas-2024", "KeyBanc Capital Markets", "KeyBanc Private SaaS Survey 2024", "2024")
KB25 = ("keybanc-private-saas-2025", "KeyBanc Capital Markets", "KeyBanc Private SaaS Survey 2025", "2025")
OTHERS370 = [row(4956, *BK25, "CY-24", "", "ARR growth", GD, "median", 34, "9", unit="%", segment="Bootstrapped"),
             row(90001, *BK25, "CY-24", "", "ARR growth", GD, "median", 30, "9", unit="%", segment="VC"),
             row(90002, *BK25, "CY-24", "", "ARR growth", GD, "median", 13, "9", unit="%", segment="PE / Control"),
             row(90003, *KB24, "2023", "", "ARR growth", GD, "median", 19, "7", unit="%", segment="Bootstrapped"),
             row(90004, *KB24, "2023", "", "ARR growth", GD, "median", 25, "7", unit="%", segment="VC"),
             row(90005, *KB24, "2023", "", "ARR growth", GD, "median", 21, "7", unit="%", segment="PE / Control"),
             row(90006, *KB25, "2024", "", "ARR growth", GD, "median", 15, "10", unit="%", segment="Bootstrapped"),
             row(90007, *KB25, "2024", "", "ARR growth", GD, "median", 19, "10", unit="%", segment="VC"),
             row(90008, *KB25, "2024", "", "ARR growth", GD, "median", 12, "13", unit="%", segment="PE / Control")]
SL370 = ("dimension\traw_name\tstd_value\tstatus\nownership_detail\tVC\tvc\tsafe\nownership_detail\tPE / Control\tpe\tsafe\n"
         "ownership\tBootstrapped\tbootstrapped\tsafe\n")
Q370 = "How does ARR growth compare for bootstrapped vs VC-backed vs PE-backed companies?"
# the lines code built on turn 370 (prestep_json), the three the context filter dropped
STORED_370_DROPPED = ["Median ARR in this report: Bootstrapped $24M, VC $19M, PE / Control $71M.",
                      "Bootstrapped is a small group in this report (n=7-9).", "PE / Control is a small group in this report (n=8)."]

# --- turn 367: NRR, AI-native vs other SaaS ---------------------------------------------------------------------------------------
CM = ("chartmogul-retention-ai-churn-2025", "ChartMogul", "ChartMogul SaaS Retention Report 2025", "2025")
CMD = "percent of prior-year revenue, annualized from monthly MRR"
C = lambda key, band, seg, val: row(key, *CM, "2025", band, "Net revenue retention", CMD, "median", val, "8", unit="%", segment=seg)
ROWS367 = [C(48066, "<$250K", "AI-native", 35.5), C(48050, "<$250K", "Non-AI (B2B SaaS)", 58.2), C(48067, "$250K-$1M", "AI-native", 43.5),
           C(48051, "$250K-$1M", "Non-AI (B2B SaaS)", 76.1), C(48068, "$1M-$5M", "AI-native", 53.7), C(48052, "$1M-$5M", "Non-AI (B2B SaaS)", 84.0),
           C(90011, ">$5M", "AI-native", 83.0), C(90012, ">$5M", "Non-AI (B2B SaaS)", 81.2)]
EM25 = ("emergence-beyond-benchmarks-2025", "Emergence Capital", "Emergence Beyond Benchmarks 2025", "2025")
ROWS367 += [row(48003, *EM25, "CY-24", "", "Net revenue retention", "", "median", 132, "9", unit="%", segment="AI-native"),
            row(48006, *EM25, "CY-24", "", "Net revenue retention", "", "median", 108, "9", unit="%", segment="Adopted or adopting AI"),
            row(48454, *KB, "2025A", "", "Net revenue retention", "(beginning ARR - churn - downsell + expansion) / beginning ARR", "median", 107, "p. 38",
                unit="%", segment="AI-native (AI product centrality: Core Product)"),
            row(48466, *KB, "2025A", "", "Net revenue retention", "(beginning ARR - churn - downsell + expansion) / beginning ARR", "median", 102, "p. 38",
                unit="%", segment="AI-enabled (AI product centrality: Embedded)")]
SL367 = ("dimension\traw_name\tstd_value\tstatus\nai_role\tAI-native\tcore\tsafe\nai_role\tNon-AI (B2B SaaS)\tnone\tsafe\n"
         "ai_role\tAdopted or adopting AI\tsupporting\tsafe\nai_role\tAI-native (AI product centrality: Core Product)\tcore\tsafe\n"
         "ai_role\tAI-enabled (AI product centrality: Embedded)\tsupporting\tsafe\n")
Q367 = "What's typical NRR for AI-native vs other SaaS?"
STORED_367_LINE = "other SaaS above AI-native in 3 of 4 ARR bands, by up to 32.6 points (1.8 points the other way in >$5M)"

REG = "canonical_metric\tcard_url\tcontains\nARR Growth\thttps://c.test/g\tContains: arr growth, growth rate\n"


def _lib(tmp_path, rows, slices, registry=REG):
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    if registry is None:
        fx.seed_registry(lib)
    else:
        reg, _ = fg.parse_registry_tsv(registry)
        lib.seed_metric_registry(reg)
    by: dict = {}
    for r in rows:
        by.setdefault(r["report_slug"], []).append(r)
    for slug, rs in by.items():
        frows = [fx.frow(source=r["source"], report=r["report"], year=r["report_year"], data_period=r["data_period"], basis="none" if not r["band"] else "ARR",
                         band=r["band"], segment=r["segment"], metric=r["metric"], denominator=r["denominator"], value=str(r["value"]),
                         unit=("percent" if r["unit"] == "%" else r["unit"]), statistic=r["statistic"], n=r.get("n", ""), page=r["page"])
                 for r in rs]
        fx.load_report(lib, slug, frows)
        for i, r in enumerate(rs, start=1):
            lib.conn.execute("UPDATE benchmark_figures SET id=? WHERE report_slug=? AND row_no=?", (r["figure_key"], slug, i))
    lib.conn.commit()
    sl, err = ss.parse_slice_tsv(slices)
    assert not err, err
    lib.apply_slice_map(ss.plan_slice_map(lib, sl)["writes"])
    return lib


def _model(monkeypatch, text):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def create(**kw):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text, citations=None)], usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))


def _ask(lib, q):
    ans = agent.answer_question(lib, q, effort="standard", use_library=True, use_feed=False, use_web=False, code_lead=True)
    assert not ans.failed, ans.error
    return ans


def _see(text: str) -> str:
    m = re.search(r"::: See the numbers\n(.*?)\n:::", text, re.S)
    assert m, text
    return m.group(1)


def _outside_blocks(text: str) -> str:
    return re.sub(r"^:::.*?^:::[ \t]*$", "", text, flags=re.M | re.S)


MODEL370 = ("In 2025A, VC-backed companies posted a median ARR growth of 25% and bootstrapped companies 24%, while PE-backed companies came "
            "in at 7%.[1]")
MODEL367 = ("AI-native NRR was 53.7% against 84% for other SaaS at $1M to $5M.[1]")


# --- 1. code-built lines are never filtered, and print in "See the numbers" --------------------------------------------------------

def test_370_population_notes_and_the_pattern_line_print_in_see_the_numbers(monkeypatch, tmp_path):
    lib = _lib(tmp_path, KB370 + OTHERS370, SL370)
    _model(monkeypatch, MODEL370)
    ans = _ask(lib, Q370)
    see = _see(ans.text)
    # the three lines the context filter dropped on turn 370 print, each with its own marker, inside the collapse
    assert re.search(r"Median ARR in this report: Bootstrapped \$24M, VC \$19M, PE / Control \$71M\.\[\d+\]", see), see
    assert re.search(r"Bootstrapped is a small group in this report \(n=7-9\)\.\[\d+\]", see)
    assert re.search(r"PE / Control is a small group in this report \(n=8\)\.\[\d+\]", see)
    # the pattern line keeps its "mixing company sizes" wording exactly as built, and its markers sit on the same line
    pat = next(ln for ln in see.split("\n") if ln.startswith("Across "))
    assert re.match(r"Across \d+ reports, mixing company sizes: VC above PE in \d of \d", pat), pat
    assert re.search(r"(?: \[\d+\])+$", pat), pat
    # none of them is a plain paragraph outside the blocks, and the code lead recorded no drop for any of them
    out = _outside_blocks(ans.text)
    assert "small group" not in out and "Across " not in out and "Median ARR in this report" not in out
    dropped = " ".join(d["sentence"] for d in ans.prestep["code_lead"]["context_dropped"])
    assert "small group" not in dropped and "Across " not in dropped and "Median ARR" not in dropped, dropped


def test_370_order_in_see_the_numbers_is_tables_then_population_notes_then_pattern_then_older_data(monkeypatch, tmp_path):
    lib = _lib(tmp_path, KB370 + OTHERS370, SL370)
    _model(monkeypatch, MODEL370)
    see = _see(_ask(lib, Q370).text)
    i_table = see.index("| Band |") if "| Band |" in see else see.index("|")
    i_size = see.index("Median ARR in this report")
    i_pat = see.index("Across ")
    assert i_table < i_size < i_pat
    for tail in ("Older data", "left out"):
        if tail in see:
            assert i_pat < see.index(tail)


def test_367_the_same_size_line_prints_in_see_the_numbers_with_its_markers(monkeypatch, tmp_path):
    lib = _lib(tmp_path, ROWS367, SL367, registry=None)
    _model(monkeypatch, MODEL367)
    ans = _ask(lib, Q367)
    see = _see(ans.text)
    line = next(ln for ln in see.split("\n") if ln.startswith("At the same size"))
    assert STORED_367_LINE in line and re.search(r"\[\d+\]\s*$", line), line
    assert STORED_367_LINE not in _outside_blocks(ans.text)
    dropped = " ".join(d["sentence"] for d in ans.prestep["code_lead"]["context_dropped"])
    assert "At the same size" not in dropped


# --- no bare marker line ------------------------------------------------------------------------------------------------------------

def test_a_line_of_only_markers_is_never_rendered(monkeypatch, tmp_path):
    lib = _lib(tmp_path, ROWS367, SL367, registry=None)
    _model(monkeypatch, MODEL367 + "\n\n[9] [10] [11] [1] [12]\n\nAI-native NRR was 43.5% at $250K to $1M.[1]")
    ans = _ask(lib, Q367)
    assert not re.search(r"(?m)^[ \t]*(?:\[\d{1,3}\][ \t]*)+$", ans.text), ans.text


def test_370_leaves_no_bare_marker_line_either(monkeypatch, tmp_path):
    lib = _lib(tmp_path, KB370 + OTHERS370, SL370)
    _model(monkeypatch, MODEL370)
    assert not re.search(r"(?m)^[ \t]*(?:\[\d{1,3}\][ \t]*)+$", _ask(lib, Q370).text)


# --- 2. pages come only from lines that printed ---------------------------------------------------------------------------------------

def _cites(rows):
    docs, seen = [], set()
    for r in rows:
        if r["report_slug"] in seen:
            continue
        seen.add(r["report_slug"])
        docs.append({"title": r["report"], "url": "https://example.test/" + r["report_slug"], "type": "library", "figures": True,
                     "identity": tuple(_row_identity(r)), "label": {"org": "", "work": r["report"], "year": "", "kind": "report"}})
    cites: list = []
    return cites, table_cite(cites, docs)


def test_a_line_that_is_not_in_the_final_answer_leaves_no_page():
    r = OTHERS370[0]
    cites, cite = _cites([r])
    use, set_text = pt.line_scope(cite)
    n = use(r)
    set_text(f"Across 5 reports, mixing company sizes: VC above PE in 5 of 5. [{n}]")
    # the final answer does not contain the line (the code lead dropped it)
    pt.finalize(cites, "A different answer.[1]", [r], table_cite(cites, []))
    assert "pages" not in cites[0] and "_pg" not in cites[0]


def test_the_same_line_in_the_final_answer_keeps_its_page():
    r = OTHERS370[0]
    cites, cite = _cites([r])
    use, set_text = pt.line_scope(cite)
    n = use(r)
    line = f"Across 5 reports, mixing company sizes: VC above PE in 5 of 5. [{n}]"
    set_text(line)
    pt.finalize(cites, "Lead.\n\n::: See the numbers\n" + line + "\n:::", [r], table_cite(cites, []))
    assert cites[0]["pages"] == ["9"]


def test_a_source_entry_with_no_printed_row_lists_no_pages():
    rows = [OTHERS370[0], OTHERS370[3]]
    cites, cite = _cites(rows)
    use, set_text = pt.line_scope(cite)
    use(rows[0])
    use(rows[1])
    set_text("a line nobody prints")
    pt.finalize(cites, "Lead only.", rows, table_cite(cites, []))
    assert all("pages" not in c for c in cites)


def test_370_the_keybanc_entry_lists_only_the_pages_of_rows_the_answer_prints(monkeypatch, tmp_path):
    """The stored Sources entry for KeyBanc 2026 listed pp. 12, 13 and 16 while the answer printed rows from p. 13 and p. 16 only. Where
    p. 12 came from: either a dropped line (the population note) or a value match of "24%" in the sentence about bootstrapped companies
    against the all-companies ARR growth row (24%, p. 12), which turn 370's table did not print (the row was cut by the cap). This fixture
    leaves that row out of the table the same way (it has no row of its own here): every row that prints is on p. 16."""
    lib = _lib(tmp_path, [r for r in KB370 if r["figure_key"] != 48098] + OTHERS370, SL370)
    _model(monkeypatch, MODEL370)
    ans = _ask(lib, Q370)
    kb = next(c for c in ans.citations if c.get("figures") and "KeyBanc AI x Software" in c["title"])
    assert kb["pages"] == ["16"], kb


@pytest.mark.parametrize("which", ["370", "367"])
def test_every_source_that_lists_a_page_has_its_marker_in_the_answer(monkeypatch, tmp_path, which):
    """The stored defect: turn 370 listed pages for [9] to [12] and printed no marker for any of them; turn 367's [3] listed p. 3
    while only p. 8 printed."""
    if which == "370":
        lib, q, text = _lib(tmp_path, KB370 + OTHERS370, SL370), Q370, MODEL370
    else:
        lib, q, text = _lib(tmp_path, ROWS367, SL367, registry=None), Q367, MODEL367
    _model(monkeypatch, text)
    ans = _ask(lib, q)
    for c in ans.citations:
        if c.get("pages"):
            assert re.search(rf"\[{c['n']}\]", ans.text), (c["title"], c["pages"])


def test_a_prose_sentence_naming_a_group_does_not_match_the_all_companies_row():
    rows = [KB370[1], KB370[3]]                     # Bootstrapped 24% (p. 16) and the all-companies 24% (p. 12)
    cites, cite = _cites(rows)
    cite(rows[0])
    pt.used_pages("Bootstrapped companies grew 24% in 2025A.[1]", rows, cite)
    got = [p for p in cites[0]["_pg"]]
    assert got == ["p. 16"] or got == ["16"], got


def test_a_prose_sentence_naming_no_group_still_matches_on_the_value():
    rows = [KB370[3]]
    cites, cite = _cites(rows)
    cite(rows[0])
    pt.used_pages("Median ARR growth was 24% in 2025A.[1]", rows, cite)
    assert cites[0]["_pg"] and "12" in fg.page_clean(cites[0]["_pg"][0])


def test_the_size_line_uses_the_pages_of_the_size_rows_it_prints(monkeypatch, tmp_path):
    lib = _lib(tmp_path, KB370 + OTHERS370, SL370)
    _model(monkeypatch, MODEL370)
    ans = _ask(lib, Q370)
    # the line prints the group size medians (p. 16); it does not print the first row of the report
    assert "Median ARR in this report" in _see(ans.text)
    kb = next(c for c in ans.citations if c.get("figures") and "KeyBanc AI x Software" in c["title"])
    assert "16" in kb["pages"]


# --- 3. a Page cell never wraps -----------------------------------------------------------------------------------------------------

PAGE_TABLE = "| Report | Page |\n|---|---|\n| Emergence 2026 [1] | pp. 15 and 21 |\n"
MIX_TABLE = "| Function | A [1] | B [2] |\n|---|---|---|\n| Sales | 20% | 19% |\n| Page | pp. 24 and 33 | p. 9 |\n"


def test_page_cells_carry_the_nowrap_class_in_the_server_renderer():
    from webapp.answer_render import render_answer_markdown
    html = render_answer_markdown(PAGE_TABLE, [{"n": 1, "title": "E", "url": "https://x.test", "figures": True}], "t")
    assert re.search(r'<td data-label="Page" class="ask-pg">pp\. 15 and 21</td>', html), html
    html2 = render_answer_markdown(MIX_TABLE, [], "t")
    assert html2.count('class="ask-pg"') == 2 and 'data-label="A [1]" class="ask-pg">pp. 24 and 33' in html2.replace("&#x27;", "'")


def test_the_nowrap_rule_is_in_the_page_css():
    import webapp.app as appmod
    css = pathlib_read(appmod)
    assert ".ask-table td.ask-pg{white-space:nowrap;}" in css


def pathlib_read(mod):
    import pathlib
    return pathlib.Path(mod.__file__).read_text()


NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node not available")
def test_the_live_js_twin_adds_the_same_class(tmp_path):
    import subprocess
    import webapp.app as appmod
    src = pathlib_read(appmod)
    a = src.index("function tableCells(")
    b = src.index("// A citation marker after a row's closing pipe")
    js = src[a:b].replace("{{", "{").replace("}}", "}").replace("\\\\", "\\")
    script = tmp_path / "t.js"
    script.write_text("function escapeHtml(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/\"/g,'&quot;');}\n"
                      "function mdInline(s){return escapeHtml(s);}\n" + js +
                      "\nvar L=" + json.dumps(MIX_TABLE.strip().split("\n")) + ";process.stdout.write(tryTable(L,0).html);")
    live = subprocess.run([NODE, str(script)], capture_output=True, text=True, check=True).stdout
    assert live.count('class="ask-pg"') == 2, live


def _chromium():
    import glob
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    for exe in [None] + sorted(glob.glob("/opt/pw-browsers/chromium*/chrome-linux*/chrome")):
        try:
            return pw, (pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch())
        except Exception:
            continue
    pw.stop()
    return None


def test_a_page_cell_is_one_line_at_1767px_and_the_frame_does_not_scroll_at_1280px(tmp_path):
    try:
        launched = _chromium()
    except ImportError:
        launched = None
    if not launched:
        pytest.skip("no Chromium in this environment")
    pw, br = launched
    try:
        import webapp.app as appmod
        from webapp.answer_render import render_answer_markdown
        src = pathlib_read(appmod)
        css = "\n".join(ln for ln in src.splitlines() if ln.startswith(".ask-table"))
        table = ("| Band | Weak | Typical | Good | Basis | Report and period | Page |\n|---|---|---|---|---|---|---|\n"
                 "| All sizes | 5% | 20% | 40% | (ending ARR - beginning ARR) / beginning ARR | Emergence Capital 2026, CY-25 [1] | pp. 15 and 21 |\n"
                 "| $20-50M | — | 17% | — | (ending ARR - beginning ARR) / beginning ARR | Benchmarkit 2026, CY-25 [2] | pp. 24 and 33 |\n")
        page_html = "<style>body{font:13px/1.45 sans-serif;margin:0;padding:16px}.table-frame{border:1px solid #ccc}" + css + "</style>" + \
            '<div id="w" style="width:100%;max-width:660px">' + render_answer_markdown(table, [], "t") + "</div>"
        f = tmp_path / "p.html"
        f.write_text(page_html)
        for width in (1767, 1280):
            # the answer column on a wide screen is about 650px; at that width the unfixed Page cell wraps to two or three lines
            pg = br.new_page(viewport={"width": 700 if width == 1767 else width, "height": 900})
            pg.goto("file://" + str(f))
            lines = pg.evaluate("[...document.querySelectorAll('td[data-label=\\'Page\\']')].map(td => { const r = document.createRange(); "
                                "r.selectNodeContents(td); return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; })")
            assert lines and all(n == 1 for n in lines), (width, lines)                  # one line, never two or three
            frame = pg.evaluate("(() => { const f = document.querySelector('.table-frame'); return [f.scrollWidth, f.clientWidth]; })()")
            assert frame[0] <= frame[1] + 1, (width, frame)
            pg.close()
    finally:
        br.close()
        pw.stop()


# --- turn 372 (burn multiple, Benchmarkit 2026): an "all companies" lead still tags its all-companies row ------------------------------
BK26 = ("benchmarkit-saas-performance-2026", "Benchmarkit", "Benchmarkit SaaS Performance Benchmarks 2026", "2026")
# the real stored row (figure 47347, read through find_figures 2026-12-28): segment "total population", no band, p. 95
ROW_372 = row(47347, *BK26, "CY-25", "", "Burn multiple", "$ net burn per $1 net new ARR", "median", 1.0, "95", unit="x", segment="total population", n="62")
LEAD_372 = "For all companies, Benchmarkit's median burn multiple was 1.0x in CY-25, with the top quartile at 0.4x and the bottom quartile at 2.0x.[1]"


def test_372_an_all_companies_lead_still_tags_its_all_companies_row():
    cites, cite = _cites([ROW_372])
    cite(ROW_372)
    pt.used_pages(LEAD_372, [ROW_372], cite)
    pt.finalize(cites, LEAD_372, [ROW_372], table_cite(cites, []))
    assert cites[0]["pages"] == ["95"], cites


def test_372_a_lead_naming_a_group_still_skips_the_all_companies_row_but_not_a_row_of_that_group():
    vc = row(90021, *BK26, "CY-25", "", "Burn multiple", "$ net burn per $1 net new ARR", "median", 1.0, "p. 97", unit="x", segment="VC")
    cites, cite = _cites([ROW_372, vc])
    cite(ROW_372)
    pt.used_pages("VC-backed companies had a median burn multiple of 1.0x.[1]", [ROW_372, vc], cite)
    assert [p for p in cites[0]["_pg"]] == ["97"], cites[0]["_pg"]          # the VC row, never the total-population row (p. 95)
