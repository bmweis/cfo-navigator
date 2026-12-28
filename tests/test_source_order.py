"""Sources are numbered in the order the answer cites them (test run 13, turns 392, 398, 390 and 400).

The stored rows are the real production answers and `citations_json` of those turns (tests/source_order_fixtures/stored_rows.json,
read through the admin tools). 392 and 390 and 400 are verbatim; 398 is verbatim except the chart block's drawing ops, which carry no
source numbers and are dropped to keep the fixture short. The model is stubbed in the end-to-end test; nothing here calls it."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))

FIX = os.path.join(os.path.dirname(__file__), "source_order_fixtures", "stored_rows.json")
MARK = re.compile(r"\[(\d{1,3})\]")


def row(tid):
    r = json.load(open(FIX))[str(tid)]
    return r["answer"], json.loads(r["citations_json"])


def markers(text):
    return [int(m.group(1)) for m in MARK.finditer(text)]


def first_seen(text):
    out = []
    for n in markers(text):
        if n not in out:
            out.append(n)
    return out


def titles(text, cites):
    by = {c["n"]: c["title"] for c in cites}
    return [by.get(n) for n in markers(text)]


def renum(tid):
    from linklib import source_order as so
    a, c = row(tid)
    t2, c2, m = so.renumber(a, c)
    return a, c, t2, c2, m


# --- the stored rows really do start at a number other than [1] (the thing being fixed) ---------------------------------------------------
def test_the_stored_answers_start_at_the_wrong_number():
    assert markers(row(392)[0])[0] == 10 and markers(row(398)[0])[0] == 4 and markers(row(390)[0])[0] == 1
    assert markers(row(400)[0])[0] == 2


# 1. the first marker is [1], and markers rise in order of first appearance
def test_first_marker_is_1_and_numbers_rise_in_order_of_first_appearance():
    for tid in (392, 398, 390, 400):
        _, _, t2, c2, _ = renum(tid)
        seen = first_seen(t2)
        assert seen[0] == 1, (tid, seen)
        assert seen == list(range(1, len(seen) + 1)), (tid, seen)


# 2. each marker still points at the same report
def test_every_marker_still_points_at_the_same_report():
    for tid in (392, 398, 390, 400):
        a, c, t2, c2, _ = renum(tid)
        assert titles(a, c) == titles(t2, c2), tid
        assert len(markers(a)) == len(markers(t2))


# 3. page tags stay on the right report
def test_page_tags_stay_on_the_right_report():
    for tid in (392, 398, 390, 400):
        _, c, _, c2, _ = renum(tid)
        assert {x["title"]: x.get("pages") for x in c} == {x["title"]: x.get("pages") for x in c2}, tid
    # 392: KeyBanc (was [10], pages 12 and 38) is now [1] and keeps them
    _, _, _, c2, _ = renum(392)
    assert c2[0]["title"] == "KeyBanc AI x Software Benchmark 2026" and c2[0]["pages"] == ["12", "38"]
    # 398: Benchmarkit 2025 (was [4], page 47) is now [1]
    _, _, _, c2, _ = renum(398)
    assert c2[0]["title"] == "Benchmarkit SaaS Performance Benchmarks 2025" and c2[0]["pages"] == ["47"]


# 4. chart blocks and "About these reports" carry the new numbers
def test_about_block_carries_the_new_numbers_and_each_title_keeps_its_number():
    _, c, t2, c2, _ = renum(392)
    about = t2.split("::: About these reports")[1]
    by = {x["title"]: x["n"] for x in c2}
    assert re.findall(r"\*\*([^*]+?) \[(\d+)\]:\*\*", about) == [
        ("ChartMogul SaaS Retention Report 2025", str(by["ChartMogul SaaS Retention Report 2025"])),
        ("Emergence Beyond Benchmarks 2025", str(by["Emergence Beyond Benchmarks 2025"])),
        ("KeyBanc AI x Software Benchmark 2026", str(by["KeyBanc AI x Software Benchmark 2026"]))]
    assert by["KeyBanc AI x Software Benchmark 2026"] == 1 and by["ChartMogul SaaS Retention Report 2025"] == 2


def test_a_chart_block_is_renumbered_only_inside_its_strings():
    from linklib import source_order as so
    spec = {"kind": "range", "title": "T [3]", "rows": [{"label": "A [2]", "mid": 5}], "ops": [["t", 0.0, 14.0, "x [3]", 12, 0, "ink", "start"], [3], [1]],
            "h": 208, "v": 4}
    text = ("Lead.[3]\n\n:::chart\n" + json.dumps(spec, separators=(",", ":"), ensure_ascii=False) + "\n:::\n\n::: About these reports (2)\n- **A [2]:** note\n:::")
    cites = [{"n": 1, "title": "one"}, {"n": 2, "title": "two"}, {"n": 3, "title": "three"}]
    t2, c2, m = so.renumber(text, cites)
    assert m == {3: 1, 2: 2, 1: 3}
    block = json.loads(t2.split(":::chart\n")[1].split("\n:::")[0])
    assert block["title"] == "T [1]" and block["rows"][0]["label"] == "A [2]" and block["ops"][0][3] == "x [1]"
    assert block["ops"][1] == [3] and block["ops"][2] == [1]            # numbers inside the drawing are not markers
    assert block["h"] == 208 and block["v"] == 4
    assert t2.startswith("Lead.[1]") and "- **A [2]:**" in t2
    assert [c["title"] for c in c2] == ["three", "two", "one"] and [c["n"] for c in c2] == [1, 2, 3]


def test_real_chart_blocks_still_parse_and_keep_their_drawing():
    for tid in (392, 398, 390):
        a, _, t2, _, _ = renum(tid)
        for src in (a, t2):
            body = src.split(":::chart\n")[1].split("\n:::")[0]
            spec = json.loads(body)
            assert spec["rows"] and spec["kind"]
        assert json.loads(a.split(":::chart\n")[1].split("\n:::")[0]) == json.loads(t2.split(":::chart\n")[1].split("\n:::")[0])


# 5. an uncited source sorts after the cited ones, in its old relative order
def test_an_uncited_source_sorts_after_the_cited_ones_in_its_old_order():
    a, c, t2, c2, m = renum(392)
    cited_old = set(markers(a))
    uncited_old = [x["n"] for x in c if x["n"] not in cited_old]
    assert uncited_old == [3, 6, 8, 9, 11]
    assert [m[n] for n in uncited_old] == [7, 8, 9, 10, 11]
    assert [x["title"] for x in c2[6:]] == [x["title"] for x in c if x["n"] in uncited_old]
    assert sorted(first_seen(t2)) == list(range(1, 7))                  # the six cited sources take 1 to 6
    a, c, t2, c2, m = renum(398)
    assert [x["title"] for x in c2][-1] == "Battery Ventures State of the OpenCloud 2023" and m[7] == 8


# 6. an old stored answer renders unchanged: the renderers are not touched, and an in-order answer is a no-op
def test_old_stored_answers_render_as_they_do_now():
    os.environ.setdefault("LINKLIB_DB", ":memory:")
    from linklib import source_order as so
    from webapp.app import _render_cited_answer
    for tid in (392, 398):
        r = json.load(open(FIX))[str(tid)]
        html1, src1 = _render_cited_answer(r["answer"], r["citations_json"])
        html2, src2 = _render_cited_answer(r["answer"], r["citations_json"])
        norm = lambda h: re.sub(r"src-s\d+-", "src-sX-", h)             # the per-render scope counter is the only thing that differs
        assert (norm(html1), norm(src1)) == (norm(html2), norm(src2)) and html1 and src1
        # the stored pair still agrees with itself: each rendered [n] carries the title of source n as stored
        by = {c["n"]: c["title"] for c in json.loads(r["citations_json"])}
        pairs = re.findall(r'title="([^"]+)">\[(\d+)\]</a>', html1)
        assert pairs and all(by[int(n)] == t for t, n in pairs)
        assert "[10]" in r["answer"] or "[4]" in r["answer"]
    # an answer already in order is returned untouched, not re-serialised
    a, c = row(390)
    t2, c2, m = so.renumber(a, c)
    a2, c3, m2 = so.renumber(t2, c2)
    assert (a2, c3, m2) == (t2, c2, {})


def test_an_answer_with_no_markers_or_sources_is_untouched():
    from linklib import source_order as so
    assert so.renumber("plain text", []) == ("plain text", [], {})
    t, c, m = so.renumber("plain text", [{"n": 1, "title": "a"}, {"n": 2, "title": "b"}])
    assert (t, m) == ("plain text", {}) and [x["n"] for x in c] == [1, 2]


# 7. a follow-up to a renumbered answer keeps its markers consistent (400 follows 390)
def test_a_follow_up_replays_the_renumbered_answer_and_its_markers_still_resolve():
    from linklib.answer_strip import strip_code_blocks
    a1, c1, t1, n1, _ = renum(390)
    history = strip_code_blocks(t1)                                  # what ask_orchestrator replays as the assistant turn
    have = {c["n"] for c in n1}
    assert markers(history) and set(markers(history)) <= have
    assert titles(strip_code_blocks(a1), c1) == titles(history, n1)  # same reports, new numbers
    a2, c2, t2, n2, _ = renum(400)                                   # the follow-up has its own sources, numbered from [1]
    assert first_seen(t2)[0] == 1 and titles(a2, c2) == titles(t2, n2)
    assert {c["n"] for c in n2} == set(range(1, len(n2) + 1))


# --- end to end through the answer path, model stubbed --------------------------------------------------------------------------------------
def test_end_to_end_the_answer_cites_source_1_first(monkeypatch, tmp_path):
    """Three reports are sent in Alpha, Bravo, Charlie order; the answer cites Charlie first. On the earlier code the first marker
    was [2] (the number Charlie was sent under); now it is [1], and the sources list follows the text."""
    import figures_fixtures as fx
    from linklib import agent
    from linklib.db import Library
    from test_round12 import _scripted, _real_row
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()

    def mk(slug, src, rep, v):
        fx.load_report(lib, slug, [_real_row(slug, src, rep, "2026", "CY-25", "$50M-$100M", "ARR", "", "sales & marketing expense", "percent of revenue",
                                             "median", v, "20")])
    mk("aa-2026", "Alpha Research", "Alpha Research Benchmarks 2026", "30")
    mk("bb-2026", "Bravo Partners", "Bravo Partners Benchmarks 2026", "34")
    mk("cc-2026", "Charlie Capital", "Charlie Capital Benchmarks 2026", "37")
    first = ("Charlie Capital puts median sales and marketing spend at 37% of revenue at $50M-$100M.[2]\n\n"
             "Bravo Partners puts it at 34%.[1]\n\n{{table:spend}}")
    _scripted(monkeypatch, first, {"intent": "benchmark", "metric": "Sales and marketing expense", "band": "$50M-$100M ARR", "segment": "", "year": "all",
                                   "text": "S&M spend at $50M-$100M ARR"})
    ans = agent.answer_question(lib, "What's typical sales and marketing spend as a percent of revenue for a $50M-$100M company?",
                                effort="standard", use_library=True, use_feed=False, use_web=False)
    assert not ans.failed, ans.error
    seen = first_seen(ans.text)
    assert seen[0] == 1 and seen == list(range(1, len(seen) + 1)), (seen, ans.text)
    by = {c["n"]: c["title"] for c in ans.citations}
    assert by[1].startswith("Charlie Capital") and by[2].startswith("Bravo Partners")
    assert [c["n"] for c in ans.citations] == list(range(1, len(ans.citations) + 1))
    # every marker in the table and the About block names the report it is numbered for
    for name, n in re.findall(r"\| ([A-Z][a-z]+ [A-Za-z]+) 2026, CY-25 \[(\d+)\] \|", ans.text):
        assert by[int(n)].startswith(name), (name, n, by)
