"""Standard view, SV2: slice_map, size bucket, per-report scope on both maps, metric folds, pulse level, the
extra std fields, the routes, the audit files. Additive: nothing here changes a find_figures row apart from its
`std`. Invented data only (see tests/figures_fixtures.py)."""
import copy
import csv
import importlib
import sqlite3

import pytest

from linklib import figures as fg
from linklib import standard_slices as ss
from linklib.db import Library
from linklib.standard_view import standard_view
from scripts import audit_benchmark_alignment as aud
from tests import figures_fixtures as fx

REG = (
    "canonical_metric\tcard_url\tcontains\n"
    "Net revenue retention\thttps://c.example.test/nrr\tContains: NRR\n"
    "ARR\thttps://c.example.test/arr\tContains: annual recurring revenue\n"
    "MRR\thttps://c.example.test/mrr\tContains: monthly recurring revenue\n"
    "Revenue Run Rate\thttps://c.example.test/rrr\tContains: run rate revenue\n"
    "Gross Dollar Retention (GRR / GDR)\thttps://c.example.test/grr\tContains: GRR\n"
    "Gross Dollar Churn\thttps://c.example.test/gdc\tContains: gross churn\n"
    "Customer (Logo) Retention\thttps://c.example.test/lr\tContains: logo retention\n"
    "Customer (Logo) Churn\thttps://c.example.test/lc\tContains: logo churn\n"
    "Burn multiple\thttps://c.example.test/burn\tContains: burn multiple\n"
)
FOLDS = (
    "from_metric\tto_metric\tform\tvariant\n"
    "Gross Dollar Churn\tGross Dollar Retention (GRR / GDR)\tchurn\t\n"
    "Customer (Logo) Churn\tCustomer (Logo) Retention\tchurn\t\n"
    "MRR\tARR\t\tMRR\n"
    "Revenue Run Rate\tARR\t\trun rate\n"
)
S4 = "dimension\traw_name\tstd_value\tstatus\n"
S5 = "dimension\traw_name\tstd_value\tstatus\treport_slug\n"
H8 = "raw_name\tcanonical_metric\tstatus\tvariant\tform\tstatistic_std\tcohort\treport_slug\n"


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "t.db"))
    rows, errors = fg.parse_registry_tsv(REG)
    assert not errors
    lb.seed_metric_registry(rows)
    fx.load_report(lb, "rep-a", [fx.frow(metric="Growth rate")])
    fx.load_report(lb, "rep-b", [fx.frow(report="Other 2099", source="Other Co", metric="Growth rate")])
    yield lb
    lb.close()


def _idx(lib):
    return fg._load_metric_index(lib)


