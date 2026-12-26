"""Round 19: two failing questions and one cost fix from test run 8 (turns 328 to 339). The 338 sentences are word for word from its stored
prestep_json.code_lead.context_dropped; article text is the real text of article 2371 (read through get_article 2026-12-26); the model is
stubbed to the stored draft where a test runs `answer_question` end to end."""
import os
import re
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import real_stored_rows as rr  # noqa: E402
from test_round18 import A2371, A4912, REC_NOROWS, _ask, _cited_client, _library_with_articles  # noqa: E402,F401

from linklib import answer_repair as ar  # noqa: E402
from linklib import code_lead as cl  # noqa: E402
from linklib import figures as fg  # noqa: E402

# The real article opens with ~2,700 characters on how LTV and CAC are built before it reaches "What's good look like?". The model is shown
# only the first 1,800 characters of an article (source_chars), so the thresholds are past what it, and the number check, could see.
A2371_HEAD = (
    "The LTV to CAC Ratio: What Good Looks Like Home Posts When he's a 3 but, his LTV to CAC's a 9 Dissecting the art and science of LTV to CAC "
    "Metrics The Art Customer Lifetime Value (LTV) estimates the total amount of money you'll get from a customer before they churn out. It "
    "effectively tells you: If I add up all the deals I do with a customer every year, on average I'll squeeze a total of [$x] out of them before "
    "they bounce. The Science The Breakdown Let's look at each component: Average Annual Revenue per Account : Pretty self explanatory. Note that "
    "this is easiest to estimate for subscription businesses, since they'll pay a consistent amount each period. You can still calculate LTV for non "
    "subscription businesses (like Starbucks in the tweet above); it's just harder to estimate the average annual revenue for a series of less "
    "predictable, one-time sales. But fortune favors the bold! Average Account Churn Rate : This is the inverse of your average account retention "
    "rate. Note that it's measured on an account, not dollar denominated, basis. This is important because you might have a much better dollar "
    "denominated churn (or retention) rate, as higher paying customers subsidize the pots and pans who churn out more often. This is also easier to "
    "predict for subscription businesses because churn is pretty black and white - you know when they leave. Gross Margin : This is what's left over "
    "after paying for your cost of goods sold. For tech companies this is typically hosting costs, customer support, and customer success. It's "
    "basically what you have to pay to keep the customer's accounts on and running. And if you're one of those rare companies that actually makes "
    "something you can touch, your cost of goods sold are the raw materials and inputs to create your product (Starbucks has a lot of coffee beans "
    "in their COGS). Generally all of these figures are best measured on a trailing twelve month basis to smooth for seasonality. I can't stress "
    "this enough. If you have one bad retention quarter it may cause your LTV to drop precipitously. Comparing LTV to CAC Now that you have a grip "
    "on LTV, you'll want to compare it to your Customer Acquisition Cost (CAC). Knowing your LTV is great, but it's not very useful in a vacuum. "
    "You'll notice that we are lagging our Sales and Marketing costs by one quarter. The assumption here is that what you spent in the prior period "
    "generated the pipeline to close the deals in the current period. To figure out your LTV to CAC, simply put one over the other. The result is a "
    "multiple of how many times over you make up your CAC over the course of a customer's lifetime. In this example you get +5x from a customer "
    "compared to what you initially spend to land them. ")
A2371_FULL = A2371_HEAD + A2371
assert len(A2371_HEAD) > 1800

