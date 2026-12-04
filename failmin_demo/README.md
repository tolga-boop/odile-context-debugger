# Replaying a Django regression with FailMin

For Django case `django__django-10880`, FailMin reduced three retrieved passages to two. With A and B, the generated edit passed the target `test_count_distinct_expression` and broke `test_count_star` in both recorded runs of the 66-test suite. A is the aggregates implementation and B is the expressions documentation. The third passage, C, is the aggregation guide.

Run from the case-pack root with [uv](https://docs.astral.sh/uv/).

```sh
uv run --script failmin_demo/replay.py
```

Verified output with the [FailMin 0.2.0 PyPI release](https://pypi.org/project/failmin/0.2.0/).

```text
FailMin 0.2.0 | original Django case | cached grader playback
A+B+C -> A+B | test_count_star failed, target passed, 66 tests per graded edit
5 subset lookups | 2 recorded observations per lookup | 0 new model calls
```

The replay callback reads the 16 frozen entries in [the original grader evidence](../original/evidence.jsonl). Its predicate requires both recorded observations to pass the target and fail exactly the named comparison test. A rejected or unassessed edit cannot reproduce that outcome. The command generates no new patches and runs no Django tests. The [original report](../original/report.md) lists all eight ordered subsets, including the cases where the model returned no applicable source edit.

The script pins the upstream release and the evidence SHA-256. It uses FailMin's Python API for the custom predicate. The published CLI's own demo and command interface can also be checked independently.

```sh
uvx --from failmin==0.2.0 failmin demo
uvx --from failmin==0.2.0 failmin minimize --help
```
