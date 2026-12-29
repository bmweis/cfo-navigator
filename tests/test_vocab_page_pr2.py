"""Question vocabulary page, PR 2 of the Admin Buddy regroup (2026-12): noise rules at capture and at read time, the new
"expense line" kind, the type-to-filter picker and the shared Approve/Reject cell. Questions are invented in the shape of the
production turns they came from; no third-party report text is committed."""
import importlib
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import benchmark_prestep as bp, figures as fg, vocab_noise as vn  # noqa: E402
from linklib.db import Library  # noqa: E402
from tests import test_metric_variants as tv  # noqa: E402

Q_SM = "What's typical S&M spend as a percent of revenue for a $50M-$100M company?"          # turn 276's shape
Q_URL = ("Review my own article \"Sail, Don't Row\" (example.test/thought-leadership/ai-hackathon-playbook) for readability for a "
         "finance leader who has never run a hackathon. Where does it lose the reader?")       # turn 234's shape
Q_POP = "Which usage-based pricing companies grow fastest at $20M-$50M ARR?"                  # turn 278's shape


@pytest.fixture
def lib(tmp_path):
    return tv._lib(tmp_path)


def _leftover(lib, q):
    return bp.detect(lib, q)["leftover"]


# --- d1 skipped turns ---------------------------------------------------------------------------------------------
def test_d1_a_skipped_turn_with_no_band_or_cue_captures_nothing(lib):
    sig = bp.detect(lib, Q_URL)
    assert sig["leftover"] == []
    assert {i["rule"] for i in sig["ignored"]} == {"skipped"}


def test_d1_a_skipped_turn_with_a_size_and_a_cue_still_captures(lib):
    sig = bp.detect(lib, "What's a typical burn efficiency for a $20M company?")
    assert "burn efficiency" in sig["leftover"]


# --- d2 report names, d3 urls ---------------------------------------------------------------------------------------
def test_d2_a_loaded_reports_source_is_blanked_before_capture(lib):
    q = "What's typical sample survey co magic number at $20M ARR?"
    # the source name is "Sample Survey Co": with it blanked, no phrase built from it survives
    left = _leftover(lib, q)
    assert not any("sample survey" in p or "survey co" in p for p in left)
    # and a phrase made of it is dropped at read time too
    assert vn.noise_reason("sample survey co", q, report_names=vn.report_terms(lib.report_name_rows())) == "report_name"


def test_d3_url_and_slug_fragments_are_never_captured(lib):
    q = "What's typical growth at $20M ARR? See example.test/thought-leadership/ai-hackathon-playbook"
    left = _leftover(lib, q)
    assert not any("hackathon" in p or "thought" in p or "example" in p for p in left)
    assert vn.noise_reason("com thought-leadership ai-hackathon-playbook", Q_URL) == "url"


# --- d4 population noun, d5 substring, d6 consumed words ----------------------------------------------------------------
def test_d4_a_company_noun_next_to_a_population_is_noise():
    assert vn.noise_reason("pricing companies", Q_POP) == "population_noun"
    assert vn.noise_reason("growth companies", Q_POP) == "population_noun"
    assert vn.noise_reason("scrappy robotics founders", Q_POP) == ""


def test_d5_a_strict_substring_of_a_longer_phrase_is_dropped():
    kept, ignored = vn.split_noise(["burn efficiency metric", "burn efficiency"], "typical burn efficiency metric $20M")
    assert kept == ["burn efficiency metric"] and ignored[0]["rule"] == "substring"


def test_d6_s_and_m_spend_is_consumed_by_the_expense_rule(lib):
    sig = bp.detect(lib, Q_SM)
    assert "s&m spend" not in sig["leftover"]
    assert vn.noise_reason("s&m spend", Q_SM) == "consumed"