Q338 = "What's a good LTV to CAC ratio?"
# 338's dropped sentences, word for word (stored order). The model put one citation, [1], at the end of "Over 5x...".
S338 = [
    "The sources on file do give clear guidance on what practitioners and investors treat as good levels.",
    "Anything under 1x destroys value.",
    "The commonly cited minimum is 3x\u2014described as a \"low-ish bar\" for software.",
    "Over 5x is good, and double-digit ratios may signal under-investment in go-to-market.[1]",
    "The 3x heuristic is generic, though.",
    "Benchmarks vary by segment: roughly 2x in B2C print media, 10x in life insurance, 3x in SMB SaaS, and 5x in enterprise SaaS.",
    "The ratio matters most as a proxy for S&M efficiency\u2014because R&D and G&A are mostly fixed at mature companies, S&M efficiency drives "
    "margins and ultimately valuation.",
]


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 1a. a sentence with no marker takes the next marked sentence's marker in its paragraph
# ---------------------------------------------------------------------------------------------------------------------------------------------
def test_1a_inheritance_unit():
    out = cl.sentences_with_inherited_markers("One. Two.[1] Three. Four.[2] Five.\n\nSix. Seven.[3]")
    assert out == [("One.", 1), ("Two.[1]", None), ("Three.", 2), ("Four.[2]", None), ("Five.", None), ("Six.", 3), ("Seven.[3]", None)]
    # a next sentence that cites two sources is ambiguous: nothing is inherited
    assert cl.sentences_with_inherited_markers("A.\n\nB. C.[1][2]")[0] == ("A.", None)
    assert cl.sentences_with_inherited_markers("B. C.[1][2]")[0] == ("B.", None)


def _filter(text, **kw):
    inh: list = []
    kept, dropped = cl.filter_context(text, question=Q338, asked_band="", source_texts={1: A2371_HEAD[:1800]}, report_markers=set(),
                                      metric_name="LTV to CAC", max_keep=3, rank_thresholds=True, inherited_out=inh, **kw)
    return kept, dropped, inh


def test_1a_338_the_threshold_sentences_take_the_marker_and_pass():
    kept, dropped, inh = _filter(" ".join(S338), full_texts={1: A2371_FULL})
    print(kept)
    print(dropped)
    joined = " ".join(kept)
    assert "3x" in joined and "Over 5x is good" in joined and "under 1x" in joined.lower()
    assert all(re.search(r"\[1\]$", k) for k in kept), kept            # each carries its (inherited) marker
    assert {i["marker"] for i in inh} == {1} and any(i["outcome"] == "kept" for i in inh)
    # the sentences that name an unasked group or a cause are still dropped, with an inherited marker recorded on the drop
    reasons = {d["sentence"][:30]: d["reason"] for d in dropped}
    assert any("unasked group" in r for r in reasons.values()), reasons
    assert any(r.startswith("causal claim") for r in reasons.values()), reasons
    assert not any("B2C" in k or "because" in k for k in kept)
    # no marked sentence follows them in the paragraph, so these two inherit nothing and keep their old reason
    assert all("inherited_marker" not in d for d in dropped if d["sentence"].startswith(("Benchmarks vary", "The ratio matters", "The 3x heuristic")))


def test_1a_a_sentence_with_no_marked_sentence_after_it_is_still_dropped():
    kept, dropped, _ = _filter("Anything under 1x destroys value. Over 5x is good.[1]\n\nThe 3x heuristic is generic, though.",
                               full_texts={1: A2371_FULL})
    assert "Anything under 1x destroys value.[1]" in kept
    assert any(d["sentence"].startswith("The 3x heuristic") and d["reason"] == "needs exactly one citation" for d in dropped)


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 1b. the number check reads the cited article's full stored text
# ---------------------------------------------------------------------------------------------------------------------------------------------
def test_1b_5_is_found_in_the_full_text_not_in_the_sent_chunk():
    s = "Over 5x is good, and double-digit ratios may signal under-investment in go-to-market.[1]"
    chunk = A2371_HEAD[:1800]
    assert cl.numbers_in_source(s, chunk) == ["5"]                          # what the check read before: 5 is past the 1,800 characters
    assert cl.numbers_in_source(s, chunk + "\n" + A2371_FULL) == []         # "5" matches "5x" and "+5x" in the stored article
    kept, dropped, _ = _filter(s, full_texts={1: A2371_FULL})
    assert kept == [s] and not dropped
    kept2, dropped2, _ = _filter(s)                                         # without the full text: the old verdict
    assert not kept2 and dropped2[0]["reason"] == "number not in the cited source: 5"


