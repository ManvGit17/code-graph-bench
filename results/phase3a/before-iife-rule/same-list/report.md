# Key before the rule for `H3`, scored against the final caller list

Hand-check of 24 symbols (their callers), with 95% Wilson intervals. 1 of the 25 sampled are left out because their callers cannot be listed by reading the source. Intervals treat edges as independent, so they are narrower than they should be when a few symbols have many callers.

| key | edges emitted | precision | recall (all true callers) | recall (direct calls only) | recall, mean per symbol |
| --- | --- | --- | --- | --- | --- |
| static | 99 | 1.00 [0.96, 1.00] (99/99) | 0.68 [0.60, 0.75] (99/145) | 0.70 [0.62, 0.77] (95/136) | 0.76 (20 symbols) |

User re-check: 0 of 5 done; agreed on n/a.
