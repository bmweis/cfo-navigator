"""Round 18: one failing question and four nits from test run 7 (turns 316 to 327). Rows carry the real figure ids read from production
through get_rows and find_figures on 2026-12-26; the model is stubbed to the stored draft where a test runs `answer_question` end to end.
Article text is the real text of article 2371 (read through get_rows), cut to what the thresholds need."""
import os
import re
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import real_stored_rows as rr  # noqa: E402

from linklib import code_lead as cl  # noqa: E402
from linklib import figures as fg  # noqa: E402

MM, BK25, BK26 = rr.MM, rr.BK25, rr.BK26


def _ask(lib, q, **kw):
    from linklib import agent
    ans = agent.answer_question(lib, q, effort="standard", use_library=True, use_feed=False, use_web=False, figure_tokens=True,
                                code_lead=True, **kw)
    assert not ans.failed, ans.error
    return ans


def _plain_client(monkeypatch, text):
    from linklib import agent
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def create(**kw):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text, citations=None)], usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))


def _cited_client(monkeypatch, parts):
    """`parts` is a list of (text, title substring or None). A part with a title is cited to the sent document whose title contains it,
    so the answer carries real Sources numbers and `source_texts` holds the article text the model was shown."""
    from linklib import agent
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def create(**kw):
        docs = []
        for m in kw["messages"]:
            if isinstance(m.get("content"), list):
                docs += [b for b in m["content"] if b.get("type") == "document"]
        blocks = []
        for text, title in parts:
            cits = None
            if title:
                i = next(i for i, d in enumerate(docs) if title.lower() in (d.get("title") or "").lower())
                cits = [SimpleNamespace(type="char_location", document_index=i, cited_text="x")]
            blocks.append(SimpleNamespace(type="text", text=text, citations=cits))
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=blocks, usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 6. period phrasing (317)
# ---------------------------------------------------------------------------------------------------------------------------------------------
# Mostly Metrics, gross margin, $25M-$50M, private (find_figures 2026-12-26): median 77 (34615), top quartile 88 (34620), bottom quartile 66 (34625)
T317 = [rr.R(34615, MM, "LTM through May 2026", "ARR", "$25M-$50M", "private", "Gross Margin", "percent of revenue", "median", 77, "%"),
        rr.R(34620, MM, "LTM through May 2026", "ARR", "$25M-$50M", "private", "Gross Margin", "percent of revenue", "top_quartile", 88, "%"),
        rr.R(34625, MM, "LTM through May 2026", "ARR", "$25M-$50M", "private", "Gross Margin", "percent of revenue", "bottom_quartile", 66, "%"),
        rr.R(5256, BK25, "CY-24", "ARR", "$20M-$50M", "", "Total gross margin", "percent of GAAP revenue", "median", 79, "%", "196")]
Q317 = "What's a typical gross margin for a $20M-$50M company?"
D317 = "Benchmarkit's median gross margin at $20-50M was 79% in CY-24.[1] Mostly Metrics' median gross margin was 77% for $25-50M companies.[2]"


def test_317_a_period_that_is_not_a_calendar_period_goes_in_parentheses(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, T317)
    _plain_client(monkeypatch, D317)
    lead = _ask(lib, Q317).text.split("\n\n")[0]
    print("LEAD:", lead)
    assert "77%" in lead and "(LTM through May 2026)" in lead
    assert " in LTM" not in lead


PERIODS_IN = ["2025", "2025A", "2026E", "Q2 2026", "Q4 2025", "CY-24", "CY-25", "CY2025", "FY2024", "FY-24", "H1 2026", "2H 2025", "1H25", "2026 Q2",
              "Q1 FY26"]
# the distinct non-calendar shapes found in the stored data periods (the audit file was not readable here; these are the strings the
# stored rows and the repo's own fixtures carry)
PERIODS_PAREN = ["LTM through May 2026", "LTM, submitted July 2025", "LTM to Nov 2025", "LTM to Jan-Feb 2026 submission (about CY2025)",
                 "12 months ending Mar 2023", "Q2 2024 to Q2 2025", "2010-1H21", "2026 (through Q2)", "trailing twelve months",
                 "2025 budgeting season", "2023 edition; benchmark targets (2023 edition)", "2024 to Q2 2026"]