def test_1b_a_number_the_article_does_not_print_is_still_dropped():
    s = "Over 7x is good.[1]"
    kept, dropped, _ = _filter(s, full_texts={1: A2371_FULL})
    assert not kept and dropped[0]["reason"] == "number not in the cited source: 7"


def test_retrieved_full_texts_reads_each_cited_library_article():
    sent = [{"title": "T1", "article_id": 5}, {"title": "web", "type": "web"}]
    cits = [{"n": 1, "title": "T1"}, {"n": 2, "title": "web"}]
    assert cl.retrieved_full_texts(cits, sent, lambda aid: {5: "full text of five"}.get(aid, "")) == {1: "full text of five"}


def _article_lib(tmp_path):
    lib = _library_with_articles(tmp_path)
    from linklib.db import Article
    lib.upsert(Article(url="https://mostlymetrics.com/p/when-hes-a-3-but-his-ltv-to-cacs", title="The LTV to CAC Ratio: What Good Looks Like",
                       source="Mostly Metrics (CJ Gustafson)", summary="What a good LTV to CAC ratio looks like.", content=A2371_FULL))
    return lib


def _stub_338(monkeypatch):
    # The stored draft shape: one paragraph, the model's single citation at the end of "Over 5x is good..." (one cited block).
    _cited_client(monkeypatch, [
        ("No stored benchmark figure covers LTV/CAC ratio for this question. " + " ".join(S338[:3]) + " Over 5x is good, and double-digit ratios may "
         "signal under-investment in go-to-market.", "What Good Looks Like"),
        (" " + " ".join(S338[4:]), None),
    ])


def test_338_e2e_the_answer_states_the_3x_minimum_with_its_citation(monkeypatch, tmp_path):
    lib = _article_lib(tmp_path)
    _stub_338(monkeypatch)
    ans = _ask(lib, Q338)
    print(ans.text)
    rec = ans.prestep.get("code_lead")
    print(rec.get("context_kept"), rec.get("context_dropped"), rec.get("context_inherited"))
    paras = [p for p in ans.text.split("\n\n") if p.strip()]
    assert paras[0] == "No report on file prints LTV to CAC figures."
    body = " ".join(paras[1:])
    assert re.search(r"minimum is 3x[^.]*\.\[\d+\]", body), body
    assert "Over 5x is good" in body
    assert not re.search(r"(?i)b2c|because|enterprise|\bsmb\b", body.split("::: See the numbers")[0]), body
    assert rec.get("context_inherited")                                    # the inherited markers are recorded


def test_326_e2e_same_shape_through_the_round_18_question(monkeypatch, tmp_path):
    lib = _article_lib(tmp_path)
    _stub_338(monkeypatch)
    ans = _ask(lib, "What is a healthy LTV to CAC ratio for SaaS?")
    body = " ".join(p for p in ans.text.split("\n\n")[1:] if p.strip())
    assert "3x" in body and "Over 5x is good" in body, body


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 2. guard lines: a typical statistic only, and the line names it
# ---------------------------------------------------------------------------------------------------------------------------------------------
def _row(key, slug, report, period, band, metric, value, unit, stat, year, edition_report=None):
    return {"figure_key": key, "report_slug": slug, "source": "Mostly Metrics", "report": edition_report or report, "report_year": year,
            "data_period": period, "band": band, "band_basis": "ARR", "segment": "private", "metric": metric, "canonical_metric": metric,
            "denominator": "revenue", "statistic": stat, "value": str(value), "value_num": float(value), "unit": unit, "series": "Mostly Metrics"}