def _load_folds(lib, text=FOLDS):
    rows, errors = ss.parse_fold_tsv(text)
    assert not errors, errors
    plan = ss.plan_folds(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_folds(plan["writes"])
    return plan


def _load_slices(lib, text):
    rows, errors = ss.parse_slice_tsv(text)
    assert not errors, errors
    plan = ss.plan_slice_map(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_slice_map(plan["writes"])
    return plan


def _load_map(lib, text):
    rows, errors = fg.parse_name_map_tsv(text)
    assert not errors, errors
    plan = fg.plan_name_map(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_name_map(plan["writes"])
    return plan


def _row(slug="rep-a", **kw):
    return dict(fx.frow(**kw), report_slug=slug)


# --- size bucket -------------------------------------------------------------------------------------

@pytest.mark.parametrize("band,basis,bucket,adjacent", [
    ("$20M-$50M", "ARR", "$20-50M", []),
    ("$20M-$30M", "Revenue", "$20-50M", []),
    ("<$1M", "ARR", "<$1M", []),
    ("$1M-$5M", "ARR", "$1-5M", []),
    ("$100M+", "ARR", "$100M+", []),
    ("$10M-$30M", "ARR", "", ["$5-20M", "$20-50M"]),                        # straddles two buckets
    ("<$100M", "ARR", "", ["<$1M", "$1-5M", "$5-20M", "$20-50M", "$50-100M"]),
    (">$50M", "ARR", "", ["$50-100M", "$100M+"]),                           # open top below the open bucket
    ("Greater than $250k", "ACV", "", []),                                    # non-size bases get no bucket
    ("$5k-$10k", "ARPA", "", []),
    ("51-200", "Employees", "", []),
    ("20-30%", "ARR", "", []),
    ("All", "ARR", "", []),
])
def test_size_bucket_cases(band, basis, bucket, adjacent):
    assert ss.size_bucket(band, basis) == (bucket, adjacent)


def test_the_printed_band_is_kept_and_the_bucket_stamped(lib):
    sv = standard_view(_row(band="$20M-$50M"), _idx(lib))
    assert (sv["size_bucket"], sv["size_adjacent"], sv["band_printed"]) == ("$20-50M", [], "$20M-$50M")
    sv = standard_view(_row(band="$10M-$30M"), _idx(lib))
    assert (sv["size_bucket"], sv["size_adjacent"], sv["band_printed"]) == ("", ["$5-20M", "$20-50M"], "$10M-$30M")


# --- pulse level -------------------------------------------------------------------------------------

@pytest.mark.parametrize("stat,level", [
    ("p90", "elite"), ("p75", "strong"), ("top_quartile", "strong"), ("median", "typical"), ("mean", "typical"),
    ("p25", "weak"), ("bottom_quartile", "weak"), ("p10", "lagging"),
    ("target", ""), ("other_percentile", ""), ("", ""), ("something", "")])
def test_each_pulse_level(stat, level):
    assert ss.level_for(stat) == level


def test_level_split_needs_both_ends_in_the_same_report():
    assert ss.level_split("p75", {"p75", "p90"}) is True
    assert ss.level_split("p90", {"p75", "p90"}) is True
    assert ss.level_split("top_quartile", {"top_quartile", "p90"}) is True
    assert ss.level_split("p25", {"p25", "p10"}) is True
    assert ss.level_split("p10", {"bottom_quartile", "p10"}) is True
    assert ss.level_split("p75", {"p75"}) is False            # no p90 printed: p75 is simply the top level
    assert ss.level_split("p90", {"p90"}) is False            # a p90 with no p75 beside it
    assert ss.level_split("p25", {"p25"}) is False
    assert ss.level_split("median", {"p75", "p90"}) is False


def test_level_and_level_split_are_stamped_from_the_report(lib):
    fx.load_report(lib, "rep-p", [fx.frow(report="P 2099", metric="NRR", statistic=s, value=str(v))
                                  for s, v in (("p90", 120), ("p75", 112), ("median", 104), ("p25", 96), ("p10", 90))])
    fx.load_report(lib, "rep-q", [fx.frow(report="Q 2099", metric="NRR", statistic=s) for s in ("p75", "median")])
    idx = _idx(lib)
    got = {s: standard_view(_row("rep-p", metric="NRR", statistic=s), idx) for s in ("p90", "p75", "median", "p25", "p10")}
    assert [got[s]["level"] for s in ("p90", "p75", "median", "p25", "p10")] == ["elite", "strong", "typical", "weak", "lagging"]
    assert [got[s]["level_split"] for s in ("p90", "p75", "median", "p25", "p10")] == [True, True, False, True, True]
    q = standard_view(_row("rep-q", metric="NRR", statistic="p75"), idx)
    assert (q["level"], q["level_split"], q["statistic"], q["statistic_note"]) == ("strong", False, "top_quartile", "quartile_by_default")


# --- slice map ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("dim,value", [
    ("market", "b2b_saas"), ("market", "b2c"), ("market", "non_saas"), ("pricing", "per_seat"), ("pricing", "usage"),
    ("employees", "51-200"), ("employees", "1000+"), ("ownership", "bootstrapped"), ("ownership_detail", "pe"),
    ("cohort", "s1_ipo"), ("cohort", "performance_tier"), ("rate_period", "monthly"), ("rate_period", "annual"),
    ("deal_size", "<$10k"), ("deal_size", "$100k+")])
def test_every_allowed_value_parses(dim, value):
    rows, errors = ss.parse_slice_tsv(S4 + f"{dim}\traw one\t{value}\tsafe\n")
    assert not errors and rows[0]["value"] == value


def test_dimension_lists_are_the_agreed_ones():
    assert fg.SLICE_DIMENSIONS == ("market", "pricing", "employees", "stage", "ownership", "ownership_detail", "cohort",
                                   "rate_period", "deal_size", "ai_role", "entity", "denominator", "motion", "business_type")
    assert fg.SV_ALLOWED["market"] == ("b2b_saas", "b2c", "non_saas", "infrastructure")
    assert fg.SV_ALLOWED["ai_role"] == ("core", "supporting", "none")
    assert fg.SV_ALLOWED["entity"] == ("single_company", "illustrative")
    assert fg.SV_ALLOWED["pricing"] == ("subscription", "per_seat", "usage", "hybrid", "outcome")
    assert fg.SV_ALLOWED["employees"] == ("1-50", "51-200", "201-500", "501-1000", "1000+")
    assert fg.SV_ALLOWED["stage"] == ("early", "growth", "late")      # 2026-12-13: lifecycle only; ownership has its own dimension
    assert fg.SV_ALLOWED["ownership"] == ("bootstrapped", "equity_backed", "public")
    assert fg.SV_ALLOWED["ownership_detail"] == ("vc", "pe")
    assert fg.SV_ALLOWED["rate_period"] == ("monthly", "quarterly", "annual")
    assert fg.SV_ALLOWED["deal_size"] == ("<$10k", "$10-50k", "$50-100k", "$100k+")
    assert fg.SV_ALLOWED["cohort"] == ("all", "s1_ipo", "public", "performance_tier", "single_company")   # SV3 adds single_company


def test_slice_refusals(lib):
    cases = {
        "unknown dimension": S4 + "colour\tx\tred\tsafe\n",
        "value off its list": S4 + "market\tx\tb3b\tsafe\n",
        "value on another dimension's list": S4 + "market\tx\tmonthly\tsafe\n",
        "value on keep_separate": S4 + "market\tx\tb2c\tkeep_separate\n",
        "value on decision": S4 + "market\tx\tb2c\tdecision\n",
        "safe with no value": S4 + "market\tx\t\tsafe\n",
        "twice, different": S4 + "market\tx\tb2c\tsafe\nmarket\tX\tnon_saas\tsafe\n",
        "bad status": S4 + "market\tx\tb2c\tmaybe\n",
        "bad header": "dimension\traw\tvalue\tstatus\nmarket\tx\tb2c\tsafe\n",
    }
    for name, text in cases.items():
        rows, errors = ss.parse_slice_tsv(text)
        assert errors, name
    rows, errors = ss.parse_slice_tsv(S5 + "market\tx\tb2c\tsafe\tno-such-report\n")
    assert not errors
    assert ss.plan_slice_map(lib, rows)["errors"] and "not a loaded report" in ss.plan_slice_map(lib, rows)["errors"][0]


def test_an_identical_repeat_is_dropped_and_review_rows_are_kept_but_never_read(lib):
    plan = _load_slices(lib, S4 + "market\tdtc\tb2c\tsafe\nmarket\tDTC\tb2c\tsafe\nmarket\tunsure\t\tdecision\nstage\tx\t\tkeep_separate\n")
    assert (plan["new"], len(plan["writes"])) == (3, 3)
    assert ss.plan_slice_map(lib, ss.parse_slice_tsv(S4 + "market\tdtc\tb2c\tsafe\n")[0])["unchanged"] == 1
    sv = standard_view(_row(segment="unsure"), _idx(lib))
    assert sv["market"] == ""


def test_each_dimension_reads_its_own_stored_string(lib):
    _load_slices(lib, S4 + "\n".join([
        "market\tdirect to consumer\tb2c\tsafe", "pricing\tper seat saas\tper_seat\tsafe", "stage\tseries b+\tgrowth\tsafe",
        "cohort\tpublic index, top 10\tpublic\tsafe", "employees\t51 to 200 staff\t51-200\tsafe",
        "deal_size\tgreater than $250k\t$100k+\tsafe", "rate_period\tper month, monthly rate\tmonthly\tsafe"]) + "\n")
    idx = _idx(lib)
    sv = standard_view(_row(segment="Direct to Consumer"), idx)
    assert sv["market"] == "b2c" and sv["pricing"] == ""
    assert standard_view(_row(segment="per seat SaaS"), idx)["pricing"] == "per_seat"
    assert standard_view(_row(segment="Series B+"), idx)["stage"] == "growth"
    assert standard_view(_row(segment="Public index, top 10"), idx)["cohort"] == "public"
    # a band is read only on a non-size basis
    assert standard_view(_row(basis="Employees", band="51 to 200 staff"), idx)["employees"] == "51-200"
    assert standard_view(_row(basis="ARR", band="51 to 200 staff"), idx)["employees"] == ""
    assert standard_view(_row(basis="ACV", band="Greater than $250k"), idx)["deal_size"] == "$100k+"
    assert standard_view(_row(basis="ARR", band="Greater than $250k"), idx)["deal_size"] == ""
    # a denominator feeds rate_period only
    assert standard_view(_row(denominator="Per month, monthly rate"), idx)["rate_period"] == "monthly"
    assert standard_view(_row(denominator="Per month, monthly rate"), idx)["market"] == ""


def test_a_name_map_cohort_beats_the_slice_map_cohort(lib):
    _load_slices(lib, S4 + "cohort\tpublic index\tpublic\tsafe\n")
    _load_map(lib, "raw_name\tcanonical_metric\tstatus\tcohort\nnrr public\tNet revenue retention\tsafe\ts1_ipo\n")
    idx = _idx(lib)
    assert standard_view(_row(metric="NRR", segment="Public index"), idx)["cohort"] == "public"
    assert standard_view(_row(metric="NRR public", segment="Public index"), idx)["cohort"] == "s1_ipo"


def test_a_scoped_slice_beats_global_for_its_own_report_only(lib):
    _load_slices(lib, S5 + "market\tcommerce\tb2c\tsafe\t\nmarket\tcommerce\tnon_saas\tsafe\trep-b\n")
    idx = _idx(lib)
    assert standard_view(_row("rep-a", segment="Commerce"), idx)["market"] == "b2c"
    assert standard_view(_row("rep-b", segment="Commerce"), idx)["market"] == "non_saas"
    assert standard_view(_row("rep-c", segment="Commerce"), idx)["market"] == "b2c"


def test_slice_export_round_trips(lib):
    _load_slices(lib, S5 + "market\tcommerce\tb2c\tsafe\t\nmarket\tcommerce\tnon_saas\tsafe\trep-b\nstage\tmaybe\t\tdecision\t\n")
    text = ss.export_slice_map_tsv(lib)
    assert text.splitlines()[0] == "dimension\traw_name\tstd_value\tstatus\treport_slug"
    rows, errors = ss.parse_slice_tsv(text)
    assert not errors
    plan = ss.plan_slice_map(lib, rows)
    assert (plan["new"], plan["changed"], plan["unchanged"], plan["writes"]) == (0, 0, 3, [])


# --- per-report scope on the name map ------------------------------------------------------------------

def test_a_scoped_row_maps_a_generic_name_for_its_report_only(lib):
    _load_map(lib, H8 + "growth rate\tARR\tsafe\tblended\t\t\t\trep-a\n")
    idx = _idx(lib)
    a = standard_view(_row("rep-a", metric="Growth rate"), idx)
    assert (a["metric"], a["scope"], a["variant"], a["resolved_by"]) == ("ARR", "report", "blended", "name_map")
    b = standard_view(_row("rep-b", metric="Growth rate"), idx)
    assert (b["metric"], b["scope"]) == ("", "")


def test_a_scoped_row_beats_a_global_row_for_its_own_report_only(lib):
    _load_map(lib, H8 + "growth rate\tNet revenue retention\tsafe\t\t\t\t\t\n"
                       "growth rate\tARR\tsafe\t\t\t\t\trep-a\n")
    idx = _idx(lib)
    assert standard_view(_row("rep-a", metric="Growth rate"), idx)["metric"] == "ARR"
    b = standard_view(_row("rep-b", metric="Growth rate"), idx)
    assert (b["metric"], b["scope"]) == ("Net revenue retention", "global")


def test_a_scoped_row_never_changes_how_a_lookup_resolves_a_name(lib):
    before = fg.find_figures(lib, "ARR")
    _load_map(lib, H8 + "growth rate\tARR\tsafe\t\t\t\t\trep-a\n")
    idx = _idx(lib)
    assert "growth rate" not in idx["mapped"].get("ARR", set())
    after = fg.find_figures(lib, "ARR")
    # Name resolution is unchanged (the scoped name is not a global alias). Since A10 a lookup under ARR also
    # returns that one report's renamed rows, and only that report's.
    assert before["rows"] == []
    assert fg.resolve_metric(lib, "growth rate") == []
    assert {r["report_slug"] for r in after["rows"]} <= {"rep-a"}


def test_a_scoped_row_may_use_a_name_another_metric_owns_globally(lib):
    # The global alias-conflict refusal (an alias of another metric) does not apply to a scoped row.
    rows, errors = fg.parse_name_map_tsv(H8 + "grr\tARR\tsafe\t\t\t\t\trep-a\n")
    assert not errors
    assert fg.plan_name_map(lib, rows)["errors"] == []
    rows, _ = fg.parse_name_map_tsv(H8 + "grr\tARR\tsafe\t\t\t\t\t\n")
    assert "already" in fg.plan_name_map(lib, rows)["errors"][0]


def test_scoped_row_needs_a_loaded_report(lib):
    rows, errors = fg.parse_name_map_tsv(H8 + "growth rate\tARR\tsafe\t\t\t\t\tnope\n")
    assert not errors
    plan = fg.plan_name_map(lib, rows)
    assert plan["errors"] and "not a loaded report" in plan["errors"][0]


def test_a_scoped_row_is_matched_to_the_stored_slug_ignoring_case(lib):
    plan = _load_map(lib, H8 + "growth rate\tARR\tsafe\t\t\t\t\tREP-A\n")
    assert plan["writes"][0][7] == "rep-a"


def test_an_sv1_shaped_file_loads_exactly_as_before(lib):
    plan = _load_map(lib, "raw_name\tcanonical_metric\tstatus\nodd label\tBurn multiple\tsafe\n")
    assert plan["writes"] == [("odd label", "Burn multiple", "safe")]
    plan = _load_map(lib, "raw_name\tcanonical_metric\tstatus\tvariant\nodd label\tBurn multiple\tsafe\texpansion\n")
    assert len(plan["writes"][0]) == 7
    r = lib.conn.execute("SELECT report_slug FROM metric_name_map WHERE raw_name_lower='odd label'").fetchone()
    assert r["report_slug"] == ""


def test_name_map_export_round_trips_with_a_scoped_row(lib):
    _load_map(lib, H8 + "growth rate\tNet revenue retention\tsafe\t\t\t\t\t\n"
                       "growth rate\tARR\tsafe\tblended\tretention\tmedian\tpublic\trep-a\n")
    text = fg.export_name_map_tsv(lib)
    assert text.splitlines()[0].endswith("\treport_slug")
    rows, errors = fg.parse_name_map_tsv(text)
    assert not errors
    plan = fg.plan_name_map(lib, rows)
    assert (plan["new"], plan["changed"], plan["unchanged"], plan["writes"]) == (0, 0, 2, [])


def test_export_keeps_the_sv1_header_while_no_row_is_scoped(lib):
    _load_map(lib, "raw_name\tcanonical_metric\tstatus\nodd\tBurn multiple\tsafe\n")
    assert fg.export_name_map_tsv(lib).splitlines()[0] == "raw_name\tcanonical_metric\tstatus\tvariant\tform\tstatistic_std\tcohort"


def test_migration_keeps_every_existing_row_and_the_new_key_allows_a_scoped_twin(tmp_path):
    path = str(tmp_path / "old.db")
    lb = Library(path)
    rows, _ = fg.parse_registry_tsv(REG)
    lb.seed_metric_registry(rows)
    lb.close()
    # Rebuild the SV1-era table (raw name alone is the key, no report_slug) and put rows in it.
    conn = sqlite3.connect(path)
    conn.executescript(
        "DROP TABLE metric_name_map;"
        "CREATE TABLE metric_name_map (raw_name_lower TEXT PRIMARY KEY, canonical_metric TEXT, "
        "status TEXT NOT NULL DEFAULT '', variant TEXT, form TEXT, statistic_std TEXT, cohort TEXT);"
        "INSERT INTO metric_name_map VALUES ('plain', 'Burn multiple', 'safe', NULL, NULL, NULL, NULL);"
        "INSERT INTO metric_name_map VALUES ('rich', 'Net revenue retention', 'safe', 'new', 'retention', 'median', 'public');"
        "INSERT INTO metric_name_map VALUES ('review', NULL, 'decision', NULL, NULL, NULL, NULL);")
    conn.commit()
    conn.close()
    lb = Library(path)
    got = {r["raw_name_lower"]: dict(r) for r in lb.conn.execute("SELECT * FROM metric_name_map")}
    assert sorted(got) == ["plain", "review", "rich"]
    assert all(r["report_slug"] == "" for r in got.values())
    assert (got["rich"]["variant"], got["rich"]["form"], got["rich"]["statistic_std"], got["rich"]["cohort"]) == \
        ("new", "retention", "median", "public")
    assert (got["review"]["canonical_metric"], got["review"]["status"]) == (None, "decision")
    assert fg.export_name_map_tsv(lb).splitlines()[1:] == [
        "plain\tBurn multiple\tsafe\t\t\t\t", "review\t\tdecision\t\t\t\t",
        "rich\tNet revenue retention\tsafe\tnew\tretention\tmedian\tpublic"]
    lb.apply_name_map([("plain", "Burn multiple", "safe", "", "", "", "", "some-report")])    # a scoped twin is allowed now
    assert lb.conn.execute("SELECT COUNT(*) FROM metric_name_map WHERE raw_name_lower='plain'").fetchone()[0] == 2
    lb.close()
    again = Library(path)                                                                       # idempotent on the next boot
    assert again.conn.execute("SELECT COUNT(*) FROM metric_name_map").fetchone()[0] == 4
    again.close()


def test_migration_keeps_all_249_production_shaped_rows_and_every_column_value(tmp_path):
    """249 SV1-era rows, with variant, form, statistic_std and cohort set on different subsets."""
    path = str(tmp_path / "old.db")
    lb = Library(path)
    lb.close()
    want = {}
    conn = sqlite3.connect(path)
    conn.executescript(
        "DROP TABLE metric_name_map;"
        "CREATE TABLE metric_name_map (raw_name_lower TEXT PRIMARY KEY, canonical_metric TEXT, "
        "status TEXT NOT NULL DEFAULT '', variant TEXT, form TEXT, statistic_std TEXT, cohort TEXT);")
    for i in range(249):
        decision = i % 11 == 0
        row = (f"raw label {i:03d}", None if decision else f"Metric {i % 17}", "decision" if decision else "safe",
               f"v{i}" if i % 3 == 0 else None, "retention" if i % 4 == 0 else None,
               "median" if i % 7 == 0 else None, "public" if i % 5 == 0 else None)
        conn.execute("INSERT INTO metric_name_map VALUES (?,?,?,?,?,?,?)", row)
        want[row[0]] = row
    conn.commit()
    conn.close()
    assert len(want) == 249
    lb = Library(path)
    got = {r["raw_name_lower"]: r for r in lb.conn.execute("SELECT * FROM metric_name_map")}
    assert len(got) == 249 and set(got) == set(want)
    for k, w in want.items():
        g = got[k]
        assert (g["canonical_metric"], g["status"], g["variant"], g["form"], g["statistic_std"], g["cohort"]) == w[1:], k
        assert g["report_slug"] == ""
    assert sum(1 for w in want.values() if w[3]) == 83 and sum(1 for w in want.values() if w[6]) == 50   # the shape is really mixed
    lb.close()
    again = Library(path)                                                                       # and the next boot changes nothing
    assert again.conn.execute("SELECT COUNT(*) FROM metric_name_map").fetchone()[0] == 249
    again.close()


def test_an_unmigrated_read_only_database_still_loads_the_index(tmp_path):
    path = str(tmp_path / "old.db")
    lb = Library(path)
    rows, _ = fg.parse_registry_tsv(REG)
    lb.seed_metric_registry(rows)
    lb.close()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript("DROP TABLE metric_name_map; DROP TABLE slice_map; DROP TABLE metric_fold;"
                       "CREATE TABLE metric_name_map (raw_name_lower TEXT PRIMARY KEY, canonical_metric TEXT, "
                       "status TEXT NOT NULL DEFAULT '');"
                       "INSERT INTO metric_name_map VALUES ('odd', 'Burn multiple', 'safe');")
    idx = fg._load_metric_index(aud._Shim(conn))
    assert idx["map_rows"]["odd"]["canonical"] == "Burn multiple" and idx["map_scoped"] == {}
    assert idx["slices"] == {"global": {}, "scoped": {}} and idx["folds"] == {}
    sv = standard_view(fx.frow(metric="odd"), idx)
    assert sv["resolved_by"] == "name_map" and sv["level"] == "typical"


# --- folds -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw,target,form,variant", [
    ("Gross Dollar Churn", "Gross Dollar Retention (GRR / GDR)", "churn", ""),
    ("Customer (Logo) Churn", "Customer (Logo) Retention", "churn", ""),
    ("MRR", "ARR", "", "MRR"),
    ("Revenue Run Rate", "ARR", "", "run rate")])
