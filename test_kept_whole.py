"""A proposal for Python code is kept whole when the check runs the code (13 Dec 2026).

On unseen pyflakes cases a writer fixed two sibling branches, the examples ran only one, and trimming removed the
other: the maintainer's own test for it then failed. Keeping only changes that some test reaches was tried and broke a
second case, where half of a restructured block was undone. Tests can show a change is needed, never that it is
needless, so trimming is left to checks that only read the text.
"""
import unittest

from debugger_fix import _import_probe, prove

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


class KeptWhole(unittest.TestCase):
    def test_sibling_fix_no_test_reaches_is_kept(self):
        self.assertEqual(run(BOTH, "named", 3), [])
        r = prove(DOC, "typed and named fail without their usual argument type", typed_only, lambda *_: BOTH)
        self.assertEqual((r["status"], r["trimmed"], r["kept_whole"]), ("proved", [], True))
        self.assertEqual(r["candidate"], BOTH)
        self.assertEqual(run(r["candidate"], "named", 3), [])

    def test_nothing_is_trimmed_from_code_the_check_runs(self):
        noisy = BOTH.replace("def typed(fields):\n", "def typed(fields):\n    fields = fields\n")
        r = prove(DOC, "typed and named fail without their usual argument type", typed_only, lambda *_: noisy)
        self.assertEqual((r["status"], r["trimmed"], r["candidate"]), ("proved", [], noisy))

    def test_a_proposal_that_fails_the_check_is_still_refused(self):
        r = prove(DOC, "typed fails without a mapping", typed_only, lambda *_: DOC.replace("sorted(fields)", "list(fields)"))
        self.assertEqual(r["status"], "unproved")

    def test_check_that_only_reads_text_trims_as_before(self):
        reads = lambda text: {"typed has a fallback": text.count("else:") >= 1 and text.index("else:") < text.index("def named")}
        r = prove(DOC, "typed fails without a mapping", reads, lambda *_: BOTH)
        self.assertEqual((r["status"], r["kept_whole"]), ("proved", False))
        self.assertEqual(r["candidate"].count("else:"), 1)

    def test_import_probe_keeps_docstring_and_future_imports_first(self):
        text = '"""Doc."""\nfrom __future__ import annotations\nimport os\n'
        probe = _import_probe(text)
        self.assertTrue(probe.startswith('"""Doc."""\nfrom __future__ import annotations\nraise AssertionError'))
        self.assertIsNone(_import_probe("def broken(:\n"))
        self.assertIsNone(_import_probe('"""Only a docstring."""\n'))


if __name__ == "__main__":
    unittest.main()
