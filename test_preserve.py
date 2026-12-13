"""Preserve existing behavior through retries and reduction, with no model or subprocess."""
import unittest

from debugger_fix import repair
from generated_checks import generate

# 13 Dec 2026: a generated check runs the document as code, so repair() keeps a proposal whole by default.
# The tests below that are about the reduction itself ask for it with trim=True.


class PreserveExamples(unittest.TestCase):
    def test_regression_rejects_first_edit_and_guides_retry(self):
        def render(text, source, options):
            if source == "supported":
                return "" if text != "regression" else None
            return "unexpected" if text == "original" else "fixed"

        seen = []

        def write(_text, _issue, feedback):
            seen.append(feedback)
            return "regression" if feedback is None else "correct"

        check = generate("original", "broken", "fixed", render, preserve=["supported", "supported"])
        result = repair("original", "fix", check, check.with_examples(write))
        self.assertEqual(result.get("candidate"), "correct")
        self.assertEqual(len(seen), 2)
        self.assertEqual(len(seen[1]), 1)
        self.assertIn("supported", seen[1][0])
        self.assertTrue(all(any("supported" in name for name in run["tests"]) for run in result["runs"]))

    def test_passing_example_blocks_trim_but_not_removal_of_other_edits(self):
        def render(text, source, options):
            if source == "normal":
                return "handles" if "compat = True" in text or "fast = False" in text else "rejects"
            return "ok" if "fast = True" in text else "old"

        old = "fast = False\ncompat = False\ntimeout = 10\n"
        wanted = "fast = True\ncompat = True\ntimeout = 10\n"
        check = generate(old, "target", "ok", render, preserve=["normal"])
        result = repair(old, "fix", check, lambda *_: wanted.replace("10", "30"), trim=True)
        self.assertEqual(result.get("candidate"), wanted)
        self.assertEqual(result["trimmed"], [3])

    def test_no_additional_repair_target_when_original_works(self):
        def render(_text, source, _options):
            self.assertEqual(source, "ok")
            return source
        check = generate("fine", "ok", "ok", render, preserve=["other"])
        self.assertFalse(check.probes)
        self.assertEqual(repair("fine", "issue", check, self.fail)["status"], "already passing")

    def test_baselines_require_stable_successful_original_output(self):
        for values in [(None, None), ("one", "two")]:
            called = iter(values)
            def render(_text, source, _options, outputs=called):
                return next(outputs) if source == "normal" else "old"
            with self.assertRaises(ValueError):
                generate("old", "bug", "fixed", render, preserve=["normal"])

    def test_explicit_examples_are_not_silently_skipped_on_long_input(self):
        check = generate("old", "X"*4100, "fixed", lambda *_: "old", preserve=["already valid"])
        self.assertEqual([p.source for p in check.probes], ["already valid"])

    def test_ambiguous_inputs_are_refused(self):
        for inputs in ("word", ["bug"], [1]):
            with self.assertRaises((ValueError, TypeError)):
                generate("original", "bug", "fixed", lambda *_: "bad", preserve=inputs)

    def test_exception_while_checking_preservation_is_inconclusive(self):
        def render(text, source, options):
            if source == "works" and text != "before":
                raise OSError("runner unavailable")
            return "bad" if text == "before" else "fixed"
        check = generate("before", "fails", "fixed", render, preserve=["works"])
        result = repair("before", "fix", check, lambda *_: "after")
        self.assertEqual(result["status"], "inconclusive")
        self.assertNotIn("candidate", result)


class TableStructure(unittest.TestCase):
    def test_check_a_real_table_before_accepting_paragraph_output(self):
        def render(text, source, options):
            if "|" not in source:
                return source
            if text == "old" or (text != "drop all" and "---" in source and
                                 (text == "correct" or "--- | ---" in source)):
                return "<table>\n<tr><th>Item</th></tr>\n</table>\n"
            return "<p>" + source.strip() + "</p>\n"
        source = "Item | Cost\nApple | 2\n"
        check = generate("old", source, render("correct", source, {}), render)
        sources = [p.source for p in check.probes if p.family == "existing table"]
        self.assertEqual(sources, ["Item | Cost\n--- | ---\nApple | 2\n", "| Item | Cost |\n| --- |   |\n| Apple | 2 |\n"])
        self.assertFalse(all(check("drop all").values()))
        self.assertFalse(all(check("dash only").values()))
        self.assertTrue(all(check("correct").values()))
        self.assertNotIn("candidate", repair("old", "fix", check, lambda *_: "dash only", attempts=1))

    def test_no_inference_on_ordinary_pipes_or_existing_separator(self):
        for source in ("a | b\nc | d\n", "A | B\n--- | ---\nC | D\n"):
            check = generate("original", source, "plain", lambda *args: "other")
            self.assertTrue(all("---" not in probe.source or "---" in source for probe in check.probes))


