"""Preserve existing behavior through retries and reduction, with no model or subprocess."""
import unittest

from debugger_fix import repair
from generated_checks import generate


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
        result = repair(old, "fix", check, lambda *_: wanted.replace("10", "30"))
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
