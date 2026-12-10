"""Round 2 Part D: duplicate articles collapse before sources are numbered; pipeline words are stripped and flagged."""
from linklib import agent
from linklib.answer_strip import strip_pipeline_vocab
from linklib.answer_lint import pipeline_vocab_problems, lint_answer
from linklib.answer_rules import HARD_RULES as ANSWER_RULES


def test_same_title_and_host_collapse_to_the_newest():
    hits = [
        {"id": 1, "title": "Gross margin guide", "url": "https://www.example.test/a?utm=1", "saved_at": "2026-01-01"},
        {"id": 2, "title": "Other piece", "url": "https://example.test/b", "saved_at": "2026-01-02"},
        {"id": 3, "title": "gross margin  guide", "url": "https://example.test/a", "saved_at": "2026-02-01"},
    ]
    out = agent.collapse_duplicate_articles(hits)
    assert [h["id"] for h in out] == [3, 2]


def test_same_title_on_two_hosts_is_kept_and_untitled_is_never_collapsed():
    hits = [{"id": 1, "title": "T", "url": "https://a.test/x"}, {"id": 2, "title": "T", "url": "https://b.test/x"},
            {"id": 3, "title": "", "url": "https://a.test/y"}, {"id": 4, "title": "", "url": "https://a.test/y"}]
    assert len(agent.collapse_duplicate_articles(hits)) == 4


def test_retrieve_returns_one_source_for_a_resaved_article(tmp_path, monkeypatch):
    from linklib.db import Library
    lib = Library(str(tmp_path / "t.db"))
    from linklib.db import Article
    for u in ("https://example.test/p-2025", "https://www.example.test/p-repost"):
        lib.upsert(Article(url=u, title="Unique benchmark essay", source="Example", content="net revenue retention benchmark essay " * 20))
    hits, _, _ = agent.retrieve(lib, "net revenue retention benchmark essay", embedded=None)
    assert len([h for h in hits if h["title"] == "Unique benchmark essay"]) == 1


def test_pipeline_absence_sentence_is_stripped_and_recorded():
    text = "Median NRR was 105% [1]. No source on file attributes the drop to a cause. Another sentence stays [2]."
    out, rec = strip_pipeline_vocab(text)
    assert "on file" not in out and "Median NRR was 105%" in out and "Another sentence stays" in out
    assert rec and rec[0]["pattern"] == "pipeline vocabulary" and rec[0]["action"] == "removed"


def test_clean_text_is_untouched_and_table_rows_stay():
    text = "| Source | Value |\n| No source on file | 1 |\n\nMedian was 40% [1]."
    out, rec = strip_pipeline_vocab(text)
    assert out == text and rec == []


def test_lint_flags_each_pipeline_word_and_rules_ban_them():
    for w in ("the archive", "the database", "a digest", "the pre-step", "on file"):
        assert pipeline_vocab_problems(f"This is {w} sentence.")
    assert not pipeline_vocab_problems("High Alpha puts the median at 40% [1].")
    for w in ("archive", "library", "database", "digest", "pre-step", "on file"):
        assert f'\\"{w}\\"' in ANSWER_RULES or f'"{w}"' in ANSWER_RULES
