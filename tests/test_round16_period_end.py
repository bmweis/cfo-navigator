"""Round 16 rider: a period naming two years is dated by the numerically latest year, not the last one printed."""
from linklib import figures as fg
from scripts.audit_period_redating import redated

FEB = "LTM to Jan-Feb 2026 submission (about CY2025)"   # stored on figures 36337 (Sales) and 36341 (Marketing)


def test_february_2026_edition_ends_in_february_2026():
    assert fg.period_end_year(FEB) == 2026
    assert fg.period_end_month(FEB) == 2026 * 12 + 2


def test_it_orders_after_the_november_2025_edition():
    assert fg.period_end_month(FEB) > fg.period_end_month("LTM to Nov 2025") > fg.period_end_month("LTM, submitted July 2025")


def test_ranges_and_single_years_are_unchanged():
    for p, y in [("Q2 2024 to Q2 2025", 2025), ("2010-1H21", 2021), ("CY-24", 2024), ("LTM through May 2026", 2026), ("Q2 2026", 2026)]:
        assert fg.period_end_year(p) == y


def test_redated_list_names_only_the_changed_strings():
    got = redated([FEB, "LTM, submitted July 2025", "Q2 2024 to Q2 2025", "FY2025 (vs FY2024)"])
    assert [(p, o, n) for p, o, n, _pl in got] == [("FY2025 (vs FY2024)", "2024-12", "2025-12"), (FEB, "2025-02", "2026-02")]