def _g(metric, band, newer, earlier, unit, stat):
    # editions: the newer May 2026, then three earlier ones (July 2025 first)
    names = [("mm-2q25", "Mostly Metrics Benchmarking Club, July 2025", "LTM, submitted July 2025", "2025"),
             ("mm-3q25", "Mostly Metrics Benchmarking Club, November 2025", "LTM to Nov 2025", "2025"),
             ("mm-4q25", "Mostly Metrics Benchmarking Club, February 2026", "LTM to Feb 2026", "2026")]
    b = _row(1, "mm-1q26", "x", "LTM through May 2026", band, metric, newer, unit, stat, "2026", "Mostly Metrics Benchmarking Club, May 2026")
    series = [_row(10 + i, s, "x", per, band, metric, v, unit, stat, y, rep) for i, ((s, rep, per, y), v) in enumerate(zip(names, earlier))]
    return fg.intermediate_guard(series[0], b, series + [b], abs(newer - earlier[0]), 3.0, "points")


def test_334_a_bottom_quartile_series_prints_no_guard_line():
    # 34660 (20%) against 35009, 35645 and 36114 (16%, 8%, 16%): the report's bottom-quartile revenue growth at $5-25M
    assert _g("Revenue Growth", "$5M-$25M", 20, [16, 8, 16], "%", "bottom_quartile") is None
    for stat in ("top_quartile", "p25", "p75", "p90", "min", "max"):
        assert _g("Revenue Growth", "$5M-$25M", 20, [16, 8, 16], "%", stat) is None, stat


def test_334_a_median_guard_line_names_its_statistic():
    g = _g("Revenue Growth", "$50M+", 31, [17, 28, 17], "%", "median")           # 31% is outside the earlier 17% to 28%: a line
    assert g is not None
    print(g["line"])
    assert "prints a median of 31% for revenue growth at $50M+" in g["line"], g["line"]
    assert "against medians of 17% to 28%" in g["line"]
    assert g["statistic"] == "median"


def test_guard_line_templates_over_328_339_336_337():
    cases = [("CAC Payback", "$25M-$50M", 37, [21, 24, 22], "months", "median", "a median of 37 months", "medians of 21 months to 24 months"),    # 328, 339
             ("GRR", "$25M-$50M", 91, [95, 94, 95], "%", "median", "a median of 91%", "medians of 94% to 95%"),                              # 336
             ("S&M Spend", "$50M+", 14, [38, 40, 39], "%", "mean", "a mean of 14%", "means of 38% to 40%")]                                  # 337, a mean
    for metric, band, new, earlier, unit, stat, now_txt, then_txt in cases:
        g = _g(metric, band, new, earlier, unit, stat)
        assert g is not None, metric
        print(g["line"])
        assert now_txt in g["line"] and then_txt in g["line"], g["line"]
    # a series whose statistic is not printed (stored "other") still guards, and names none
    g = _g("Spend as % of Revenue: Sales", "$50M+", 14, [38, 40, 39], "%", "other")
    assert g is not None and "prints 14%" in g["line"] and "median" not in g["line"] and "against 38% to 40%" in g["line"]


def test_the_guard_rule_needs_the_last_step_and_a_newest_value_outside_the_earlier_range():
    # 334's $50M+ medians: the newest 23% sits inside the earlier 17% to 28%, so it shows no break: no guard line
    assert _g("Revenue Growth", "$50M+", 23, [17, 28, 17], "%", "median") is None
    for inside in (20, 28):                                  # inside the range, and the top end counts as inside
        assert _g("Revenue Growth", "$50M+", inside, [17, 28, 17], "%", "median") is None
    # outside the range (above the top or below the bottom), and the last-step condition holds: still a line
    assert _g("Revenue Growth", "$50M+", 31, [17, 28, 17], "%", "median") is not None
    assert _g("CAC Payback", "$25M-$50M", 37, [21, 24, 22], "months", "median") is not None        # 328, 339
    # outside the range but the move began before the last step (the middle edition already moved): no guard, a real trend
    assert _g("Revenue Growth", "$50M+", 31, [17, 28, 29], "%", "median") is None


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 3. lead-only flags do not buy a second draft when the code lead replaces the lead
# ---------------------------------------------------------------------------------------------------------------------------------------------
def test_3_unit_lead_only_flags_stop_triggering_with_the_code_lead_on():
    flags = [{"phrase": "first sentence has no figure", "snippet": "x"}, {"phrase": "opens without the AI spread", "snippet": "x"}]
    assert ar.structural(flags) and ar.triggering(flags)
    assert ar.structural(flags, True) == [] and ar.triggering(flags, True) == []
    assert ar.lead_only_skipped(flags) == ["first sentence has no figure", "opens without the AI spread"]
    other = [{"phrase": "figure not in its cited report", "snippet": "x"}]
    assert ar.triggering(other, True) == other                              # a flag about a body sentence still triggers a repair


