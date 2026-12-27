"""Period-end parsing after the production audit of #872 (2026-12-20): 82 stored data_period strings were re-dated,
57 of them wrongly (an edition prefix read as the data year, a comparison's quarter read with the wrong month, an
explicit end date and a survey date read as the period). The table below is the whole audit output with the value each
string must read as now. `AUDIT` columns: string, value before #872, value #872 gave, expected, is a plan or estimate.
"""
import pytest

from linklib import figures as fg
from scripts.audit_period_redating import label, redated

AUDIT = [
    ('% change to 2026-10-13: Since Aug 2013', '2013-10', '2026-10', '2026-10', False),
    ('2013-08-16 to 2026-10-13 (max on 2021-11-09)', '2021-12', '2026-12', '2026-10', False),
    ('2013-08-16 to 2026-10-13 (min on 2013-08-27)', '2013-12', '2026-12', '2026-10', False),
    ('2013-08-16 to 2026-10-13 (min on 2014-04-28)', '2014-12', '2026-12', '2026-10', False),
    ('2021 vs 2020', '2020-12', '2021-12', '2021-12', False),
    ('2022 vs 2021', '2021-12', '2022-12', '2022-12', False),
    ('2023 edition; 2006', '2006-12', '2023-12', '2006-12', False),
    ('2023 edition; 2006-2010', '2010-12', '2023-12', '2010-12', False),
    ('2023 edition; 2007', '2007-12', '2023-12', '2007-12', False),
    ('2023 edition; 2008', '2008-12', '2023-12', '2008-12', False),
    ('2023 edition; 2009', '2009-12', '2023-12', '2009-12', False),
    ('2023 edition; 2010', '2010-12', '2023-12', '2010-12', False),
    ('2023 edition; 2011', '2011-12', '2023-12', '2011-12', False),
    ('2023 edition; 2012', '2012-12', '2023-12', '2012-12', False),
    ('2023 edition; 2012-2016', '2016-12', '2023-12', '2016-12', False),
    ('2023 edition; 2013', '2013-12', '2023-12', '2013-12', False),
    ('2023 edition; 2014', '2014-12', '2023-12', '2014-12', False),
    ('2023 edition; 2015', '2015-12', '2023-12', '2015-12', False),
    ('2023 edition; 2016', '2016-12', '2023-12', '2016-12', False),
    ('2023 edition; 2016-2018', '2018-12', '2023-12', '2018-12', False),
    ('2023 edition; 2016-Nov 2023 (since 2016)', '2016-11', '2023-11', '2023-11', False),
    ('2023 edition; 2017', '2017-12', '2023-12', '2017-12', False),
    ('2023 edition; 2018', '2018-12', '2023-12', '2018-12', False),
    ('2023 edition; 2019', '2019-12', '2023-12', '2019-12', False),
    ('2023 edition; 2020', '2020-12', '2023-12', '2020-12', False),
    ('2023 edition; 2020-2021', '2021-12', '2023-12', '2021-12', False),
    ('2023 edition; 2021', '2021-12', '2023-12', '2021-12', False),
    ('2023 edition; 2021-2022', '2022-12', '2023-12', '2022-12', False),
    ('2023 edition; 2022', '2022-12', '2023-12', '2022-12', False),
    ('2023 edition; 2022 (actual/estimate)', '2022-12', '2023-12', '2022-12', True),
    ('2023 edition; CY2019', '2019-12', '2023-12', '2019-12', False),
    ('2023 edition; CY2020', '2020-12', '2023-12', '2020-12', False),
    ('2023 edition; CY2021', '2021-12', '2023-12', '2021-12', False),
    ('2023 edition; CY2022', '2022-12', '2023-12', '2022-12', False),
    ('2023 edition; CY2024E consensus, market data 7 Nov 2023', '2023-11', '2024-11', '2024-12', True),
    ('2023 edition; CY2024E, market data 7 Nov 2023', '2023-11', '2024-11', '2024-12', True),
    ('2023 edition; FY2019', '2019-12', '2023-12', '2019-12', False),
    ('2023 edition; FY2020', '2020-12', '2023-12', '2020-12', False),
    ('2023 edition; FY2021', '2021-12', '2023-12', '2021-12', False),
    ('2023 edition; FY2022', '2022-12', '2023-12', '2022-12', False),
    ('2023 edition; LTM at IPO (IPOs 2016-2021)', '2021-12', '2023-12', '2021-12', False),
    ('2023 edition; Q1 2020', '2020-03', '2023-03', '2020-03', False),
    ('2023 edition; Q1 2021', '2021-03', '2023-03', '2021-03', False),
    ('2023 edition; Q1 2022', '2022-03', '2023-03', '2022-03', False),
    ('2023 edition; Q2 2020', '2020-06', '2023-06', '2020-06', False),
    ('2023 edition; Q2 2021', '2021-06', '2023-06', '2021-06', False),
    ('2023 edition; Q2 2022', '2022-06', '2023-06', '2022-06', False),
    ('2023 edition; Q3 2020', '2020-09', '2023-09', '2020-09', False),
    ('2023 edition; Q3 2021', '2021-09', '2023-09', '2021-09', False),
    ('2023 edition; Q3 2022', '2022-09', '2023-09', '2022-09', False),
    ('2023 edition; Q4 2020', '2020-12', '2023-12', '2020-12', False),
    ('2023 edition; Q4 2021', '2021-12', '2023-12', '2021-12', False),
    ('2023 edition; Q4 2022', '2022-12', '2023-12', '2022-12', False),
    ('2023 edition; at IPO (IPOs 2016-2021)', '2021-12', '2023-12', '2021-12', False),
    ('2023 edition; at IPO, 2018-2019', '2019-12', '2023-12', '2019-12', False),
    ('2023 edition; at IPO, 2020-2021', '2021-12', '2023-12', '2021-12', False),
    ('2023 edition; marker (about mid-2020s)', '2020-03', '2023-03', '2020-03', False),
    ('2023 vs 2022', '2022-12', '2023-12', '2023-12', False),
    ('2024 plan (Dec 2023 survey)', '2023-12', '2024-12', '2024-12', True),
    ('2024 priorities (Dec 2023 survey)', '2023-12', '2024-12', '2024-12', True),
    ('2024 vs 2023 survey', '2023-12', '2024-12', '2024-12', False),
    ('2025 budget process (survey Nov-Dec 2024)', '2024-12', '2025-12', '2025-12', True),
    ('2025 budget vs 2024 actual', '2024-12', '2025-12', '2025-12', True),
    ('2025 vs 2024', '2024-12', '2025-12', '2025-12', False),
    ("2025A vs 2024A ('25/'24)", '2024-12', '2025-12', '2025-12', False),
    ('2026 (forward-looking, from 2025 survey)', '2025-12', '2026-12', '2026-12', True),
    ('2026 YTD to 2026-10-13 (from 2025-12-31)', '2024-12', '2025-12', '2026-10', False),
    ('2026 budgeting season; survey 2025 (fielding dates not printed)', '2025-12', '2026-12', '2026-12', False),
    ('2026 survey (growth 2024 to 2025)', '2025-12', '2026-12', '2025-12', False),       # polish PR, item 9: the parenthesis dates the row,
    ('2026 survey vs Q1 2025', '2025-03', '2026-03', '2026-12', False),
    ("2026E vs 2025A ('26/'25)", '2025-12', '2026-12', '2026-12', True),
    ('2026E vs 2025E', '2025-12', '2026-12', '2026-12', True),
    ('2026P vs 2025', '2025-12', '2026-12', '2026-12', True),
    ('2027P vs 2025', '2025-12', '2027-12', '2027-12', True),
    ("2027P vs 2026E ('27/'26)", '2026-12', '2027-12', '2027-12', True),
    ('2027P vs 2026P', '2026-12', '2027-12', '2027-12', True),
    ('FY2027E vs FY2026 (Y/Y)', '2026-12', '2027-12', '2027-12', True),
    ('LTM to Jan-Feb 2026 submission (about CY2025)', '2025-02', '2026-02', '2026-02', False),
    ('Q1 2024 vs Q1 2023', '2023-03', '2024-03', '2024-03', False),
    ('Q1 2024 vs Q4 2023', '2023-12', '2024-12', '2024-03', False),
    ('Q2 2026 vs Q4 2025', '2025-12', '2026-12', '2026-06', False),
    ('Q4 2023 vs Q4 2022', '2022-12', '2023-12', '2023-12', False),
]

