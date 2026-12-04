"""Run the Django 10880 aggregation suite on a private copy of the audited source tree."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

SOURCE = "django/db/models/aggregates.py"
TARGET = "test_count_distinct_expression"
CASE_COMMIT = "838e432e3e5519c5383d12018e6c78f8ec7833c1"
TEMPLATE = "%(function)s(%(distinct)s%(expressions)s)"
CONDITION = "extra_context['distinct'] = 'DISTINCT' if self.distinct else ''"


def outcome(status, detail, *, failed=(), target=None, count=None):
    return dict(status=status, detail=detail, failed_tests=list(failed),
                target_passed=target, suite_total=count)


class DjangoCase:
    def __init__(self, audit_dir):
        self.audit = Path(audit_dir).resolve()
        self.snapshot = self.audit / "src10880"
        self.python = self.audit / "test-env/bin/python"
        self.data = json.loads((self.audit / "10880.json").read_text())
        self.original = (self.snapshot / SOURCE).read_text()
        expected = [
            (self.original, "1aa401c76018749ed1769af29da7a33157c4d155af5b846b47d40f15bd460882"),
            (self.data["test_patch"], "70cc58aeadaae6a3355bf4c47c493d359096e1bbadc0aab91c9ba7dbeef9e50a"),
            (self.data["patch"], "368159ac79ebf4e6772a128199ec8d64b4e5db571d99bce2d0dec42733974e31"),
        ]
        if self.data["base_commit"] != CASE_COMMIT or any(
            hashlib.sha256(text.encode()).hexdigest() != digest for text, digest in expected
        ):
            raise ValueError("Fixture differs from the audited Django 10880 source or patches")

    def control(self, which):
        if which not in {"unedited", "reference"}:
            raise ValueError("control must be unedited or reference")
        return self._test(reference=(which == "reference"))

    def grade(self, answer):
        raw = re.sub(r"^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$", "", answer.strip())
        try:
            edit = json.loads(raw)
        except ValueError:
            return outcome("no_edit", "No parseable JSON edit")
        if not isinstance(edit, dict) or not all(isinstance(edit.get(k), str) for k in ("path", "old", "new")):
            return outcome("no_edit", "Expected path, old and new strings")
        old, new = edit["old"], edit["new"]
        if not old or old == new:
            return outcome("no_edit", "Empty search or unchanged text")
        # These plain documentation files are never loaded by the aggregation test runner.
        if edit["path"] in {"docs/ref/models/expressions.txt", "docs/topics/db/aggregation.txt"}:
            document = (self.snapshot / edit["path"]).read_text()
            if document.count(old) != 1:
                return outcome("no_edit", "Documentation replacement needs one exact match")
            return self._test(changed=document.replace(old, new), file=edit["path"])
        if edit["path"] != SOURCE:
            return outcome("error", "Unassessed: file outside this fixture's allowlist")
        if self.original.count(old) != 1:
            return outcome("no_edit", "Replacement needs exactly one match and a change")
        changed = self.original.replace(old, new)
        # Only execute variants whose entire resulting module equals a known-safe literal edit.
        safe = {self.original.replace(TEMPLATE, TEMPLATE.replace("s%(", "s" + " " * n + "%("))
                for n in range(1, 5)}
        safe.update(self.original.replace(CONDITION, CONDITION.replace("DISTINCT'", "DISTINCT" + " " * n + "'"))
                    for n in range(1, 5))
        if changed not in safe:
            return outcome("error", "Unassessed: edit outside this fixture's SQL whitespace allowlist")
        return self._test(changed=changed)

    def _test(self, *, changed=None, reference=False, file=SOURCE):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "source"
                shutil.copytree(self.snapshot, root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                patches = [self.data["test_patch"]]
                if reference:
                    patches.append(self.data["patch"])
                for patch in patches:
                    subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], input=patch, cwd=root,
                                   capture_output=True, text=True, timeout=30, check=True)
                if changed is not None:
                    (root / file).write_text(changed)
                run = subprocess.run([str(self.python), "tests/runtests.py", "--parallel", "1", "-v", "2", "aggregation"],
                                     cwd=root, env={**os.environ, "PYTHONPATH": str(root)}, text=True,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            return outcome("error", f"Fixture execution failed: {exc}")
        log = run.stdout
        total = re.search(r"^Ran (\d+) tests? in ", log, re.M)
        target = re.search(r"^" + TARGET + r" \(aggregation.tests.AggregateTestCase\) \.\.\. (ok|FAIL|ERROR)$", log, re.M)
        failed = re.findall(r"^(?:FAIL|ERROR): (\S+) \([^)]+\)$", log, re.M)
        if not target or not total or int(total[1]) != 66:
            return outcome("error", "Incomplete or unrecognized suite output: " + log[-700:])
        target_passed = target[1] == "ok"
        if run.returncode not in (0, 1) or bool(run.returncode) != bool(failed):
            return outcome("error", "Suite exit and recognized failures disagree: " + log[-700:])
        status = "target_failed" if not target_passed else "regression" if failed else "clean"
        return outcome(status, "Executed Django's aggregation suite", failed=failed,
                       target=target_passed, count=int(total[1]))