def test_each_fold_sets_the_target_and_its_label_and_records_the_original(lib, raw, target, form, variant):
    _load_folds(lib)
    sv = standard_view(_row(metric=raw), _idx(lib))
    assert (sv["metric"], sv["folded_from"], sv["form"], sv["variant"]) == (target, raw, form, variant)
    assert fg.resolve_metric(lib, raw)[0]["canonical"] == raw            # the registry entry itself is untouched


def test_an_unfolded_metric_is_untouched(lib):
    _load_folds(lib)
    sv = standard_view(_row(metric="ARR"), _idx(lib))
    assert (sv["metric"], sv["folded_from"], sv["form"], sv["variant"]) == ("ARR", "", "", "")


def test_a_name_map_form_or_variant_beats_the_folds(lib):
    _load_folds(lib)
    _load_map(lib, "raw_name\tcanonical_metric\tstatus\tvariant\tform\n"
                   "gross churn\tGross Dollar Churn\tsafe\tblended\tretention\n")
    sv = standard_view(_row(metric="gross churn"), _idx(lib))
    assert (sv["metric"], sv["folded_from"], sv["form"], sv["variant"]) == ("Gross Dollar Retention (GRR / GDR)", "Gross Dollar Churn", "retention", "blended")


def test_a_fold_does_not_change_the_stored_value_or_label(lib):
    _load_folds(lib)
    row = _row(metric="Gross Dollar Churn", value="12")
    standard_view(row, _idx(lib))
    assert row["value"] == "12" and row["metric"] == "Gross Dollar Churn"


