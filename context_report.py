"""Compare every subset of a small retrieved context using observed test outcomes."""
import argparse
import itertools
import json
from pathlib import Path
from statistics import median


def signature(run):
    status = run["status"]
    if status not in {"no_edit", "target_failed", "regression", "clean", "error", "unassessed", "rejected"}:
        raise ValueError(f"Unexpected status: {status}")
    failures = tuple(sorted(set(run["failed_tests"])))
    if status == "regression" and (not failures or run["target_passed"] is not True):
        raise ValueError("A regression requires a passing target and named failing tests")
    if status == "clean" and (failures or run["target_passed"] is not True or not run["suite_total"]):
        raise ValueError("Clean requires the target and a nonempty passing suite")
    return (status, failures)


def analyze(chunks, runs):
    ids = tuple(c["id"] for c in chunks)
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("Chunk IDs must be nonempty and unique")
    variants = {
        combo: {} for n in range(len(ids) + 1)
        for combo in itertools.combinations(ids, n)
    }
    for row in runs:
        combo, repeat = tuple(row["ids"]), row["repeat"]
        if combo not in variants or repeat in variants[combo]:
            raise ValueError("Unknown/out-of-order subset or duplicate repetition")
        variants[combo][repeat] = row
    expected = set(variants[ids])
    if len(expected) < 2 or any(set(records) != expected for records in variants.values()):
        raise ValueError("Need every subset, with identical repeat IDs and at least two observations")
    observed = {}
    for combo, records in variants.items():
        outcomes = {signature(row) for row in records.values()}
        observed[combo] = outcomes.pop() if len(outcomes) == 1 else ("unstable", ())
    def name(combo):
        return "+".join(combo) or "∅"
    lines = ["# Retrieved context and tested edits", "",
             "Same issue, model and decoder. Only the included passages change. "
             "Tests grade the generated edit. An inapplicable answer cannot fix a regression.", ""]
    for chunk in chunks:
        lines.append(f"- **{chunk['id']}** — {chunk.get('path', 'unnamed passage')}")
    lines += ["", "| Passages | Test outcome | Distinct replies | Median generation time |",
              "|---|---|---:|---:|"]
    for combo, records in variants.items():
        status, failures = observed[combo]
        label = status + (": " + ", ".join(failures) if failures else "")
        replies = len({row["answer"] for row in records.values()})
        elapsed = median(row["seconds"] for row in records.values())
        lines.append(f"| {name(combo)} | {label} | {replies}/{len(records)} | {elapsed:.2f} s |")
    full = observed[ids]
    lines += ["", "## Interventions", ""]
    for title, goal in [("Reproduce the full-context test outcome", full),
                        ("Produce an edit that passes the target and comparison suite", ("clean", ()))]:
        eligible = [combo for combo in variants if observed[combo] == goal]
        if goal[0] in {"error", "unstable", "unassessed", "rejected"}:
            lines.append(f"- **{title}** — full result is inconclusive.")
        elif eligible:
            minimum = min(map(len, eligible))
            names = ", ".join(name(c) for c in eligible if len(c) == minimum)
            lines.append(f"- **{title}** — smallest observed subset(s): {names}.")
        else:
            lines.append(f"- **{title}** — no observed subset.")
    unknown = any(s[0] in {"unstable","error","unassessed","rejected"} for s in observed.values())
    if unknown:
        lines.append("- At least one subset was unstable or unassessed. Its repair behavior is unknown.")
    lines += ["", "Results are conditional on this model, prompt order, output budget and tests. "
              "Repeated greedy decoding checks replay stability, not statistical generalization."]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    chunks = json.loads(args.fixture.read_text())["chunks"]
    rows = [json.loads(line) for line in args.evidence.read_text().splitlines() if line.strip()]
    print(analyze(chunks, rows), end="")


if __name__ == "__main__":
    main()
