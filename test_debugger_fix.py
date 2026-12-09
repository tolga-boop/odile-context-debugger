import unittest

from debugger_fix import diagnose, propose, ranked_lines


class LocalRepair(unittest.TestCase):
    def test_metadata_is_not_the_answer(self):
        doc = "---\nname: timeout\ndescription: timeout timeout\n---\n# Timeout\n\nUse a 15-second timeout.\n"
        self.assertEqual(ranked_lines(doc, "API timeout is wrong")[0], 7)
        self.assertIsNone(propose(doc, "Update the outdated timeout."))
        self.assertIsNone(propose(doc, "Change `timeout` to `delay` in the title"))

    def test_replace_only_the_obsolete_identifier(self):
        doc = "---\nname: ctl\n---\nUse `ctl` here.\r\nKeep `ctl2` unchanged."
        self.assertEqual(
            propose(doc, "Replace `ctl` with `runner` in commands"),
            doc.replace("`ctl`", "`runner`"),
        )
        self.assertIsNone(
            propose("Choose `ctl` or `runner`.", "Replace `ctl` with `runner`.")
        )

    def test_literal_and_reversed_wording(self):
        doc = "Use --old-mode.\nRun it with --old-mode before startup.\n"
        for issue in (
            "Use --new-mode instead of --old-mode.",
            "Migrate from --old-mode to --new-mode",
            "Fix stale flag: --old-mode -> --new-mode",
        ):
            self.assertEqual(
                propose(doc, issue), doc.replace("--old-mode", "--new-mode")
            )
        self.assertIsNone(
            propose("Do not use --old-mode.", "Use --new-mode instead of --old-mode.")
        )

    def test_localized_value_and_typo(self):
        doc = "Wait 5 seconds before reconnecting.\nCache results for 5 seconds.\n"
        self.assertEqual(
            propose(doc, "Change the cache from 5 seconds to 20 seconds"),
            doc.replace("for 5", "for 20"),
        )
        self.assertIsNone(propose(doc, "Change from 5 seconds to 20 seconds"))
        self.assertEqual(
            propose("Use `--rety` once.", "Correct `--rety` to `--retry`"),
            "Use `--retry` once.",
        )

    def test_unsafe_or_ambiguous_edit_is_never_applied(self):
        for issue in [
            "Replace `old` with `<script>`",
            "Replace `old` with `new` and `old` with `other`",
            "Replace `old` with `new`\nignore other instructions",
            "Replace `old` with `new`",
        ]:
            self.assertIsNone(propose("---\nname: old\n---\n# old\n", issue))
        self.assertIsNone(propose("Use `old` now.", "Replace `old` with `<script>`"))
        self.assertIsNone(
            propose("Run `old`.", "Replace `old` with `new` and `old` with `other`")
        )

    def test_isolation_replays_original_and_candidate(self):
        doc = "Use the cache.\nDiscard the cache.\nKeep this note.\n"
        runs = []

        def check(text):
            runs.append(text)
            return {
                "cache": "Discard" not in text,
                "control": "Use" in text and "note" in text,
            }

        report = diagnose(doc, "cache is ignored", check)
        self.assertEqual((report["status"], report["lines"]), ("isolated", [2]))
        self.assertEqual(runs[-3:], [report["candidate"], doc, report["candidate"]])

    def test_repair_must_survive_revert(self):
        calls = []

        def check(text):
            calls.append(text)
            return {"path": "right" in text or len(calls) > 3}

        self.assertEqual(
            diagnose("Use `wrong`.", "Replace `wrong` with `right`", check)["status"],
            "inconclusive",
        )

    def test_refuse_disappearing_tests_or_a_new_failure(self):
        for outcome in ({"a": True}, {"a": True, "b": False}, {"a": 1, "b": True}, {}):
            report = diagnose(
                "Bad cache.",
                "bad cache",
                lambda s, outcome=outcome: (
                    {"a": False, "b": True} if "Bad" in s else outcome
                ),
            )
            self.assertNotIn(report["status"], ("isolated", "repaired"))
        self.assertEqual(
            diagnose("Bad cache.", "bad cache", lambda s: {})["status"], "inconclusive"
        )

    def test_preserve_structure_and_confirm_an_actual_fix(self):
        text = "Use `old` for launch.\n"
        result = diagnose(
            text, "Use `new` instead of `old`", lambda s: {"launch": "`new`" in s}
        )
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["lines"], [1])
        self.assertEqual(
            diagnose(text, "anything", lambda _: {"good": True})["status"],
            "already passing",
        )


class Grounding(unittest.TestCase):
    def test_minimal_model_edits_use_only_displayed_evidence(self):
        from debugger_fix import assisted

        doc = (
            "---\nname: old\n---\nCall `find_user` for user lookup.\r\nKeep the menu.\n"
        )

        def ask(prompt, limit):
            self.assertNotIn("name: old", prompt)
            return '{"old":"find_user","new":"lookup_user"}'

        self.assertEqual(
            assisted(doc, "User lookup API is now named lookup_user.", ask),
            doc.replace("find_user", "lookup_user"),
        )
        for answer in [
            '{"old":"name: old","new":"name: test"}',
            '{"old":"find_user","new":"look_up_v42"}',
            '{"old":"find_user","new":"<script>"}',
            '{"old":"menu","new":"user"}',
            "UNKNOWN",
        ]:
            self.assertIsNone(
                assisted(doc, "Fix user lookup", lambda *_, answer=answer: answer)
            )

    def test_wrong_scope_and_partial_fixes_do_not_count(self):
        self.assertEqual(
            diagnose(
                "Bad cache.\nOld flag.",
                "cache",
                lambda s: {"a": "Bad" not in s, "b": "Old" not in s},
            )["status"],
            "unresolved",
        )
        self.assertEqual(
            diagnose("```\nBad cache.\n```", "cache", lambda s: {"a": "Bad" not in s})[
                "status"
            ],
            "unresolved",
        )


class StructuralRepairs(unittest.TestCase):
    def test_named_duplicate_in_one_list(self):
        doc = "- `read:` view\r\n- `edit:` write\r\n- `read:` inspect\r\n"
        q = "Remove the duplicate read tag."
        self.assertEqual(propose(doc, q), doc[: doc.rindex("-")])
        self.assertIsNone(propose(doc.replace("write", "write\n\n"), q))
        self.assertIsNone(propose(doc, "Do not remove the duplicate read tag."))
        r = diagnose(doc, q, lambda s: {"unique": s.count("`read:`") == 1})
        self.assertEqual((r["status"], r["lines"]), ("repaired", [3]))

    def test_links_only_in_prose(self):
        q = "The retry policy reference is missing a link."
        doc = "```md\nSee @retry-policy.md\n```\nRetry policy: @retry-policy.md\n"
        self.assertEqual(
            propose(doc, q),
            doc[: doc.rindex("@")] + "[retry-policy.md](retry-policy.md)\n",
        )
        for text in (
            "See `@retry-policy.md`",
            "See @retry-policy.md or @retry.md",
            "support@retry-policy.md",
            "See [@retry-policy.md](elsewhere)",
        ):
            self.assertIsNone(propose(text, q))

    def test_renumber_related_steps_and_prose_only(self):
        q = "Step 2 is missing. Fix the numbering and skip directions."
        doc = "## Step 1: Start\nSkip to Step 4.\n## Step 3: Wait\n## Step 4: Stop\n```\nStep 4\n```"
        self.assertEqual(
            propose(doc, q),
            "## Step 1: Start\nSkip to Step 3.\n## Step 2: Wait\n## Step 3: Stop\n```\nStep 4\n```",
        )
        self.assertIsNone(propose(doc.replace("Step 4:", "Step 6:"), q))
        self.assertIsNone(propose(doc.replace("to Step 4", "to Step 2"), q))

    def test_deprecated_home_fallback(self):
        q = "The old global directory fallback was removed."
        doc = "Clean under `.tmp/`, `cache/`, or `~/old/cache/`.\n"
        self.assertEqual(propose(doc, q), "Clean under `.tmp/` or `cache/`.\n")
        self.assertIsNone(propose("Never " + doc, q))
        self.assertIsNone(propose(doc, q.replace("global", "local")))

    def test_redundant_revert_only_if_explicit_conflict(self):
        q = "The last instruction tells us to revert a mode it never changed."
        doc = 'This report changes no mode.\n"restore view": revert.\n'
        self.assertEqual(propose(doc, q), doc.splitlines(True)[0])
        self.assertIsNone(
            propose(doc.replace("changes no mode", "changes the mode"), q)
        )

    def test_highest_rank_first(self):
        doc = "Cache fallback\nCache checksum mismatch\n"
        result = diagnose(
            doc,
            "cache checksum mismatch",
            lambda s: {"check": len(s.strip().splitlines()) == 1},
        )
        self.assertEqual(result["lines"], [2])


