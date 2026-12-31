"""Empty statistic and run 16 wording (2026-12-31). A row that prints no statistic never reads "median" or "mean" in the code-written
lead or the group size line: it names none and says "(statistic not printed)" once. Plus run 16's four wording nits: definitions keep
their grouping (turns 426, 434), a shared band note is said once (429), group labels share one casing (431, 432), and a report is named
the same way in the lead and the charts (434). Rows are shaped like real stored rows (tests/code_lead_rows.py); the empty-statistic
rows are INVENTED variants of them. Pure composer tests except the size line, which runs the real prestep on a scratch library."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from linklib import code_lead as cl, chart_render as cr  # noqa: E402
from code_lead_rows import row, HA_MED, MM_CAC  # noqa: E402

cite = lambda r: 1


def _blank(r, **kw):
    """The same row with no stored statistic and no standard one."""
    out = dict(r, **{"statistic": "", **kw})
    out["std"] = dict(r["std"], statistic="")
    return out


# ---- empty statistic: the figure sentence ----

def test_a_blank_statistic_names_no_statistic_and_says_so_once():
    s = cl._figure_sentence(_blank(HA_MED), 1, "$20-50M")
    assert "median" not in s.lower() and "mean" not in s.lower()
    assert s.startswith("The CAC payback at $20-50M was 11 months")
    assert s.endswith("per High Alpha (statistic not printed).")
    assert s.count("statistic not printed") == 1


def test_a_value_or_reported_statistic_is_not_printed_as_a_word():
    for word in ("value", "reported", "single_value"):
        s = cl._figure_sentence(_blank(HA_MED, statistic=word), 1, "$20-50M")
        assert f"The {word}" not in s and "(statistic not printed)" in s


def test_guard_a_printed_median_still_reads_median():
    # guard: passes on main too; locks that the fix only touches rows with no printed statistic
    s = cl._figure_sentence(HA_MED, 1, "$20-50M")
    assert s.startswith("The median CAC payback at $20-50M was 11 months") and "statistic not printed" not in s


# ---- empty statistic: segmented groups ----

def _seg(key, label, value, stat):
    r = row(key, "iconiq-state-of-gtm-2026", "ICONIQ", "2026", "2026 survey", "", label, "Pipeline coverage ratio",
            "Pipeline Coverage", "pipeline to quota or target (not defined)", stat, value, "x", stat, "typical")
    return r


def test_segmented_groups_with_no_statistic_name_none():
    s, _ = cl.segmented_sentence([_seg(1, "SMB", 2.0, ""), _seg(2, "Enterprise", 3.0, "")], cite)
    assert "median" not in s.lower() and "mean" not in s.lower()
    assert s.count("(statistic not printed)") == 1


def test_mixed_segmented_groups_carry_their_own_statistic():
    s, _ = cl.segmented_sentence([_seg(1, "SMB", 2.0, "mean"), _seg(2, "Enterprise", 3.0, "")], cite)
    assert "2.0x (mean) for SMB" in s and "3.0x (statistic not printed) for enterprise" in s
    assert not s.startswith("The mean")


# ---- the group size line under a comparison chart: one statistic named only when every group prints it ----

def _size_lib(tmp_path, size_stats, size_note=""):
    import figures_fixtures as fx
    from linklib import figures as fg, standard_slices as ss
    from linklib.db import Library
    sl = ("dimension\traw_name\tstd_value\tstatus\nownership_detail\tVC\tvc\tsafe\nownership_detail\tPE / Control\tpe\tsafe\n"
          "ownership\tBootstrapped\tbootstrapped\tsafe\n")
    lib = Library(str(tmp_path / "t.db"))
    lib.seed_voice_prompts()
    reg, _ = fg.parse_registry_tsv("canonical_metric\tcard_url\tcontains\nARR Growth\thttps://c.test/g\tContains: arr growth, growth rate\n")
    lib.seed_metric_registry(reg)
    r, _e = ss.parse_slice_tsv(sl)
    lib.apply_slice_map(ss.plan_slice_map(lib, r)["writes"])

    def g(seg, v, n, metric="ARR growth", unit="percent", den="percent of prior-year ARR", stat="median", note=""):
        return fx.frow(source="KeyBanc", report="KeyBanc AI Software 2026", year="2026", data_period="2025A", basis="none", band="",
                       segment=seg, metric=metric, denominator=den, value=v, unit=unit, statistic=stat, n=n, note=note)
    rows = [g("VC", "25", "30"), g("Bootstrapped", "24", "41"), g("PE / Control", "7", "8")]
    rows += [g(s, v, n, metric="ARR", unit="$M", den="", stat=st, note=size_note) for (s, v, n), st in
             zip((("VC", "19", "30"), ("Bootstrapped", "24", "41"), ("PE / Control", "71", "8")), size_stats)]
    fx.load_report(lib, "kbcm-2026", rows)
    return lib


def _size_md(lib):
    from linklib import answer_shape as ash, benchmark_prestep as bp

    def nosplit():
        raise RuntimeError("no splitter in tests")
    S = {"max_library": 8, "source_chars": 1800, "global_chars": 16000, "max_feed": 5, "max_web": 4}
    q = "What's typical ARR growth for bootstrapped vs VC-backed vs PE-backed SaaS companies?"
    ps = bp.plan_turn(lib, q, tier="standard", settings=S, model="claude-sonnet-4-6", remaining_usd=None, client_factory=nosplit)
    return ash.pop_notes_mod.render(ps.pop_notes, lambda r: 1, ps.table_rows)


def test_a_size_line_of_medians_and_means_is_not_called_mean(tmp_path):
    md = _size_md(_size_lib(tmp_path, ("median", "mean", "median")))
    assert "Mean ARR" not in md and "Median ARR" not in md
    assert "ARR in this report: Bootstrapped $24M (mean), VC $19M (median), PE / Control $71M (median).[1]" in md


def test_a_size_line_the_report_does_not_label_says_so(tmp_path):
    md = _size_md(_size_lib(tmp_path, ("mean",) * 3, size_note="Chart title cut off; statistic not printed."))
    assert "Mean ARR" not in md
    assert "ARR in this report (statistic not printed): Bootstrapped $24M, VC $19M, PE / Control $71M.[1]" in md


def test_guard_a_median_size_line_still_reads_median(tmp_path):
    # guard: passes on main too
    assert "Median ARR in this report: Bootstrapped $24M, VC $19M, PE / Control $71M.[1]" in _size_md(
        _size_lib(tmp_path, ("median",) * 3))


def test_guard_a_mean_size_line_reads_mean(tmp_path):
    # guard: passes on main too
    assert "Mean ARR in this report: " in _size_md(_size_lib(tmp_path, ("mean",) * 3))


# ---- run 16, turns 426 and 434: a definition keeps every term and its grouping ----

def test_the_mostly_metrics_cac_definition_keeps_ltm_and_times_12():
    assert cl.basis_words("[(LTM S&M + COGS) / new ARR] x 12") == "LTM S&M plus COGS, divided by new ARR, times 12"


def test_the_grr_definition_keeps_its_grouping():
    assert (cl.basis_words("(beginning ARR \u2212 churn \u2212 downsell) / beginning ARR")
            == "beginning ARR minus churn and downsell, divided by beginning ARR")


def test_guard_a_plain_denominator_reads_as_printed():
    # guard: passes on main too
    assert cl.basis_words("percent year over year") == "percent year over year"


def test_a_definition_sentence_reads_the_whole_formula():
    g = {"central": MM_CAC, "good": None, "weak": None}
    s = cl.definition_sentence(g, 3, "$20-50M", cite)
    assert "It measures CAC payback as LTM S&M plus COGS, divided by new ARR, times 12.[1]" in s


# ---- run 16, turn 429: one band note for two figures from the same band ----

def test_a_shared_band_note_is_said_once_with_both_markers():
    a = "The median X for $5-20M companies was 1, per A.[1] $5-20M is a wider band that includes $10-20M.[1]"
    b = "The median X for $5-20M companies was 2, per B.[2] $5-20M is a wider band that includes $10-20M.[2]"
    out = cl._one_band_note([a, b])
    joined = " ".join(out)
    assert joined.count("is a wider band that includes") == 1
    assert out[1].endswith("$5-20M is a wider band that includes $10-20M.[1][2]")


def test_guard_two_different_band_notes_both_stay():
    # guard: fails on main only because _one_band_note is new; different bands keep their own notes
    a = "The median X was 1, per A.[1] $5-20M is a wider band that includes $10-20M.[1]"
    b = "The median X was 2, per B.[2] $1-20M is a wider band that includes $10-20M.[2]"
    assert cl._one_band_note([a, b]) == [a, b]


# ---- run 16, turns 431 and 432: one casing for group labels inside a sentence ----

def test_group_labels_share_one_casing():
    assert cl.label_text("Sales-led") == "sales-led"
    assert cl.label_text("Non-AI") == "non-AI"
    assert cl.label_text("Medium/low AI adopters (AI not fully embedded in GTM)") == "medium/low AI adopters (AI not fully embedded in GTM)"
    assert cl.label_text("Overall") == "all companies"
    assert cl.label_text("All companies") == "all companies"


def test_guard_acronyms_keep_their_capitals():
    # guard: fails on main only because label_text is new; locks that the casing rule leaves acronyms alone
    for label in ("VC", "SMB", "PE / Control", "AI-native"):
        assert cl.label_text(label) == label


# ---- run 16, turn 434: the lead names a report the way its chart row does ----

def test_a_long_source_with_no_short_name_reads_as_its_chart_row():
    r = dict(HA_MED, short_name="", source="KeyBanc Capital Markets", report="KeyBanc AI x Software Benchmark 2026",
             report_named=True, report_year="2026")
    assert cl.report_name(r) == cr._short(r)
    assert cl.report_name(r) != "KeyBanc Capital Markets"


def test_guard_a_short_name_still_wins():
    # guard: passes on main too
    assert cl.report_name(HA_MED) == "High Alpha"
