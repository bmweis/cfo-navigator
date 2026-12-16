"""FP&A Buddy round 10 (2026-12-16), E1 to E6, built from the values the brief quotes for ask_questions 228 to 232. Where the brief does
not quote a value (a report's other rows, the middle of the admin-written difference text) the fixture says so; none is a production row."""
import json
import os
import pathlib
import re
import sys


sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import round8_fixtures as r8  # noqa: E402
from round8_fixtures import g  # noqa: E402
import org_spend_fixtures as F  # noqa: E402
from linklib import agent, answer_repair as ar, answer_strip as st, corroborate as co, figures as fg  # noqa: E402
from linklib.db import Library  # noqa: E402
from linklib.history_trim import trim_history  # noqa: E402
from test_answer_accuracy_repair import run, NOFIG, GOOD  # noqa: E402


# --- E1: a retry that does not converge is thrown away ---------------------------------------------------------------------------------------

# 228's first draft tripped four flags (change written by the model with no computed line, first sentence has no figure, pair chart report
# not named, gap stated as a finding) and the retry left five. These are the phrases the brief quotes; the texts here are invented.
WORSE_RETRY = "Spend looks fine for a company this size. Margins run in the high 70s. Opex runs in the low 40s.\n\n{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}"


def test_e1_a_retry_with_as_many_structural_flags_and_more_flags_overall_is_discarded(monkeypatch, tmp_path):
    ans, calls = run(monkeypatch, tmp_path, NOFIG, repair=json.dumps({"repairs": []}), retry=WORSE_RETRY)
    rec = ans.prestep["retry"]
    assert rec["kept"] == "first"
    assert rec["kept_counts"]["first_structural"] == 1 and rec["kept_counts"]["retry_structural"] == 1
    assert rec["kept_counts"]["retry_flags"] > rec["kept_counts"]["first_flags"]
    assert ans.text.startswith("Spend looks healthy for a company this size.") and "high 70s" not in ans.text
    assert rec["full_retry"]["cost_usd"] > 0 and rec["cost_usd"] >= rec["full_retry"]["cost_usd"]      # the retry's cost is still recorded
    assert ans.cost_usd > 0
    assert rec["full_retry"]["retry_draft"].startswith("Spend looks fine")
    # the flags on the answer are the kept draft's, not the retry's
    assert not any(f["phrase"] == "vague range instead of figures" for f in ans.lint_flags)


def test_e1_a_retry_with_fewer_structural_flags_is_kept(monkeypatch, tmp_path):
    ans, _ = run(monkeypatch, tmp_path, NOFIG, repair=json.dumps({"repairs": []}), retry=GOOD)
    assert ans.prestep["retry"]["kept"] == "retry" and "30% to 38%" in ans.text


def test_e1_a_tie_keeps_the_repaired_first_draft(monkeypatch, tmp_path):
    ans, _ = run(monkeypatch, tmp_path, NOFIG, repair=json.dumps({"repairs": []}),
                 retry="Spend looks healthy for a firm this size.\n\n{{table:spend}}\n\nGross margin is 74%.\n\n{{table:margins}}")
    rec = ans.prestep["retry"]
    assert rec["kept_counts"]["retry_flags"] == rec["kept_counts"]["first_flags"] and rec["kept"] == "first"
    assert ans.text.startswith("Spend looks healthy")


def _gap_rec(verdict, other_sized):
    return {"trigger": "gap", "verdict": verdict, "lead_pair": ["Bootstrapped", "VC"], "lead_slug": "kb-2026", "line": "pattern line",
            "sized": other_sized, "pairs": []}


SENT = "Bootstrapped companies grew faster than VC-backed ones, 24% against 20%."


def test_e1_a_gap_nothing_else_backs_is_still_a_repair_trigger():
    (f,) = co.finding_problems(SENT, _gap_rec("in_none", []))
    assert f["phrase"] == co.PHRASE_FINDING and f["phrase"] in ar.TRIGGER_PHRASES