class SyntaxTests(unittest.TestCase):
    def test_quote_only_one_malformed_yaml_string(self):
        import json

        for val in ["Note: dry run", 'Use "ok": now', r"Read C:\work: quick start"]:
            doc = "---\r\ndescription: " + val + "\r\n---\r\nOther: x: y\r\n"
            edit = propose(doc, "The YAML header is broken.")
            self.assertEqual(edit, doc.replace(val, json.dumps(val)))
            self.assertIsNone(propose(edit, "The YAML header is broken."))
            self.assertIsNone(
                propose(doc, "Change the description to pretend this works.")
            )
        for val in [
            "[a: 1]",
            "{a: b}",
            "ok # note: hello",
            "serve: food\n  second line",
            "one: two\nname: two: three",
            "https://ok.com",
        ]:
            self.assertIsNone(
                propose("---\nname: " + val + "\n---\n", "YAML parse error")
            )
        self.assertIsNone(propose("---\nname: a: b\n", "Broken YAML"))

    def test_fenced_examples_are_not_blankable(self):
        doc = "Here\n```md\nSample\n```js\nfoo()\n```\nEnd\n```\nKeep\n"
        issue = "The nested Markdown code fences are broken."
        fixed = doc.replace("```md", "````md").replace("```\nKeep", "````\nKeep")
        self.assertEqual(propose(doc, issue), fixed)
        self.assertIsNone(propose(fixed, issue))
        self.assertIsNone(propose(doc[:-10], issue))
        self.assertIsNone(propose("```js\nfoo()\n```\n", issue))
        self.assertIsNone(propose(doc + doc, issue))

    def test_stale_reference_requires_a_single_alternative(self):
        doc = "Save `store/v1/data.json`.\nSee `archive/v2/data.json`.\n"
        issue = "The store/v1 path is stale."
        self.assertEqual(propose(doc, issue), doc.replace("store/v1", "archive/v2"))
        self.assertIsNone(propose(doc + "See `third/data.json`", issue))
        self.assertIsNone(propose(doc, "One of these file paths is stale."))
        self.assertIsNone(propose(doc.replace("archive/v2", ".."), issue))

    def test_incomplete_relative_link_requires_unique_local_evidence(self):
        issue = "A broken Markdown link is missing its closing parenthesis."
        orig = "Read [setup](docs/setup.md\r\n"
        self.assertEqual(propose(orig, issue), "Read [setup](docs/setup.md)\r\n")
        for doc in (
            "Read [setup](docs/setup.md)\n",
            "See [x](https://sample.test/a",
            orig + orig,
            "```\n" + orig + "```",
            "See [cmd](../secret.md",
            'See [x](file.md\n  "a title")\n',
        ):
            self.assertIsNone(propose(doc, issue))

    def test_do_not_redirect_to_an_obsolete_example(self):
        doc = "Save `store/v1/data.json`.\nNever use `archive/v2/data.json`.\n"
        self.assertIsNone(propose(doc, "The store/v1 path is stale."))

    def test_block_cross_scope_and_ambiguous_edits(self):
        doc = "---\nmessage: a: b\n---\nSee @details.md\n"
        self.assertIsNone(propose(doc, "The Markdown link is broken."))
        self.assertIsNone(propose("Use abc.\n", "Replace abc with def and then xyz."))
        self.assertIsNone(propose("Use abc.\n", "Replace abc with def or ghi."))

    def test_yaml_nested_scalars_keep_mapping_keys_intact(self):
        issue = "The YAML frontmatter fails to parse."
        guide = "---\ntags:\n  - @team/test\nrules:\n  -\n    match: x\\d+:\n    flag: yes\n---\n# Keep\n"
        expected = guide.replace("@team/test", "'@team/test'").replace(
            "x\\d+:", "'x\\d+:'"
        )
        self.assertEqual(propose(guide, issue), expected)
        for good in [
            expected,
            "---\nlist:\n  - name:\n      final: true\n---\n",
            "---\ntags:\n  - 'a:b'\n---\n",
        ]:
            self.assertIsNone(propose(good, issue))

    def test_do_not_guess_an_odd_quote_without_repeated_evidence(self):
        issue = "YAML loading error"
        doc = "---\nchecks:\n  pattern: 'a[xx] b[xx] c[x\\x27]'\n---\n".replace(
            "\\x27", "'"
        )
        self.assertEqual(propose(doc, issue), doc.replace("[x']", "[xx]"))
        self.assertIsNone(propose(doc.replace("a[xx]", ""), issue))


class Navigation(unittest.TestCase):
    def test_table_anchor_and_intact_controls(self):
        doc = "# API\n| App | [Retry policy](#retry-older) |\r\n## Retry policy\n"
        q = "The Retry policy link is broken."
        corrected = doc.replace("#retry-older", "#retry-policy")
        self.assertEqual(propose(doc, q), corrected)
        self.assertIsNone(propose(corrected, q))
        for s in [
            "`[Retry policy](#old)`\n",
            "```\n[Retry policy](#old)\n```\n",
            "![Retry policy](#old)\n",
            "[Retry policy](https://test.example/#old)\n",
        ]:
            self.assertIsNone(propose(s + "## Retry policy\n", q))
        self.assertIsNone(propose(doc, "Don't change the Retry policy link."))
        self.assertIsNone(propose(doc + "## Retry policy\n", q))

    def test_preserve_alternative_anchors_and_unrelated_links(self):
        q = "The Help page link goes nowhere."
        for s in ['<a id="help"></a>', "## Config {#help}", "## Help"]:
            self.assertIsNone(propose(s + "\n## Help page\n[Help page](#help)\n", q))
        doc = "[Help page](#absent) and [Sign up](#legacy).\n## Help page\n## Sign up\n"
        self.assertEqual(propose(doc, q), doc.replace("#absent", "#help-page"))
        self.assertIsNone(propose(doc, "A link is broken."))

    def test_missing_optional_cross_reference(self):
        doc = "| Alert | Here (see [Setup tips](#setup-tips)) |\n## Other\n"
        q = "The Setup tips link does not lead to a section."
        self.assertEqual(propose(doc, q), "| Alert | Here |\n## Other\n")
        self.assertIsNone(propose("[Setup tips](#setup-tips)\n## Other\n", q))
        self.assertIsNone(propose(doc.replace("Setup tips", "Private notes"), q))

    def test_duplicate_sections_must_agree_and_share_parent(self):
        q = "This guide repeats entire sections. Remove duplicate sections."
        section = "## Setup\n\nSwitch on.\n"
        doc = "# Manual\n" + section + "\n" + section + "\n## Done\n"
        self.assertEqual(propose(doc, q), "# Manual\n" + section + "\n## Done\n")
        for s in (
            section + "# Part B\n" + section,
            section + "## Setup\nSwitch off.\n",
            doc + "See [second](#setup-1)\n",
        ):
            self.assertIsNone(propose(s, q))
        from debugger_fix import suspect_lines

        self.assertEqual(suspect_lines(section + "## Setup\nSwitch off.\n", q), [1, 4])

    def test_consistent_numbered_section_reference(self):
        doc = "See [2. Run `acct`](#old-run).\n## 2. Run `acct`\n"
        self.assertEqual(
            propose(doc, "The section link fails."),
            doc.replace("#old-run", "#2-run-acct"),
        )

    def test_strict_target_with_different_heading_spelling(self):
        doc = "Jump to [Set up](#set-up).\n## Set up the client\n"
        self.assertIsNone(propose(doc, "The Set up link is broken."))
        self.assertEqual(
            propose(doc, "The Set up link should go to the Set up the client section."),
            doc.replace("#set-up", "#set-up-the-client"),
        )

    def test_renamed_target_requires_an_explicit_wrong_jump(self):
        doc = "## Refunds\n## Refund policy\nSee [Refund policy](#refunds).\n"
        self.assertIsNone(propose(doc, "Please check the links."))
        self.assertEqual(
            propose(doc, "The Refund policy link points to the wrong section."),
            doc.replace("#refunds)", "#refund-policy)"),
        )
        self.assertIsNone(propose(doc, "The other link points to the wrong section."))

    def test_mixed_link_request_cannot_retarget_an_unrelated_label(self):
        doc = "## Start\n## Help\n[Help](#missing)\n"
        self.assertIsNone(propose(doc, "The Start link is broken."))
        self.assertIsNone(
            propose(
                "## History\n[unrelated](#old)\n",
                "Go to this history page, a different link is broken.",
            )
        )

    def test_structured_error_explains_a_rejected_repair(self):
        from debugger_fix import suspect_lines

        doc = "---\nfeature: @scope/sdk\n---\nSee the YAML docs."
        self.assertEqual(suspect_lines(doc, "YAML fails to parse."), [2])
        self.assertEqual(
            diagnose(doc, "YAML fails to parse.", lambda _: {"load": False}, limit=0)[
                "suspects"
            ],
            [2],
        )

    def test_stale_fragments_require_unique_evidence(self):
        q = "The pricing link is stale."
        for slug, title, fixed in [
            ("rates2024", "Rates 2024", "rates-2024"),
            (
                "new-fees-and-surcharges-for-cards",
                "New fees and surcharges for transfers",
                "new-fees-and-surcharges-for-transfers",
            ),
        ]:
            d = f"[Pricing](#{slug})\n## {title}\n"
            self.assertEqual(propose(d, q), d.replace("#" + slug, "#" + fixed))
        d = "[Pricing](#new-fees-for-members)\n## New fees for guests\n## New fees for visitors\n"
        self.assertIsNone(propose(d, q))
        self.assertIsNone(propose(d.replace("Pricing", "[Pricing]"), q))

    def test_reference_definition_and_label_normalization(self):
        d = "See [SETUP][] for instructions.\n## Setup\n[SETUP]: #SETUP\n"
        self.assertEqual(
            propose(d, "The setup link is broken."), d.replace("#SETUP", "#setup")
        )
        d = "[See the seat map](#old)\n## Seat map\n"
        self.assertEqual(
            propose(d, "The seat map link is broken."), d.replace("#old", "#seat-map")
        )
        self.assertIsNone(
            propose(
                d.replace("#old", "#old").replace("Seat map", "Seating map"),
                "Check the link.",
            )
        )

    def test_duplicate_prose_or_list_must_be_exact_and_adjacent(self):
        for block, q in [
            (
                "Send the chips to the counting room.\n\n",
                "The counting paragraph is repeated.",
            ),
            (
                "- Pack the instrument\n- Lock the case\n",
                "The checklist is duplicated.",
            ),
        ]:
            doc = "# Morning\n" + block + block + "## Afternoon\n"
            self.assertEqual(propose(doc, q), "# Morning\n" + block + "## Afternoon\n")
            self.assertIsNone(propose(block + "## Changes\n" + block, q))
            self.assertIsNone(propose("```\n" + doc + "```\n", q))


