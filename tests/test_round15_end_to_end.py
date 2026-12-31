"""Round 15: the end-to-end proof. The model is stubbed to return the draft a turn produced; the real stored rows (real ids) are loaded;
`answer_question` runs the real pipeline. On the code-lead branch the lead is code-written. Without the code lead (origin/main has no such
parameter) the lead is the model's sentence, so these fail there."""
import inspect
import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import real_stored_rows as rr  # noqa: E402


def _client(monkeypatch, text):
    from linklib import agent
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")

    def create(**kw):
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text, citations=None)], usage=usage, stop_reason="end_turn")
    monkeypatch.setattr(agent, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))


def _ask(lib, q):
    from linklib import agent
    kw = {"code_lead": True} if "code_lead" in inspect.signature(agent.answer_question).parameters else {}
    ans = agent.answer_question(lib, q, effort="standard", use_library=True, use_feed=False, use_web=False, figure_tokens=True, **kw)
    assert not ans.failed, ans.error
    return ans


def _lead(ans):
    return ans.text.split("\n\n")[0]


def test_279_the_lead_is_code_written_full_sentences(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, rr.T279)
    _client(monkeypatch, "High Alpha's median CAC payback at $20M\u2013$50M was 11 months for Q2 2026, with the top quartile at 8 months and the bottom "
                         "quartile at 21 months (shorter is better).[1] The reports diverge: Emergence Beyond Benchmarks puts the top-quartile "
                         "threshold at 12 months for CY-24 at the same band.[2]")
    ans = _ask(lib, "What's a typical CAC payback for a $20M-$50M company?")
    lead = _lead(ans)
    print("LEAD:", lead)
    assert lead.startswith("The median CAC payback at $20-50M was 11 months in Q2 2026, per High Alpha.[1] Its top quartile was 8 months "
                           "and its bottom quartile 21 months.[")
    assert "(shorter is better)" not in lead and "The reports diverge" not in ans.text
    assert ans.prestep["code_lead"]["composed"] and 46529 in ans.prestep["code_lead"]["ids"]


def test_283_the_lead_names_the_printed_groups_and_the_chart_is_measured(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, rr.T283)
    _client(monkeypatch, "A good pipeline coverage ratio is about 3x of target.[1] Mostly Metrics suggests 2x for SMB, 2.5x mid-market and 3x enterprise.[2]")
    ans = _ask(lib, "What's a good pipeline coverage ratio?")
    lead = _lead(ans)
    print("LEAD:", lead)
    assert "3.6x for medium/low AI adopters (AI not fully embedded in GTM)" in lead and "3.9x for high AI adopters (AI fully embedded in GTM)" in lead
    charts = [json.loads(b.split("\n:::", 1)[0]) for b in ans.text.split(":::chart\n")[1:]]
    assert charts and "planning heuristic" not in charts[0]["title"] and any("planning heuristic" in c["title"] for c in charts[1:])


def test_288_an_exact_band_older_edition_leads_over_a_wider_newer_band(monkeypatch, tmp_path):
    lib = rr.load(tmp_path, rr.T288)
    _client(monkeypatch, "Typical S&M spend is about 41% of revenue for companies in the $20M\u2013$100M band.[1]")
    ans = _ask(lib, "What's typical S&M spend as a percent of revenue for a $50M-$100M company?")
    lead = _lead(ans)
    print("LEAD:", lead)
    assert lead.startswith("The median S&M expense at $50-100M was 37% in 2024, per Benchmarkit.")