# --- read time: old stored turns clean up, nothing stored is rewritten ----------------------------------------------------
def test_read_time_cleanup_of_old_turns_and_the_ignored_list(lib):
    uid = lib.create_user("u1", "supersecret", role="user")
    rows = [(Q_SM, ["s&m spend"], "ran"), (Q_URL, ["finance leader", "never run"], "skipped: no benchmark metric detected"),
            ("What's typical for scrappy robotics founders at $20M ARR?", ["scrappy robotics founders"], "skipped: x")]
    for q, ph, out in rows:
        lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json) VALUES (?,?,?,?,?)",
                         (uid, q, "a", "2026-12-12T00:00:00", json.dumps({"outcome": out, "signals": {"leftover": ph}})))
    lib.conn.commit()
    full = lib.leftover_phrase_report_full()
    assert [e["phrase"] for e in full["entries"]] == ["scrappy robotics founders"]
    assert {(i["phrase"], i["rule"]) for i in full["ignored"]} == {("s&m spend", "consumed"), ("finance leader", "skipped"), ("never run", "skipped")}
    stored = lib.conn.execute("SELECT prestep_json FROM ask_questions WHERE id=1").fetchone()[0]
    assert "s&m spend" in stored            # stored data is untouched


def test_a_phrase_from_the_rewrite_shows_the_rewrite_under_its_question(lib):
    uid = lib.create_user("u1", "supersecret", role="user")
    lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json, rewrite_text) VALUES (?,?,?,?,?,?)",
                     (uid, "and for those?", "a", "2026-12-12T00:00:00",
                      json.dumps({"outcome": "ran", "signals": {"leftover": ["scrappy robotics founders"]}}),
                      "What is typical for scrappy robotics founders at $20M ARR?"))
    lib.conn.commit()
    t = lib.leftover_phrase_report()[0]["turns"][0]
    assert t["rewrite"].startswith("What is typical for scrappy")


# --- c: the expense-line kind --------------------------------------------------------------------------------------------
Q_BURN = "What is a typical go-to-market burn at $20M ARR?"


def _terms(lib, q):
    idx = fg._load_metric_index(lib)
    return bp.detect(lib, q, _idx=idx)["terms"]


def test_c_an_approved_expense_line_phrase_changes_detection(lib):
    before = _terms(lib, Q_BURN)
    assert "Sales and marketing expense" not in before
    lib.decide_question_phrase("go-to-market burn", "expense_line", "sm", by="brian")
    assert "Sales and marketing expense" in _terms(lib, Q_BURN)


def test_c_unapproved_and_rejected_phrases_change_nothing(lib):
    assert "Sales and marketing expense" not in _terms(lib, Q_BURN)
    lib.decide_question_phrase("go-to-market burn", status="rejected", by="brian")
    assert "Sales and marketing expense" not in _terms(lib, Q_BURN)


def test_c_the_kind_records_who_and_when_and_writes_no_alias_or_registry_row(lib):
    n_alias = lib.conn.execute("SELECT COUNT(*) FROM metric_aliases").fetchone()[0]
    n_reg = lib.conn.execute("SELECT COUNT(*) FROM metric_registry").fetchone()[0]
    row = lib.decide_question_phrase("go-to-market burn", "expense_line", "sm", by="brian")
    assert row["decided_by"] == "brian" and row["decided_at"] and (row["kind"], row["value"]) == ("expense_line", "sm")
    assert lib.conn.execute("SELECT COUNT(*) FROM metric_aliases").fetchone()[0] == n_alias
    assert lib.conn.execute("SELECT COUNT(*) FROM metric_registry").fetchone()[0] == n_reg
    with pytest.raises(ValueError):
        lib.decide_question_phrase("burn two", "expense_line", "payroll", by="brian")