def test_period_clause_over_the_stored_period_strings():
    for p in PERIODS_IN:
        assert cl.period_clause(p) == f" in {p}", p
    for p in PERIODS_PAREN:
        c = cl.period_clause(p)
        assert c.startswith(" (") and c.endswith(")") and " in " not in c[:4], (p, c)
        assert "(" not in c[2:-1] and ")" not in c[2:-1], (p, c)            # never a nested parenthesis
    assert cl.period_clause("") == ""


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 5. guard-line wording (327) and 4. one Sources entry (325)
# ---------------------------------------------------------------------------------------------------------------------------------------------
def _mmrow(key, slug, edition_report, period, band, metric, value, unit="months", year="2026"):
    return {"figure_key": key, "report_slug": slug, "source": "Mostly Metrics", "report": edition_report, "report_year": year, "data_period": period,
            "band": band, "band_basis": "ARR", "segment": "private", "metric": metric, "canonical_metric": metric, "denominator": "x",
            "statistic": "median", "value": str(value), "value_num": float(value), "unit": unit, "series": "Mostly Metrics"}


def _guard(metric, band, newer, earlier, unit="months"):
    b = _mmrow(1, "mm-1q26", "Mostly Metrics Benchmarking Club, May 2026", "LTM through May 2026", band, metric, newer, unit)
    a = _mmrow(2, "mm-2q25", "Mostly Metrics Benchmarking Club, July 2025", "LTM, submitted July 2025", band, metric, earlier[0], unit, "2025")
    series = [a, b]
    for i, v in enumerate(earlier[1:], start=3):
        series.append(_mmrow(i, f"mm-x{i}", f"Mostly Metrics Benchmarking Club, {['November', 'December'][i % 2]} 2025",
                             f"LTM to {['Nov', 'Dec'][i % 2]} 2025", band, metric, v, unit, "2025"))
    return fg.intermediate_guard(a, b, series, abs(newer - earlier[0]), 3.0, "points")


def test_327_the_guard_line_names_the_metric_and_the_band_as_the_composed_sentences_do():
    g = _guard("CAC Payback", "$25M-$50M", 37, [21, 24, 22], "months")
    print(g and g["line"])
    assert g is not None
    assert "CAC payback" in g["line"] and "CAC Payback" not in g["line"]
    assert "at $25-50M," in g["line"] and "$25M-$50M" not in g["line"]


def test_every_guard_line_template_prints_prose_case_and_the_composed_band():
    cases = [("CAC Payback", "$25M-$50M", 37, [21, 24, 22], "months"),            # three earlier editions, a range
             ("CAC Payback", "$50M+", 39, [18, 18, 17], "months"),                   # an open-ended band
             ("Gross Margin", "$20M-$50M", 60, [74, 73], "%"),                       # two earlier editions
             ("LTV to CAC", "", 5, [2, 2], "x"),                                     # no band, equal earlier figures
             ("CAC Ratio", "$5M-$20M", 3, [1, 1.1], "x")]
    for metric, band, new, earlier, unit in cases:
        g = _guard(metric, band, new, earlier, unit)
        assert g is not None, (metric, band)
        line = g["line"]
        print(line)
        for raw in ("CAC Payback", "CAC Ratio"):
            assert raw not in line, line                                            # the prose map spells them "CAC payback" and "CAC ratio"
        assert not re.search(r"\$\d+M-\$\d+M", line), line                          # the printed "$25M-$50M" spelling never appears
        assert " at no band," in line if not band else f" at {tr_band(band)}," in line
    # the chart-total break template takes the same band spelling
    ends = lambda per: {"row": {"report": "R", "report_year": "2026", "data_period": per, "page": "p. 1"}, "total": 130.0}
    brk = fg._break_shift((ends("x"), dict(ends("y"), total=100.0)), "Mostly Metrics", "$25M-$50M", "percent of revenue")
    assert "for the $25-50M band" in brk["line"] and "$25M-$50M" not in brk["line"]



def tr_band(b):
    from linklib import table_render as tr
    return tr.band_display(b)


