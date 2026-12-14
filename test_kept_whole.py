"""Whether a proposal is trimmed is the caller's statement, never a guess (13 Dec 2026).

On unseen pyflakes cases a writer fixed two sibling branches, the examples ran only one, and trimming removed the
other: the maintainer's own test for it then failed. A first fix guessed whether the check runs the document by
running a copy with a raise at the top. An independent review the same day showed five ways that went wrong
(release notes: a failed probe run still ended in a proof, the 60-change limit was skipped, and the guess was wrong
for a first-line text check, a check that expects the exception, and a docstring sharing a line with a statement).
Now prove(trim=False), or runs_code = True on the check's class, keeps the proposal whole, and both limits still apply.
"""
import unittest

from debugger_fix import prove, repair
from generated_checks import GeneratedCheck, generate

DOC = '''"""Field readers."""


def typed(fields):
    if isinstance(fields, dict):
        names = sorted(fields)
    return names


def named(fields):
    if isinstance(fields, list):
        names = sorted(fields)
    return names
'''
BOTH = DOC.replace("        names = sorted(fields)\n    return names\n\n\ndef named",
                   "        names = sorted(fields)\n    else:\n        names = []\n    return names\n\n\ndef named")
BOTH = BOTH[:BOTH.rindex("    return names")] + "    else:\n        names = []\n    return names\n"
ISSUE = "typed and named fail without their usual argument type"
D, P = "x = 0\n\ny = 0\n", "x = 1\n\ny = 1\n"


def run(text, name, value):
    scope = {}
    try:
        exec(compile(text, "candidate.py", "exec"), scope)
        return scope[name](value)
    except Exception as exc:  # the candidate's own failure is a test result
        return type(exc).__name__


def typed_only(text):
    """An executing check that reaches typed() and never calls named()."""
    return {"typed without a mapping": run(text, "typed", 3) == [], "typed with a mapping": run(text, "typed", {"b": 1, "a": 2}) == ["a", "b"]}


class Declared:
    """The same check, on a class that says it runs the document."""
    runs_code = True

    def __init__(self):
        self.seen = []

    def __call__(self, text):
        self.seen.append(text)
        return typed_only(text)


def first_line(text):
    return {"x": text.startswith("x = 1\n")}


def executes(text):
    scope = {}
    try:
        exec(text, scope)
        return {"x": scope.get("x") == 1}
    except Exception:
        return {"x": False}