def test_fold_refusals(lib):
    rows, errors = ss.parse_fold_tsv("from_metric\tto_metric\tform\tvariant\nMRR\tARR\t\t\n")
    assert errors and "form or a variant" in errors[0]
    assert ss.parse_fold_tsv("from_metric\tto_metric\tform\tvariant\nMRR\tARR\tshrinkage\t\n")[1]
    assert ss.parse_fold_tsv("from_metric\tto_metric\tform\tvariant\nMRR\tMRR\t\tx\n")[1]
    assert ss.parse_fold_tsv("from_metric\tto_metric\tform\tvariant\nMRR\tARR\t\t" + "x" * 41 + "\n")[1]
    assert ss.parse_fold_tsv("from_metric\tto_metric\tform\tvariant\nMRR\tARR\t\ta\nMRR\tARR\t\tb\n")[1]
    rows, _ = ss.parse_fold_tsv("from_metric\tto_metric\tform\tvariant\nMRR\tNo such metric\t\tx\n")
    assert "not a canonical metric" in ss.plan_folds(lib, rows)["errors"][0]
    rows, _ = ss.parse_fold_tsv("from_metric\tto_metric\tform\tvariant\nMRR\tARR\t\tMRR\nARR\tBurn multiple\t\tx\n")
    assert "do not chain" in " ".join(ss.plan_folds(lib, rows)["errors"])