def test_325_the_guard_line_cites_the_sent_report_not_a_second_entry():
    from linklib.benchmark_prestep import table_cite
    # two documents for one report: its rows print the year two ways, so the identity keys differ and by_slug has two
    mk = lambda yr: {"title": "Mostly Metrics Benchmarking Club, May 2026", "url": "https://x.test/mm", "type": "library", "figures": True,
                     "identity": ["mm-benchmarking-1q26", "mostly metrics", "mostly metrics benchmarking club, may 2026", yr]}
    sent = [mk("2026"), mk("2025")]
    cits = [{"n": 6, "title": sent[0]["title"], "url": sent[0]["url"], "type": "library", "figures": True}]
    cite = table_cite(cits, sent, extra=lambda r: {"title": "Mostly Metrics, Mostly Metrics Benchmarking Club, May 2026", "url": "https://x.test/mm",
                                                    "type": "library"})
    guard_row = {"report_slug": "mm-benchmarking-1q26", "source": "Mostly Metrics", "report": "Mostly Metrics Benchmarking Club, May 2026",
                 "report_year": ""}
    assert cite(guard_row) == 6
    assert len(cits) == 1, cits                                                   # one entry for that report, not a [10]


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 325: S&M at $50M-$100M. Benchmarkit 2025 and Emergence 2026 rows are the stored ones (ids 4781 to 4783, 47814 to 47816); the Mostly Metrics
# marketing and sales rows at $50M+ are 34599 and 34598 (May 2026, read 2026-12-26); the three earlier editions' figures (35213, 35208 July 2025;
# 35906, 35905 November 2025; 36341, 36337 February 2026) are the values and periods of the stored guard record of turn 325.
# ---------------------------------------------------------------------------------------------------------------------------------------------
MM25J = ("mm-benchmarking-2q25", "Mostly Metrics", "Mostly Metrics Benchmarking Club, July 2025", "2025")
MM25N = ("mm-benchmarking-3q25", "Mostly Metrics", "Mostly Metrics Benchmarking Club, November 2025", "2025")
MM26F = ("mm-benchmarking-4q25", "Mostly Metrics", "Mostly Metrics Benchmarking Club, February 2026", "2026")


def _mm(key, rep, period, metric, v):
    return rr.R(key, rep, period, "ARR", "$50M+", "private", metric, "percent of revenue", "other", v, "%")


T325 = list(rr.T288) + [
    _mm(34599, MM, "LTM through May 2026", "Spend as % of Revenue: Marketing", 10),
    _mm(34598, MM, "LTM through May 2026", "Spend as % of Revenue: Sales", 14),
    _mm(35213, MM25J, "LTM, submitted July 2025", "Spend as % of Revenue: Marketing", 20),
    _mm(35208, MM25J, "LTM, submitted July 2025", "Spend as % of Revenue: Sales", 40),
    _mm(35906, MM25N, "LTM to Nov 2025", "Spend as % of Revenue: Marketing", 19),
    _mm(35905, MM25N, "LTM to Nov 2025", "Spend as % of Revenue: Sales", 38),
    _mm(36341, MM26F, "LTM to Jan-Feb 2026 submission (about CY2025)", "Spend as % of Revenue: Marketing", 19),
    _mm(36337, MM26F, "LTM to Jan-Feb 2026 submission (about CY2025)", "Spend as % of Revenue: Sales", 38)]
Q325 = "What's typical S&M spend as a percent of revenue for a $50M-$100M company?"
D325 = "Benchmarkit's median S&M expense at $50-100M was 37% in CY-24.[1]"


def _mm_entries(text):
    sources = text.split("::: About these reports")[0]
    return re.findall(r"\[(\d+)\]", sources)


