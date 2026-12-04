# Retrieved context and tested edits

Same issue, model and decoder. Only the included passages change. Tests grade the generated edit. An inapplicable answer cannot fix a regression.

- **A** — django/db/models/aggregates.py
- **B** — docs/ref/models/expressions.txt
- **C** — docs/topics/db/aggregation.txt

| Passages | Test outcome | Distinct replies | Median generation time |
|---|---|---:|---:|
| ∅ | no_edit | 1/2 | 1.40 s |
| A | no_edit | 1/2 | 1.55 s |
| B | target_failed: test_count_distinct_expression | 1/2 | 1.55 s |
| C | no_edit | 1/2 | 1.49 s |
| A+B | regression: test_count_star | 1/2 | 1.67 s |
| A+C | no_edit | 1/2 | 1.74 s |
| B+C | target_failed: test_count_distinct_expression | 1/2 | 1.76 s |
| A+B+C | regression: test_count_star | 1/2 | 1.91 s |

## Interventions

- **Reproduce the full-context test outcome** — smallest observed subset(s): A+B.
- **Produce an edit that passes the target and comparison suite** — no observed subset.

Results are conditional on this model, prompt order, output budget and tests. Repeated greedy decoding checks replay stability, not statistical generalization.