def test_fold_load_is_idempotent_and_exports_round_trip(lib):
    plan = _load_folds(lib)
    assert (plan["new"], len(plan["writes"])) == (4, 4)
    rows, _ = ss.parse_fold_tsv(ss.export_folds_tsv(lib))
    again = ss.plan_folds(lib, rows)
    assert (again["new"], again["changed"], again["unchanged"], again["writes"]) == (0, 0, 4, [])


def test_folds_are_case_insensitive_and_stored_in_the_registry_spelling(lib):
    _load_folds(lib, "from_metric\tto_metric\tform\tvariant\ngross dollar churn\tgross dollar retention (grr / gdr)\tchurn\t\n")
    assert list(ss.load_folds(lib)) == ["Gross Dollar Churn"]


# --- additive identity -------------------------------------------------------------------------------

def test_loading_every_sv2_map_changes_find_figures_only_in_std(lib):
    fx.load_report(lib, "rep-n", [fx.frow(report="N 2099", metric="NRR", segment="Commerce", statistic=s)
                                  for s in ("median", "p75", "p90")]
                   + [fx.frow(report="N 2099", metric="Gross Dollar Churn", band="$20M-$30M")])
    base = {m: fg.find_figures(lib, m, band="$10M-$20M", all_editions=True) for m in ("NRR", "Gross Dollar Churn", "Growth rate")}
    _load_folds(lib)
    _load_slices(lib, S5 + "market\tcommerce\tb2c\tsafe\t\nstage\tcommerce\tgrowth\tsafe\trep-n\n")
    _load_map(lib, H8 + "growth rate\tARR\tsafe\tblended\t\t\t\trep-a\n")
    after = {m: fg.find_figures(lib, m, band="$10M-$20M", all_editions=True) for m in ("NRR", "Gross Dollar Churn", "Growth rate")}
    strip = lambda res: copy.deepcopy([{k: v for k, v in r.items() if k not in ("std", "variant", "variant_asked")} for r in res["rows"]])
    total = 0
    for m in base:
        assert strip(base[m]) == strip(after[m]), m
        assert {k: v for k, v in base[m].items() if k != "rows"} == {k: v for k, v in after[m].items() if k != "rows"}
        total += len(after[m]["rows"])
    assert total >= 4
    std = [r["std"] for r in after["NRR"]["rows"] if r["report_slug"] == "rep-n"]
    assert std and all(s["market"] == "b2c" and s["stage"] == "growth" for s in std)
    assert {s["level"] for s in std} == {"typical", "strong", "elite"}