def test_e1_a_gap_other_reports_counts_back_is_flag_only():
    other = [{"slug": "sc-2025", "pair": ["Bootstrapped", "VC"], "i_above": 5, "j_above": 1, "ties": 0, "n": 6}]
    (f,) = co.finding_problems(SENT, _gap_rec("in_none", other))
    assert f["phrase"] == co.PHRASE_FINDING_BACKED and f["phrase"] not in ar.TRIGGER_PHRASES
    assert not ar.triggering([f])
    # the lead report's own bands never back it
    own = [dict(other[0], slug="kb-2026")]
    assert co.finding_problems(SENT, _gap_rec("in_none", own))[0]["phrase"] == co.PHRASE_FINDING
    # a verdict of "seen" never flags at all
    assert co.finding_problems(SENT, _gap_rec("seen", other)) == []


# --- E2: follow-up cost (#853) ---------------------------------------------------------------------------------------------------------------

CHART = ':::chart\n{"v":4,"kind":"range","rows":[' + ",".join(
    '{"label":"Report %d","lo":%d,"hi":%d,"mid":%d}' % (i, 10 + i, 30 + i, 20 + i) for i in range(30)) + ']}\n:::'
SEE = "::: See the numbers\n| Report | Level | Value |\n| --- | --- | --- |\n" + "\n".join(
    f"| Report {i} [{i % 4 + 1}] | Typical | {20 + i}% |" for i in range(40)) + "\n:::"
ABOUT = "::: About these reports\n" + "\n".join(f"**Report {i}** Sample of {100 + i} companies, surveyed in 2025." for i in range(12)) + "\n:::"
PROSE = "Sales and marketing runs 30% to 38% of revenue at this size [1]. Median gross margin is 74% [2]."
STORED = f"{PROSE}\n\n{CHART}\n\n{SEE}\n\n{ABOUT}"


def test_e2_replayed_history_loses_the_blocks_and_keeps_the_prose_and_markers():
    out = st.strip_code_blocks(STORED)
    assert out == PROSE
    assert ":::" not in out and "[1]" in out and "[2]" in out


def test_e2_an_unclosed_block_is_ordinary_text_and_an_answer_of_only_blocks_keeps_one_line():
    t = "Prose [1].\n\n::: See the numbers\n| a |\n"
    assert st.strip_code_blocks(t) == t.strip()
    assert st.strip_code_blocks(CHART) == st.CODE_BLOCKS_PLACEHOLDER
    assert st.strip_code_blocks("") == ""


def test_e2_a_follow_up_is_sent_the_stripped_history_and_the_numbers(monkeypatch, tmp_path, capsys):
    from webapp.ask_orchestrator import run_ask
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    uid = lib.create_user("u", "pw12345678", role="user")
    first = lib.record_ask_question(uid, "What do sales and marketing cost?", STORED, "m", "standard", True, False, False,
                                    conversation_id="", turn_index=0)
    seen = {}

    def fake_answer(lib_, question, **kw):
        seen["history"] = kw.get("history")
        return agent.Answer(text="stub", model="m")
    monkeypatch.setattr(agent, "answer_question", fake_answer)
    run_ask(lib, uid, "And at $30M?", conversation_id=str(first), use_library=True, use_feed=False, use_web=False)
    hist = seen["history"]
    assert [m["role"] for m in hist] == ["user", "assistant"] and hist[1]["content"] == PROSE
    before = len(json.dumps([{"role": "user", "content": "What do sales and marketing cost?"}, {"role": "assistant", "content": STORED}]))
    after = len(json.dumps(hist))
    print(f"\nE2 replayed history: {before} characters before, {after} after (about {before // 4} and {after // 4} tokens at 4 characters a token)")
    assert after < before * 0.2


