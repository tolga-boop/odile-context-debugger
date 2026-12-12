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

    def test_requested_token_role_protects_a_keyword_the_broken_lexer_misreads(self):
        # Even when "emit" and its misspelling are transported identically,
        # the expected keyword token is evidence the spelling matters.
        def render(doc, source, options):
            if len(source.split()) != 2:
                return None
            first, name = source.split()
            role = "Keyword.Declaration" if doc == "fixed" and first == "emit" else "Name"
            return f"{first!r} {role}\n{name!r} Name.Variable\n"

        src = "emit total"
        expected = render("fixed", src, {})
        check = generate("broken", src, expected, render)
        attempts = []

        def writer(doc, issue, feedback):
            attempts.append(feedback)
            return "fixed"

        result = repair("broken", "Mark declarations", check, check.with_examples(writer))
        self.assertEqual(attempts, [None])
        self.assertEqual(result["candidate"], "fixed")
        variants = [p.source for p in check.probes if p.family == "literal substitution"]
        self.assertTrue(variants)
        self.assertTrue(all(s.startswith("emit ") for s in variants))

    def test_escapes_are_syntax_even_when_the_emitted_role_is_string(self):
        def render(doc, source, options):
            return f"{source!r} Literal.String.Regex\n" + ("extra\n" if doc == "old" else "")

        src = r"prefix\d+"
        check = generate("old", src, render("fixed", src, {}), render)
        variants = [p.source for p in check.probes if p.family == "literal substitution"]
        self.assertTrue(variants)
        self.assertTrue(all(s.endswith(r"\d+") for s in variants))

    def test_literal_changes_need_data_roles_in_both_token_streams(self):
        for left, right in [("Token.Keyword", "Token.Name"), ("Name", "Operator.Word"),
                            ("Name.Builtin", "Name"), ("Name", "Literal.String.Affix"),
                            ("Name", "Literal.String.Escape"), ("Name", "Unrecognized.Syntax"),
                            ("Name.Unknown", "Name")]:
            with self.subTest(left=left, right=right):
                def render(doc, source, options, role=left):
                    return f"{source!r} {role}\n"

                check = generate("old", "emit", f"'emit' {right}\n", render)
                self.assertFalse(any(p.family == "literal substitution" for p in check.probes))

    def test_syntax_protection_does_not_blacklist_the_spelling_in_plain_text(self):
        check = generate("old", "## emit", "emit", lambda d, src, o: src)
        self.assertTrue(any(p.family == "literal substitution" for p in check.probes))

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