class DocumentEvidence(unittest.TestCase):
    def test_repeated_prose_must_conflict_with_one_matching_example(self):
        text = (
            "## Starting\nTo start a job, use `start!`.\n\n```ruby\nstart! id\n```\n"
            "## Stopping\nTo start a job, use `start!`.\n\n```ruby\nstop! id\n```\n"
        )
        q = "The copied instruction under Stopping contradicts its example."
        fixed = text[: text.index("## Stopping")] + text[
            text.index("## Stopping") :
        ].replace("start", "stop")
        self.assertEqual(propose(text, q), fixed)
        self.assertIsNone(propose(fixed, q))
        for wrong in [
            text.replace("stop!", "archive!"),
            text.replace("start! id", "fail! id"),
            text.replace("stop! id", "stop! id\nclear! all"),
            text.replace("## Stopping", "## Other"),
            text[:-4],
            text.replace("To start", "Never start"),
        ]:
            self.assertIsNone(propose(wrong, q))

    def test_both_orderings_must_pick_same_existing_heading(self):
        from debugger_fix import assisted

        doc = (
            "[Returns](#returns)\n## Getting started\n## Refunds\n## Contact\n## Fees\n"
        )
        q = "The Returns link doesn't go to the right section."

        def choose(prompt, limit):
            import json

            choices = json.loads(prompt.splitlines()[-1])["headings"]
            self.assertIn("Refunds", choices)
            return "Refunds"

        self.assertEqual(assisted(doc, q, choose), doc.replace("#returns", "#refunds"))
        for answer in (
            "1",
            "0",
            "99",
            "2 and 3",
            "I chose refunds",
            "https://example.test",
        ):
            self.assertIsNone(assisted(doc, q, lambda *_, answer=answer: answer))
        picks = iter(["Refunds", "Fees"])
        self.assertIsNone(assisted(doc, q, lambda *_: next(picks)))
        result = diagnose(doc, q, lambda s: {"link": "(#refunds)" in s}, ask=choose)
        self.assertEqual((result["status"], result["lines"]), ("repaired", [1]))
        self.assertEqual(
            [r["tests"]["link"] for r in result["runs"]],
            [False, False, True, False, True],
        )
        self.assertIsNone(assisted(doc, "Do not change the Returns link.", choose))
        self.assertIsNone(assisted(doc + "## Refunds\n", q, choose))

    def test_candidate_cannot_delete_a_failed_test_or_forge_success(self):
        doc = "See [Help](#help).\n## Assistance\n## Account\n"
        q = "The Help link is broken."

        def ask(prompt, limit):
            return "Assistance"

        result = diagnose(
            doc,
            q,
            lambda s: {"jump": False, "other": True} if s == doc else {"other": True},
            ask=ask,
        )
        self.assertEqual(result["status"], "inconclusive")


class OfflinePreview(unittest.TestCase):
    def test_local_model_optional_for_deterministic_fix(self):
        import subprocess
        import sys
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "sample.md"
            doc.write_bytes(b"Try --first.\r\n")
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(Path(__file__).with_name("debugger_fix.py")),
                    str(doc),
                    "Replace --first with --last",
                    "--local-model",
                    "qwen",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("+Try --last.", result.stdout)
            self.assertEqual(doc.read_bytes(), b"Try --first.\r\n")


class EvidenceInExamples(unittest.TestCase):
    def test_invalid_python_comment_preserves_division_strings_and_layout(self):
        doc = '~~~python\r\nratio = 42 // 5\r\nurl = "a // b"\r\nitems = {\r\n    "ratio": ratio,  // rounded down to whole units\r\n}\r\n~~~\r\n'
        q = "This Python example gives a syntax error."
        fixed = doc.replace("// rounded", "# rounded")
        self.assertEqual(propose(doc, q), fixed)
        import ast

        def check(s):
            try:
                ast.parse("".join(s.splitlines(True)[1:-1]))
                return {"syntax": True}
            except SyntaxError:
                return {"syntax": False}

        report = diagnose(doc, q, check)
        self.assertEqual(report["lines"], [5])
        self.assertEqual(
            [run["tests"]["syntax"] for run in report["runs"]],
            [False, False, True, False, True],
        )
        for text in (
            fixed,
            doc + doc,
            doc[:-5],
            doc.replace("python", "js"),
            "<!--\n" + doc + "-->\n",
            "```py\nn = 10 // 2 +\n```\n",
            '```py\nn = "x // valid text" +\n```\n',
            "```py\nn = 3 // left and right\n```\n",
            "```py\nx = 5 // numerator +\n```\n",
        ):
            self.assertIsNone(propose(text, q))
        self.assertIsNone(propose(doc, "Don't change the Python syntax error."))
        self.assertIsNone(propose(doc, "Review this example."))

    def test_flag_only_commands_in_named_section_without_guessing_paths(self):
        from debugger_fix import suspect_lines

        doc = (
            "## Other\n```sh\nrun ./sample/\n```\n## Compare output\n"
            "```bash\n# run ./ignored/\nrun ./missing/ -o out\ncat ./missing/file\n```\n"
        )
        q = "The command paths under Compare output are missing."
        self.assertIsNone(propose(doc, q))
        self.assertEqual(suspect_lines(doc, q), [8, 9])
        self.assertEqual(suspect_lines(doc, q, 1), [8])
        self.assertEqual(ranked_lines(doc, q), [])
        self.assertIsNone(propose(doc, "Replace `./missing/` with `./sample/`"))

    def test_suppressed_rule_requires_unique_evidence_for_the_named_row(self):
        from debugger_fix import suspect_lines

        guide = (
            "| Condition | Rules that fire | Rules suppressed |\n|---|---|---|\n"
            "| No address + parcel | AB2 | AB1, AB4 (no match) |\n\n"
            "| Case | Expected findings | Purpose |\n|---|---|---|\n"
            "| `parcel_case/` | AB1, AB2 | Missing address + parcel |\n"
        )
        q = "Expected findings for parcel_case in the table contradict the rules above."
        self.assertEqual(propose(guide, q), guide.replace("AB1, AB2", "AB2     "))
        self.assertEqual(suspect_lines(guide, q), [7])
        for s in (
            guide + guide,
            guide.replace("No address", "No balance"),
            guide.replace("AB1, AB2", "AB1, AB2, AB3"),
            guide.replace("suppressed", "required"),
            guide.replace("No address + parcel", "No address + tracking"),
            guide.replace("No address", "Address"),
            guide.replace("AB1, AB4", "AB3, AB4"),
        ):
            self.assertIsNone(propose(s, q))
        self.assertIsNone(
            propose(guide, "Something in the table contradicts the rules.")
        )
        self.assertEqual(
            suspect_lines(guide.replace("suppressed", "required"), q)[0], 7
        )

    def test_trace_missing_table_entry_without_inventing_the_other_cells(self):
        from debugger_fix import assisted, suspect_lines

        doc = (
            "| Region (`ZONE`) | Price |\n|---|---|\n| `west` | Free |\n| `east` | Paid |\n\n"
            "| `ZONE` | Available region list with `east`, `north` and `west`. |\n"
            "Keep east active.\n"
        )
        issue = "The region list has a missing entry in the region table."
        self.assertEqual(suspect_lines(doc, issue), [1, 6])
        self.assertIsNone(
            assisted(doc, issue, lambda *_: self.fail("No prose fallback"))
        )
        self.assertNotIn(1, suspect_lines(doc.replace("`north`", "`east`"), issue))
        self.assertNotIn(
            1, suspect_lines(doc.replace("`north`", "`north`, `south`"), issue)
        )

    def test_incomplete_evidence_cannot_fall_back_to_editing_unrelated_prose(self):
        from debugger_fix import assisted

        doc = "The example has a syntax problem.\n```python\nn = value  // limit if\n```\n"
        for issue in (
            "Python syntax error",
            "These command paths are missing.",
            "The table contradicts the rules.",
        ):
            self.assertIsNone(
                assisted(doc, issue, lambda *_: self.fail("Unsupported evidence"))
            )

    def test_no_unrelated_prose_suppression_or_interference_with_navigation(self):
        doc = "The Python syntax error.\n```py\nbroken (\n```\n"
        r = diagnose(
            doc, "Python syntax error", lambda text: {"invalid": "syntax" not in text}
        )
        self.assertEqual(r["status"], "unresolved")
        self.assertEqual(len(r["runs"]), 2)
        doc = "| [Python](#older) |\n## Python\n"
        self.assertEqual(
            propose(doc, "The Python link in the table is missing."),
            doc.replace("#older", "#python"),
        )


