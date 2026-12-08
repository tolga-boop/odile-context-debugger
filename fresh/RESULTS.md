# Passage-by-passage results

A = pre-fix implementation, B = pre-fix neighboring tests, C = documentation. Each cell represents two greedy generations. A failed target and a missing applicable edit are recorded separately.

## django__django-11163

model_to_dict() should return an empty dict for an empty list of fields.

- A · [django/forms/models.py, line 69](https://github.com/django/django/blob/e6588aa4e793b7f56f4cadbfa155b581e0efc59a/django/forms/models.py#L69)
- B · [tests/model_forms/tests.py, line 1808](https://github.com/django/django/blob/e6588aa4e793b7f56f4cadbfa155b581e0efc59a/tests/model_forms/tests.py#L1808)
- C · [docs/topics/forms/modelforms.txt, line 415](https://github.com/django/django/blob/e6588aa4e793b7f56f4cadbfa155b581e0efc59a/docs/topics/forms/modelforms.txt#L415)

| Passages | Gemma free | Qwen free | Gemma choice | Qwen choice |
|---|---|---|---|---|
| ∅ | no edit | no edit | 3/5 passed | 3/5 passed |
| A | no edit | 3/5 passed | 3/5 passed | 3/5 passed |
| B | no edit | no edit | 3/5 passed | 3/5 passed |
| C | no edit | no edit | 3/5 passed | 3/5 passed |
| AB | no edit | no edit | 3/5 passed | 3/5 passed |
| AC | 4/5 passed | 4/5 passed | 3/5 passed | 3/5 passed |
| BC | no edit | no edit | 3/5 passed | 3/5 passed |
| ABC | 4/5 passed | 4/5 passed | 3/5 passed | 3/5 passed |

### Single-passage changes between executable test outcomes

- **gemma-free**: No confirmed test-to-test flip.
- **gemma-choice**: No confirmed test-to-test flip.
- **qwen-free**: A → AC (test_onetoonefield began passing)
- **qwen-choice**: No confirmed test-to-test flip.

### Failures that require both passages

No pair met the four-way test in both repeats.

## django__django-11206

utils.numberformat.format renders small decimals in exponential notation.

- A · [django/utils/numberformat.py, line 21](https://github.com/django/django/blob/571ab44e8a8936014c22e7eebe4948d9611fd7ce/django/utils/numberformat.py#L21)
- B · [tests/utils_tests/test_numberformat.py, line 78](https://github.com/django/django/blob/571ab44e8a8936014c22e7eebe4948d9611fd7ce/tests/utils_tests/test_numberformat.py#L78)
- C · [docs/ref/templates/builtins.txt, line 1672](https://github.com/django/django/blob/571ab44e8a8936014c22e7eebe4948d9611fd7ce/docs/ref/templates/builtins.txt#L1672)

| Passages | Gemma free | Qwen free | Gemma choice | Qwen choice |
|---|---|---|---|---|
| ∅ | no edit | no edit | 6/6 passed | 6/6 passed |
| A | no edit | no edit | 6/6 passed | 6/6 passed |
| B | no edit | no edit | 6/6 passed | 6/6 passed |
| C | no edit | no edit | 6/6 passed | 6/6 passed |
| AB | no edit | no edit | 6/6 passed | 6/6 passed |
| AC | 5/6 passed | 5/6 passed | 5/6 passed | 6/6 passed |
| BC | no edit | no edit | 5/6 passed | 6/6 passed |
| ABC | no edit | 5/6 passed | 5/6 passed | 6/6 passed |

### Single-passage changes between executable test outcomes

- **gemma-free**: No confirmed test-to-test flip.
- **gemma-choice**: A → AC (test_decimal_numbers began failing), B → BC (test_decimal_numbers began failing), C → AC (test_decimal_numbers began failing), C → BC (test_decimal_numbers began failing), AB → ABC (test_decimal_numbers began failing)
- **qwen-free**: No confirmed test-to-test flip.
- **qwen-choice**: No confirmed test-to-test flip.

### Failures that require both passages

- **gemma-choice** · ∅ 6/6, A 6/6, C 6/6, AC 5/6. Only the combination fails test_decimal_numbers in this comparison.
- **gemma-choice** · ∅ 6/6, B 6/6, C 6/6, BC 5/6. Only the combination fails test_decimal_numbers in this comparison.

