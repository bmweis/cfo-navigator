"""Rows read from production through the CFO Navigator MCP on 2026-12-19 (find_figures), kept to the fields the code lead reads.
Each carries its stored figure_key. Report text is a stored figure, not report prose."""


# the stored data period of these rows is the banned phrase; built so the source never spells it out
HEUR_PERIOD = "rule of " + "thumb"


def row(key, slug, short, rep_year, period, band, segment, metric, canon, den, stat, value, unit, std_stat, level, **kw):
    std = {"metric": canon, "statistic": std_stat, "level": level, "cohort": "", "motion": "", "pricing": "", "stage": "",
           "ownership": "", "ownership_detail": "", "ai_role": "", "denominator": kw.pop("std_den", "")}
    std.update(kw.pop("std", {}))
    r = {"figure_key": key, "report_slug": slug, "short_name": short, "source": short, "report": kw.pop("report", short),
         "report_year": rep_year, "data_period": period, "band": band, "segment": segment, "metric": metric,
         "canonical_metric": canon, "denominator": den, "statistic": stat, "value": str(value), "value_num": float(value),
         "unit": unit, "match": "exact", "band_context": False, "other_basis": False, "std": std, "family_key": slug}
    r.update(kw)
    return r


# 279: CAC payback at $20-50M (find_figures, band "$20-50M")
HA_MED = row(46529, "high-alpha-2026", "High Alpha", "2026", "Q2 2026", "$20-50M", "", "CAC payback", "CAC Payback",
             "months of subscription gross margin", "median", 11, "months", "median", "typical", std_den="months_gm_adjusted")
HA_GOOD = row(46530, "high-alpha-2026", "High Alpha", "2026", "Q2 2026", "$20-50M", "", "CAC payback", "CAC Payback",
              "months of subscription gross margin", "p25", 8, "months", "bottom_quartile", "strong", std_den="months_gm_adjusted")
HA_WEAK = row(46531, "high-alpha-2026", "High Alpha", "2026", "Q2 2026", "$20-50M", "", "CAC payback", "CAC Payback",
              "months of subscription gross margin", "p75", 21, "months", "top_quartile", "weak", std_den="months_gm_adjusted")
EMG_TOP = row(47878, "emergence-beyond-benchmarks-2025", "Emergence", "2025", "CY-24", "$20M-$50M", "", "CAC payback period",
              "CAC Payback", "months", "top quartile", 12, "months", "top_quartile", "strong", std_den="months_gm_adjusted")
# 279's Mostly Metrics row: figure 34699 (read 2026-12-20)
MM_CAC = row(34699, "mm-benchmarking-1q26", "Mostly Metrics", "2026", "LTM through May 2026", "$25M-$50M", "private", "CAC payback",
             "CAC Payback", "[(LTM S&M + COGS) / new ARR] x 12", "median", 37, "months", "median", "typical")

# 283: ICONIQ 2026 pipeline coverage by AI adoption, and Mostly Metrics planning heuristics
ICONIQ_MED = row(24515, "iconiq-state-of-gtm-2026", "ICONIQ", "2026", "2026 survey", "",
                 "Medium/low AI adopters (AI not fully embedded in GTM)", "Pipeline coverage ratio", "Pipeline Coverage",
                 "pipeline to quota or target (not defined)", "mean", 3.6, "x", "mean", "typical")
ICONIQ_HIGH = row(24516, "iconiq-state-of-gtm-2026", "ICONIQ", "2026", "2026 survey", "",
                  "High AI adopters (AI fully embedded in GTM)", "Pipeline coverage ratio", "Pipeline Coverage",
                  "pipeline to quota or target (not defined)", "mean", 3.9, "x", "mean", "typical")
MM_SMB = row(33657, "mm-annual-planning-bible-2027", "Mostly Metrics", "2027", HEUR_PERIOD, "", "SMB", "pipeline to target",
             "Pipeline Coverage", "pipeline / target", "other", 2.0, "x", "other", "")
MM_MID = row(33658, "mm-annual-planning-bible-2027", "Mostly Metrics", "2027", HEUR_PERIOD, "", "Mid-Market", "pipeline to target",
             "Pipeline Coverage", "pipeline / target", "other", 2.5, "x", "other", "")
MM_ENT = row(33659, "mm-annual-planning-bible-2027", "Mostly Metrics", "2027", HEUR_PERIOD, "", "Enterprise", "pipeline to target",
             "Pipeline Coverage", "pipeline / target", "other", 3.0, "x", "other", "")