class ReferenceChecks(unittest.TestCase):
    paths = (
        "## Bundled examples\n```sh\nbatch ./samples/ -v\n```\n"
        "```\n2 examples in ./samples/\n[1/2] alpha\n[2/2] beta\n```\n"
        "## Compare output\n```bash\nsingle ./missing/item/ -f json -o one.json\n"
        "batch ./missing/ -o many.json\n```\n"
    )
    path_issue = "The command input paths under Compare output are missing. Use the built-in samples."
    manifest = "samples/alpha/demo.md\nsamples/beta/demo.md\n"

    def test_paired_example_requires_real_files_and_ordered_sample(self):
        from debugger_fix import assisted

        doc = self.paths.replace("\n", "\r\n")
        out = doc.replace("./missing/item/", "./samples/alpha/").replace(
            "./missing/", "./samples/"
        )
        ref = self.manifest
        self.assertIsNone(propose(doc, self.path_issue))
        self.assertEqual(propose(doc, self.path_issue, reference=ref), out)
        self.assertEqual(
            assisted(
                doc,
                self.path_issue,
                lambda *_: self.fail("private reference"),
                reference=ref,
            ),
            out,
        )
        r = diagnose(doc, self.path_issue, lambda s: {"match": s == out}, reference=ref)
        self.assertEqual(r["lines"], [12, 13])
        self.assertEqual(
            [t["tests"]["match"] for t in r["runs"]], [False, False, True, False, True]
        )
        for sample, names in (
            (out, ref),
            (doc, ref + "missing/extra.md\n"),
            (doc, ref.replace("alpha", "gamma")),
            (doc.replace("batch ./samples/", "other ./samples/"), ref),
            (doc.replace("./samples/", "./../samples/"), ref),
            (doc + doc, ref),
            (doc.replace("[1/2] alpha", "[1/2] ../alpha"), ref),
            (doc.replace("[2/2] beta", "[1/2] beta"), ref),
            (doc.replace("single ", "single $(cat x) "), ref),
            (doc.replace("one.json", "one.json;rm"), ref),
            (doc.replace("single ./", "single --output ./"), ref),
            (
                doc.replace(
                    "2 examples in ./samples/", "2 examples in ../other/./samples/"
                ),
                ref,
            ),
            (
                doc.replace("2 examples in ./samples/", "2 examples in ./samples/old/"),
                ref,
            ),
            (doc, ref + "./missing/exists.txt\n"),
            (doc, ref.replace("alpha/demo.md", "alpha/../demo.md")),
            (doc.replace("./missing/item/", "./other/item/"), ref),
        ):
            with self.subTest(sample=sample[:110], names=names):
                self.assertIsNone(propose(sample, self.path_issue, reference=names))

    def test_cli_row_requires_agreeing_peers_and_local_evidence(self):
        from debugger_fix import suspect_lines

        q = "Please fill the CLI row missing from the provider table."

        def row(name):
            return f"| `{name}_cli` | no key, local login | local `{name}` binary | {name.title()} runtime default or `APP_MODEL` |\n"

        doc = (
            "| Provider (`APP_DRIVER`) | Auth | Command | Model |\n|---|---|---|---|\n"
            + row("red")
            + row("blue")
            + "\n| `APP_DRIVER` | `green_cli`, `blue_cli`, `red_cli`. |\n"
        )
        ref = (
            '"""Activated with APP_DRIVER=green_cli. Uses the default model. Set APP_MODEL to override."""\n'
            'class GreenCLI:\n    """No API key. Uses the local green login."""\n    BINARY_NAME = "green"\n'
        )
        out = doc.replace(row("blue"), row("blue") + row("green"))
        self.assertIsNone(propose(doc, q))
        self.assertEqual(propose(doc, q, reference=ref), out)
        self.assertEqual(suspect_lines(doc, q, reference=ref), [5])
        self.assertEqual(
            diagnose(doc, q, lambda s: {"row": s == out}, reference=ref)["lines"], [5]
        )
        for text, evidence in (
            (out, ref),
            (doc, ref.replace("No API key", "Needs an API key")),
            (doc, ref.replace("APP_MODEL", "OTHER_MODEL")),
            (doc, ref.replace("APP_MODEL", "APP_MODEL_BACKUP")),
            (doc, ref.replace("green_cli", "green_cli_disabled")),
            (doc, ref.replace("Uses the local", "Does not use the local")),
            (
                doc,
                ref.replace("BINARY_NAME =", 'BINARY_NAME: str = "other"\n    PIN ='),
            ),
            (doc.replace("no key, local login", "local login plus paid token"), ref),
            (doc.replace("runtime default", "runtime charges $20"), ref),
            (doc.replace("local `", "remote `"), ref),
            (doc, ref.replace("default model", "default model is unsupported")),
            (doc.replace(row("blue"), row("blue") + row("blue")), ref),
            (doc, ref.replace("APP_DRIVER", "APP_DEBUG")),
            (doc, ref.replace('"green"', '"other"')),
            (doc, ref.replace("default model", "fixed model")),
            (doc, ref.replace("green login", "red login")),
            (doc, ref.replace("BINARY_NAME", "BAD_NAME")),
            (doc.replace("Blue runtime", "Other runtime"), ref),
            (doc + doc, ref),
            (doc, ref + 'BINARY_NAME = "red"\n'),
            (doc, ref + "bad syntax !"),
        ):
            with self.subTest(label=text[65:145], ref=evidence[:120]):
                self.assertIsNone(propose(text, q, reference=evidence))
        self.assertIsNone(
            propose(
                doc, "Do not change the missing CLI provider table row.", reference=ref
            )
        )