# --- routes --------------------------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LINKLIB_DB", str(tmp_path / "lib.db"))
    monkeypatch.setenv("LINKLIB_SITES_OPML", str(tmp_path / "sites.opml"))
    monkeypatch.setenv("LINKLIB_PASSWORD", "adminpass")
    monkeypatch.setenv("LINKLIB_SAVE_TOKEN", "savetok")
    monkeypatch.setenv("LINKLIB_SECRET_KEY", "k")
    import webapp.app as appmod
    importlib.reload(appmod)
    lb = appmod._lib()
    rows, _ = fg.parse_registry_tsv(REG)
    lb.seed_metric_registry(rows)
    fx.load_report(lb, "rep-a", [fx.frow()])
    lb.close()
    return appmod


def _client(appmod, login=True):
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    if login:
        c.post("/login", data={"username": "admin", "password": "adminpass"}, follow_redirects=False)
    return c


def _upload(c, url, text):
    return c.post(url, files={"tsv": ("m.tsv", text.encode(), "text/tab-separated-values")})


def test_slice_map_routes_preview_load_export(env):
    c = _client(env)
    text = S5 + "market\tcommerce\tb2c\tsafe\t\nstage\tseed\tearly\tsafe\trep-a\n"
    r = _upload(c, "/admin/fpa-buddy/figures/slice-map-preview", text)
    assert r.status_code == 200 and "2 new" in r.text and "Load 2 mappings" in r.text
    lb = env._lib()
    assert lb.conn.execute("SELECT COUNT(*) FROM slice_map").fetchone()[0] == 0          # preview writes nothing
    lb.close()
    r = c.post("/admin/fpa-buddy/figures/slice-map-load", data={"tsv_text": text})
    assert r.status_code == 200 and "Slice map loaded: 2 new" in r.text
    ex = c.get("/admin/fpa-buddy/figures/slice-map-export")
    assert ex.status_code == 200 and ex.headers["content-type"].startswith("text/tab-separated-values")
    assert "stage\tseed\tearly\tsafe\trep-a" in ex.text
    r = _upload(c, "/admin/fpa-buddy/figures/slice-map-preview", ex.text)
    assert "0 new, 0 changed, 2 unchanged" in r.text and "Nothing would change" in r.text