def test_e2_the_rest_part_with_no_metric_does_not_search_when_it_is_only_leftover_words(tmp_path):
    from linklib import benchmark_prestep as bp
    assert bp.REST_WORDS_SKIP_MAX == 3
    lib = F.make_lib(tmp_path / "t.db")
    F.add_articles(lib)

    def subs():
        return [bp.Sub(intent="benchmark", text="Total employees at $20-$30M ARR", metrics=["total employees"]),
                bp.Sub(intent="other", text="organizational structure and spend profile")]
    # 228 had rest_words 2 and 231 had 1: both skip. 3 is the last value that skips.
    for rw in (1, 2, 3):
        ss = subs()
        hits, _tin, _cost = agent._retrieve_per_sub(lib, ss, 8, rest_words=rw)
        assert hits[0] and hits[1] == [] and ss[1].retrieval_skipped and not ss[0].retrieval_skipped, rw
    # 4 leftover words is a question of its own: it retrieves. So does a turn with no rest_words signal.
    for rw in (4, 16, None):
        ss = subs()
        hits, _tin, _cost = agent._retrieve_per_sub(lib, ss, 8, rest_words=rw)
        assert hits[1] and not ss[1].retrieval_skipped, rw
    # a lone rest part is the only source there is: it still searches, whatever its word count
    lone = [bp.Sub(intent="other", text="total employees headcount fte")]
    h2, _a, _b = agent._retrieve_per_sub(lib, lone, 8, rest_words=1)
    assert h2[0] and not lone[0].retrieval_skipped
    # a rest part that names a metric of its own still searches
    named = [bp.Sub(intent="benchmark", text="Total employees", metrics=["total employees"]),
             bp.Sub(intent="other", text="operating expenses by function", metrics=["operating expenses"])]
    h3, _a, _b = agent._retrieve_per_sub(lib, named, 8, rest_words=1)
    assert h3[1] and not named[1].retrieval_skipped


# --- E3: _trim_history keeps a question with its answer (#790) ------------------------------------------------------------------------------

def _hist(*sizes):
    out = []
    for i, (q, a) in enumerate(sizes):
        out += [{"role": "user", "content": f"question {i} " + "q" * q}, {"role": "assistant", "content": f"answer {i} " + "a" * a}]
    return out


def test_e3_a_long_history_never_keeps_an_answer_without_its_question():
    # question 0 (200) + answer 0 (6,000) + question 1 (150) + answer 1 (1,700): the old walk kept answer 0 and cut question 0
    h = _hist((200, 6000), (150, 1700))
    kept = agent._trim_history(h)
    assert kept[0]["role"] == "user"
    assert all(kept[i]["role"] == "user" and kept[i + 1]["role"] == "assistant" for i in range(0, len(kept), 2))
    assert [m["content"].split()[1] for m in kept] == ["1", "1"]          # whole turn 0 went, whole turn 1 stayed


def test_e3_turns_are_kept_whole_newest_first_within_the_budget():
    h = _hist((100, 1000), (100, 1000), (100, 1000))
    assert len(agent._trim_history(h)) == 6
    h = _hist((100, 3500), (100, 3500), (100, 3500))                      # 3,600 a turn, budget 8,000: two turns fit
    kept = agent._trim_history(h)
    assert [m["content"].split()[1] for m in kept] == ["1", "1", "2", "2"]


def test_e3_the_newest_turn_is_kept_even_when_it_alone_is_over_the_budget():
    kept = agent._trim_history(_hist((100, 20000)))
    assert [m["role"] for m in kept] == ["user", "assistant"] and len(kept[1]["content"]) > agent.MAX_HISTORY_CHARS


def test_e3_malformed_messages_are_dropped_and_the_matchmaker_trims_the_same_way():
    from linklib import matchmaker
    bad = [{"role": "assistant", "content": "orphan answer"}] + _hist((10, 10)) + [{"role": "tool", "content": "x"}, "junk", {"role": "user", "content": " "}]
    assert [m["role"] for m in agent._trim_history(bad)] == ["user", "assistant"]
    h = _hist((200, 4500), (150, 1700))
    kept = matchmaker._trim_history(h)                                    # its budget is 6,000
    assert kept[0]["role"] == "user" and [m["content"].split()[1] for m in kept] == ["1", "1"]
    assert trim_history(None, 100, 3) == []


# --- E4: the companion citation is moved, not removed -------------------------------------------------------------------------------------------

# The KeyBanc sentence is the one the brief quotes. The middle of the admin-written text is invented ("…" in the brief's stripped_json). The
# marker sits where the API puts it, after the span it cited, so the sentence does not END with one.
DIFF = "ARR growth tracks the recurring run rate; revenue growth tracks recognised revenue over the period."
KB = ("KeyBanc's 2026 AI x Software Benchmark reports a bootstrapped median ARR growth of 24% for 2025A[2], "
      "though that is a different measure from revenue growth.")
