"""Grade the fixed, reviewed candidate edits for a public Django issue.

Usage: python fresh/oracle.py FIXTURE PRISTINE_CHECKOUT TEST_PYTHON NEW_OUTPUT_DIR
The model's free-form edits are matched as text; only fixture edits can execute.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def edit_variants(case, source):
    old = case["old"]
    if old and source.count(old) == 1:
        offset = source.index(old)
    elif (case.get("case") == "django__django-11163" and old and
          hashlib.sha256(source.encode()).hexdigest() == case["source_sha256"]):
        # The same condition occurs in two functions. The upstream diff targets line 86.
        lines = source.splitlines(keepends=True)
        if len(lines) < 86 or lines[85].strip() != old:
            raise ValueError("Upstream edit location differs")
        offset = sum(map(len, lines[:85])) + lines[85].index(old)
    else:
        raise ValueError("Fixture does not match the pinned source")
    edits = {"0": source}
    for choice in case["choices"]:
        key = str(choice["id"])
        if key != "0":
            if key in edits:
                raise ValueError("Duplicate choice ID")
            after = source[:offset] + choice["text"] + source[offset + len(old):]
            if after in edits.values():
                raise ValueError("Duplicate resulting source")
            edits[key] = after
    if str(case["reference"]) not in edits or str(case["reference"]) == "0":
        raise ValueError("Reference edit missing")
    return edits


def match_edit(case, source, answer):
    """Map a raw JSON edit to a tested candidate, without executing supplied code."""
    def verdict(status, key=None):
        return {"classification": status, "choice": key}
    raw = answer.strip()
    if raw.upper() == "UNKNOWN":
        return verdict("abstained")
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, re.S)
    try:
        obj = json.loads(fenced[1] if fenced else raw)
    except ValueError:
        return verdict("malformed")
    if not isinstance(obj, dict) or not all(isinstance(obj.get(k), str) for k in ("path","old","new")):
        return verdict("malformed")
    if obj["path"] != case["source_path"]:
        return verdict("wrong_path")
    if not obj["old"] or source.count(obj["old"]) != 1:
        return verdict("old_text_not_unique_or_absent")
    if obj["old"] == obj["new"]:
        return verdict("no_op", "0")
    changed = source.replace(obj["old"], obj["new"], 1)
    for key, variant in edit_variants(case, source).items():
        if changed == variant:
            return verdict("matched", key)
    return verdict("unassessed")


def parse_suite(log, exit_code, target, *, include_names=False):
    """Validate completion and extract named unittest outcomes, including skipped tests."""
    match = re.search(r"^Ran (\d+) tests? in [\d.]+s", log, re.M)
    if not match or not int(match[1]):
        raise ValueError("No completed tests")
    # A failing subtest can leave the next method on the same output line.
    log = re.sub(r"(?<=\.\.\. )(?=test\w* \([\w.]+\) \.\.\. )", "\n", log)
    cases = {}
    for method, context, status in re.findall(
        r"^(test\w*) \(([\w.]+)\) (?:\.\.\. |[^\n]*\n(?!test\w* \()[^\n]*?\.\.\. )(ok|FAIL|ERROR|skipped)\b",
        log, re.M
    ):
        label = context if context.endswith("." + method) else context + "." + method
        cases[label] = status
    # Subtests can fail multiple times in one method. The footer includes each occurrence.
    failures = re.findall(r"^(?:FAIL|ERROR): (test\w*) \(([\w.]+)\)", log, re.M)
    for method, context in failures:
        label = context if context.endswith("." + method) else context + "." + method
        cases[label] = "FAIL"
    if target not in cases or cases[target] not in {"ok","FAIL","ERROR"}:
        raise ValueError(f"Missing executed target: {target}")
    failed = sorted(label for label, value in cases.items() if value in {"FAIL","ERROR"})
    summary = re.search(r"^FAILED \(([^)]+)\)", log, re.M)
    expected_failures = sum(map(int, re.findall(r"(?:failures|errors)=(\d+)", summary[1]))) if summary else 0
    if len(failures) != expected_failures or exit_code != (1 if failed else 0):
        raise ValueError("Suite exit, failure summary and named failures disagree")
    if not failed and not re.search(r"^OK\b", log, re.M):
        raise ValueError("Missing test success summary")
    result = {"target_passed": cases[target] == "ok", "failed_tests": failed,
            "other_failed_tests": [label for label in failed if label != target],
            "suite_total": int(match[1]), "exit_code":exit_code}
    if include_names:
        if len(cases) != result["suite_total"] or "skipped" in cases.values():
            raise ValueError("Incomplete or skipped test inventory")
        return result, set(cases)
    return result


def patch(root, text):
    subprocess.run(["git","apply","--whitespace=nowarn","-"], input=text, text=True,
                   cwd=root, capture_output=True, check=True, timeout=20)


def run_case(case, snapshot, python, dest):
    snapshot = snapshot.resolve()
    # Keep the venv executable path intact rather than resolving its symlink.
    python = Path(os.path.abspath(python))
    dest = dest.resolve()
    if dest.exists():
        raise ValueError(f"Choose a new output directory: {dest}")
    location = Path(case["source_path"])
    if location.is_absolute() or ".." in location.parts:
        raise ValueError("Fixture source must be a relative path below the checkout")
    source = (snapshot/location).read_text()
    source_hash = hashlib.sha256(source.encode()).hexdigest()
    if source_hash != case['source_sha256']:
        raise ValueError("Pinned source hash mismatch")
    edits = edit_variants(case, source)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "django"
        shutil.copytree(snapshot, folder, ignore=shutil.ignore_patterns(".git","__pycache__","*.pyc"))
        patch(folder, case["test_patch"])
        if case.get("patch"):
            patch(folder, case["patch"])
            if (folder/location).read_text() != edits[str(case["reference"])]:
                raise ValueError("Reference choice differs from the upstream edit")
            subprocess.run(["git","apply","-R","--whitespace=nowarn","-"],input=case["patch"],
                           text=True,cwd=folder,check=True,capture_output=True)
        evidence = Path(tmp)/"evidence"
        evidence.mkdir()
        results = {}
        for key, after in edits.items():
            (folder/location).write_text(after)
            # Ignore Python bytecode, which can survive same-sized rapid replacements.
            cache = (folder/location).parent/"__pycache__"
            if cache.exists():
                shutil.rmtree(cache)
            run = subprocess.run([str(python), "tests/runtests.py","--parallel","1","-v","2",case["suite"]],
                    cwd=folder,env={**os.environ, "PYTHONPATH":str(folder),"PYTHONDONTWRITEBYTECODE":"1",
                                     "PYTHONNOUSERSITE":"1"},text=True,stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,timeout=180)
            log = run.stdout.replace(str(folder), "<django>").replace(str(Path.home()), "<home>")
            try:
                result = parse_suite(log, run.returncode, case["target"])
            except ValueError as exc:
                raise ValueError(f"{exc} on choice {key}; log tail:\n{log[-3500:]}") from exc
            result["status"] = ("target_failed" if not result["target_passed"] else
                                "regression" if result["other_failed_tests"] else "clean")
            result["log"] = f"choice-{key}.log"
            result["source_sha256"] = hashlib.sha256(after.encode()).hexdigest()
            (evidence/result["log"]).write_text(log)
            results[key] = result
        baseline, reference = results["0"], results[str(case["reference"])]
        if baseline["target_passed"] or reference["status"] != "clean":
            raise ValueError(f"Baseline or reference failed verification: {results}")
        for result in results.values():
            result["regressions"] = sorted(set(result["failed_tests"]) - set(baseline["failed_tests"]))
            result["preexisting_failures"] = sorted(set(result["failed_tests"]) & set(baseline["failed_tests"]))
            if result["target_passed"] and result["failed_tests"] and not result["regressions"]:
                result["status"] = "partial"
        if len({r["suite_total"] for r in results.values()}) != 1:
            raise ValueError("Candidates ran different test counts")
        data = {"case":case["case"],"base_commit":case["base_commit"],"target":case["target"],
                "suite":case["suite"],"baseline_choice":"0","reference_choice":str(case["reference"]),
                "python": subprocess.check_output([str(python), "--version"],text=True).strip(),
                "outcomes":results}
        (evidence/"results.json").write_text(json.dumps(data,indent=2)+"\n")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(evidence,dest)
        return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["fixture","snapshot","python","dest"]:
        parser.add_argument(name,type=Path)
    args = parser.parse_args()
    values = run_case(json.loads(args.fixture.read_text()),args.snapshot,Path(os.path.abspath(args.python)),args.dest)
    print(json.dumps(values,indent=2))