class PositionAndComposition(unittest.TestCase):
    def test_moves_ignored_text_to_edges_before_accepting_a_patch(self):
        src = "north # obsolete\nsouth"
        goal = "north\nsouth"

        def render(doc, s, options):
            if " # obsolete\n" in s:
                if doc == "original":
                    return s.replace(" # obsolete\n", " ")
                return s.replace(" # obsolete", "")
            if s.startswith("# obsolete\n"):
                return ("\n" if doc == "bad" else "") + s.split("\n", 1)[1]
            if s.endswith(" # obsolete"):
                return s.removesuffix(" # obsolete")
            return s

        check = generate("original", src, goal, render)
        self.assertTrue(any(p.source == "# obsolete\n" + goal for p in check.probes))
        self.assertTrue(any(p.source == goal + " # obsolete" for p in check.probes))
        report = repair("original", "preserve newlines", check, lambda d, i, f: "bad" if f is None else "fixed")
        self.assertEqual(report["candidate"], "fixed")
        self.assertFalse(all(check("bad").values()))

    def test_dont_impose_a_rule_when_the_position_changes_the_meaning(self):
        check = generate("before", "alpha # note\nbeta", "alpha\nbeta", lambda d, s, o: s)
        self.assertFalse(any(p.source.startswith("# note") for p in check.probes))

    def test_no_sql_keyword_typos_in_variants(self):
        check = generate("doc", "select orange from garden", "select orange\nfrom garden", lambda d, s, o: s)
        self.assertTrue(any("orange" not in p.source for p in check.probes))
        for p in check.probes:
            self.assertIn("select", p.source)
            self.assertIn("from", p.source)

    def test_python_prefix_combinations_use_other_strings_too(self):
        src = 'r"""notice"""\nimport data\n'
        variants = {p.source.split('"')[0] for p in python_variants(src, src)}
        self.assertTrue({"br", "rb", "rf", "fr"}.issubset(variants))
        self.assertFalse(any("rb" in p.source for p in python_variants('r"""été"""', 'r"""été"""')))

    def test_already_correct_wrapping_is_protected(self):
        src = 'words = ["ß", "a"]\n'
        goal = 'words = ["a", "ß"]\n'

        def render(doc, s, o):
            import json

            if ",\n" in s and doc == "lossy":
                return goal + "extra"
            if ",\n" not in s and doc == "old":
                return s
            name, raw = s.split(" = ")
            return name + " = " + json.dumps(sorted(json.loads(raw)), ensure_ascii=False) + "\n"

        check = generate("old", src, goal, render, variants=python_variants)
        self.assertTrue(any(",\n" in p.source and p.expected == goal for p in check.probes))
        self.assertFalse(all(check("lossy").values()))
        self.assertTrue(all(check("correct").values()))

    def test_exception_can_still_yield_a_stable_reduction(self):
        def render(doc, s, opts):
            if s.endswith(";"):
                return None
            return s.upper()

        check = generate("source", "echo;", "ECHO;", render)
        self.assertTrue(any(p.source == "echo" and p.expected == "ECHO" for p in check.probes))

    def test_retry_separates_previously_passing_examples_from_failures(self):
        from generated_checks import GeneratedCheck, Probe

        seed = Probe("example", "a", "A")
        lost = Probe("position", "b", "B")
        kept = Probe("layout", "c", "C")
        checks = GeneratedCheck(None, seed, (lost, kept))
        writer = checks.with_examples(lambda d, q, f: (q, f))
        self.assertEqual(writer("doc", "issue", None), ("issue", None))
        retry = writer("doc", "issue", [lost.label(1)])
        self.assertEqual(retry[1], [lost.label(1)])
        self.assertIn(kept.label(2), retry[0])
        self.assertNotIn(lost.label(1), retry[0])
        self.assertEqual(writer("doc", "issue", ["other"]), ("issue", ["other"]))


class RepeatedBreaks(unittest.TestCase):
    def test_preserves_the_number_of_breaks_around_removed_inline_text(self):
        def render(doc, s, opts):
            import re

            if doc == "old":
                return re.sub(r" !meta\n+", " ", s)
            if doc == "lossy":
                return re.sub(r" !meta\n+", "\n", s)
            return s.replace(" !meta", "")

        check = generate("old", "item !meta\nnext", "item\nnext", render)
        self.assertTrue(
            any(p.source == "item !meta\n\nnext" and p.expected == "item\n\nnext" for p in check.probes)
        )
        self.assertFalse(all(check("lossy").values()))
        self.assertTrue(all(check("ok").values()))

    def test_avoid_break_hypothesis_for_a_collapsing_renderer(self):
        check = generate("old", "item !meta\nnext", "item\nnext", lambda d, s, o: s.replace("\n\n", "\n"))
        self.assertFalse(any(p.family == "repeated line break" for p in check.probes))


class InlineMarks(unittest.TestCase):
    def test_alternative_punctuation_only_if_original_transports_it(self):
        src = "Read (<strong>this</strong>)"
        goal = "Read (**this**)"

        def render(doc, s, o):
            if s.startswith("Read {"):
                return "curly syntax is special here"
            value = s.replace("<strong>", "**").replace("</strong>", "**")
            if doc == "bad" and "[" not in s:
                return value
            return value.replace("(**this**)", "( **this** )").replace("[**this**]", "[ **this** ]")

        check = generate("before", src, goal, render)
        self.assertTrue(any(p.expected == "Read [**this**]" for p in check.probes))
        self.assertFalse(any("{" in p.source for p in check.probes))
        self.assertFalse(all(check("bad").values()))

    def test_no_orphan_tags_introduced_by_moving_markup(self):
        import re

        src = "<p>read <i>this</i></p>"
        check = generate("doc", src, "read _this_", lambda d, s, o: re.sub("<[^>]*>", "", s))
        self.assertTrue(check.probes)
        for p in check.probes:
            self.assertEqual(re.findall("</?[a-z]+>", p.source), ["<p>", "<i>", "</i>", "</p>"])
