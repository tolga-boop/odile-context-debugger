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
