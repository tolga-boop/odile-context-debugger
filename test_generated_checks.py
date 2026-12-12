"""Exercise generated checks with tiny deterministic formatters. No model or repository needed."""

import unittest

from debugger_fix import repair
from generated_checks import generate, isort_variants, python_variants


class GeneratedChecks(unittest.TestCase):
    def test_rejects_literal_patch_and_shares_counterexample_on_retry(self):
        def render(doc, source, options):
            if doc == "bad" or (doc == "literal" and source != "## orange"):
                return source
            return source.removeprefix("## ")

        check = generate("bad", "## orange", "orange", render)
        seen = []

        def writer(doc, issue, feedback):
            seen.append(feedback)
            return "literal" if feedback is None else "general"

        report = repair("bad", "Remove the marker", check, writer)
        self.assertEqual(report["candidate"], "general")
        self.assertTrue(any("## " in k and "expected" in k for k in seen[1]))
        self.assertFalse(all(check("literal").values()))
        self.assertEqual(set(check("literal")), set(check("general")))

    def test_generated_examples_cannot_turn_a_passing_original_into_a_bug(self):
        calls = []

        def render(doc, source, options):
            calls.append(source)
            return "ok" if source == "seed" else None

        check = generate("good", "seed", "ok", render)
        result = repair("good", "check", check, self.fail)
        self.assertEqual(result["status"], "already passing")
        self.assertEqual(set(calls), {"seed"})

    def test_nondeterminism_and_infrastructure_fail_closed(self):
        def broken(*args):
            raise OSError("no runtime")

        with self.assertRaises(OSError):
            generate("doc", "seen", "seed", broken)
        calls = iter(["before", "after"])
        with self.assertRaises(ValueError):
            generate("doc", "seen", "seed", lambda *_: next(calls))

    def test_keywords_are_not_treated_as_pass_through_data(self):
        def render(doc, source, options):
            return "open" if source == "open" else "unknown"

        checks = generate("bad", "open", "<open>", render)
        self.assertFalse(any(v.expected.startswith("<") for v in checks.probes))

    def test_profile_follows_input_instead_of_a_fixed_fixture(self):
        self.assertTrue(
            any(
                "**=" in p.source and "**=" in p.expected
                for p in python_variants("group -= [7, 2]", "group -= [2, 7]")
            )
        )
        self.assertTrue(any("b'''" in p.source for p in python_variants("u'''hello'''", "u'''hello'''")))
        self.assertTrue(
            any("\u2028" in p.source for p in python_variants('items = ["café"]', 'items = ["café"]'))
        )
        self.assertFalse(list(python_variants("x = 'a += b'", "x = 'a += b'")))

    def test_option_families_are_explicit(self):
        source = "import red as blue, orange\nimport orange as green\n"
        output = "import orange\nimport orange as green\nimport red as blue\n"
        variants = list(isort_variants(source, output))
        self.assertTrue(
            any("orange as orange" in v.source and v.options.get("remove_redundant_aliases") for v in variants)
        )
        self.assertFalse(any(v.options for v in python_variants(source, output)))

    def test_target_runtime_errors_are_not_success(self):
        def render(doc, source, options):
            return None if doc == "broken" else source

        checks = generate("broken", "alpha", "alpha", render)
        self.assertFalse(all(checks("broken").values()))
        self.assertTrue(all(checks("ok").values()))

    def test_mutations_do_not_break_python_syntax_or_rename_keywords(self):
        import ast

        before = "def run():\n    pass\n"
        after = "def run():\n    pass\n\n"
        check = generate("original", before, after, lambda doc, src, opts: src, variants=python_variants)
        self.assertTrue(check.probes)
        for p in check.probes:
            self.assertIn("def ", p.source)
            self.assertIn("pass", p.source)
            ast.parse(p.source)

    def test_generator_does_not_call_writer_on_check_error(self):
        def render(doc, src, options):
            if doc == "proposal":
                raise OSError("child runner unavailable")
            return src

        check = generate("doc", "orange", "new orange", render)
        result = repair("doc", "change", check, lambda *_: "proposal")
        self.assertEqual(result["status"], "inconclusive")
        self.assertNotIn("candidate", result)

    def test_absent_evidence_does_not_create_a_fictitious_check(self):
        check = generate("bad", "++", "ok", lambda *args: None)
        self.assertEqual(check.probes, ())
        self.assertEqual(list(check("bad").values()), [False])

    def test_previously_supported_input_remains_supported(self):
        def render(doc, src, opts):
            if doc == "candidate":
                return "hello!" if src == "hello?" else "no"
            return "hello!" if src == "hello!" else None

        check = generate("doc", "hello?", "hello!", render)
        self.assertTrue(any(p.source == "hello!" for p in check.probes))
        self.assertFalse(all(check("candidate").values()))
