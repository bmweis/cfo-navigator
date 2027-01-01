"""Open web results keep a share of the grounding budget (#740, 2027-01-01). Library text used to claim the budget
first, so at Standard 8 full library sources (14,400 characters) plus the feed left Exa about 100 characters, and at
Deep 16 library sources overran the cap on their own. Fixtures are INVENTED."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib import agent  # noqa: E402


def _lib(n, chars):
    return [{"id": i, "title": f"Library {i}", "url": f"https://lib.example.test/{i}",
             "summary": "s" * 200, "content": "c" * chars} for i in range(n)]


def _feed(n, chars=300):
    return [{"title": f"Feed {i}", "url": f"https://feed.example.test/{i}", "summary": "f" * chars} for i in range(n)]


def _web(n, chars=600):
    return [{"title": f"Web {i}", "url": f"https://web.example.test/{i}", "summary": "w" * chars} for i in range(n)]


def _sent(tier, lib, feed, web):
    s = agent.EFFORT_SETTINGS[tier]
    blocks, sent = agent._build_source_documents(lib, feed, web, source_chars=s["source_chars"],
                                                 global_chars=s["global_chars"], web_share=s["web_share"])
    return blocks, sent


def _web_chars(blocks, sent):
    return sum(len(b["source"]["data"]) for b, d in zip(blocks, sent) if d["type"] == "web")


def test_every_effort_holds_a_web_share():
    for tier, s in agent.EFFORT_SETTINGS.items():
        assert 0 < s.get("web_share", 0) < 1, tier


def test_standard_sends_every_web_result_whole():
    s = agent.EFFORT_SETTINGS["standard"]
    blocks, sent = _sent("standard", _lib(s["max_library"], 5000), _feed(s["max_feed"]), _web(s["max_web"]))
    assert [d["type"] for d in sent].count("web") == s["max_web"]
    assert _web_chars(blocks, sent) == s["max_web"] * 600
    assert sum(len(b["source"]["data"]) for b in blocks) <= s["global_chars"]


def test_deep_sends_web_results_even_when_library_alone_overruns_the_cap():
    s = agent.EFFORT_SETTINGS["deep"]
    blocks, sent = _sent("deep", _lib(s["max_library"], 8000), _feed(s["max_feed"]), _web(s["max_web"]))
    assert [d["type"] for d in sent].count("web") == s["max_web"]
    assert sum(len(b["source"]["data"]) for b in blocks) <= s["global_chars"]


def test_reserve_never_exceeds_the_share():
    s = agent.EFFORT_SETTINGS["standard"]
    blocks, sent = _sent("standard", _lib(s["max_library"], 5000), [], _web(s["max_web"], chars=s["source_chars"]))
    assert _web_chars(blocks, sent) <= s["global_chars"] * s["web_share"] + 1
    lib_chars = sum(len(b["source"]["data"]) for b, d in zip(blocks, sent) if d["type"] == "library")
    assert lib_chars >= s["global_chars"] * (1 - s["web_share"]) - 1


def test_short_web_highlights_cost_library_only_what_they_use():
    s = agent.EFFORT_SETTINGS["standard"]
    blocks, sent = _sent("standard", _lib(12, 5000), [], _web(2, chars=100))   # more library text than the cap
    lib_chars = sum(len(b["source"]["data"]) for b, d in zip(blocks, sent) if d["type"] == "library")
    assert lib_chars == s["global_chars"] - 200


def test_no_web_results_means_no_reserve():
    s = agent.EFFORT_SETTINGS["standard"]
    blocks, sent = _sent("standard", _lib(s["max_library"], 5000), [], [])
    assert sum(len(b["source"]["data"]) for b in blocks) == s["max_library"] * s["source_chars"]


def test_ask_path_passes_the_effort_web_share():
    src = (pathlib.Path(agent.__file__)).read_text()
    assert src.count("web_share=web_share") == 2
    assert 'web_share = settings.get("web_share", 0.0)' in src
