# Uncorrected caller list against the final key

Hand-check of 24 symbols (their callers), with 95% Wilson intervals. 1 of the 25 sampled are left out because their callers cannot be listed by reading the source. Intervals treat edges as independent, so they are narrower than they should be when a few symbols have many callers.

| key | edges emitted | precision | recall (all true callers) | recall (direct calls only) | recall, mean per symbol |
| --- | --- | --- | --- | --- | --- |
| static | 137 | 0.96 [0.91, 0.98] (131/137) | 0.95 [0.90, 0.98] (131/138) | 0.98 [0.95, 1.00] (127/129) | 0.80 (20 symbols) |

User re-check: 0 of 5 done; agreed on n/a.
