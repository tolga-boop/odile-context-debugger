# /// script
# requires-python = ">=3.10"
# dependencies = ["failmin==0.2.0"]
# ///
"""Replay the original Django evidence through FailMin's Python API."""
import hashlib
import json
from importlib.metadata import version
from pathlib import Path

from failmin import RunResult, Trace, TraceEvent, minimize

EVIDENCE = Path(__file__).resolve().parents[1] / "original" / "evidence.jsonl"
SHA256 = "72da6a7a8f1644fccd0edcafb845b1644e3306969351ee12322d3a708340e0d8"
FULL = Trace(tuple(TraceEvent(id=key, type="retrieval_result") for key in "ABC"))


def recorded_replay():
    data = EVIDENCE.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Expected the original 16 graded Django captures")
    by_subset = {}
    for line in data.splitlines():
        row = json.loads(line)
        by_subset.setdefault(tuple(row["ids"]), []).append(row)

    def replay(trace):
        ids = tuple(event.id for event in trace.events)
        if ids not in by_subset or trace.events != tuple(e for e in FULL.events if e.id in ids):
            raise ValueError(f"Unrecorded passage set or order: {ids}")
        return RunResult(output=by_subset[ids])

    return replay


def count_star_regression(result):
    return len(result.output) == 2 and all(
        row["status"] == "regression"
        and row["target_passed"] is True
        and row["suite_total"] == 66
        and row["failed_tests"] == ["test_count_star"]
        for row in result.output
    )


if __name__ == "__main__":
    result = minimize(FULL, replay=recorded_replay(), failure=count_star_regression)
    ids = tuple(event.id for event in result.minimal.events)
    if ids != ("A", "B"):
        raise RuntimeError(f"Unexpected minimum for the recorded regression: {ids}")
    print(f"FailMin {version('failmin')} | original Django case | cached grader playback")
    print(f"A+B+C -> {'+'.join(ids)} | test_count_star failed, target passed, 66 tests per graded edit")
    print(f"{result.replay_calls} subset lookups | 2 recorded observations per lookup | 0 new model calls")
