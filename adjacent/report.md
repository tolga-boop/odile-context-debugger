# Retrieved context and tested edits

Same issue, model and decoder. Only the included passages change. Tests grade the generated edit. An inapplicable answer cannot fix a regression.

- **A** — django/db/models/aggregates.py
- **B** — docs/ref/models/expressions.txt
- **D** — django/db/models/aggregates.py

| Passages | Test outcome | Distinct replies | Median generation time |
|---|---|---:|---:|
| ∅ | no_edit | 1/2 | 1.43 s |
| A | no_edit | 1/2 | 1.59 s |
| B | target_failed: test_count_distinct_expression | 1/2 | 1.51 s |
| D | no_edit | 1/2 | 1.98 s |
| A+B | regression: test_count_star | 1/2 | 1.71 s |
| A+D | no_edit | 1/2 | 1.85 s |
| B+D | regression: test_count_star | 1/2 | 1.91 s |
| A+B+D | regression: test_count_star | 1/2 | 1.99 s |

## Interventions

- **Reproduce the full-context test outcome** — smallest observed subset(s): A+B, B+D.
- **Produce an edit that passes the target and comparison suite** — no observed subset.

Results are conditional on this model, prompt order, output budget and tests. Repeated greedy decoding checks replay stability, not statistical generalization.