def test_c_the_org_structure_and_level_cue_values_are_offered_and_read(lib):
    for v in ("headcount_by_function", "cost_of_revenue", "by_function", "all_functions", "sm", "rd", "ga", "cs", "opex"):
        assert not fg.phrase_value_error("expense_line", v)
    for c in ("level_elite", "level_strong", "level_weak", "level_lagging", "range", "extreme"):
        assert not fg.phrase_value_error("cue", c)
    lib.decide_question_phrase("the very best", "cue", "level_elite", by="b")
    lib.decide_question_phrase("the full spread", "cue", "range", by="b")
    idx = fg._load_metric_index(lib)
    tok = fg.set_approved_phrases(idx["phrases"])
    try:
        assert "elite" in fg.asked_levels("what do the very best teams do")
        assert fg.statistic_wants("show the full spread")["range"] is True
    finally:
        fg.reset_approved_phrases(tok)


# --- picker, shared cell, page ---------------------------------------------------------------------------------------------
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "w.db"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "pw")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    from fastapi.testclient import TestClient
    import webapp.app as a
    importlib.reload(a)
    c = TestClient(a.app)
    assert c.post("/login", data={"username": "admin", "password": "pw"}, follow_redirects=False).status_code in (200, 303)
    return c, a


def _seed(a, phrase="pay as you go"):
    lib = a._lib()
    lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json) VALUES (1,?,?,?,?)",
                     ("What's typical for pay as you go at $20M ARR?", "a", "2026-12-12T00:00:00",
                      json.dumps({"outcome": "ran", "signals": {"leftover": [phrase]}})))
    lib.conn.commit(); lib.close()


def test_picker_labels_are_kind_first_sorted_and_cover_every_detectable_value(client):
    c, a = client
    lib = a._lib()
    labels = [lab for lab, _ in a._vocab_options(lib)]
    lib.close()
    kinds = [lab.split(":")[0].split(" (")[0] for lab in labels]
    order = ["Variant", "Population", "Cue", "Expense line", "Metric"]
    assert [k for k in order if k in kinds] == list(dict.fromkeys(kinds))
    for must in ("Expense line: Sales and marketing expense (S&M)", "Expense line: Operating expenses by function",
                 "Expense line: Expense lines as a percent of revenue (all functions)", "Expense line: Headcount by function",
                 "Expense line: Cost of revenue and gross margin", "Cue: elite level", "Cue: range or spread",
                 "Population (ownership): bootstrapped", "Variant: new customer"):
        assert must in labels
    assert len(labels) == len(set(labels))


def test_typing_s_and_m_matches_an_option_label(client):
    c, a = client
    lib = a._lib(); labels = [lab for lab, _ in a._vocab_options(lib)]; lib.close()
    assert [x for x in labels if "s&m" in x.lower()] == ["Expense line: Sales and marketing expense (S&M)"]


def test_server_accepts_only_an_exact_label_and_a_refusal_saves_nothing(client):
    c, a = client
    _seed(a)
    for bad in ("sales and marketing", "dimension:pricing:usage", "Population (pricing): free", ""):
        r = c.post("/admin/fpa-buddy/vocabulary/decide", data={"phrase": "pay as you go", "action": "approve", "choice": bad})
        assert r.status_code == 400 and "Pick a meaning from the list" in r.text
    lib = a._lib(); assert lib.get_question_phrase("pay as you go") is None; lib.close()
    ok = c.post("/admin/fpa-buddy/vocabulary/decide", data={"phrase": "pay as you go", "action": "approve", "choice": "Expense line: Sales and marketing expense (S&M)"}, follow_redirects=False)
    assert ok.status_code == 303
    lib = a._lib(); row = lib.get_question_phrase("pay as you go"); lib.close()
    assert (row["kind"], row["value"]) == ("expense_line", "sm")