def test_slice_map_preview_refuses_a_bad_file_and_writes_nothing(env):
    c = _client(env)
    r = _upload(c, "/admin/fpa-buddy/figures/slice-map-preview", S4 + "market\tx\tb3b\tsafe\n")
    assert r.status_code == 400 and "not one of" in r.text
    r = _upload(c, "/admin/fpa-buddy/figures/slice-map-preview", S5 + "market\tx\tb2c\tsafe\tghost\n")
    assert r.status_code == 400 and "not a loaded report" in r.text
    r = c.post("/admin/fpa-buddy/figures/slice-map-load", data={"tsv_text": S5 + "market\tx\tb2c\tsafe\tghost\n"})
    assert r.status_code == 400
    lb = env._lib()
    assert lb.conn.execute("SELECT COUNT(*) FROM slice_map").fetchone()[0] == 0
    lb.close()


def test_fold_routes_preview_load_export(env):
    c = _client(env)
    r = _upload(c, "/admin/fpa-buddy/figures/folds-preview", FOLDS)
    assert r.status_code == 200 and "Load 4 folds" in r.text
    r = c.post("/admin/fpa-buddy/figures/folds-load", data={"tsv_text": FOLDS})
    assert "Metric folds loaded: 4 new" in r.text
    ex = c.get("/admin/fpa-buddy/figures/folds-export")
    assert "MRR\tARR\t\tMRR" in ex.text
    assert "0 new, 0 changed, 4 unchanged" in _upload(c, "/admin/fpa-buddy/figures/folds-preview", ex.text).text


