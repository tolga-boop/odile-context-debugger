"""Opt-in Python repairs with repeatable, caller-supplied project checks.

Callers run code in disposable sandboxes. This module never runs a shell,
loads the target module, writes a patch or calls a model on its own.
"""
import ast
import copy
from hashlib import sha256

from debugger_fix import prove


def _function_spans(source):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return []
    return [(min([n.lineno] + [d.lineno for d in n.decorator_list]) - 1, n.end_lineno)
            for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _definitions(source):
    definitions = {}

    def visit(node, scope):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # The whole subtree includes decorators, signatures and nested defs.
            definitions.setdefault(scope + (node.name,), []).append(ast.dump(node))
            return
        if isinstance(node, ast.ClassDef):
            scope = scope + (node.name,)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.stmt):
                visit(child, scope)
            elif isinstance(child, (ast.ExceptHandler, ast.match_case)):
                visit(child, scope)

    visit(ast.parse(source), ())
    return definitions


def whole_functions(original, proposal, trial):
    """Only allow complete original or proposed definitions in a reduction."""
    try:
        before, full, after = map(_definitions, (original, proposal, trial))
    except (SyntaxError, ValueError, RecursionError):
        return False
    return all(after.get(k) in (before.get(k), full.get(k))
               for k in before.keys() | full.keys() | after.keys())


def malformed_comparison(source, compare):
    """Opt in only for an unsupported operand with Boolean equality semantics.

    The caller supplies the *same* known malformed example and a sandboxed
    compare(text, source, operation). No new inputs are presumed invalid.
    Signal conflicts for review. These inferred expectations never prove a fix.
    """
    expected = dict(eq="false", ne="true", lt="raises TypeError", le="raises TypeError",
                    gt="raises TypeError", ge="raises TypeError")

    def diagnose(text):
        conflicts = []
        for op, value in expected.items():
            observed = compare(text, source, op)
            if type(observed) is not str or not observed.strip():
                raise ValueError("invalid comparison observation")
            if observed != value:
                conflicts.append(dict(operation=op, source=source, expected=value,
                                      observed=observed, inferred=True))
        return conflicts

    return diagnose


def _suite(run, text):
    results = run(text)
    if type(results) is not dict or not results:
        raise ValueError("empty or invalid suite")
    tests = {}
    for name, value in results.items():
        if type(name) is not str or not name.strip():
            raise ValueError("invalid test name")
        if type(value) is bool:
            value = "pass" if value else "fail"
        if type(value) is not str or value not in ("pass", "fail", "skip", "error"):
            raise ValueError("invalid test outcome")
        tests[name] = value
    return tests


class _Recoveries:
    """Constrain reductions only. An author-suggested output is never an oracle."""

    def __init__(self, document, check, observe):
        self.document = document
        self.check = check
        self.observe = observe
        self.original = None

    def __call__(self, text):
        return self.check(text)

    def _results(self, text):
        outputs = self.observe(text)
        if type(outputs) is not dict or not outputs or any(
            type(k) is not str or not k.strip() or (v is not None and type(v) is not str)
            for k, v in outputs.items()
        ):
            raise ValueError("invalid neighboring outputs")
        return dict(outputs)

    def trim_checks(self, text):
        if self.original is None:
            self.original = self._results(self.document)
            if self.original != self._results(self.document):
                raise ValueError("unstable neighboring outputs")
        values = self._results(text)
        if self.original.keys() != values.keys():
            raise ValueError("neighboring examples changed")
        results = {}
        if hasattr(type(self.check), "trim_checks"):
            prior = self.check.trim_checks(text)
            if not isinstance(prior, dict):
                raise ValueError("invalid preservation checks")
            results.update(prior)
        for name, original in self.original.items():
            if original is not None:
                continue
            key = "recovered input: " + name
            if key in results:
                raise ValueError("duplicate preservation check")
            value = values[name]
            results[key] = (False if value is None else
                            "sha256:" + sha256(value.encode("utf-8", "surrogatepass")).hexdigest())
        return results


