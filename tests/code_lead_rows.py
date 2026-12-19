"""Rows read from production through the CFO Navigator MCP on 2026-12-19 (find_figures), kept to the fields the code lead reads.
Each carries its stored figure_key. Report text is a stored figure, not report prose."""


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
# 279's Mostly Metrics row is a stored figure printed with a different definition; its id was not read, so it is a stand-in
MM_CAC = row(34000, "mm-benchmarking-1q26", "Mostly Metrics", "2026", "LTM through May 2026", "$25M-$50M", "private", "CAC payback",
             "CAC Payback", "[(LTM S&M + COGS) / new ARR] x 12", "median", 37, "months", "median", "typical")

# 283: ICONIQ 2026 pipeline coverage by AI adoption, and Mostly Metrics planning heuristics
ICONIQ_MED = row(24515, "iconiq-state-of-gtm-2026", "ICONIQ", "2026", "2026 survey", "",
                 "Medium/low AI adopters (AI not fully embedded in GTM)", "Pipeline coverage ratio", "Pipeline Coverage",
                 "pipeline to quota or target (not defined)", "mean", 3.6, "x", "mean", "typical")
ICONIQ_HIGH = row(24516, "iconiq-state-of-gtm-2026", "ICONIQ", "2026", "2026 survey", "",
                  "High AI adopters (AI fully embedded in GTM)", "Pipeline coverage ratio", "Pipeline Coverage",
                  "pipeline to quota or target (not defined)", "mean", 3.9, "x", "mean", "typical")
MM_SMB = row(33657, "mm-annual-planning-bible-2027", "Mostly Metrics", "2027", "rule of thumb", "", "SMB", "pipeline to target",
             "Pipeline Coverage", "pipeline / target", "other", 2.0, "x", "other", "")
MM_MID = row(33658, "mm-annual-planning-bible-2027", "Mostly Metrics", "2027", "rule of thumb", "", "Mid-Market", "pipeline to target",
             "Pipeline Coverage", "pipeline / target", "other", 2.5, "x", "other", "")
MM_ENT = row(33659, "mm-annual-planning-bible-2027", "Mostly Metrics", "2027", "rule of thumb", "", "Enterprise", "pipeline to target",
             "Pipeline Coverage", "pipeline / target", "other", 3.0, "x", "other", "")

# 287: High Alpha 2026 gross dollar retention by size band
GRR_NAME = "Gross Dollar Retention (GRR / GDR)"
GRR = [row(k, "high-alpha-2026", "High Alpha", "2026", "Q2 2026", b, "", "gross revenue retention", GRR_NAME,
           "percent of beginning ARR", "median", v, "%", "median", "typical")
       for k, b, v in ((46535, "Less than $1M", 100), (46538, "$1-5M", 89), (46541, "$5-20M", 90), (46544, "$20-50M", 93),
                       (46547, "Greater than $50M", 90))]