# 19 distinct strings #872 did NOT re-date, read from stored rows (benchmark_figures id in the comment): they must not move.
CONTROLS = [
    ("2025 target", "2025-12", 3001),
    ("month-end 2014-02", "2014-02", 8180),
    ("month-end 2014-03", "2014-03", 8181),
    ("2025", "2025-12", 13363),
    ("Feb-23", None, 18363),
    ("Mar-23", None, 18364),
    ("Dec 2023 survey", "2023-12", 23363),
    ("2025E", "2025-12", 29130),
    ("LTM to April 2025", "2025-04", 34130),
    ("", None, 44130),
    ("Q3'23", "2023-09", 1001),
    ("2019", "2019-12", 5680),
    ("not stated", None, 10680),
    ("2023", "2023-12", 15863),
    ("2026 survey", "2026-12", 20863),
    ("2026", "2026-12", 25863),
    ("Q2 2022", "2022-06", 36630),
    ("2017", "2017-12", 41630),
    ("CY-25", "2025-12", 46630),
]


def _lab(period):
    m = fg.period_end_month(period)
    return None if m is None else label(m)


@pytest.mark.parametrize("period,old,v872,expected,plan", AUDIT)
def test_audit_string_dates_as_expected(period, old, v872, expected, plan):
    assert _lab(period) == expected


