# Uncorrected caller list against the fixed key

Hand-check of 24 symbols (their callers), with 95% Wilson intervals. 1 of the 25 sampled are left out because their callers cannot be listed by reading the source. Intervals treat edges as independent, so they are narrower than they should be when a few symbols have many callers.

| key | edges emitted | precision | recall (all true callers) | recall (direct calls only) | recall, mean per symbol |
| --- | --- | --- | --- | --- | --- |
| static | 99 | 0.98 [0.93, 0.99] (97/99) | 0.70 [0.62, 0.77] (97/138) | 0.72 [0.64, 0.79] (93/129) | 0.75 (20 symbols) |

User re-check: 0 of 5 done; agreed on n/a.
