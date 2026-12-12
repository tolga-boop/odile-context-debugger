"""Outside the original example, exercise other expressions under the same rule."""

import re
import unittest

from debugger_fix import repair
from generated_checks import generate


def brackets(doc, text, _):
    def pad(match):
        key = match[1].strip()
        missing = key.endswith(":") or key.startswith("'")
        if doc == "colon only" and key.endswith(":"):
            missing = False
        if doc == "fixed":
            missing = False
        return "[ " + key + ("]" if missing else " ]")
    return re.sub(r"\[([^\]]+)\]", pad, text)


def wrap(doc, text, _):
    m = re.fullmatch(r"(\w+ = \()(\w+) (is not|not in) ([\w{}]+)\)\n", text)
    if not m or len(text) < 26:
        return text
    prefix, lhs, op, rhs = m.groups()
    line = "\n" + " " * len(prefix)
    if doc == "fixed" or (doc == "partial" and op == "is not"):
        return prefix + lhs + line + op + " " + rhs + ")\n"
    return prefix + lhs + " " + op.replace(" ", line) + " " + rhs + ")\n"


class ExpressionChecks(unittest.TestCase):
    def test_a_closing_space_is_required_on_string_keys_as_well_as_colons(self):
        source = "v = rows[pos:]\n"
        check = generate("old", source, "v = rows[ pos: ]\n", brackets)
        self.assertFalse(all(check("colon only").values()))
        self.assertTrue(all(check("fixed").values()))
        self.assertIn("v = rows[ 'pos' ][ 0 ]\n", [p.expected for p in check.probes])
        self.assertTrue(any(p.source.endswith("[0]\n") and p.family == "index spacing" for p in check.probes))

    def test_mirror_the_break_before_a_compound_comparison(self):
        source = "ok = (a_very_long_name is not another_long_name)\n"
        check = generate("old", source, wrap("fixed", source, {}), wrap)
        retry = []

        def writer(doc, issue, failures):
            retry.append(failures)
            return "partial" if failures is None else "fixed"

        result = repair("old", "keep the operator together", check, check.with_examples(writer))
        self.assertEqual(result.get("candidate"), "fixed")
        self.assertTrue(any("not in {" in failure for failure in retry[1]))
        self.assertTrue(any("not in another_long_name" in failure for failure in retry[1]))

    def test_reverse_operator_and_nonidentifier_slice_bound(self):
        source = "ok = (a_very_long_name not in another_long_name)\n"
        check = generate("old", source, wrap("fixed", source, {}), wrap)
        self.assertIn("ok = (a_very_long_name\n      is not another_long_name)\n",
                      [p.expected for p in check.probes])
        nums = generate("old", "tab[1:]\n", "tab[ 1: ]\n", brackets)
        self.assertFalse(all(nums("colon only").values()))

    def test_no_speculation_on_strings_comments_changed_values_or_nonuniform_style(self):
        for source, target in [
            ("'v = rows[pos:]'\n", "'v = rows[ pos: ]'\n"),
            ("# v = rows[pos:]\n", "# v = rows[ pos: ]\n"),
            ("v = rows[pos:]\n", "v = rows[ other: ]\n"),
            ("v = rows[pos:]\n", "v = rows[ pos:]\n"),
            ("v = rows[pos:]\n", "v = rows[pos: ]\n"),
            ("ok = (a is not b)\n", "ok = (a\n      is not c)\n"),
        ]:
            with self.subTest(source=source, target=target):
                check = generate("old", source, target, brackets)
                self.assertFalse(any(p.family in ("index spacing", "compound comparison") for p in check.probes))

    def test_skip_keys_if_formatter_does_not_pad_simple_index(self):
        def renderer(doc, text, opts):
            return text if "[0]" in text else brackets(doc, text, opts)

        check = generate("old", "x = data[y:]\n", "x = data[ y: ]\n", renderer)
        self.assertFalse(any(p.family == "index spacing" for p in check.probes))