COMP = [{"difference": DIFF, "names": ["KeyBanc"], "values": [24.0]}]


# The fixture below is INVENTED (a marker mid-sentence on the KeyBanc sentence); 231's stored text is the test above. Both shapes are handled.
def test_e4_a_removed_marker_moves_to_the_end_of_the_sentence_that_names_the_companion():
    text = f"Bootstrapped revenue growth is 20%[1]. {KB} {DIFF}[2]"
    old, rec_old = st.fix_difference_markers(text, [DIFF])
    assert rec_old[0]["action"] == "removed" and not re.search(r"\[\d\]\s+" + re.escape(DIFF[:20]), old) and "revenue growth.[2]" not in old
    out, rec = st.fix_difference_markers(text, [DIFF], COMP)
    assert rec[0]["action"] == "moved to the end of the preceding sentence"
    assert "different measure from revenue growth.[2] " + DIFF in out and "2025A," in out and "2025A[2]" not in out
    assert out.endswith(DIFF) and out.count("[2]") == 1


# The stored text of ask_questions 231 as Planning Claude read it over the MCP (the answer's first part is elided, the quoted tail is exact).
STORED_231 = ("...measured as year-over-year revenue growth.[1] KeyBanc's 2026 AI x Software Benchmark reports a bootstrapped median ARR growth "
              "of 24% for 2025A, though that is a different measure from revenue growth. ARR growth tracks the recurring run rate; revenue growth "
              "also counts non-recurring revenue and is recognised over the period.")
DIFF_231 = "ARR growth tracks the recurring run rate; revenue growth also counts non-recurring revenue and is recognised over the period."


def test_e4_231_the_marker_after_the_admin_text_moves_onto_the_companion_sentence_that_carries_none():
    """The real 231 shape: the previous sentence's [1] sits after its full stop (".[1] KeyBanc's"), the KeyBanc sentence has no marker, and
    [2] sits only after the admin text. The old split left that [1] on the KeyBanc sentence, so the sentence looked cited and [2] was removed."""
    out, rec = st.fix_difference_markers(STORED_231 + "[2]", [DIFF_231], [dict(COMP[0], difference=DIFF_231)])
    assert out == STORED_231.replace("revenue growth. ARR growth tracks", "revenue growth.[2] ARR growth tracks")
    assert not out.rstrip().endswith("]") and out.count("[2]") == 1 and out.count("[1]") == 1
    assert rec[0]["pattern"] == "marker on admin-written text" and rec[0]["action"] == "moved before the text"
    # the same without the companion anchor (the strip has no report names to go on): same result, since the cause was the split
    out2, _ = st.fix_difference_markers(STORED_231 + "[2]", [DIFF_231])
    assert out2 == out


def test_e4_a_preceding_sentence_that_does_not_name_the_companion_loses_the_marker_as_before():
    text = f"Bootstrapped revenue growth is 20%[1]. {DIFF}[2]"
    out, rec = st.fix_difference_markers(text, [DIFF], COMP)
    assert rec[0]["action"] == "removed" and "[2]" not in out


def test_e4_the_marker_pin_checks_the_moved_sentence_end_to_end(monkeypatch, tmp_path):
    from linklib import citation_check as cc
    import re as _re
    out, _ = st.fix_difference_markers(f"{KB} {DIFF}[2]", [DIFF], COMP)
    pinned = [(_re.compile(r"\bARR growth\b", _re.I), {2})]
    fixed, changes, amb = cc.check_citations(out, {2: {(24.0, "%")}, 4: {(24.0, "%")}}, {}, pinned=pinned)
    assert "growth.[2]" in fixed and "[4]" not in fixed and not amb


# --- E5: pattern-line wording -------------------------------------------------------------------------------------------------------------------

def test_e5_a_gap_range_with_a_reversed_band_is_worded_by_its_largest_end_and_names_the_band():
    cells = [{"band": b} for b in ("$1-3M", "$3-5M", "More than $20 Million")]
    s = co._reversal_range([21.0, 4.0, -6.0], cells, False, "percent")
    assert s == "by up to 21 points (6 points the other way in More than $20 Million)"
    assert co._reversal_range([21.0, 4.0], cells[:2], False, "percent") == ""          # no reversal: the plain range stays
    assert co._reversal_range([-2.2, 32.6, -1.0], cells, False, "percent") == "by up to 32.6 points (2.2 points the other way in $1-3M; 1 in More than $20 Million)"