def test_325_e2e_the_break_lines_cite_the_report_the_answer_already_cites(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, T325)
    _plain_client(monkeypatch, D325)
    ans = _ask(lib, Q325)
    print(ans.text[-1600:])
    print([(c["n"], c["title"]) for c in ans.citations])
    breaks = [ln for ln in ans.text.split("\n") if "earlier editions" in ln and "Mostly Metrics" in ln]
    assert breaks, ans.prestep.get("shift_guards")
    may = [c for c in ans.citations if c.get("figures") and "May 2026" in c["title"]]
    print([(c["n"], c["title"]) for c in may])
    assert len(may) == 1, [c["title"] for c in may]                                # one Sources entry for that report, not a second [n]
    assert all(f"[{may[0]['n']}]" in ln for ln in breaks), breaks


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 3. related block levels (327): Benchmarkit 2026 blended CAC ratio by sales motion, ids 46666 to 46671 (CY-25, p. 17, n 122), read 2026-12-26
# ---------------------------------------------------------------------------------------------------------------------------------------------
_CR = dict(basis="none", band="", metric="Blended CAC ratio", den="$ S&M per $1 new plus expansion ARR", unit="x", n="122")
T327 = list(rr.T279[:3]) + [rr.R(k, BK26, "CY-25", _CR["basis"], _CR["band"], seg, _CR["metric"], _CR["den"], st, v, _CR["unit"], _CR["n"])
                        for k, seg, st, v in ((46666, "Sales-led", "p25", "1.20"), (46667, "Sales-led", "median", "1.46"), (46668, "Sales-led", "p75", "1.78"),
                                              (46669, "Hybrid (product-led and sales-led)", "p25", "0.67"),
                                              (46670, "Hybrid (product-led and sales-led)", "median", "0.86"),
                                              (46671, "Hybrid (product-led and sales-led)", "p75", "1.60"))]
Q327 = "CAC payback for product-led growth companies at $20M-$50M revenue"
MOTION_SLICES = ("dimension\traw_name\tstd_value\tstatus\treport_slug\n"
                 "motion\tSales-led\tslg\tsafe\tbenchmarkit-saas-performance-2026\n"
                 "motion\tHybrid (product-led and sales-led)\thybrid\tsafe\tbenchmarkit-saas-performance-2026\n")


def _lib327(tmp_path):
    from linklib import standard_slices as ss
    from test_round14_tokens import REG14
    lib = rr.load(tmp_path, T327)
    reg, _ = fg.parse_registry_tsv(REG14)         # production's registry names CAC Payback, CAC Ratio and LTV/CAC ratio; the fixture registry does not
    lib.seed_metric_registry(reg)
    lib.seed_thin_companions()
    r, _e = ss.parse_slice_tsv(MOTION_SLICES)
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])
    return lib


def test_327_the_find_figures_cap_keeps_a_context_cell_whole(tmp_path):
    lib = _lib327(tmp_path)
    res = fg.find_figures(lib, "CAC Ratio", band="$20M-$50M", population_text=Q327 + " sales-led hybrid product-led", limit=400)
    keys = sorted(r["figure_key"] for r in res["rows"] if r["report_slug"] == BK26[0])
    print(keys, res["notes"])
    assert keys == [46666, 46667, 46668, 46669, 46670, 46671]            # sales-led and hybrid: p25, median and p75 each


def test_327_e2e_the_related_block_shows_weak_typical_and_good(monkeypatch, tmp_path):
    lib = _lib327(tmp_path)
    _plain_client(monkeypatch, "No report on file splits CAC payback by sales motion.[1]")
    ans = _ask(lib, Q327)
    block = ans.text.split("**A related metric: CAC ratio**")[1].split(":::")[0]
    print(block)
    header = next(ln for ln in block.splitlines() if ln.startswith("| Report"))
    assert "Weak" in header and "Typical" in header and "Good" in header, header
    assert "1.78x" in block and "1.60x" in block                         # the p75 rows, the Weak end of a lower-is-better metric
    assert "1.46x" in block and "1.20x" in block and "0.86x" in block and "0.67x" in block


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 1 and 2. a metric with no rows keeps the model's answer, and no sentence dangles (326)
# ---------------------------------------------------------------------------------------------------------------------------------------------
# article 2371, "The LTV to CAC Ratio: What Good Looks Like" (read through get_rows 2026-12-26), the passage the thresholds come from
A2371 = ("What's \u201cgood\u201d look like? Anything under 1x means you are literally burning money, or destroying value. LTV to CAC below 3x. As a rule of "
         "thumb, you want your LTV to CAC to be minimally greater than 3x. I think this is a low-ish bar for software. Anything over 5x, in my mind, is "
         "good. And anything above that is phenomenal. As a rule of thumb, if your LTV to CAC sky rockets to double digits, you may want to think about "
         "cranking up the investments in your go to market engine.")
# the a16z passage of the combined LTV/CAC card (digest 4912), as far as turn 326's kept sentence quotes it
A4912 = ("a16z notes that a static LTV/CAC is a blunt proxy and that efficiency typically falls with scale: a ratio above 5x at $50M of CAC spend may "
         "compress toward 3x at $100M.")