class LocalWeightCheck(unittest.TestCase):
    base = (
        "BASE = 40\nNORMAL = 12\n"
        "def layout(left, right, pair):\n"
        "    weight(left, 0)\n    weight(right, 0)\n"
        "    weight(pair, BASE)\n"
    )
    partial = base.replace("pair, BASE", "pair, NORMAL if pair.long else BASE")
    wanted = partial.replace("NORMAL if", "0 if")

    def test_reuse_a_local_weight_only_in_the_new_conditional(self):
        from generated_checks import _weight_alternative

        self.assertEqual(_weight_alternative(self.base, self.partial), self.wanted)
        for changed in (
            self.partial.replace("pair, NORMAL", "left, NORMAL"),
            self.partial.replace("else BASE", "else NORMAL"),
            self.partial.replace("NORMAL if", "unknown if"),
            self.partial.replace("pair, NORMAL", "pair, 12"),
            self.base,
        ):
            self.assertIsNone(_weight_alternative(self.base, changed))
        self.assertIsNone(_weight_alternative(self.partial, self.partial))
        for other in ("different(right, 0)", "weight(right, 8)", "weight(right, False)"):
            with self.subTest(other=other):
                self.assertIsNone(_weight_alternative(self.base.replace("weight(right, 0)", other),
                                                     self.partial.replace("weight(right, 0)", other)))

    def test_no_guess_when_two_calls_changed_or_the_context_is_different(self):
        from generated_checks import _weight_alternative

        original = self.base + "    weight(another, BASE)\n"
        both = original.replace(", BASE)", ", NORMAL if pair.long else BASE)")
        self.assertIsNone(_weight_alternative(original, both))
        self.assertIsNone(_weight_alternative(self.base, self.partial.replace("layout(", "different(")))
        self.assertIsNone(_weight_alternative(self.base, "invalid syntax"))

    def run_repair(self, safe=True, progress=True):
        from generated_checks import GeneratedCheck, Probe, repair_formatter

        def render(doc, example, _):
            if example == "main":
                return "ok" if doc != self.base else "no"
            if example == "simple" and doc == self.partial and progress:
                return "ok"
            return "ok" if doc == self.wanted else "no"

        check = GeneratedCheck(render, Probe("reported", "main", "ok"),
                               (Probe("variant", "simple", "ok"), Probe("variant", "complex", "ok")),
                               lambda doc: {"regression: safe": safe or doc != self.wanted})
        calls = []

        def writer(doc, question, failures):
            calls.append(failures)
            return self.partial if failures else self.base + "# pass main only\n"

        result = repair_formatter(self.base, "fix", check, writer)
        self.assertEqual(len(calls), 2)
        return result

    def test_full_proof_including_regressions_and_prior_attempts(self):
        result = self.run_repair()
        self.assertEqual(result.get("candidate"), self.wanted)
        self.assertEqual(result["proposer"], "local weight")
        self.assertEqual(len(result["prior"]["attempts"]), 2)
        self.assertTrue(all(result["runs"][-1]["tests"].values()))

    def test_never_return_a_regression_or_search_without_progress(self):
        unsafe = self.run_repair(safe=False)
        self.assertEqual(unsafe["status"], "unproved")
        self.assertNotIn("candidate", unsafe)
        stalled = self.run_repair(progress=False)
        self.assertNotIn("prior", stalled)
        self.assertNotIn("candidate", stalled)

    def test_never_change_an_existing_branch_even_if_its_fallback_is_also_a_plain_call(self):
        from generated_checks import _weight_alternative

        original = self.base + "    weight(pair, NORMAL if pair.fast else BASE)\n"
        self.assertIsNone(_weight_alternative(original, original + "# unrelated\n"))
        duplicate = self.base + "    weight(pair, NORMAL if pair.long else BASE)\n"
        self.assertIsNone(_weight_alternative(self.base, duplicate))
