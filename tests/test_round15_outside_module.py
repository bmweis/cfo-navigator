"""Round 15, the four fixes outside tests/test_round15_code_lead.py's new module. They import nothing new, so they run against the
pre-change checkout and fail there (the output is in the PR body)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from code_lead_rows import row
from linklib import figures as fg


def test_a_stored_pricing_phrase_is_not_a_second_metric(tmp_path):
    from linklib.db import Library
    from figures_fixtures import frow, load_report
    lib = Library(str(tmp_path / "t.db"))
    load_report(lib, "ha-2099", [frow(metric="Usage based pricing (almost)", value="5"), frow(metric="Gross dollar retention", value="90")])
    q = "What's typical gross dollar retention for usage-based pricing companies?"
    names = {n.lower() for n in fg.detect_stored_metric_names(lib, q)}
    assert "usage based pricing (almost)" not in names
    lib.close()


def test_a_stored_other_statistic_is_not_a_label_in_a_shift_line():
    a = {"statistic": "other"}
    assert fg._shift_stat_text(a, a) == ""


def test_separate_sales_and_marketing_lines_do_not_count_as_a_second_metric():
    from linklib import table_render as tr
    sm = row(1, "x", "X", "2026", "CY-25", "$50-100M", "", "S&M expense", "Sales and marketing expense", "percent of revenue", "median", 37, "%", "median", "typical")
    sales = row(2, "mm", "MM", "2026", "LTM", "$50M+", "private", "Spend as % of Revenue: Sales", "Spend as % of Revenue: Sales", "percent of revenue", "other", 14, "%", "other", "")
    assert tr.drop_split_sm([sm, sales]) == [sm]
    assert tr.drop_split_sm([sales]) == [sales]


def test_plain_words_replace_site_wording_in_the_pattern_line():
    import inspect
    from linklib import corroborate
    src = inspect.getsource(corroborate)
    assert "all sizes mixed\"" not in src.replace("labelled \"all sizes mixed\"", "")
    assert "mixing company sizes" in src