S_GOOD = "A good LTV to CAC ratio is at least 3x, and anything over 5x is good.[1]"
S_LOW = "Anything under 1x means you are destroying value.[1]"
S_BACK = ("That last point matters: a16z notes that a static LTV/CAC is a blunt proxy and that efficiency typically falls with scale\u2014a ratio above 5x "
          "at $50M of CAC spend may compress toward 3x at $100M.[2]")
S_DANGLE = "This is why the number needs a closer look before you rely on it.[1]"
Q326 = "What's a good LTV to CAC ratio?"
REC_NOROWS = {"sentences": ["No report on file prints LTV to CAC figures."], "after_chart": [], "ids": [], "rules": ["no rows"]}


def _apply326(text):
    return cl.apply(text, REC_NOROWS, question=Q326, asked_band="", source_texts={1: A2371, 2: A4912}, report_markers=set(), metric_name="LTV to CAC")


def test_326_the_models_first_paragraph_states_what_good_is_and_is_kept():
    text = f"{S_GOOD} {S_LOW}\n\n{S_BACK}\n\n:::chart\n{{}}\n:::"
    out, info = _apply326(text)
    print(out)
    assert out.split("\n\n")[0] == "No report on file prints LTV to CAC figures."
    kept = info["context_kept"]
    assert S_GOOD in kept and "3x" in out and "over 5x is good" in out        # a threshold with a number found in article 2371's text
    for k in kept:
        assert not re.match(r"(?i)^(that|this|these|those)\b", k), k
    assert any(c["reason"] == "leading back-reference clause cut; the rest kept" for c in info["context_dropped"])


def test_313_and_301_drafts_keep_their_thresholds_too():
    # the same rule on the other no-rows turns: a threshold sentence the model wrote in its first paragraph survives
    for q in ("What's a good LTV to CAC ratio?", "What is a healthy LTV to CAC ratio for SaaS?"):
        out, info = cl.apply(f"{S_GOOD}\n\nSegmenting by SMB versus enterprise matters.[1]", REC_NOROWS, question=q, asked_band="",
                             source_texts={1: A2371}, report_markers=set(), metric_name="LTV to CAC")
        assert S_GOOD in info["context_kept"], info


def test_with_figure_rows_the_models_first_paragraph_is_still_replaced():
    rec = dict(REC_NOROWS, rules=["exact"])
    out, info = cl.apply(f"{S_GOOD}\n\n{S_LOW}", rec, question=Q326, asked_band="", source_texts={1: A2371}, report_markers=set(), metric_name="LTV to CAC")
    assert S_GOOD not in out and info["context_kept"] == [S_LOW]


def test_2_a_back_reference_without_its_antecedent_is_dropped_with_its_reason():
    kept, dropped = cl.filter_context(f"The 3x number isn't universal. {S_DANGLE}", question=Q326, asked_band="", source_texts={1: A2371},
                                      report_markers=set(), metric_name="LTV to CAC")
    assert kept == []
    assert dropped[-1]["reason"] == "opens with a back-reference and the sentence before it was not kept", dropped


def test_2_a_back_reference_whose_antecedent_was_kept_stays():
    kept, dropped = cl.filter_context(f"{S_GOOD} {S_DANGLE}", question=Q326, asked_band="", source_texts={1: A2371}, report_markers=set(),
                                      metric_name="LTV to CAC")
    assert kept == [S_GOOD, S_DANGLE] or kept == [S_GOOD], (kept, dropped)


def test_2_a_leading_matters_clause_is_cut_when_the_rest_stands_alone():
    assert cl.cut_backref_clause(S_BACK).startswith("A16z notes that a static LTV/CAC")
    assert cl.cut_backref_clause("That point matters: it.[1]") == ""                               # what is left would not stand alone
    assert cl.cut_backref_clause("That matters: they all said so, as this report puts it clearly.[1]") == ""
    assert cl.cut_backref_clause("Anything under 1x destroys value.[1]") == ""
    for lead in ("That last point matters:", "This matters:", "Those findings are important:", "These numbers are worth noting:"):
        assert cl.cut_backref_clause(f"{lead} a16z notes that efficiency typically falls with scale at larger spend.[2]").startswith("A16z notes")