class BranchReduction(unittest.TestCase):
    def test_new_elif_that_retains_old_fallback_must_stay_with_replacement(self):
        original = (
            "def fee(category):\n"
            "    if category == 'free':\n"
            "        return 0\n"
            "    else:\n"
            "        return 3\n"
            "hours = 6\n"
        )
        wanted = original.replace("    else:\n        return 3", (
            "    elif category == 'regular':\n"
            "        return 3\n"
            "    else:\n"
            "        return None"
        ))
        check = lambda text: {"unknown": "return None" in text}
        result = repair(original, "Reject unknown categories", check, lambda *_: wanted.replace("hours = 6", "hours = 9"))
        self.assertEqual(result.get("candidate"), wanted)
        self.assertEqual(result["trimmed"], [6])

    def test_extra_elif_that_does_not_preserve_old_fallback_can_be_removed(self):
        old = "def value(k):\n    if k == 0:\n        return 0\n    else:\n        return 3\n"
        fixed = old.replace("return 3", "return None")
        proposal = fixed.replace("    else:", "    elif k == 8:\n        return 7\n    else:")
        def check(text):
            return {"bug": "return None" in text, "syntax": ("elif" in text) == ("return 7" in text)}
        result = repair(old, "fix", check, lambda *_: proposal)
        self.assertEqual(result.get("candidate"), fixed)


class NativeRegressionChecks(unittest.TestCase):
    def test_use_passing_assertions_instead_of_copying_old_mistakes(self):
        def render(text, source, _options):
            return "old" if text == "old" else "desired"

        def tests(text):
            return {"broken before": text == "fix", "works": text != "unsafe", "unrelated": False}

        check = generate("old", "example", "desired", render, regressions=tests)
        retry = []

        def writer(_doc, _issue, feedback):
            retry.append(feedback)
            return "unsafe" if feedback is None else "fix"

        result = repair("old", "fix", check, check.with_examples(writer))
        self.assertEqual(result.get("candidate"), "fix")
        self.assertEqual(retry, [None, ["regression: works"]])
        self.assertTrue(all("regression: works" in r["tests"] for r in result["runs"]))

    def test_assertions_are_checked_while_trimming(self):
        original = "strict = False\ncompat = False\nrate = 10\n"
        wanted = "strict = True\ncompat = True\nrate = 10\n"
        check = generate(
            original, "x", "valid",
            lambda text, *_: "valid" if "strict = True" in text else "invalid",
            regressions=lambda text: {"valid inputs": "strict = False" in text or "compat = True" in text},
        )
        result = repair(original, "fix", check, lambda *_: wanted.replace("10", "20"), trim=True)
        self.assertEqual(result.get("candidate"), wanted)

    def test_missing_assertion_is_inconclusive_even_when_another_passes(self):
        check = generate(
            "before", "x", "ok", lambda text, *_: "bad" if text == "before" else "ok",
            regressions=lambda text: {"a": True, "b": True} if text == "before" else {"a": True},
        )
        result = repair("before", "fix", check, lambda *_: "after")
        self.assertEqual(result["status"], "inconclusive")

    def test_unstable_empty_and_invalid_baselines_are_refused(self):
        for value in ({"unstable": 1}, {}, {"": True}, {"all fail": False}, None):
            with self.assertRaises(ValueError):
                generate("old", "x", "ok", lambda *_: "bad", regressions=lambda _, v=value: v)
        sequence = iter([{"a": True, "b": False}, {"a": True, "b": True}])
        with self.assertRaises(ValueError):
            generate("old", "x", "ok", lambda *_: "bad", regressions=lambda _: next(sequence))

    def test_no_literal_substitutions_inside_comment_commands(self):
        source = "# custom: fmt: disable\namount=   12\n# fmt: enable\n"
        expected = source.replace("   12", " 12")
        check = generate("old", source, expected, lambda _, s, __: s)
        substitutions = [p.source for p in check.probes if p.family == "literal substitution"]
        self.assertTrue(substitutions)
        for changed in substitutions:
            self.assertEqual(changed.splitlines()[::2], source.splitlines()[::2])

    def test_preserve_both_ends_of_a_command_pair(self):
        source = "# note: fmt: off\na =  3\n# fmt: on\nb=3\n"
        expected = source.replace("b=3", "b = 3")

        def render(text, s, _opts):
            if text == "old" or (text == "partial" and "# note: fmt: on" in s):
                return s
            return s.replace("=3", " = 3").replace("=5", " = 5")

        check = generate("old", source, expected, render)
        self.assertFalse(all(check("partial").values()))
        self.assertTrue(all(check("complete").values()))
        paired = [p.source for p in check.probes if p.family == "paired directives"]
        self.assertEqual(paired, [source.replace("# fmt: on", "# note: fmt: on")])

    def test_only_infer_a_directive_pair_with_an_unambiguous_literal_prefix(self):
        for alt in ("# other: on", "# fmt: start", "# fmt: on\n# fmt: on", "# fmt: off", "# xyz: fmt: on"):
            source = f"# note: fmt: off\na =  3\n{alt}\nb=3\n"
            check = generate("old", source, source.replace("b=3", "b = 3"), lambda _, s, __: s)
            self.assertNotIn("paired directives", {p.family for p in check.probes})