class KeptWhole(unittest.TestCase):
    def test_trim_false_keeps_a_sibling_fix_no_test_reaches(self):
        r = prove(DOC, ISSUE, typed_only, lambda *_: BOTH, trim=False)
        self.assertEqual((r["status"], r["trimmed"], r["kept_whole"], r["candidate"]), ("proved", [], True, BOTH))
        self.assertEqual(run(r["candidate"], "named", 3), [])

    def test_a_check_class_can_declare_that_it_runs_the_document(self):
        check = Declared()
        r = prove(DOC, ISSUE, check, lambda *_: BOTH)
        self.assertEqual((r["status"], r["kept_whole"], r["candidate"]), ("proved", True, BOTH))
        # nothing but the original and the proposal was ever run: no probe, no trial version
        self.assertEqual(set(check.seen), {DOC, BOTH})
        r = prove(DOC, ISSUE, Declared(), lambda *_: BOTH, trim=True)
        self.assertEqual((r["status"], r["kept_whole"]), ("proved", False))
        self.assertEqual(r["candidate"].count("else:"), 1)

    def test_the_default_for_a_plain_function_is_unchanged(self):
        r = prove(DOC, ISSUE, typed_only, lambda *_: BOTH)
        self.assertEqual((r["status"], r["kept_whole"]), ("proved", False))
        self.assertEqual(r["candidate"].count("else:"), 1)

    def test_nothing_is_trimmed_when_kept_whole(self):
        noisy = BOTH.replace("def typed(fields):\n", "def typed(fields):\n    fields = fields\n")
        r = prove(DOC, ISSUE, typed_only, lambda *_: noisy, trim=False)
        self.assertEqual((r["status"], r["trimmed"], r["candidate"]), ("proved", [], noisy))

    def test_a_proposal_that_fails_the_check_is_still_refused(self):
        r = prove(DOC, ISSUE, typed_only, lambda *_: DOC.replace("sorted(fields)", "list(fields)"), trim=False)
        self.assertEqual(r["status"], "unproved")

    def test_the_sixty_change_limit_applies_when_kept_whole(self):
        large = "x = 1\n" + "".join(f"extra_{i} = 1\n" for i in range(61))
        for check in (first_line, executes):
            for trim in (False, True, None):
                r = prove("x = 0\n", "fix x", check, lambda *_: large, attempts=1, trim=trim)
                self.assertEqual(r["status"], "unproved", (check.__name__, trim))
                self.assertIn("too many separate changes", r["attempts"][-1]["reason"])

    def test_an_unmatched_rewrite_is_refused_when_kept_whole(self):
        old = "x = 0\nalpha = 1\nbeta = 2\ngamma = 3\n"
        new = "x = 1\nomega = [9, 8, 7, 6]\n"
        whole = prove(old, "fix x", executes, lambda *_: new, attempts=1, trim=False)
        trimmed = prove(old, "fix x", executes, lambda *_: new, attempts=1, trim=True)
        self.assertEqual(whole["status"], "unproved")
        self.assertIn("matched one to one", whole["attempts"][-1]["reason"])
        self.assertEqual(trimmed["status"], "proved")

    def test_kept_whole_runs_the_check_exactly_five_times(self):
        calls = []

        def check(text):
            calls.append(text)
            return executes(text)

        r = prove(D, "fix x", check, lambda *_: P, attempts=1, trim=False)
        self.assertEqual((r["status"], r["candidate"]), ("proved", P))
        self.assertEqual(calls, [D, D, P, D, P])   # original twice, proposal, undo, reapply: no other version
        self.assertFalse(any("error" in x or "invalid" in x for x in r["runs"]))

    def test_a_check_that_raises_or_misreports_on_the_proposal_is_inconclusive(self):
        def raises(text):
            scope = {}
            exec(text, scope)          # the proposal's exception escapes this check
            return {"x": scope["x"] == 1}

        def unreadable(text):
            return {} if "x = 1" in text else {"x": False}

        def renamed(text):
            return {"other": True} if "x = 1" in text else {"x": False}

        boom = "x = 1\nraise RuntimeError('boom')\n"
        for check, proposal in ((raises, boom), (unreadable, P), (renamed, P)):
            for trim in (False, True):
                r = prove(D, "fix x", check, lambda *_: proposal, attempts=1, trim=trim)
                self.assertEqual(r["status"], "inconclusive", (check.__name__, trim))
                self.assertNotIn("candidate", r)

    def test_the_declaration_is_read_from_the_class_without_running_code(self):
        text = lambda self, document: {"x": "x = 1" in document}
        trimmed = "x = 1\n\ny = 0\n"

        class Flag:
            def __get__(self, instance, owner):
                raise RuntimeError("unavailable")

        class Meta(type):
            def __getattr__(cls, name):
                if name == "runs_code":
                    return True
                raise AttributeError(name)

        Raising = type("Raising", (), {"runs_code": Flag(), "__call__": text})
        Dynamic = Meta("Dynamic", (), {"__call__": text})
        Base = type("Base", (), {"runs_code": True, "__call__": text})
        Inherits = type("Inherits", (Base,), {})
        Overrides = type("Overrides", (Base,), {"runs_code": False})
        Integer = type("Integer", (), {"runs_code": 1, "__call__": text})
        Plain = type("Plain", (), {"__call__": text})
        instance_only = Plain()
        instance_only.runs_code = True
        for check, whole in ((Raising(), False), (Dynamic(), False), (Base(), True), (Inherits(), True),
                             (Overrides(), False), (Integer(), False), (instance_only, False)):
            r = prove(D, "fix x", check, lambda *_: P, attempts=1)
            self.assertEqual((r["status"], r["kept_whole"], r["candidate"]),
                             ("proved", whole, P if whole else trimmed), type(check).__name__)

    def test_a_metaclass_can_neither_break_nor_fake_the_declaration(self):
        text = lambda self, document: {"x": "x = 1" in document}

        def meta(name, value):
            class Meta(type):
                def __getattribute__(cls, attribute):
                    if attribute == name:
                        if isinstance(value, Exception):
                            raise value
                        return value(cls)
                    return super().__getattribute__(attribute)
            return Meta("Check", (), {"__call__": text})()

        fake_base = type("Fake", (), {"runs_code": True})
        for check in (meta("__dict__", RuntimeError("unavailable")), meta("__dict__", lambda cls: {"runs_code": True}),
                      meta("__mro__", RuntimeError("unavailable")), meta("__mro__", lambda cls: (fake_base, object))):
            r = prove(D, "fix x", check, lambda *_: P, attempts=1)
            self.assertEqual((r["status"], r["kept_whole"], r["candidate"]), ("proved", False, "x = 1\n\ny = 0\n"))

    def test_a_colliding_class_key_can_neither_break_nor_fake_the_declaration(self):
        import warnings

        def colliding(equal):
            class Key:
                def __hash__(self):
                    return hash("runs_code")

                def __eq__(self, other):
                    if isinstance(equal, Exception):
                        raise equal
                    return equal

            with warnings.catch_warnings():
                warnings.simplefilter("ignore")           # Python warns about a non-string class key

                class Check:
                    locals()[Key()] = True

                    def __call__(self, text):
                        return {"x": "x = 1" in text}
            return Check()

        for check in (colliding(RuntimeError("unavailable")), colliding(True)):
            r = prove(D, "fix x", check, lambda *_: P, attempts=1)
            self.assertEqual((r["status"], r["kept_whole"], r["candidate"]), ("proved", False, "x = 1\n\ny = 0\n"))

    def test_a_failing_lookup_of_the_reduction_checks_is_inconclusive(self):
        class Meta(type):
            def __getattribute__(cls, name):
                if name == "trim_checks":
                    raise RuntimeError("unavailable")
                return super().__getattribute__(name)

        class Check(metaclass=Meta):
            def __call__(self, text):
                return {"x": "x = 1" in text}

        r = prove(D, "fix x", Check(), lambda *_: P, attempts=1)
        self.assertEqual(r["status"], "inconclusive")
        self.assertNotIn("candidate", r)
        # told to keep the proposal whole, the reduction checks are never looked up
        r = prove(D, "fix x", Check(), lambda *_: P, attempts=1, trim=False)
        self.assertEqual((r["status"], r["kept_whole"], r["candidate"]), ("proved", True, P))

    def test_a_result_object_whose_truth_test_raises_is_inconclusive(self):
        class Untestable(dict):
            def __bool__(self):
                raise RuntimeError("unavailable")

        class Unreadable(dict):
            def items(self):
                raise RuntimeError("unavailable")

        class Ordinary(dict):
            pass

        def check(results):
            class Check:
                def __call__(self, text):
                    return {"x": "x = 1" in text}

                def trim_checks(self, text):
                    return results(x=True)
            return Check()

        # Unreadable: a copy taken before validation skipped its items() and proved (seventh review)
        for results in (Untestable, Unreadable):
            r = prove(D, "fix x", check(results), lambda *_: P, attempts=1)
            self.assertEqual(r["status"], "inconclusive", results.__name__)
            self.assertNotIn("candidate", r)
        # a dict subclass that behaves is read as before
        r = prove(D, "fix x", check(Ordinary), lambda *_: P, attempts=1)
        self.assertEqual((r["status"], r["candidate"]), ("proved", "x = 1\n\ny = 0\n"))

    def test_a_result_pair_is_read_once_and_kept_as_validated(self):
        class Pair:
            def __init__(self):
                self.calls = 0

            def __iter__(self):
                self.calls += 1
                return iter(("x", True if self.calls == 1 else None))

        class Results(dict):
            def items(self):
                return [Pair()]

        class Check:
            def __call__(self, text):
                return {"x": "x = 1" in text}

            def trim_checks(self, text):
                return Results(x=True)

        r = prove(D, "fix x", Check(), lambda *_: P, attempts=1)
        stored = [run["preserved"] for run in r["runs"] if "preserved" in run]
        self.assertTrue(stored)
        self.assertTrue(all(value == {"x": True} for value in stored), stored)   # eighth review: was {"x": None}

    def test_the_trial_limit_is_where_it_was(self):
        def source(n):
            return "".join(f"x{i} = {int(i < n)}\n# anchor {i}\n" for i in range(50))

        def check(text):
            return {"prefix": any(text.endswith(source(n)) for n in range(46, 51))}

        r = prove(source(0), "fix", check, lambda *_: source(50), attempts=1)
        self.assertEqual(r["status"], "inconclusive")       # as before 13 Dec: 243 runs, no probe run added
        self.assertEqual(len(r["runs"]), 243)
        self.assertIn("240 trial runs", r["reason"])

    def test_reduction_only_observations_are_not_consulted_when_kept_whole(self):
        class Failing:
            def __call__(self, text):
                return {"x": text.startswith("x = 1\n")}

            def trim_checks(self, text):
                raise RuntimeError

        class Unstable(Failing):
            flips = 0

            def trim_checks(self, text):
                Unstable.flips += 1
                return {"neighbour": bool(Unstable.flips % 2)}

        for check in (Failing(), Unstable()):
            r = prove(D, "fix x", check, lambda *_: P, attempts=1, trim=False)
            self.assertEqual((r["status"], r["kept_whole"], r["candidate"]), ("proved", True, P), type(check).__name__)
        self.assertEqual(Unstable.flips, 0)
        # asked to trim, the same observations still decide: a failing one ends the proof
        self.assertEqual(prove(D, "fix x", Failing(), lambda *_: P, attempts=1, trim=True)["status"], "inconclusive")

    def test_the_cases_the_guess_got_wrong(self):
        # a text check that looks at the first line: trimmed as before unless the caller says otherwise
        r = prove(D, "fix x", first_line, lambda *_: P, attempts=1)
        self.assertEqual((r["kept_whole"], r["candidate"]), (False, "x = 1\n\ny = 0\n"))

        # a check that runs the file and expects an exception
        def expects(text):
            try:
                exec(text, {})
            except AssertionError:
                return {"reject invalid input": True}
            return {"reject invalid input": False}

        d, p = D + "\nassert x == 0\n", P + "\nassert x == 0\n"
        r = prove(d, "fix x", expects, lambda *_: p, attempts=1, trim=False)
        self.assertEqual((r["kept_whole"], r["candidate"]), (True, p))
        # a docstring and the first statement on one line
        d = '"""Module."""; x = 0\n\ny = 0\n'
        p = d.replace("= 0", "= 1")
        r = prove(d, "fix x", executes, lambda *_: p, attempts=1, trim=False)
        self.assertEqual((r["kept_whole"], r["candidate"]), (True, p))

    def test_trim_must_be_a_boolean_or_none(self):
        for bad in (0, 1, "no", []):
            with self.assertRaises(ValueError):
                prove(D, "fix x", first_line, lambda *_: P, trim=bad)

    def test_repair_passes_the_setting_on_and_generated_checks_declare_it(self):
        self.assertIs(GeneratedCheck.runs_code, True)
        r = repair(DOC, ISSUE, typed_only, lambda *_: BOTH, trim=False)
        self.assertEqual((r["status"], r["kept_whole"], r["candidate"]), ("proved", True, BOTH))
        check = generate(DOC, "3", "[]", lambda text, source, options: repr(run(text, "typed", eval(source))))
        r = repair(DOC, ISSUE, check, lambda *_: BOTH)
        self.assertEqual((r["status"], r["kept_whole"], r["candidate"]), ("proved", True, BOTH))


if __name__ == "__main__":
    unittest.main()
