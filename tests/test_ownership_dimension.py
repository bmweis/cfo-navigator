"""2026-12-13: ownership is split from stage. `ownership` (bootstrapped, equity_backed, public) with `ownership_detail`
(vc, pe) under equity_backed; `stage` is lifecycle only (early, growth, late). Segment strings are the shapes the reports
print (KeyBanc "VC", "Minority / Growth", "PE / Control", "Bootstrapped"; SaaS Capital "Equity-backed"); every figure and
publisher is invented."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from linklib import drivers as dv  # noqa: E402
from linklib import figures as fg  # noqa: E402
from linklib import standard_slices as ss  # noqa: E402
from linklib.db import Library  # noqa: E402
from scripts import audit_untagged_splits as aus  # noqa: E402
from tests import figures_fixtures as fx  # noqa: E402

M = "Net revenue retention"
SLICES = ("dimension\traw_name\tstd_value\tstatus\n"
          "ownership_detail\tVC\tvc\tsafe\n"
          "ownership_detail\tPE / Control\tpe\tsafe\n"
          "ownership\tMinority / Growth\tequity_backed\tsafe\n"
          "ownership\tEquity-backed\tequity_backed\tsafe\n"
          "ownership\tBootstrapped\tbootstrapped\tsafe\n"
          "cohort\tPublic SaaS\tpublic\tsafe\n"
          "stage\tLate stage\tlate\tsafe\n")


def load_slices(lib, text=SLICES):
    rows, errors = ss.parse_slice_tsv(text)
    assert not errors, errors
    plan = ss.plan_slice_map(lib, rows)
    assert not plan["errors"], plan["errors"]
    lib.apply_slice_map(plan["writes"])


def row(src="Alpha", rep="Alpha 2026", seg="All", value="104", band="$20M-$50M"):
    return fx.frow(metric=M, band=band, segment=seg, data_period="FY2025", value=value, unit="%", source=src, report=rep,
                   year="2026", denominator="percent of prior ARR", statistic="median")


@pytest.fixture
def lib(tmp_path):
    lb = Library(str(tmp_path / "lib.db"))
    fx.seed_registry(lb)
    yield lb
    lb.close()


def seed(lib):
    load_slices(lib)
    fx.load_report(lib, "base", [row(value="104")])
    fx.load_report(lib, "vc", [row("Vee", "Vee 2026", seg="VC", value="111")])
    fx.load_report(lib, "pe", [row("Pee", "Pee 2026", seg="PE / Control", value="112")])
    fx.load_report(lib, "pool", [row("Pool", "Pool 2026", seg="Equity-backed", value="113")])
    fx.load_report(lib, "boot", [row("Boot", "Boot 2026", seg="Bootstrapped", value="114")])
    fx.load_report(lib, "pub", [row("Pub", "Pub 2026", seg="Public SaaS", value="120")])


def vals(res):
    return sorted(r["value"] for r in res["rows"])


def ask(lib, text):
    return fg.find_figures(lib, M, population_text=text)


# --- allowed values and the loader ---------------------------------------------------------------------------

def test_stage_is_lifecycle_only_and_ownership_has_two_levels():
    assert fg.SV_ALLOWED["stage"] == ("early", "growth", "late")
    assert fg.SV_ALLOWED["ownership"] == ("bootstrapped", "equity_backed", "public")
    assert fg.SV_ALLOWED["ownership_detail"] == ("vc", "pe")
    assert "ownership" in fg.SLICE_DIMENSIONS and "ownership_detail" in fg.SLICE_DIMENSIONS


def test_a_new_load_cannot_put_ownership_on_stage():
    for v in ("pe_backed", "bootstrapped", "public"):
        _rows, errors = ss.parse_slice_tsv(f"dimension\traw_name\tstd_value\tstatus\nstage\tX\t{v}\tsafe\n")
        assert errors and "stage value" in errors[0]


def test_a_detail_row_contradicting_an_explicit_parent_row_is_refused():
    text = ("dimension\traw_name\tstd_value\tstatus\n"
            "ownership_detail\tVC\tvc\tsafe\n"
            "ownership\tVC\tbootstrapped\tsafe\n")
    _rows, errors = ss.parse_slice_tsv(text)
    assert errors and "equity_backed" in errors[0] and "line 3" in errors[0]
    ok = ("dimension\traw_name\tstd_value\tstatus\n"
          "ownership_detail\tVC\tvc\tsafe\nownership\tVC\tequity_backed\tsafe\n")
    assert not ss.parse_slice_tsv(ok)[1]


# --- the standard view ---------------------------------------------------------------------------------------

def stamp(lib, **kw):
    load_slices(lib)
    fx.load_report(lib, "r", [row(**kw)])
    return fg.find_figures(lib, M, population_text="all of them for ownership vc backed pe backed equity backed "
                           "bootstrapped public companies late stage")["rows"][0]["std"]


def test_a_detail_tag_stamps_its_parent(lib):
    s = stamp(lib, seg="VC")
    assert (s["ownership"], s["ownership_detail"]) == ("equity_backed", "vc")


@pytest.mark.parametrize("seg", ["Equity-backed", "Minority / Growth"])
def test_a_pooled_row_keeps_the_top_level_only(tmp_path, seg):
    lb = Library(str(tmp_path / f"{abs(hash(seg))}.db"))
    fx.seed_registry(lb)
    try:
        s = stamp(lb, seg=seg)
        assert (s["ownership"], s["ownership_detail"]) == ("equity_backed", "")
    finally:
        lb.close()


def test_a_public_cohort_row_is_ownership_public(lib):
    s = stamp(lib, seg="Public SaaS")
    assert s["cohort"] == "public" and s["ownership"] == "public"


def test_a_stage_row_stays_lifecycle(lib):
    s = stamp(lib, seg="Late stage")
    assert s["stage"] == "late" and s["ownership"] == ""


def test_an_unmigrated_legacy_stage_row_still_reads_as_ownership(lib):
    """A slice_map row not yet moved by the startup migration (stage / pe_backed) lands in the right place at read time."""
    lib.conn.execute("INSERT INTO slice_map (dimension, raw_lower, std_value, status, report_slug) VALUES "
                     "('stage','pe / control','pe_backed','safe',''), ('stage','bootstrapped','bootstrapped','safe','')")
    lib.conn.commit()
    fx.load_report(lib, "r", [row(seg="PE / Control")])
    s = fg.find_figures(lib, M, population_text="pe-backed")["rows"][0]["std"]
    assert s["stage"] == "" and (s["ownership"], s["ownership_detail"]) == ("equity_backed", "pe")


# --- the migration -------------------------------------------------------------------------------------------

def _put(lib, dim, raw, val, slug=""):
    lib.conn.execute("INSERT INTO slice_map (dimension, raw_lower, std_value, status, report_slug) VALUES (?,?,?,'safe',?)",
                     (dim, raw, val, slug))
    lib.conn.commit()


def test_the_migration_moves_rows_in_place_records_them_and_is_idempotent(lib):
    _put(lib, "stage", "bootstrapped", "bootstrapped")
    _put(lib, "stage", "independent", "bootstrapped", "rpt")
    _put(lib, "stage", "pe / control", "pe_backed")
    _put(lib, "stage", "public saas", "public")
    _put(lib, "stage", "late stage", "late")
    total = lib.conn.execute("SELECT COUNT(*) FROM slice_map").fetchone()[0]
    out = lib.migrate_ownership_from_stage()
    assert out["moved"] == {"ownership/bootstrapped": 2, "ownership_detail/pe": 1, "ownership/public": 1}
    assert lib.conn.execute("SELECT COUNT(*) FROM slice_map").fetchone()[0] == total       # moved, never deleted
    kept = lib.conn.execute("SELECT dimension, std_value FROM slice_map WHERE raw_lower='late stage'").fetchone()
    assert tuple(kept) == ("stage", "late")
    assert not lib.conn.execute("SELECT 1 FROM slice_map WHERE dimension='stage' AND std_value IN "
                                "('pe_backed','bootstrapped','public')").fetchall()
    rec = lib.ownership_migration_record()
    assert rec["moved"] == out["moved"] and len(rec["rows"]) == 4 and rec["unplaced"] == []
    again = lib.migrate_ownership_from_stage()
    assert again["moved"] == {} and again["rows"] == []
    assert lib.ownership_migration_record() == rec                                           # nothing rewritten


def test_a_row_that_cannot_be_placed_stays_and_is_listed(lib):
    _put(lib, "stage", "bootstrapped", "bootstrapped")
    _put(lib, "ownership", "bootstrapped", "public")            # the target key is taken, with another value
    _put(lib, "stage", "mystery", "seed_round")                  # a stage value the migration does not know
    out = lib.migrate_ownership_from_stage()
    assert out["moved"] == {} and len(out["unplaced"]) == 2
    assert lib.conn.execute("SELECT COUNT(*) FROM slice_map WHERE dimension='stage'").fetchone()[0] == 2
    why = {u["raw"]: u["why"] for u in lib.ownership_migration_record()["unplaced"]}
    assert "already has a row" in why["bootstrapped"] and "does not know" in why["mystery"]


# --- population rules ----------------------------------------------------------------------------------------

def test_no_ownership_named_sends_none(lib):
    seed(lib)
    res = ask(lib, "What is typical net dollar retention?")
    assert vals(res) == ["104"]
    assert set(res["population_left_out"]["counts"]) == {"public", "VC-backed", "PE-backed", "equity-backed", "bootstrapped"}


def test_vc_backed_sends_vc_rows_and_the_pooled_row_as_labelled_context(lib):
    seed(lib)
    res = ask(lib, "What is typical NRR for VC-backed companies?")
    assert vals(res) == ["104", "111", "113"]
    pooled = [r for r in res["rows"] if r["value"] == "113"][0]
    assert pooled["pop_context"] == "VC and PE pooled" and any("pooled" in g for g in pooled["gaps"])
    assert not [r for r in res["rows"] if r["value"] == "111" and r.get("pop_context")]


def test_pe_backed_works_the_same_way(lib):
    seed(lib)
    assert vals(ask(lib, "NRR for PE-backed companies")) == ["104", "112", "113"]


def test_bootstrapped_sends_bootstrapped_rows(lib):
    seed(lib)
    assert vals(ask(lib, "Magic number for bootstrapped companies")) == ["104", "114"]


def test_equity_backed_sends_vc_pe_and_pooled_each_unmarked(lib):
    seed(lib)
    res = ask(lib, "NRR growth for equity-backed companies")
    assert vals(res) == ["104", "111", "112", "113"]
    assert not [r for r in res["rows"] if r.get("pop_context")]


def test_public_keeps_the_public_cohort_behaviour(lib):
    seed(lib)
    assert vals(ask(lib, "NRR for public companies")) == ["104", "120"]


def test_a_pooled_row_is_never_the_chart_or_pulse_row(lib):
    seed(lib)
    pooled = [r for r in ask(lib, "NRR for VC-backed companies")["rows"] if r["value"] == "113"][0]
    from linklib import chart_render as cr
    assert not cr.chart_segment_ok(pooled)


@pytest.mark.parametrize("text,want", [
    ("growth for PE-owned companies", {("ownership_detail", "pe"), ("ownership", "equity_backed")}),
    ("for sponsor-backed software", {("ownership_detail", "pe"), ("ownership", "equity_backed")}),
    ("venture-backed SaaS", {("ownership_detail", "vc"), ("ownership", "equity_backed")}),
    ("VC companies", {("ownership_detail", "vc")}),
    ("investor-backed businesses", {("ownership", "equity_backed"), ("ownership_detail", "*")}),
    ("self-funded founders", {("ownership", "bootstrapped")}),
    ("independent companies", {("ownership", "bootstrapped")}),
    ("publicly traded companies", {("cohort", "public"), ("ownership", "public")}),
    ("late-stage companies", {("stage", "late")}),
    ("pre-IPO companies", {("stage", "late")}),
])
def test_vocabulary(text, want):
    got = fg.asked_populations(text)
    assert want <= got, (text, got)


def test_pre_ipo_is_not_the_ipo_cohort_and_ipo_still_is():
    assert ("cohort", "s1_ipo") not in fg.asked_populations("pre-IPO companies")
    assert ("cohort", "s1_ipo") in fg.asked_populations("NRR at IPO")


def test_independent_alone_is_not_bootstrapped():
    assert ("ownership", "bootstrapped") not in fg.asked_populations("an independent variable in the model")


def test_seed_phrases_are_valid_and_do_not_overwrite(lib):
    from webapp import app as appmod
    rows = [r for r in appmod._question_phrase_seed() if r[1] == "dimension" and r[2].startswith("ownership")]
    assert len(rows) >= 15
    for _p, kind, val in rows:
        assert not fg.phrase_value_error(kind, val), val
    assert lib.seed_question_phrases(rows) == len(rows)
    assert lib.seed_question_phrases(rows) == 0
    # an approved phrase Brian already decided is never overwritten by a seed
    lib.conn.execute("UPDATE question_phrase_map SET value='ownership_detail:pe', source='admin' WHERE phrase='vc companies'")
    lib.conn.commit()
    lib.seed_question_phrases(rows)
    assert lib.conn.execute("SELECT value FROM question_phrase_map WHERE phrase='vc companies'").fetchone()[0] == "ownership_detail:pe"


# --- drivers -------------------------------------------------------------------------------------------------

def test_ownership_driver_value_and_label(lib):
    seed(lib)
    rows = {r["segment"]: r for r in fg.find_figures(
        lib, M, population_text="NRR for equity-backed, bootstrapped and pe-backed companies")["rows"]}
    assert dv.value_of(rows["VC"], "ownership") == "vc"
    assert dv.value_of(rows["PE / Control"], "ownership") == "pe"
    assert dv.value_of(rows["Bootstrapped"], "ownership") == "bootstrapped"
    assert dv.value_of(rows["Equity-backed"], "ownership") == "equity_backed"
    assert dv.label_of(rows["VC"], "ownership", "vc") == "VC-backed"
    assert dv.label_of(rows["Equity-backed"], "ownership", "equity_backed") == "Equity-backed"


def test_a_pooled_group_keeps_its_printed_label_in_a_driver_split(lib):
    load_slices(lib)
    fx.load_report(lib, "kb", [row("KB", "KB 2026", seg=s, value=v) for s, v in
                               (("VC", "101"), ("Minority / Growth", "102"), ("PE / Control", "103"), ("Bootstrapped", "104"))])
    rows = fg.find_figures(lib, M, population_text="NRR for equity-backed and bootstrapped companies")["rows"]
    labels = {dv.value_of(r, "ownership"): dv.label_of(r, "ownership", dv.value_of(r, "ownership")) for r in rows}
    assert labels == {"vc": "VC-backed", "equity_backed": "Minority / Growth", "pe": "PE-backed", "bootstrapped": "Bootstrapped"}
    assert "ownership" in ss.DRIVER_DIMENSIONS


# --- the audit -----------------------------------------------------------------------------------------------

def test_the_audit_lists_untagged_ownership_and_stage_strings(lib):
    load_slices(lib, "dimension\traw_name\tstd_value\tstatus\nownership_detail\tVC\tvc\tsafe\n")
    segs = ["VC", "VC backed", "Independent", "Equity-backed", "Minority / Growth", "Late stage", "Pre-IPO", "All"]
    fx.load_report(lib, "aud", [row("Aud", "Aud 2026", seg=s, value=str(100 + i)) for i, s in enumerate(segs)])
    from linklib.standard_view import standard_view
    idx = fg._load_metric_index(lib)
    rows = [dict(r) for r in lib.conn.execute("SELECT * FROM benchmark_figures")]
    for r in rows:
        r["std"] = standard_view(r, idx)
    own = aus.untagged_by_report(rows, "ownership")["aud"]["bands"]
    assert set(own) == {"VC backed", "Independent", "Equity-backed", "Minority / Growth"}      # VC is mapped, so it is not listed
    det = aus.untagged_by_report(rows, "ownership_detail")["aud"]["bands"]
    assert det == ["VC backed"]
    st = aus.untagged_by_report(rows, "stage")["aud"]["bands"]
    assert set(st) == {"Late stage", "Pre-IPO"}