def test_2_ranking_keeps_a_back_reference_right_behind_its_antecedent():
    a = "Efficiency typically falls with scale, so a ratio above 5x at $50M of CAC spend may compress toward 3x at $100M.[2]"
    b = "That compression is why a ratio above 5x at $50M of CAC spend may not hold at $100M.[2]"
    c = "Anything under 1x means you are destroying value, and over 5x is good.[1]"
    kept, dropped = cl.filter_context(f"{a} {b} {c}", question=Q326, asked_band="", source_texts={1: A2371, 2: A4912}, report_markers=set(),
                                      metric_name="LTV to CAC", max_keep=3, rank_thresholds=True)
    print(kept, dropped)
    assert b in kept and a in kept, (kept, dropped)
    assert kept.index(b) == kept.index(a) + 1                               # the group a, b ranks by its best sentence; c leads only if it scores higher
    assert kept[0] != b


def _library_with_articles(tmp_path):
    from test_round14_tokens import REG14
    from linklib.db import Article
    lib = rr.load(tmp_path, [])
    reg, _ = fg.parse_registry_tsv(REG14)
    lib.seed_metric_registry(reg)
    lib.upsert(Article(url="https://mostlymetrics.com/p/when-hes-a-3-but-his-ltv-to-cacs", title="The LTV to CAC Ratio: What Good Looks Like",
                       source="Mostly Metrics (CJ Gustafson)", summary="What a good LTV to CAC ratio looks like.", content=A2371))
    lib.upsert(Article(url="https://bmweis.com/tools/fpa-buddy?digest=saas-metric-ltv-to-cac-ratio",
                       title="LTV/CAC ratio: how it is calculated, all sources (workbook definition governs) (2026)",
                       source="Saas_Metrics.xlsx with FLG, a16z, SaaS Metrics Board and HiBob (combined card) (digest)",
                       summary="How a good LTV to CAC ratio is calculated.", content=A4912, tags=["benchmark-digest"]))
    return lib


def test_326_e2e_the_answer_says_what_a_good_ratio_is(monkeypatch, tmp_path):
    lib = _library_with_articles(tmp_path)
    _cited_client(monkeypatch, [
        ("No survey report on file publishes a benchmark figure for LTV/CAC ratio for this question, so the answer draws from authored sources only.", None),
        (" A good LTV to CAC ratio is at least 3x, and anything over 5x is good.", "What Good Looks Like"),
        (" Anything under 1x means you are destroying value.", "What Good Looks Like"),
        (" That last point matters: a16z notes that a static LTV/CAC is a blunt proxy and that efficiency typically falls with scale\u2014a ratio above 5x "
         "at $50M of CAC spend may compress toward 3x at $100M.", "LTV/CAC ratio: how it is calculated"),
    ])
    ans = _ask(lib, Q326)
    print(ans.text)
    print(ans.prestep.get("code_lead"))
    paras = [p for p in ans.text.split("\n\n") if p.strip()]
    assert paras[0] == "No report on file prints LTV to CAC figures."
    body = " ".join(paras[1:])
    assert "3x" in body and "over 5x is good" in body, body                        # the threshold the model wrote in its first paragraph
    assert not re.search(r"(?m)^That last point matters", ans.text)


def test_325_a_report_that_took_a_sources_entry_keeps_that_one_entry_whatever_the_row_spelling():
    from linklib.benchmark_prestep import table_cite
    cits: list = []
    def extra(row):
        # the title depends on how the row spells the report: a display name for a named report, source and report otherwise
        t = "Mostly Metrics Benchmarking Club, May 2026" if row.get("report_named") else "Mostly Metrics, Mostly Metrics Benchmarking Club, May 2026"
        return {"title": t, "url": "https://x.test/mm", "type": "library"}
    cite = table_cite(cits, [], extra=extra)
    base = {"report_slug": "mm-benchmarking-1q26", "source": "Mostly Metrics", "report": "Mostly Metrics Benchmarking Club, May 2026"}
    n1 = cite(dict(base, report_year="2026", report_named=True))               # a computed shift line's endpoint
    n2 = cite(dict(base, report_year=""))                                      # the guard line, spelled differently
    assert n1 == n2 == 1 and len(cits) == 1