def guarded_repair(document, issue, check, write, suite, *, diagnose=None, observe=None, attempts=2):
    """Prove the complaint, then check the original project's full suite.

    check has prove's contract. suite(text) returns stable test IDs mapped
    to bool or pass/fail/error/skip and must raise on infrastructure failure.
    Start with a green original checkout. diagnose(text) optionally returns
    a list of additional contract conflicts. A writer gets None first and a
    feedback dict once on retry. Only 'proved' returns a candidate. A held
    review_candidate is the first held edit. review_candidates lists every
    distinct held edit in attempt order. Neither field grants approval.

    Optional observe(text) returns {example_id: output_string_or_None}. Use
    None only for application errors. Raise for infrastructure failures. If a
    full proposal recovers an error, trimming must keep its observed output.
    No predicted expected output is required or used.
    """
    if type(attempts) is not int or attempts not in (1, 2):
        raise ValueError("one proposal and at most one retry")
    if observe is not None:
        check = _Recoveries(document, check, observe)
    history = []
    baseline = original = feedback = None
    held = []
    observations = {}

    def consistent(kind, digest, value):
        key = (kind, digest)
        return observations.setdefault(key, copy.deepcopy(value)) == value

    def result(status, **details):
        return dict(status=status, attempts=history, **details)

    for _ in range(attempts):
        proof = prove(document, issue, check, lambda d, i, _: write(d, i, copy.deepcopy(feedback)),
                      attempts=1, _baseline=baseline, _allow_trial=whole_functions,
                      _function_spans=_function_spans)
        for run in proof["runs"]:
            for kind in ("tests", "preserved"):
                if kind in run and not consistent(kind, run["sha256"], run[kind]):
                    return result("inconclusive", reason="contradictory checks for the same code")
        status = proof["status"]
        if status in ("inconclusive", "already passing"):
            return result(status, reason=proof.get("reason"))
        baseline = proof["runs"][0]["tests"]
        last = proof["attempts"][-1]
        if "error" in last:
            return result("inconclusive", reason="writer error: " + last["error"])
        record = dict(status=status, failed=[], lost=[], conflicts=[])
        history.append(record)
        feedback = record
        if status != "proved":
            tests = last.get("tests") or baseline
            record.update(failed=sorted(k for k, v in tests.items() if not v),
                          reason=last.get("reason", "complaint not proved"))
            continue
        text = proof["candidate"]
        try:
            compile(text, "<candidate>", "exec", dont_inherit=True)
            if original is None:
                original = _suite(suite, document)
                if "pass" not in original.values() or set(original.values()) - {"skip", "pass"}:
                    raise ValueError("existing suite needs a clean baseline")
            updated = _suite(suite, text)
            if original.keys() != updated.keys():
                raise ValueError("test inventory changed")
            conflicts = [] if diagnose is None else copy.deepcopy(diagnose(text))
            if type(conflicts) is not list or not all(type(x) is dict for x in conflicts):
                raise ValueError("invalid diagnostics")
            digest = proof["runs"][-1]["sha256"]
            if (_suite(suite, document) != original or _suite(suite, text) != updated
                    or not consistent("suite", digest, updated)
                    or not consistent("diagnostics", digest, conflicts)
                    or (diagnose is not None and diagnose(text) != conflicts)):
                raise ValueError("unstable suite or diagnostics")
        except Exception as exc:
            record["status"] = "inconclusive"
            return result("inconclusive", reason=str(exc) or type(exc).__name__)
        lost = sorted(k for k in original if original[k] == "pass" and updated[k] != "pass")
        failed = sorted(k for k in updated if updated[k] in ("fail", "error"))
        record.update(lost=lost, failed=failed, conflicts=conflicts, trimmed=proof["trimmed"],
                      tested=len(updated), digest=proof["runs"][-1]["sha256"])
        if not (lost or failed or conflicts):
            return result("proved", candidate=text, lines=proof["lines"], fixed=proof["fixed"])
        record["status"] = "review"
        if text not in held:
            held.append(text)
    if held:
        return result("review", review_candidate=held[0], review_candidates=held)
    return result("unproved")