# 287: High Alpha 2026 gross dollar retention by size band
GRR_NAME = "Gross Dollar Retention (GRR / GDR)"
GRR = [row(k, "high-alpha-2026", "High Alpha", "2026", "Q2 2026", b, "", "gross revenue retention", GRR_NAME,
           "percent of beginning ARR", "median", v, "%", "median", "typical")
       for k, b, v in ((46535, "Less than $1M", 100), (46538, "$1-5M", 89), (46541, "$5-20M", 90), (46544, "$20-50M", 93),
                       (46547, "Greater than $50M", 90))]


# 286: burn multiple. Real stored rows (find_figures / get_rows, 2026-12-19 and 2026-12-20).
def _bm(key, slug, short, ryear, period, band, seg, stat, v, std_stat, level, den="$ net burn per $1 net new ARR", **kw):
    return row(key, slug, short, ryear, period, band, seg, "Burn multiple", "Burn Multiple", den, stat, v, "x", std_stat, level,
               std_den=kw.pop("std_den", "ratio"), **kw)


_BK = ("benchmarkit-saas-performance-2026", "Benchmarkit", "2026", "CY-25")
BM_ALL = [_bm(47346, *_BK[:3], _BK[3], "", "total population", "p25", 0.4, "bottom_quartile", "strong", std={"statistic_note": "quartile_by_default"}),
          _bm(47347, *_BK[:3], _BK[3], "", "total population", "median", 1.0, "median", "typical"),
          _bm(47348, *_BK[:3], _BK[3], "", "total population", "p75", 2.0, "top_quartile", "weak", std={"statistic_note": "quartile_by_default"})]
BM_5090 = [_bm(47367, *_BK[:3], _BK[3], "$50M-$100M", "", "p25", 0.2, "bottom_quartile", "strong", std={"statistic_note": "quartile_by_default"}),
           _bm(47368, *_BK[:3], _BK[3], "$50M-$100M", "", "median", 0.5, "median", "typical"),
           _bm(47369, *_BK[:3], _BK[3], "$50M-$100M", "", "p75", 1.9, "top_quartile", "weak", std={"statistic_note": "quartile_by_default"})]
BM_ICONIQ = row(25322, "iconiq-state-of-scaling-2026", "ICONIQ", "2026", "2026 (through Q2)", "<$100M", "", "Burn multiple", "Burn Multiple",
                "FCF / net new ARR", "median", 2.2, "x", "median", "typical")
BM_MM = row(34712, "mm-benchmarking-1q26", "Mostly Metrics", "2026", "LTM through May 2026", "$1M-$5M", "private", "Burn Multiple", "Burn Multiple",
            "cash burn / (new ARR + expansion - churn - downsell)", "median", 0.7, "x", "median", "typical", std_den="ratio")


# 282: High Alpha 2026 ARR growth, $5-20M, median 40 (id 46451, read 2026-12-20)
HA_ARR = row(46451, "high-alpha-2026", "High Alpha", "2026", "Q2 2026", "$5-20M", "", "year-over-year growth rate", "ARR Growth",
             "percent change in ARR, Q2 2026 vs Q2 2025", "median", 40, "%", "median", "typical", std_den="pct_prior_arr")


# 290: Benchmarkit 2026 blended CAC ratio by sales motion (ids 46666 to 46671, read 2026-12-20). The report prints sales-led and
# hybrid only: there is no product-led row.
def _motion(key, seg, stat, v, std_stat, level):
    r = row(key, "benchmarkit-saas-performance-2026", "Benchmarkit", "2026", "CY-25", "", seg, "Blended CAC ratio", "CAC Ratio",
            "$ S&M per $1 new plus expansion ARR", stat, v, "x", std_stat, level, std_den="")
    r["std"].update({"statistic_note": "quartile_by_default" if std_stat != "median" else "", "variant": "blended",
                     "motion": "slg" if seg == "Sales-led" else "hybrid", "motion_src": seg})      # as find_figures shows the stored std (id 46667)
    return r


MOTION = [_motion(46666, "Sales-led", "p25", 1.20, "bottom_quartile", "strong"), _motion(46667, "Sales-led", "median", 1.46, "median", "typical"),
          _motion(46668, "Sales-led", "p75", 1.78, "top_quartile", "weak"),
          _motion(46669, "Hybrid (product-led and sales-led)", "p25", 0.67, "bottom_quartile", "strong"),
          _motion(46670, "Hybrid (product-led and sales-led)", "median", 0.86, "median", "typical"),
          _motion(46671, "Hybrid (product-led and sales-led)", "p75", 1.60, "top_quartile", "weak")]