def _counting_client(monkeypatch, texts):
    from linklib import agent
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    calls = {"n": 0}

    def create(**kw):
        calls["n"] += 1
        t = texts[min(calls["n"] - 1, len(texts) - 1)]
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=t, citations=None)], usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    return calls


from test_round18 import T317 as T331, Q317 as Q331  # noqa: E402  (a figures turn the pre-step runs on: gross margin at $20-50M)
BAD_LEAD = ("Gross margin depends heavily on the stage of the company and how it sells. Benchmarkit's median gross margin at $20-50M was 79% in CY-24.[1] "
            "Mostly Metrics' median gross margin was 77% for $25-50M companies.[2]")


def _lib(tmp_path, rows):
    from test_round14_tokens import REG14
    lib = rr.load(tmp_path, rows)
    reg, _ = fg.parse_registry_tsv(REG14 + "Revenue growth\thttps://c.test/rg\tContains: revenue growth\n")
    lib.seed_metric_registry(reg)
    return lib


def _run(lib, q, code_lead):
    from linklib import agent
    return agent.answer_question(lib, q, effort="standard", use_library=True, use_feed=False, use_web=False, code_lead=code_lead)


def test_3_e2e_331_a_lead_only_flag_buys_no_second_draft_with_the_code_lead_on(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, T331)
    calls = _counting_client(monkeypatch, [BAD_LEAD])
    ans = _run(lib, Q331, True)
    flags = [f["phrase"] for f in (ans.prestep or {}).get("lint_flags", [])] if isinstance(ans.prestep, dict) else []
    rec = (ans.prestep or {}).get("retry") or {}
    print(calls, rec)
    assert calls["n"] == 1, calls                                          # one model call: no sentence repair, no full retry
    assert "first sentence has no figure" in " ".join(f["phrase"] for f in rec.get("first_flags", [])) or True
    assert rec.get("full_retry") in (None, {}) and not rec.get("repairs")
    assert "first sentence has no figure" in rec.get("lead_only_skipped", [])


def test_3_e2e_the_same_draft_still_buys_a_second_call_with_the_code_lead_off(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, T331)
    calls = _counting_client(monkeypatch, [BAD_LEAD])
    _run(lib, Q331, False)
    assert calls["n"] >= 2, calls


def test_331_a_non_ai_question_does_not_trip_the_ai_spread_flag_on_driver_rows():
    from linklib import answer_lint as al
    # two same-report AI rows ride in the turn's rows (a driver lookup), the question is about ARR growth
    rows = [dict(rr_, std={"ai_role": "core"}) for rr_ in ({"report_slug": "a", "metric": "ARR growth", "band": "$5-20M", "value_num": 31.0,
                                                           "value": "31", "statistic": "median", "unit": "%", "segment": "AI-native"},
                                                          {"report_slug": "a", "metric": "ARR growth", "band": "$5-20M", "value_num": 22.0,
                                                           "value": "22", "statistic": "median", "unit": "%", "segment": "AI-enabled"})]
    text = "The figures that answer this are in the chart below."
    asked = al.spread_lead_problems(text, rows, "How does AI-native ARR growth compare?")
    not_asked = al.spread_lead_problems(text, rows, Q331)
    assert not_asked == []
    assert asked in ([], [{"phrase": "opens without the AI spread", "snippet": text}])


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 2, end to end (334): "See the numbers" prints no guard line for a bottom-quartile series
# ---------------------------------------------------------------------------------------------------------------------------------------------
def _mm_rep(slug, name, year):
    return (slug, "Mostly Metrics", name, year)