def test_e5_one_other_report_that_disagrees_leaves_no_dangling_sentence(tmp_path):
    src = pathlib.Path(co.__file__).read_text()
    assert "The other report on file does not show this order." not in src


# --- E6: unasked segments in the table on a one-population question ---------------------------------------------------------------------------------------

def _rev(src, rep, yr, per, seg, v):
    return g(src, rep, yr, per, seg, v, "100", "percent of prior-year revenue", metric="Revenue growth")


def test_e6_unasked_industry_segments_are_left_out_of_a_one_population_table(tmp_path):
    reports = {"sc-2025": [_rev("SaaS Capital", "SaaS Capital 2025", "2025", "2024", "Bootstrapped", "20"),
                           _rev("SaaS Capital", "SaaS Capital 2025", "2025", "2024", "Minority / Growth", "25")],
               # the brief quotes these two segment names from Maxio's rows; their values and the report's title here are invented
               "maxio-2025": [_rev("Maxio", "Maxio Benchmarks 2025", "2025", "2024", "Developer and Engineering", "18"),
                              _rev("Maxio", "Maxio Benchmarks 2025", "2025", "2024", "Transportation, Logistics, and Supply Chain", "21")],
               "all-2025": [_rev("Example Survey", "Example Survey 2025", "2025", "2024", "All", "22")]}
    lib = r8.lib_with(tmp_path, reports)
    res = fg.find_figures(lib, "Revenue Growth", population_text="What's typical revenue growth for bootstrapped SaaS companies?", scope_asked_segments=True)
    segs = {r["segment"] for r in res["rows"]}
    assert "Developer and Engineering" not in segs and "Transportation, Logistics, and Supply Chain" not in segs
    assert "Bootstrapped" in segs and "All" in segs                                    # the asked group and the all-company row stay as context
    left = res["population_left_out"]
    assert left["counts"].get("industry or business-type") == 2 and left["n"] >= 2
    assert "left out: 2" in fg.population_clause(left["counts"]) or "left out" in fg.population_clause(left["counts"])


def test_e6_the_shift_and_pattern_lookups_keep_every_segment(tmp_path):
    reports = {"sc-2025": [_rev("SaaS Capital", "SaaS Capital 2025", "2025", "2024", "Bootstrapped", "20")],
               "maxio-2025": [_rev("Maxio", "Maxio Benchmarks 2025", "2025", "2024", "Developer and Engineering", "18")],
               "all-2025": [_rev("Example Survey", "Example Survey 2025", "2025", "2024", "All", "22")]}
    lib = r8.lib_with(tmp_path, reports)
    res = fg.find_figures(lib, "Revenue Growth", population_text="revenue growth for bootstrapped companies")
    assert "Developer and Engineering" in {r["segment"] for r in res["rows"]}


def test_e6_a_question_that_names_the_segment_or_names_no_population_keeps_them(tmp_path):
    reports = {"sc-2025": [_rev("SaaS Capital", "SaaS Capital 2025", "2025", "2024", "Bootstrapped", "20")],
               "maxio-2025": [_rev("Maxio", "Maxio Benchmarks 2025", "2025", "2024", "Developer and Engineering", "18")],
               "all-2025": [_rev("Example Survey", "Example Survey 2025", "2025", "2024", "All", "22")]}
    lib = r8.lib_with(tmp_path, reports)
    named = fg.find_figures(lib, "Revenue Growth", population_text="revenue growth for bootstrapped developer and engineering companies", scope_asked_segments=True)
    assert "Developer and Engineering" in {r["segment"] for r in named["rows"]}
    plain = fg.find_figures(lib, "Revenue Growth", population_text="What's typical revenue growth for SaaS companies?", scope_asked_segments=True)
    assert "Developer and Engineering" in {r["segment"] for r in plain["rows"]}         # no population named: the rule never runs