def test_both_tables_share_one_column_set_and_the_two_line_actions_cell(client):
    c, a = client
    _seed(a)
    lib = a._lib(); lib.decide_question_phrase("already done", "cue", "typical", by="b"); lib.close()
    page = c.get("/admin/fpa-buddy/vocabulary").text
    heads = [h for h in page.split("<thead>")[1:3]]
    cols = [[x.split("</th>")[0].split(">")[-1] for x in h.split("</thead>")[0].split("<th")[1:]] for h in heads]
    # Option A (2026-12-28): the phrase table adds "Why it's here" and puts Seen under the phrase; Approved keeps its Seen column.
    assert cols == [["Phrase", "Why it&#39;s here", "Questions", "Actions"], ["Phrase", "Seen", "Questions", "Actions"]]
    assert page.count('class="apr-cell"') == 2
    assert '<datalist id="vocab-meanings">' in page and 'list="vocab-meanings"' in page
    assert "Pick a meaning from the list to enable Approve." in page and "title=" not in page.split('class="apr-pick')[1].split(">")[0]
    cell = page.split('class="apr-cell"')[1].split("</form>")[0]
    assert cell.index("apr-pick") < cell.index("apr-btns") and cell.count('class="btn') == 2 and "disabled" in cell
    assert "ignored automatically" in page


def test_the_cell_helper_is_shared_and_reused_for_edit(client):
    c, a = client
    cell = a._approve_reject_cell("x y", action="edit", label="Save", picked="Cue: typical")
    assert 'value="edit"' in cell and ">Save<" in cell and ">Reject<" in cell and 'value="Cue: typical"' in cell


# --- PR 2 review round ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("phrase", ["typical", "typical burn", "median", "the median spread", "elite", "top quartile", "bottom quartile",
                                    "best in class", "over time", "year on year", "range", "highest"])
def test_a_word_detection_already_reads_as_a_cue_is_never_a_leftover(phrase):
    assert vn.noise_reason(phrase, "anything") == "cue"


def test_a_real_leftover_is_not_a_cue():
    assert vn.noise_reason("scrappy robotics founders", "what do scrappy robotics founders pay") == ""


def test_cue_words_are_dropped_at_read_time_from_old_turns(lib):
    uid = lib.create_user("u1", "supersecret", role="user")
    lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json) VALUES (?,?,?,?,?)",
                     (uid, "What's typical for scrappy robotics founders at $20M ARR?", "a", "2026-12-12T00:00:00",
                      json.dumps({"outcome": "ran", "signals": {"leftover": ["typical", "typical burn", "scrappy robotics founders"]}})))
    lib.conn.commit()
    full = lib.leftover_phrase_report_full()
    assert [e["phrase"] for e in full["entries"]] == ["scrappy robotics founders"]
    assert {(i["phrase"], i["rule"]) for i in full["ignored"]} == {("typical", "cue"), ("typical burn", "cue")}


def test_approved_row_note_reads_kind_dimension_value_approved_by_on_date(client):
    c, a = client
    lib = a._lib(); lib.decide_question_phrase("pay as you go", "dimension", "pricing:usage", by="brian"); lib.close()
    page = c.get("/admin/fpa-buddy/vocabulary").text
    assert "Population (pricing): usage. Approved by brian on 20" in page
    assert "Meaning:" not in page and "Decided by" not in page


def test_a_disabled_approve_is_muted_and_the_hint_stays(client):
    c, a = client
    _seed(a)
    page = c.get("/admin/fpa-buddy/vocabulary").text
    assert ".apr-btns .btn:disabled{background:var(--line)" in page and "color:var(--muted)" in page.split(".apr-btns .btn:disabled")[1][:200]
    assert "Pick a meaning from the list to enable Approve." in page


def test_the_ignored_list_is_collapsed_and_names_each_rule(client):
    c, a = client
    lib = a._lib()
    lib.conn.execute("INSERT INTO ask_questions (user_id, question, answer, created_at, prestep_json) VALUES (1,?,?,?,?)",
                     ("Review my article for readability", "a", "2026-12-12T00:00:00",
                      json.dumps({"outcome": "skipped: none", "signals": {"leftover": ["finance leader"]}})))
    lib.conn.commit(); lib.close()
    page = c.get("/admin/fpa-buddy/vocabulary").text
    det = page.split("ignored automatically")[0].rsplit("<details", 1)[1]
    assert "open" not in det.split(">")[0]
    assert "<strong>finance leader</strong> (1): Skipped turn with no size band or statistic cue" in page
