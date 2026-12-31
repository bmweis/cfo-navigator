# FP&A Buddy test set

Twelve benchmark questions, asked in this order in production after every change to how Buddy answers. Each run is logged by its turn
numbers (run 4 was turns 279 to 290; run 16 was turns 426 to 437), and each answer is read against the stored rows it cites.

| # | Question |
|---|----------|
| 1 | What's a typical CAC payback for a $20M-$50M company? |
| 2 | What's a typical gross margin for a $20M-$50M company? |
| 3 | What's typical NRR for AI-native vs other SaaS? |
| 4 | What's typical ARR growth for a $10M-$20M company? |
| 5 | What's a good pipeline coverage ratio? |
| 6 | How does ARR growth compare for bootstrapped vs VC-backed vs PE-backed companies? |
| 7 | What's typical revenue growth for bootstrapped SaaS companies? |
| 8 | What's a typical burn multiple for a growth-stage company? |
| 9 | What's typical gross dollar retention for usage-based pricing companies? |
| 10 | What's typical S&M spend as a percent of revenue for a $50M-$100M company? |
| 11 | What's a good LTV to CAC ratio? |
| 12 | What's the CAC payback for product-led companies at $20M-$50M ARR? |

## The local copy

`tests/tone_questions.py` holds the same twelve questions, in the same order, each on a small database shaped like the stored rows that
answer it, plus a thirteenth ("What's a good CAC ratio?") that keeps the motion rows covered. `tests/tone_baseline_870.json` holds the
figures, bands, statistic words, group labels, markers and Sources pages each lead must keep, and `tests/test_tone_pass_870.py` checks
them. A wording change that moves none of those passes the golden check unchanged; a change that moves one updates the baseline in the
same PR, with the reason in the PR body.

When a question here changes, change it in `tests/tone_questions.py` and this file in the same PR. Until 2026-12-31 the local copy
had "What's a good CAC ratio?" in Q7's place, so the golden check covered eleven of the twelve.