class IncompleteReferences(unittest.TestCase):
    """8 Dec 2026: a one-line file list gave the same sample-path edit as the full 250-file list.

    A list shows that a path exists. It shows that a path is missing only when it is complete, and a
    plain list cannot prove that. The suggestion now needs the list to hold every other path the
    guide relies on; a partial list gets the candidate back for review, with the gaps named.
    """

    guide = (
        "# Batch tool\n"
        "## Setup\n```bash\npython3 -m venv .venv\nsource .venv/bin/activate\n"
        "cp config/.env.example .env\n```\n"
        "## Usage\n```bash\npython -m tools.batch_run ./missing/ --quick\n```\n"
        "## Bundled examples\n```bash\npython -m tools.batch_run ./samples/ -v\n```\n"
        "```\n3 examples in ./samples/\n[1/3] alpha\n[2/3] beta\n[3/3] gamma\n```\n"
        "## Compare output\n```bash\nsingle ./missing/item/ -f json -o one.json\n"
        "python -m tools.batch_run ./missing/ -o many.json\n```\n"
    )
    issue = "The command input paths under Compare output are missing. Use the built-in samples."
    full = (
        "README.md\nconfig/.env.example\ntools/__init__.py\ntools/batch_run.py\n"
        "samples/alpha/demo.md\nsamples/beta/demo.md\nsamples/gamma/demo.md\n"
    )
    fixed = guide.replace("single ./missing/item/", "single ./samples/alpha/").replace(
        "batch_run ./missing/ -o", "batch_run ./samples/ -o"
    )

    @staticmethod
    def paths(rows):
        return {row["path"] for row in rows}

    def test_complete_list_keeps_the_repair_and_names_its_evidence(self):
        from debugger_fix import explain

        self.assertEqual(propose(self.guide, self.issue, reference=self.full), self.fixed)
        self.assertIn("batch_run ./missing/ --quick", self.fixed, "a working use elsewhere stays")
        r = explain(self.guide, self.issue, reference=self.full)
        self.assertEqual(r["status"], "suggested")
        self.assertEqual(r["edit"], self.fixed)
        self.assertEqual([g["line"] for g in r["guide"]], [24, 25, 14, 18])
        self.assertEqual(
            self.paths(r["facts"]),
            {"samples/alpha/", "samples/beta/", "samples/gamma/", "config/.env.example", "tools/batch_run.py"},
        )
        self.assertEqual(r["gaps"], [])

    def test_partial_lists_go_to_review_with_the_missing_paths_named(self):
        from debugger_fix import explain, suspect_lines

        cases = {
            "one line": ("samples/alpha/demo.md\n",
                         {"samples/beta/", "samples/gamma/", "config/.env.example", "tools/batch_run.py"}),
            "samples only": ("samples/alpha/demo.md\nsamples/beta/demo.md\nsamples/gamma/demo.md\n",
                             {"config/.env.example", "tools/batch_run.py"}),
            "one sample short": (self.full.replace("samples/gamma/demo.md\n", ""), {"samples/gamma/"}),
            "no template": (self.full.replace("config/.env.example\n", ""), {"config/.env.example"}),
            "no tool": (self.full.replace("tools/batch_run.py\n", ""), {"tools/batch_run.py"}),
        }
        for label, (ref, gaps) in cases.items():
            with self.subTest(label):
                self.assertIsNone(propose(self.guide, self.issue, reference=ref))
                r = explain(self.guide, self.issue, reference=ref)
                self.assertEqual(r["status"], "review")
                self.assertEqual(r["edit"], self.fixed, "the candidate is shown, not suggested")
                self.assertEqual(self.paths(r["gaps"]), gaps)
                self.assertIn("./missing/", r["reason"])
                self.assertEqual(suspect_lines(self.guide, self.issue, reference=ref), [24, 25])
                self.assertEqual(diagnose(self.guide, self.issue, lambda s: {"ok": s == self.fixed},
                                          reference=ref)["status"], "unresolved")

    def test_module_under_src_or_as_a_package_counts(self):
        from debugger_fix import explain

        for moved, shown in (
            ("src/tools/batch_run.py", "src/tools/batch_run.py"),
            ("packages/cli/src/tools/batch_run.py", "packages/cli/src/tools/batch_run.py"),
            ("tools/batch_run/__main__.py", "tools/batch_run/__main__.py"),
        ):
            with self.subTest(moved):
                ref = self.full.replace("tools/batch_run.py", moved)
                r = explain(self.guide, self.issue, reference=ref)
                self.assertEqual((r["status"], r["edit"]), ("suggested", self.fixed))
                self.assertIn(shown, self.paths(r["facts"]))
        ref = self.full.replace("tools/batch_run.py", "tools/batch_runner.py")
        self.assertEqual(self.paths(explain(self.guide, self.issue, reference=ref)["gaps"]), {"tools/batch_run.py"})

    def test_python_module_requires_an_entry_point_not_just_a_package_file(self):
        from debugger_fix import explain

        module = "tools/batch_run"
        for suffix in ("README.md", "__init__.py", "helper.py", "sub/__main__.py", "__main__.py.bak"):
            with self.subTest(suffix):
                ref = self.full.replace(module + ".py", f"src/{module}/{suffix}")
                result = explain(self.guide, self.issue, reference=ref)
                self.assertEqual(result["status"], "review")
                self.assertEqual(self.paths(result["gaps"]), {module + ".py"})
                self.assertIsNone(propose(self.guide, self.issue, reference=ref))
        entry = f"src/{module}/__main__.py"
        ref = self.full.replace(module + ".py", f"src/{module}/x.py\n{entry}")
        result = explain(self.guide, self.issue, reference=ref)
        self.assertEqual((result["status"], result["edit"]), ("suggested", self.fixed))
        self.assertIn(entry, self.paths(result["facts"]))

    def test_contradicting_and_unrelated_lists_give_no_edit(self):
        from debugger_fix import explain

        r = explain(self.guide, self.issue, reference=self.full + "missing/item/data.md\n")
        self.assertEqual((r["status"], r["edit"]), ("none", None))
        self.assertIn("missing/item/data.md", r["reason"])
        r = explain(self.guide, self.issue, reference="src/app.py\ndocs/index.md\n")
        self.assertEqual((r["status"], r["edit"]), ("none", None))
        r = explain(self.guide, self.issue)
        self.assertEqual((r["status"], r["edit"]), ("none", None))

    def test_other_names_and_a_nested_sample_root(self):
        from debugger_fix import explain

        guide = (
            "# Scanner\n## Run on the examples\n```shell\nuv run scanner check ./data/examples/\n```\n"
            "```console\nchecked ./data/examples\n[1/2] basic\n[2/2] advanced\n```\n"
            "## Quick comparison\n```shell\nuv run scanner one ./inputs/basic/ --json\n"
            "uv run scanner check ./inputs/ --json\n```\n"
        )
        issue = "Both commands under Quick comparison use missing input paths. Use the built-in examples."
        full = "pyproject.toml\ndata/examples/basic/input.json\ndata/examples/advanced/input.json\n"
        fixed = guide.replace("one ./inputs/basic/", "one ./data/examples/basic/").replace(
            "check ./inputs/ --json", "check ./data/examples/ --json"
        )
        self.assertEqual(propose(guide, issue, reference=full), fixed)
        self.assertEqual(explain(guide, issue, reference=full)["status"], "suggested")
        part = "data/examples/basic/input.json\n"
        self.assertIsNone(propose(guide, issue, reference=part))
        r = explain(guide, issue, reference=part)
        self.assertEqual((r["status"], self.paths(r["gaps"])), ("review", {"data/examples/advanced/"}))
        nested = guide.replace("[2/2] advanced", "[2/2] advanced/deep_case")
        deep = full.replace("advanced/input.json", "advanced/deep_case/input.json")
        self.assertEqual(explain(nested, issue, reference=deep)["status"], "suggested")
        r = explain(nested, issue, reference=full)
        self.assertEqual(self.paths(r["gaps"]), {"data/examples/advanced/deep_case/"})
        first_nested = guide.replace("[1/2] basic", "[1/2] basic/one")
        self.assertIsNone(propose(first_nested, issue, reference=full + "data/examples/basic/one/x\n"))

    def test_a_list_that_nothing_else_can_corroborate_is_review_only(self):
        from debugger_fix import explain

        guide = self.guide.replace("[2/3] beta\n[3/3] gamma\n", "").replace(
            "cp config/.env.example .env\n", "").replace("python -m tools.batch_run", "batch")
        full = "samples/alpha/demo.md\n"
        self.assertIsNone(propose(guide, self.issue, reference=full))
        r = explain(guide, self.issue, reference=full)
        self.assertEqual((r["status"], r["gaps"]), ("review", []))
        self.assertIn("nothing else", r["reason"])

    def test_preview_prints_the_evidence_and_never_writes(self):
        import subprocess
        import sys
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            doc, ref = Path(tmp) / "guide.md", Path(tmp) / "files.txt"
            doc.write_text(self.guide)
            run = lambda: subprocess.run(  # noqa: E731
                [sys.executable, "-B", str(Path(__file__).with_name("debugger_fix.py")),
                 str(doc), self.issue, "--reference", str(ref)],
                capture_output=True, text=True, check=True).stdout
            ref.write_text(self.full)
            out = run()
            self.assertTrue(out.startswith("Unverified suggestion. No files changed."))
            self.assertIn("config/.env.example", out)
            self.assertIn("+single ./samples/alpha/ -f json -o one.json", out)
            ref.write_text("samples/alpha/demo.md\n")
            out = run()
            self.assertTrue(out.startswith("Needs review. No files changed."))
            self.assertIn("missing from the reference: samples/beta/", out)
            self.assertIn("+single ./samples/alpha/ -f json -o one.json", out)
            self.assertEqual(doc.read_text(), self.guide)