def test_name_map_load_route_accepts_report_slug(env):
    c = _client(env)
    text = H8 + "growth rate\tARR\tsafe\t\t\t\t\trep-a\n"
    assert "Load 1 mapping" in _upload(c, "/admin/fpa-buddy/figures/name-map-preview", text).text
    assert "Metric name map loaded: 1 new" in c.post("/admin/fpa-buddy/figures/name-map-load", data={"tsv_text": text}).text
    assert "growth rate\tARR\tsafe\t\t\t\t\trep-a" in c.get("/admin/fpa-buddy/figures/name-map-export").text


def test_the_new_routes_are_admin_session_only(env):
    anon = _client(env, login=False)
    for path in ("slice-map-export", "folds-export"):
        assert anon.get(f"/admin/fpa-buddy/figures/{path}", follow_redirects=False).status_code in (302, 303, 307, 401)
    for path in ("slice-map-preview", "folds-preview"):
        assert anon.post(f"/admin/fpa-buddy/figures/{path}", follow_redirects=False).status_code in (302, 303, 307, 401)
    tok = _client(env, login=False)
    assert tok.get("/admin/fpa-buddy/figures/slice-map-export", headers={"X-Save-Token": "savetok"},
                   follow_redirects=False).status_code in (302, 303, 307, 401)


# --- audit ---------------------------------------------------------------------------------------------

def test_audit_writes_segments_buckets_and_the_new_standard_view_columns(lib, tmp_path):
    fx.load_report(lib, "rep-s", [
        fx.frow(report="S 2099", band="$20M-$50M", segment="Commerce", metric="NRR"),
        fx.frow(report="S 2099", band="$10M-$30M", segment="Commerce", metric="NRR"),
        fx.frow(report="S 2099", band="Greater than $250k", basis="ACV", segment="All", metric="NRR"),
        fx.frow(report="S 2099", band="$20M-$50M", segment="Pacesetters", metric="Gross Dollar Churn")])
    _load_folds(lib)
    _load_slices(lib, S4 + "market\tcommerce\tb2c\tsafe\n")
    _load_map(lib, H8 + "growth rate\tARR\tsafe\t\t\t\t\trep-a\n")
    lib.conn.commit()
    out = tmp_path / "audit"
    out.mkdir()
    conn = aud.open_readonly(str(tmp_path / "t.db"))
    text = aud.build(conn, str(out))
    conn.close()
    seg = list(csv.DictReader(open(out / "segments.csv")))
    commerce = next(r for r in seg if r["segment"] == "Commerce")
    assert (commerce["rows"], commerce["reports"]) == ("2", "1") and commerce["top_reports"].startswith("rep-s (2)")
    assert commerce["sample_1"].startswith("rep-s | NRR |")
    bands = {r["band"]: r["size_bucket"] for r in csv.DictReader(open(out / "bands.csv"))}
    assert bands["$20M-$50M"] == "$20-50M" and bands["$10M-$30M"] == "[$5-20M|$20-50M]"
    assert bands["Greater than $250k"] == ""
    sv = {r["report_slug"]: r for r in csv.DictReader(open(out / "standard_view.csv"))}
    assert (sv["rep-s"]["with_size_bucket"], sv["rep-s"]["straddling"], sv["rep-s"]["with_any_slice"], sv["rep-s"]["folded"]) \
        == ("2", "1", "2", "1")
    assert sv["rep-a"]["with_any_slice"] == "0"
    assert "Bands by size bucket (distinct bands): fit one bucket" in text
    assert "resolved by a report-scoped name-map row 1" in text
    assert "segments" in text