@pytest.mark.parametrize("period,old,v872,expected,plan", AUDIT)
def test_audit_string_plan_flag(period, old, v872, expected, plan):
    assert fg.is_estimate({"data_period": period}) is plan


@pytest.mark.parametrize("period,expected,fig_id", CONTROLS)
def test_strings_872_did_not_redate_do_not_move(period, expected, fig_id):
    assert _lab(period) == expected


def test_the_target_stays_february_2026():
    p = "LTM to Jan-Feb 2026 submission (about CY2025)"
    assert _lab(p) == "2026-02" and fg.period_end_year(p) == 2026


def test_edition_year_is_not_a_data_period():
    assert _lab("2023 edition; Q1 2020") == "2020-03"
    assert fg.period_end_year("2023 edition; FY2019") == 2019


def test_comparison_takes_the_newer_endpoints_own_quarter():
    assert _lab("Q2 2026 vs Q4 2025") == "2026-06"
    assert _lab("Q1 2024 vs Q4 2023") == "2024-03"
    assert _lab("2021 vs 2020") == "2021-12"


def test_explicit_end_date_wins():
    assert _lab("2026 YTD to 2026-10-13 (from 2025-12-31)") == "2026-10"
    assert _lab("2013-08-16 to 2026-10-13 (max on 2021-11-09)") == "2026-10"


def test_survey_and_market_data_dates_do_not_date_the_period():
    assert _lab("2023 edition; CY2024E, market data 7 Nov 2023") == "2024-12"
    assert _lab("2024 plan (Dec 2023 survey)") == "2024-12"


def test_plans_and_estimates_are_flagged():
    for p in ("2024 plan (Dec 2023 survey)", "2024 priorities (Dec 2023 survey)", "2025 budget process (survey Nov-Dec 2024)",
              "2023 edition; CY2024E, market data 7 Nov 2023", "FY2027E vs FY2026 (Y/Y)", "2026 (forward-looking, from 2025 survey)"):
        assert fg.is_estimate({"data_period": p}), p
    assert not fg.is_estimate({"data_period": "Dec 2023 survey"})
    assert not fg.is_estimate({"data_period": "2025A vs 2024A ('25/'24)"})
    # "priorities" in a metric name is an actual, not a plan
    assert not fg.is_estimate({"data_period": "2025", "metric": "Top priorities for the year"})


def test_period_core_is_idempotent():
    for row in AUDIT:
        c = fg.period_core(row[0])
        assert fg.period_core(c) == c


def test_audit_script_logic_over_the_82_strings():
    got = {p: n for p, _o, n, _pl in redated([r[0] for r in AUDIT])}
    for period, old, v872, expected, plan in AUDIT:
        if period in got:
            assert got[period] == expected, period
        else:
            assert old == expected, period       # not listed: the end year did not change


# --- after the production audit of #875 (2026-12-25): "A vs B" keeps the LATER endpoint, whichever side it is on -----
@pytest.mark.parametrize("period,expected", [
    ("2025 vs 2026", "2026-12"),            # cfo-tech-guide-2026, 12 rows (#875 read 2025-12)
    ("FY 2022 vs FY 2023", "2023-12"),      # maxio-institute-2024, 8 rows (#875 read 2022-12)
    ("Q4 2025 vs Q2 2026", "2026-06"),
    ("Q4 2023 vs Q1 2024", "2024-03"),
    ("Q2 2026 vs Q4 2025", "2026-06"),      # already right: the first side is the later one
    ("2021 vs 2020", "2021-12"),
    ("2025 vs 2026 vs 2024", "2026-12"),
    ("Q1 2025 vs 2025", "2025-12"),         # same year: the bare year (December) is the later end
    ("Q3 2025 vs Q3 2025", "2025-09"),      # a tie keeps the first
])
def test_comparison_keeps_the_later_endpoint(period, expected):
    assert _lab(period) == expected


def test_comparison_later_endpoint_keeps_plan_flag():
    assert fg.is_estimate({"data_period": "FY2026E vs FY2025"})
    assert fg.is_estimate({"data_period": "FY2025 vs FY2026E"})
    assert not fg.is_estimate({"data_period": "2025 vs 2026"})


def test_audit_lists_only_strings_whose_date_changes():
    out = redated(["2023 edition; BLS (year not stated)", "2025 vs 2026", "Q2 2026 vs Q4 2025", "CY2024E"])
    assert [r[0] for r in out] == ["Q2 2026 vs Q4 2025"]


def test_audit_never_lists_none_to_none():
    for p in ("2023 edition; BLS (year not stated)", "2023 edition; marker (year not stated)"):
        assert redated([p]) == []


def test_audit_shows_a_changed_plan_flag_in_its_own_column():
    out = redated(["2026 (forward-looking, from 2025 survey) vs Q1 2025", "Q2 2026 vs Q4 2025"])
    cols = {r[0]: r[3] for r in out}
    assert cols["Q2 2026 vs Q4 2025"] == "same"
    for p, v in cols.items():
        assert v == "same" or " to " in v