class NumericTrimming(unittest.TestCase):
    def test_keep_a_whole_branch_when_a_known_boundary_would_change(self):
        old = "def units(n):\n    return str(n)\nlimit = 2\n"
        fixed = (
            "def units(n):\n"
            "    if n % 100 == 0:\n"
            "        return str(n)\n"
            "    return str(n) + ' units'\nlimit = 2\n"
        )

        def render(doc, source, options):
            n = int(source)
            if "units'" in doc and ("n % 100" not in doc or n % 100):
                return f"{n} units"
            return str(n)

        check = generate(old, "327", "327 units", render)
        result = repair(old, "Add units", check, lambda *_: fixed.replace("limit = 2", "limit = 5"), trim=True)
        self.assertEqual(result.get("candidate"), fixed)
        self.assertIn("300", {p.source for p in check.trim_probes})
        self.assertTrue(any(False in r.get("preserved", {}).values() for r in result["runs"]))

    def test_neighboring_numbers_never_force_the_original_bug_onto_the_writer(self):
        old = "scale = 1\n"
        fixed = "scale = 2\n"
        def render(doc, source, opts):
            return str(int(source) * (2 if "2" in doc else 1))
        check = generate(old, "-382", "-764", render)
        self.assertFalse(any(p.source.strip() == "-382" for p in check.probes))
        self.assertIn("-300", {p.source for p in check.trim_probes})
        self.assertEqual(repair(old, "double", check, lambda *_: fixed)["candidate"], fixed)

    def test_boundary_sampling_is_bounded_and_skips_invalid_or_unstable_inputs(self):
        seen = {}
        def render(doc, source, opts):
            seen[source] = seen.get(source, 0) + 1
            if source == "400":
                return None
            return str(seen[source]) if source == "300" else "unchanged"

        check = generate("old", "327", "changed", render)
        samples = {p.source for p in check.trim_probes}
        self.assertGreater(len(samples), 0)
        self.assertLessEqual(len(samples), 6)
        self.assertTrue(samples.isdisjoint({"300", "400", "327"}))
        for source in ("009", "1.20", "2**8", "1" * 50):
            self.assertEqual(generate("old", source, "changed", render).trim_probes, ())

    def test_boundary_check_changing_on_reapply_ends_the_proof(self):
        class Check:
            visits = 0

            def __call__(self, text):
                return {"fixed": text == "ok = True\n"}

            def trim_checks(self, text):
                self.visits += 1
                return {"neighbor": self.visits > 1}

        result = repair("ok = False\n", "fix", Check(), lambda *_: "ok = True\n")
        self.assertEqual(result["status"], "inconclusive")

    def test_check_exception_does_not_prove_the_trim_necessary(self):
        class Check:
            def __call__(self, text):
                return {"fixed": "ok = True" in text}

            def trim_checks(self, text):
                if "ok = True" in text and "extra" not in text:
                    raise RuntimeError("missing comparison")
                return {"neighbor": True}

        result = repair("ok = False\n", "fix", Check(), lambda *_: "ok = True\nextra = 3\n")
        self.assertEqual(result["status"], "inconclusive")