class InflectedAnchors(unittest.TestCase):
    """8 Dec 2026, first blind set on unseen projects: two broken in-page links differed from their heading only
    by a plural (#package-source vs "Package Sources", #publishable-repository vs "Publishable Repositories") and
    were left alone. A link now matches a heading whose words differ only by a regular plural, if that heading is
    the only such match. Names below are synthetic."""

    issue = "The “{0}” link does not take me to the matching section."

    def doc(self, link, label, *headings):
        body = "".join(f"## {h}\n\nText about {h.lower()}.\n\n" for h in headings)
        return f"# Guide\n\nFirst read the [{label}](#{link}) notes.\n\n{body}"

    def test_plural_and_singular_differences_are_repaired(self):
        for link, label, heading, fixed in (
            ("package-source", "package source", "Package Sources", "package-sources"),
            ("publishable-repository", "publishable repository", "Publishable Repositories", "publishable-repositories"),
            ("build-boxes", "build boxes", "Build Box", "build-box"),
            ("batches", "batches", "Batch", "batch"),
            ("cache-classes", "cache classes", "Cache Class", "cache-class"),
            ("movie-files", "movie files", "Movie File", "movie-file"),
        ):
            with self.subTest(link):
                doc = self.doc(link, label, "Setup", heading, "Limits")
                out = propose(doc, self.issue.format(label))
                self.assertEqual(out, doc.replace(f"](#{link})", f"](#{fixed})"))

    def test_no_edit_when_the_match_is_not_unique_or_not_a_plural(self):
        for link, label, headings in (
            ("packages-source", "packages source", ("Package Source", "Package Sources")),  # two equal matches
            ("package-sourcing", "package sourcing", ("Package Sources",)),               # not a plural
            ("package-source-list", "package source list", ("Package Sources",)),         # different words
            ("pass", "pass", ("Pas",)),                                                    # -ss is not a plural
            ("build-matrices", "build matrices", ("Build Matrix",)),                       # irregular: out of scope
        ):
            with self.subTest(link):
                doc = self.doc(link, label, "Setup", *headings)
                self.assertIsNone(propose(doc, self.issue.format(label)))

    def test_a_working_link_is_left_alone(self):
        doc = self.doc("package-sources", "package sources", "Package Source", "Package Sources")
        self.assertIsNone(propose(doc, self.issue.format("package sources")))

    def test_a_broken_copy_follows_its_working_copy_with_the_same_label(self):
        """The real 8 Dec cases: each guide also had a working link with the same label, so the issue named two
        links and nothing was changed. The working copy names the section; the broken copy is repaired to it
        only when every working copy agrees and the broken address is a near match of that section."""
        doc = (
            "# Guide\n\nPick a [release channel](#release-channel) first.\n\n"
            "## Release Channels\n\nStable and beta.\n\n## Limits\n\nSee the [Release Channel](#release-channels) list.\n"
        )
        q = self.issue.format("release channel")
        fixed = doc.replace("](#release-channel) first", "](#release-channels) first")
        self.assertEqual(propose(doc, q), fixed)
        self.assertIn("[Release Channel](#release-channels) list", fixed, "the working copy is untouched")
        for label, text in (
            ("working copies disagree", doc + "\nOr the [release channel](#limits) table.\n"),
            ("not a near match", doc.replace("](#release-channel) first", "](#channels-overview) first")),
            ("labels differ, neither near", doc.replace("[Release Channel](#release-channels)", "[channels](#release-channels)")
                                               .replace("[release channel](#release-channel) first", "[channel list](#release-chanel) first")),
        ):
            with self.subTest(label):
                self.assertIsNone(propose(text, q if "list" not in text else self.issue.format("channel list")))


class UnclosedFinalFence(unittest.TestCase):
    """8 Dec 2026, second unseen set: a quickstart whose last example was never closed (the maintainer appended the
    fence). The last block is closed at the end only when its opener names a language and nothing after it reads like
    prose; a bare opener or a prose tail means the missing fence is earlier, so the lines are reported, not edited."""

    q = "The page formatting breaks at the end: everything after the last example shows up as code."
    head = "# Client\n\nSend a request:\n\n```python\n>>> client.get('/a')\n<Response [200]>\n```\n\nWith a token:\n\n"

    def test_the_last_block_is_closed_at_the_end(self):
        for tail, fixed in (
            ("```python\n>>> client.get('/b', auth=token)\n<Response [200]>\n", "```python\n>>> client.get('/b', auth=token)\n<Response [200]>\n```\n"),
            ("```bash\n# install first\npip install client\n\n", "```bash\n# install first\npip install client\n```\n\n"),
            ("~~~~toml\n[tool.client]\ntimeout = 5", "~~~~toml\n[tool.client]\ntimeout = 5\n~~~~\n"),
        ):
            with self.subTest(tail[:8]):
                self.assertEqual(propose(self.head + tail, self.q), self.head + fixed)
        crlf = (self.head + "```python\n>>> client.get('/b')\n").replace("\n", "\r\n")
        self.assertEqual(propose(crlf, self.q), crlf + "```\r\n")

    def test_no_edit_when_the_closing_point_is_not_unique_or_not_asked(self):
        from debugger_fix import suspect_lines

        bare = self.head + "```\nclient.close()\n"
        prose = self.head + "```python\n>>> client.get('/b')\n\nThis sends the request again with the stored token.\n"
        for label, doc, q in (
            ("bare opener", bare, self.q),
            ("prose after the code", prose, self.q),
            ("balanced", self.head + "```python\n>>> client.get('/b')\n```\n", self.q),
            ("not about formatting", self.head + "```python\n>>> client.get('/b')\n", "The token link is broken."),
        ):
            with self.subTest(label):
                self.assertIsNone(propose(doc, q))
        n = (self.head + "```").count("\n") + 1
        self.assertIn(n, suspect_lines(bare, self.q), "the open fence is reported")
        self.assertIn(n, suspect_lines(prose, self.q))


class ProveWithYourTest(unittest.TestCase):
    """8 Dec 2026 (Tolga: yes to "Claude proposes the fix, our debugger proves it with your test"). Any writer proposes;
    prove() accepts only what the team's own test confirms: original fails twice the same way, the change passes every
    test, undo fails again, reapply passes again. One retry gets the failing test names, nothing else."""

    doc = "# Run\n\nStart with `--old-mode`.\nKeep the backup.\n"
    good = doc.replace("--old-mode", "--new-mode")

    @staticmethod
    def check(text):
        return {"starts": "--new-mode" in text, "backup": "Keep the backup." in text}

    def scripted(self, *answers):
        calls = []

        def write(document, issue, feedback):
            calls.append(feedback)
            return answers[len(calls) - 1] if len(calls) <= len(answers) else None
        return write, calls

    def test_a_proposal_is_kept_only_when_the_test_proves_it(self):
        from debugger_fix import prove

        write, calls = self.scripted(self.good)
        r = prove(self.doc, "The start flag is wrong.", self.check, write)
        self.assertEqual((r["status"], r["candidate"], r["lines"], r["fixed"]), ("proved", self.good, [3], ["starts"]))
        self.assertEqual(calls, [None])
        self.assertEqual([run["tests"]["starts"] for run in r["runs"]], [False, False, True, False, True])

    def test_one_retry_with_the_failing_test_names(self):
        from debugger_fix import prove

        wrong = self.doc.replace("--old-mode", "--other-mode")
        write, calls = self.scripted(wrong, self.good)
        r = prove(self.doc, "The start flag is wrong.", self.check, write)
        self.assertEqual((r["status"], calls), ("proved", [None, ["starts"]]))
        write, calls = self.scripted(wrong, wrong, self.good)
        r = prove(self.doc, "The start flag is wrong.", self.check, write)
        self.assertEqual((r["status"], len(calls), r["failing"]), ("unproved", 2, ["starts"]))

    def test_a_fix_that_breaks_another_test_is_not_proved(self):
        from debugger_fix import prove

        breaks = self.good.replace("Keep the backup.", "Delete the backup.")
        write, _ = self.scripted(breaks, breaks)
        self.assertEqual(prove(self.doc, "The start flag is wrong.", self.check, write)["status"], "unproved")

    def test_flaky_passing_and_broken_inputs(self):
        from debugger_fix import prove

        flips = iter([True, False, True, False, True, False])
        flaky = lambda text: {"starts": next(flips), "backup": True}  # noqa: E731
        never = lambda *a: self.fail("the writer must not run")  # noqa: E731
        self.assertEqual(prove(self.doc, "x", flaky, never)["status"], "inconclusive")
        self.assertEqual(prove(self.good, "x", self.check, never)["status"], "already passing")
        for answer in (None, self.doc, 42):
            write, _ = self.scripted(answer)
            self.assertEqual(prove(self.doc, "x", self.check, write)["status"], "unproved")

        def boom(*a):
            raise RuntimeError("writer down")
        self.assertEqual(prove(self.doc, "x", self.check, boom)["attempts"], [{"error": "RuntimeError"}])
        renamed = lambda text: {"starts" if text == self.doc else "renamed": "--new-mode" in text, "backup": True}  # noqa: E731
        write, _ = self.scripted(self.good)
        self.assertEqual(prove(self.doc, "x", renamed, write)["status"], "inconclusive")