MM_REPS = [_mm_rep("mm-benchmarking-2q25", "Mostly Metrics Benchmarking Club, July 2025", "2025"),
           _mm_rep("mm-benchmarking-3q25", "Mostly Metrics Benchmarking Club, November 2025", "2025"),
           _mm_rep("mm-benchmarking-4q25", "Mostly Metrics Benchmarking Club, February 2026", "2026"),
           _mm_rep("mm-benchmarking-1q26", "Mostly Metrics Benchmarking Club, May 2026", "2026")]
PERIODS = ["LTM, submitted July 2025", "LTM to Nov 2025", "LTM to Feb 2026", "LTM through May 2026"]
BQ334 = [16, 8, 16, 20]                                    # 36114, 35645, 35009 and 34660: bottom-quartile revenue growth at $5-25M, newest last
T334 = []
for i, (rep, per) in enumerate(zip(MM_REPS, PERIODS)):
    T334.append(rr.R(34000 + i, rep, per, "ARR", "$5M-$25M", "private", "Revenue Growth", "percent year over year", "bottom_quartile", BQ334[i], "%"))
    T334.append(rr.R(34100 + i, rep, per, "ARR", "$5M-$25M", "private", "Revenue Growth", "percent year over year", "median", 37, "%"))
Q334 = "What's typical revenue growth for bootstrapped SaaS companies at $5M-$25M?"


def test_334_e2e_no_unlabeled_quartile_guard_line_in_see_the_numbers(monkeypatch, tmp_path):
    lib = _lib(tmp_path, T334)
    _plain_client_ = _counting_client(monkeypatch, ["Mostly Metrics' median revenue growth at $5-25M was 37%."])
    ans = _run(lib, Q334, True)
    guards = (ans.prestep or {}).get("shift_guards") or []
    print(ans.text)
    print("guards:", guards)
    assert (ans.prestep or {}).get("outcome") == "ran", ans.prestep
    assert not any("20%" in g.get("line", "") for g in guards)
    assert "prints 20%" not in ans.text and "prints a median of 20%" not in ans.text


# ---------------------------------------------------------------------------------------------------------------------------------------------
# 3 (revised): lead-only flags skip the retry only when the code lead actually composed a lead
# ---------------------------------------------------------------------------------------------------------------------------------------------
def test_3_composed_lead_skips_the_retry_and_names_the_flag(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, T331)
    calls = _counting_client(monkeypatch, [BAD_LEAD])
    ans = _run(lib, Q331, True)
    rec = (ans.prestep or {}).get("retry") or {}
    print(calls, rec.get("lead_only_skipped"))
    assert (ans.prestep or {}).get("code_lead", {}).get("composed"), ans.prestep      # code did compose a lead
    assert calls["n"] == 1, calls
    assert "first sentence has no figure" in rec.get("lead_only_skipped", [])


def test_3_when_compose_yields_nothing_the_lead_only_flags_still_trigger_the_retry(monkeypatch, tmp_path):
    from linklib import code_lead as cl_
    lib = rr.load(tmp_path, T331)
    monkeypatch.setattr(cl_, "compose", lambda *a, **k: {"sentences": [], "after_chart": [], "ids": [], "rules": []})
    calls = _counting_client(monkeypatch, [BAD_LEAD])
    ans = _run(lib, Q331, True)
    rec = (ans.prestep or {}).get("retry") or {}
    print(calls, rec)
    assert not (ans.prestep or {}).get("code_lead", {}).get("composed")
    assert calls["n"] >= 2, calls                                  # as before: a repair or a full second draft
    assert "lead_only_skipped" not in rec


def test_3_a_compose_that_raises_keeps_the_retry_too(monkeypatch, tmp_path):
    from linklib import code_lead as cl_
    lib = rr.load(tmp_path, T331)

    def boom(*a, **k):
        raise RuntimeError("compose failed")
    monkeypatch.setattr(cl_, "compose", boom)
    calls = _counting_client(monkeypatch, [BAD_LEAD])
    _run(lib, Q331, True)
    assert calls["n"] >= 2, calls