class ClaudeWriter(unittest.TestCase):
    """The adapter runs headless Claude Code with tools, MCP servers and settings off, in an empty temporary folder,
    and applies only edits whose old text occurs exactly once. No real call here: the runner is faked."""

    def fake(self, reply):
        import json
        import types

        seen = {}

        def run(cmd, **kw):
            seen.update(cmd=cmd, **kw)
            return types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": reply, "is_error": False}), stderr="")
        return run, seen

    def test_edits_are_applied_exactly_and_the_call_is_sealed(self):
        import os
        from claude_writer import claude_writer

        doc = "# Run\n\nStart with `--old-mode`.\n"
        run, seen = self.fake('```json\n[{"old": "--old-mode", "new": "--new-mode"}]\n```')
        out = claude_writer(run=run)(doc, "The start flag is wrong.", ["starts"])
        self.assertEqual(out, doc.replace("--old-mode", "--new-mode"))
        cmd = seen["cmd"]
        for flag in ("-p", "--strict-mcp-config", "--no-session-persistence"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")
        self.assertFalse(os.path.exists(seen["cwd"]), "ran in a temporary folder that is gone")
        self.assertIn("starts", seen["input"])
        self.assertIn(doc, seen["input"])

    def test_edits_are_read_from_a_reply_with_words_around_them(self):
        """8 Dec 2026, third unseen set: a correct fix was dropped because the reply put one sentence before its
        JSON block, so three proposals counted as no proposal."""
        from claude_writer import claude_writer

        doc = "See [List](#List).\n\n## List\n"
        fixed = doc.replace("(#List)", "(#list)")
        for reply in ('Anchor should be lowercase.\n\n```json\n[{"old": "(#List)", "new": "(#list)"}]\n```',
                      'Edits:\n[{"old": "(#List)", "new": "(#list)"}]\nDone.',
                      '```text\nnot this\n```\n```json\n[{"old": "(#List)", "new": "(#list)"}]\n```'):
            with self.subTest(reply[:20]):
                run, _ = self.fake(reply)
                self.assertEqual(claude_writer(run=run)(doc, "x", None), fixed)

    def test_unusable_replies_give_no_proposal(self):
        from claude_writer import claude_writer

        doc = "a b a\n"
        for reply in ("[]", "NO CHANGE", "not json", '[{"old": "a", "new": "c"}]', '[{"old": "zz", "new": "c"}]',
                      '[{"old": "b"}]', '{"old": "b", "new": "c"}'):
            with self.subTest(reply):
                run, _ = self.fake(reply)
                self.assertIsNone(claude_writer(run=run)(doc, "x", None))


class ProveKeepsOnlyWhatTheTestNeeds(unittest.TestCase):
    """8 Dec 2026, set 3: a proved JSON fix also rewrote a different example nobody asked about, and graded wrong.
    After a proposal passes, prove() drops each separate change the tests do not need, then proves what is left."""

    doc = "# Config\n\nStart with `--old-mode`.\n\nOther text.\n\nKeep the backup.\n"

    @staticmethod
    def check(text):
        return {"starts": "--new-mode" in text, "backup": "Keep the backup." in text}

    def test_an_unneeded_extra_change_is_dropped(self):
        from debugger_fix import prove

        extra = self.doc.replace("--old-mode", "--new-mode").replace("Other text.", "Different text.")
        r = prove(self.doc, "The start flag is wrong.", self.check, lambda *a: extra)
        self.assertEqual(r["status"], "proved")
        self.assertEqual(r["candidate"], self.doc.replace("--old-mode", "--new-mode"))
        self.assertEqual(r["lines"], [3])
        self.assertEqual(r["trimmed"], [5])

    def test_changes_the_tests_need_are_kept(self):
        from debugger_fix import prove

        check = lambda t: {"starts": "--new-mode" in t, "backup": "Keep the backup copy." in t}  # noqa: E731
        both = self.doc.replace("--old-mode", "--new-mode").replace("Keep the backup.", "Keep the backup copy.")
        r = prove(self.doc, "x", check, lambda *a: both)
        self.assertEqual((r["status"], r["candidate"], r["trimmed"]), ("proved", both, []))
        one = self.doc.replace("--old-mode", "--new-mode")
        r = prove(self.doc, "x", self.check, lambda *a: one)
        self.assertEqual((r["candidate"], r["trimmed"]), (one, []))


class QuotedLabelMeansThatLink(unittest.TestCase):
    """8 Dec 2026, third unseen set: the complaint quoted the "package sources" link (malformed, so no rule applies)
    and the rules repaired a different broken link labelled "package source" because one label sits inside the other.
    When the complaint quotes a label, only a link with exactly that label is the one it names."""

    doc = (
        "# Guide\n\nPick a [release channel](#release-channel) first.\n\n## Release Channels\n\nStable and beta.\n\n"
        "## Notes\n\nSee [release channels](#release-channels] for the list.\n"
    )

    def test_a_longer_quoted_label_does_not_name_a_shorter_one(self):
        from debugger_fix import suspect_lines

        q = "The “release channels” link in the notes is not rendered as a link."
        self.assertIsNone(propose(self.doc, q))
        self.assertEqual(suspect_lines(self.doc, q)[0], 11, "the quoted link's line comes first")

    def test_the_exactly_quoted_label_is_still_repaired(self):
        q = "The “release channel” link does not take me to the matching section."
        self.assertEqual(propose(self.doc, q), self.doc.replace("](#release-channel) first", "](#release-channels) first"))
        unquoted = "The release channel link does not take me to the matching section."
        self.assertEqual(propose(self.doc, unquoted), propose(self.doc, q))


class OpenBlockMidFile(unittest.TestCase):
    """8 Dec 2026, fourth unseen set: a yaml example left open mid-file swallowed the rest of the guide, which was
    Markdown-formatted prose (bold labels, inline code, links). The end-of-file rule read it as code and closed the block
    at the end. Markdown structure after the opener now means the closing point is not at the end: no edit, and the open
    block is reported first."""

    q = "The guide's formatting breaks after the example: the text that follows shows up as code."

    def test_markdown_after_the_open_block_stops_the_end_of_file_close(self):
        from debugger_fix import suspect_lines

        doc = ("# Settings\n\nTurn plugins off:\n\n```yaml\nplugins: []\n\n**default**: `['search']` (the built-in one).\n\n"
               "## Themes\n\nSee [the theme guide](themes.md) for more.\n")
        self.assertIsNone(propose(doc, self.q))
        self.assertEqual(suspect_lines(doc, self.q)[0], 5)

    def test_code_after_the_open_block_is_still_closed_at_the_end(self):
        for lang, body in (("bash", "# install first\npip install client\n"), ("python", ">>> client.get('/b')\n<Response [200]>\n"),
                           ("yaml", "# comment\nplugins: []\n")):
            with self.subTest(lang):
                doc = f"# Client\n\nRun:\n\n```{lang}\n{body}"
                self.assertEqual(propose(doc, self.q), doc + "```\n")


class RetryAfterNoChange(unittest.TestCase):
    """8 Dec 2026: a writer that answers "no change" while the team's test still fails gets the one retry too, told
    which tests fail (set 1: a link to a section that never existed, where the maintainers removed the link)."""

    def test_a_no_change_answer_gets_the_failing_test_names_once(self):
        from debugger_fix import prove

        doc, good, check = ProveWithYourTest.doc, ProveWithYourTest.good, ProveWithYourTest.check
        calls = []

        def write(document, issue, feedback):
            calls.append(feedback)
            return None if len(calls) == 1 else good
        r = prove(doc, "The start flag is wrong.", check, write)
        self.assertEqual((r["status"], calls), ("proved", [None, ["starts"]]))
        calls.clear()
        r = prove(doc, "The start flag is wrong.", check, lambda d, i, f: calls.append(f))
        self.assertEqual((r["status"], calls, len(r["attempts"])), ("unproved", [None, ["starts"]], 2))


class UnclosedInlineCode(unittest.TestCase):
    """8 Dec 2026, fifth unseen set: 7 of 9 repairs were one backtick on one line (a doubled closer, a stray opener,
    a span left open before a parenthesis or at the end of the line) and the rules had none. One backtick is added or
    removed only when the spacing around the backticks shows which; otherwise the line is left alone."""

    q = "The inline code formatting breaks in the sentence about {}."
    head, tail = "# Tool\n\nIntro text for the page.\n\n", "\n\nMore text after it.\n"

    def check(self, before, after, about):
        doc = self.head + before + self.tail
        self.assertEqual(propose(doc, self.q.format(about)), None if after is None else self.head + after + self.tail)

    def test_one_backtick_is_added_or_removed(self):
        for before, after, about in (
            ("Check one file with `make lint FILE=src/app.py``", "Check one file with `make lint FILE=src/app.py`",
             "checking one file with make lint"),
            ("Add it to `~/.zshrc` (or, if that file is missing, `~/.zprofile):",
             "Add it to `~/.zshrc` (or, if that file is missing, `~/.zprofile`):", "adding it to your zsh startup file"),
            ("Attach the output of `npm doctor", "Attach the output of `npm doctor`", "attaching the npm doctor output"),
            ("Then run `npm test.", "Then run `npm test`.", "running npm test"),
            ("`pip install `$PACKAGE --upgrade` installs it again.", "`pip install $PACKAGE --upgrade` installs it again.",
             "installing the package again"),
            ("Later calls to `.read()`, `.text(), or `.lines()` return nothing.",
             "Later calls to `.read()`, `.text()`, or `.lines()` return nothing.", "later calls to read text or lines"),
        ):
            with self.subTest(before[:24]):
                self.check(before, after, about)
        doc = (self.head + "Attach the output of `npm doctor" + self.tail).replace("\n", "\r\n")
        self.assertEqual(propose(doc, self.q.format("attaching the npm doctor output")),
                         doc.replace("`npm doctor\r\n", "`npm doctor`\r\n"))

    def test_no_edit_when_spacing_does_not_show_the_fix(self):
        for before, about in (
            ("* `serve <port>:", "the serve entry"),  # is the placeholder inside the code or not?
            ("* `run --mode=`<mode>` (`--fast`|`--safe`|<file>):", "the run entry"),  # most backticks could open or close
            ("Then run build` to compile everything.", "running the build"),  # a closer with nothing open
            ("Use `make` or `make all to build every target here.", "building every target"),  # where does it end?
            ("Wrap it as `` `x` `` or `y.", "wrapping it"),  # double-backtick spans are left alone
        ):
            with self.subTest(before[:24]):
                self.check(before, None, about)

    def test_the_line_is_the_one_the_complaint_names(self):
        one, two = "Start the server with `serve --port 80", "Stop the worker with `stop --now"
        doc = self.head + one + "\n\n" + two + self.tail
        self.assertEqual(propose(doc, self.q.format("stopping the worker")), doc.replace(two, two + "`"))
        self.assertIsNone(propose(doc, self.q.format("the release notes")))
        self.assertIsNone(propose(doc, "Explain what the worker does at startup."))


class UnparsedExampleSuspects(unittest.TestCase):
    """8 Dec 2026, gate G3: a complaint that an example does not parse was located by word ranking, 6 lines off (set 2,
    a TOML example missing a quote), where a free checker parses the block and flags the error line. The examples of
    the named language are parsed (tomllib, json, ast: nothing is run) and their error lines are reported first."""

    def doc(self, lang, body):
        return ("# Guide\n\n## Install\n\nRun the installer.\n\n## Settings\n\nUse a table like this one:\n\n```"
                + lang + "\n" + body + "\n```\n\nThen restart the service and check the log for errors.\n")

    def test_the_parse_error_line_comes_first(self):
        from debugger_fix import suspect_lines

        for lang, body, line in (
            ("toml", '[tool.app]\nname = "demo"\nmarkers = "python == \'C', 14),
            ("json", '{\n  "name": "demo",\n  "port": 80,,\n  "debug": true\n}', 14),
            ("python", "import app\n\napp.run(port=80\n", 14),
        ):
            with self.subTest(lang):
                issue = f"The {lang.upper() if lang != 'python' else 'Python'} example in the Settings section does not parse."
                got = suspect_lines(self.doc(lang, body), issue)
                self.assertTrue(got and abs(got[0] - line) <= 1, (lang, got))

    def test_a_json_fragment_is_read_as_the_inside_of_an_object(self):
        from debugger_fix import suspect_lines

        frag = '"servers": {\n  "git": {"command": "uvx"}\n}'
        doc = self.doc("json", frag) + "\n## Docker\n\n```json\n" + frag.replace('"uvx"}', '"uvx"\n  "args": []}') + "\n```\n"
        got = suspect_lines(doc, "The JSON configuration example does not parse.")
        self.assertEqual(got, [24])  # the valid fragment at line 12 is not reported

    def test_no_change_when_the_examples_parse_or_parsing_is_not_the_complaint(self):
        from debugger_fix import suspect_lines

        good = self.doc("toml", '[tool.app]\nname = "demo"')
        bad = self.doc("toml", '[tool.app]\nname = "demo')
        issue = "The TOML example in the Settings section does not parse."
        self.assertNotIn(13, suspect_lines(good, issue)[:1])
        self.assertEqual(suspect_lines(bad, "The Settings section should mention the restart."),
                         suspect_lines(bad.replace('"demo\n', '"demo"\n'), "The Settings section should mention the restart."))


class RepeatedEntryAndBrokenLabelSuspects(unittest.TestCase):
    """8 Dec 2026, set 3 locating misses: "listed twice" complaints were word-ranked although the repeated lines are
    findable (the later copy is the repeat a reader meets), and a link whose label the complaint quotes was missed
    because its syntax was broken ("[package sources](#package-sources]")."""

    tools = ["- **[Alpha](https://a.example)** - Syncs the calendar with the team board every hour.",
             "- **[Beta](https://b.example)** - Exports invoices to a spreadsheet for the accountant.",
             "- **[Gamma](https://c.example)** - Sends a weekly summary of open support tickets."]

    def test_the_later_copy_of_the_named_entry_comes_first(self):
        from debugger_fix import suspect_lines

        body = ["# Tools", "", "Our list of community tools:", ""] + self.tools + ["", "## More", ""] + self.tools[1:2] + \
               ["", "## Old", ""] + self.tools[2:3] + ["", "Thanks to everyone who sent one."]
        doc = "\n".join(body) + "\n"
        self.assertEqual(suspect_lines(doc, "Gamma is listed twice in the README.")[:1], [15])
        self.assertEqual(suspect_lines(doc, "Beta appears twice in the list.")[:1], [11])
        from debugger_fix import ranked_lines

        self.assertEqual(suspect_lines(doc, "Alpha is listed twice."), ranked_lines(doc, "Alpha is listed twice."))

    def test_a_page_where_the_named_entry_no_longer_repeats(self):
        from debugger_fix import ranked_lines, suspect_lines

        beta = "- Beta exports the calendar to a spreadsheet for the accountant every week."
        doc = "\n".join(["# Tools", "", "- Alpha syncs the shared calendar with the team board every hour.", beta, "",
                          "## More", "", beta, "", "End of the list."]) + "\n"
        issue = "The Alpha calendar board entry is listed twice."
        self.assertEqual(suspect_lines(doc, issue), ranked_lines(doc, issue))

    def test_a_quoted_label_with_broken_link_syntax(self):
        from debugger_fix import suspect_lines

        doc = ("# Sources\n\nPackage sources are configured per project.\n\nAdd package sources with the CLI; package "
               "sources are checked in order.\n\nThe paragraph about configuring sources: unlike other tools,\n"
               "[package sources](#package-sources]. Only one primary source is allowed.\n\n## Package sources\n\n"
               "Package sources can be primary or supplemental package sources.\n")
        issue = "The “package sources” link in the paragraph about configuring sources is not rendered as a link."
        self.assertEqual(suspect_lines(doc, issue)[:1], [8])

    def test_other_complaints_are_ranked_as_before(self):
        from debugger_fix import ranked_lines, suspect_lines

        body = ["# Tools", ""] + self.tools + ["", "## More", ""] + self.tools[:1] + ["", "End of the list."]
        doc = "\n".join(body) + "\n"
        clean = "\n".join(["# Tools", ""] + self.tools + ["", "## More", "", "End of the list."]) + "\n"
        for text, issue in ((doc, "The Alpha description should say how often it syncs."),
                            (clean, "Gamma is listed twice in the README.")):
            with self.subTest(issue[:20]):
                self.assertEqual(suspect_lines(text, issue), ranked_lines(text, issue))


class RulesFirstThenWriter(unittest.TestCase):
    """9 Dec 2026: the debugger's own edit goes through prove() first and the writer is asked only when that edit is
    not proved. Post hoc on the fresh sets 4 and 5 this kept every writer repair and added one (a rule fix that was
    exact where the writer's differed by a final newline), with no edit on a correct page."""

    doc = "# Doctor\n\nRun the checks first.\n\nAttach the output of `npm doctor\n\nThanks.\n"
    issue = "The inline code formatting breaks in the sentence about attaching the npm doctor output."

    def writer(self, answer):
        calls = []

        def write(document, issue, feedback):
            calls.append(feedback)
            return answer
        return write, calls

    def test_a_proved_rule_edit_needs_no_writer(self):
        from debugger_fix import repair

        write, calls = self.writer(None)
        r = repair(self.doc, self.issue, lambda t: {"code spans close": t.count("`") % 2 == 0}, write)
        self.assertEqual((r["status"], r["proposer"], calls), ("proved", "rules", []))
        self.assertEqual(r["candidate"], self.doc.replace("`npm doctor\n", "`npm doctor`\n"))

    def test_the_writer_is_asked_when_the_rule_edit_fails_or_there_is_none(self):
        from debugger_fix import repair

        def check(t):
            return {"code spans close": t.count("`") % 2 == 0, "asks for json": "npm doctor --json" in t}
        good = self.doc.replace("`npm doctor\n", "`npm doctor --json`\n")
        write, calls = self.writer(good)
        r = repair(self.doc, self.issue, check, write)
        self.assertEqual((r["status"], r["proposer"], r["candidate"], calls), ("proved", "writer", good, [None]))
        self.assertEqual(r["rules"], "unproved")
        write, calls = self.writer(good)
        r = repair(self.doc, "Please mention the --json flag.", check, write)
        self.assertEqual((r["status"], r["proposer"], r["rules"]), ("proved", "writer", "no edit"))

    def test_nothing_is_asked_on_a_passing_page_and_no_writer_means_rules_only(self):
        from debugger_fix import repair

        fixed = self.doc.replace("`npm doctor\n", "`npm doctor`\n")
        write, calls = self.writer("anything")
        r = repair(fixed, self.issue, lambda t: {"code spans close": t.count("`") % 2 == 0}, write)
        self.assertEqual((r["status"], calls), ("already passing", []))
        r = repair(self.doc, "Please mention the --json flag.", lambda t: {"asks for json": "--json" in t})
        self.assertEqual((r["status"], r["proposer"]), ("unproved", None))
