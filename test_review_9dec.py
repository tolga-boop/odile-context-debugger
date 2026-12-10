"""Regression tests for the ten findings of the independent review of 9 Dec 2026 (gpt-6.2-astra). Each was reproduced
on a1fe205 first; the numbers follow the review. Run: python3 -B -m unittest test_review_9dec"""
import json
import subprocess
import sys
import time
import types
import unittest
from pathlib import Path

import debugger_fix
from debugger_fix import prove, repair

HERE = Path(__file__).resolve().parent


class TrimInsideAChangedBlock(unittest.TestCase):
    """1. A fix and a change the test never looked at arrived in one diff block and came back "proved":
    "Port: 80 / Keep backups." -> "Port: 443" lost the backups line. Each line change is now tried on its own."""

    doc = "Port: 80\nKeep backups.\n"
    port = staticmethod(lambda t: {"port": "Port: 443\n" in t.splitlines(True)})

    def test_an_untested_deletion_next_to_the_fix_is_restored(self):
        r = prove(self.doc, "Correct the port to 443", self.port, lambda *a: "Port: 443\n")
        self.assertEqual((r["status"], r["candidate"]), ("proved", "Port: 443\nKeep backups.\n"))
        self.assertEqual((r["lines"], r["trimmed"]), ([1], [2]))

    def test_an_untested_rewrite_or_addition_next_to_the_fix_is_dropped(self):
        for extra in ("Port: 443\nKeep backup copies.\n", "Port: 443\nNew advice.\nKeep backups.\n",
                      "Read this first.\nPort: 443\nKeep backups.\n"):
            with self.subTest(extra):
                r = prove(self.doc, "Correct the port to 443", self.port, lambda *a: extra)
                self.assertEqual((r["status"], r["candidate"]), ("proved", "Port: 443\nKeep backups.\n"))

    def test_changes_in_the_same_block_that_the_test_needs_are_kept(self):
        both = lambda t: {"port": t.startswith("Port: 443\n"), "no backups line": "Keep backups." not in t}  # noqa: E731
        r = prove(self.doc, "Correct the port and drop the backups line", both, lambda *a: "Port: 443\n")
        self.assertEqual((r["status"], r["candidate"], r["trimmed"]), ("proved", "Port: 443\n", []))

    def test_a_rewrite_of_everything_is_not_checked_change_by_change(self):
        doc = "".join(f"line {n} old\n" for n in range(200))
        runs = []

        def check(t):
            runs.append(1)
            return {"first": t.startswith("line 0 new\n")}
        answers = iter([doc.replace("old", "new"), None])
        r = prove(doc, "Correct the first line", check, lambda *a: next(answers))
        self.assertEqual(r["status"], "unproved")
        self.assertIn("too many separate changes", r["attempts"][0]["reason"])
        self.assertLess(len(runs), 10)


class OneBaselineForTheWholeRepair(unittest.TestCase):
    """2. After an inconclusive rule edit, repair() took a fresh baseline: a check that had lost a test in between
    proved the writer's edit against fewer tests."""

    def test_a_check_that_loses_a_test_between_the_two_attempts_proves_nothing(self):
        doc, calls = "Use old-id.\nKeep notes.\n", []

        def check(t):
            calls.append(1)
            return {"id": "new-id" in t, "notes": "Keep notes." in t} if len(calls) <= 2 else {"id": "new-id" in t}
        self.assertNotIn(debugger_fix.propose(doc, "replace old-id with new-id"), (None, doc))   # the rule edit exists
        r = repair(doc, "replace old-id with new-id", check, lambda *a: "Use new-id.\n")
        self.assertEqual(r["status"], "inconclusive")
        self.assertNotIn("candidate", r)
        self.assertIsNone(r["proposer"])

    def test_a_steady_check_still_reaches_the_writer_after_an_unproved_rule_edit(self):
        doc = "Use old-id.\nKeep notes.\n"
        check = lambda t: {"id": "newer-id" in t, "notes": "Keep notes." in t}  # noqa: E731  the rule's own edit fails it
        r = repair(doc, "replace old-id with new-id", check, lambda *a: "Use newer-id.\nKeep notes.\n")
        self.assertEqual((r["status"], r["proposer"], r["rules"]), ("proved", "writer", "unproved"))


class ACheckThatBreaksOnATrialVersion(unittest.TestCase):
    """3. A check that crashed while smaller versions were tried counted as "this change is needed": proved, with error
    runs in the record. An invalid observation anywhere now ends the proof as inconclusive."""

    def test_a_crash_on_the_trial_versions_is_inconclusive(self):
        doc, full = "bad\nmiddle\nkeep\n", "good\nmiddle\ndrop\n"

        def check(t):
            if t in (doc, full):
                return {"t": t == full}
            raise RuntimeError("probe")
        r = prove(doc, "Correct the first line", check, lambda *a: full)
        self.assertEqual(r["status"], "inconclusive")
        self.assertNotIn("candidate", r)
        self.assertIn("trial version", r["reason"])

    def test_a_check_that_cannot_run_on_the_original_says_so(self):
        def check(t):
            raise OSError("no test runner")
        never = lambda *a: self.fail("the writer must not run")  # noqa: E731
        r = prove("old\n", "x", check, never)
        self.assertEqual((r["status"], r["reason"]), ("inconclusive", "the check failed or gave no valid result on the original"))
        r = repair("- `read:` a\n- `read:` b\n", "Remove the duplicate read tag.", check, never)
        self.assertEqual((r["status"], r["proposer"]), ("inconclusive", None))


class ManyIdenticalLines(unittest.TestCase):
    """4. Recording the changed lines of a one-line edit took 18 s on 20,000 identical list items."""

    def test_a_one_line_edit_in_a_long_repetitive_page_is_quick(self):
        doc = "- item\n" * 20_000 + "old\n"
        started = time.perf_counter()
        self.assertEqual(debugger_fix._changes(doc.splitlines(True), doc[:-4] + "new\n"), [20_001])
        r = prove(doc, "Correct the last line", lambda t: {"last": t.endswith("new\n")}, lambda *a: doc[:-4] + "new\n")
        self.assertEqual((r["status"], r["lines"]), ("proved", [20_001]))
        self.assertLess(time.perf_counter() - started, 5)


class DifferentItemsUnderOneLabel(unittest.TestCase):
    """5. The rule editor removed one of two different items that shared a label and a count check proved it. Same rule
    as for duplicated links: the check has to tell the two apart, or the items have to be the same."""

    doc = "- Mode: use red on Linux.\n- Mode: use blue on Mac.\n"
    count = staticmethod(lambda t: {"one": t.count("- Mode:") == 1})

    def test_a_count_check_cannot_prove_which_item_goes(self):
        r = repair(self.doc, "Remove duplicate Mode entry", self.count)
        self.assertEqual((r["status"], r["rules"]), ("unproved", "unproved"))
        keep_first = lambda *a: "- Mode: use red on Linux.\n"  # noqa: E731
        r = prove(self.doc, "Remove duplicate Mode entry", self.count, keep_first, attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertEqual(r["attempts"][0]["reason"], "the check accepts different descriptions for the same entry")

    def test_identical_items_or_a_check_that_names_the_one_to_keep_are_proved(self):
        twice = "- Mode: use red on Linux.\n" * 2
        r = repair(twice, "Remove duplicate Mode entry", self.count)
        self.assertEqual((r["status"], r["proposer"], r["candidate"]), ("proved", "rules", "- Mode: use red on Linux.\n"))
        named = lambda t: {"one": t.count("- Mode:") == 1, "linux stays": "Linux" in t}  # noqa: E731
        r = repair(self.doc, "Remove duplicate Mode entry", named)
        self.assertEqual((r["status"], r["candidate"]), ("proved", "- Mode: use red on Linux.\n"))

    def test_the_same_label_in_another_list_is_not_the_same_entry(self):
        doc = "- Mode: red.\n- Mode: red.\n\nLater:\n\n- Mode: blue.\n"
        r = prove(doc, "Remove the duplicate Mode entry", lambda t: {"two": t.count("- Mode:") == 2},
                  lambda *a: "- Mode: red.\n\nLater:\n\n- Mode: blue.\n", attempts=1)
        self.assertEqual(r["status"], "proved")


class WriterEditsAreReadAgainstTheDocument(unittest.TestCase):
    """6. Edits were applied one after another, so a later edit could match text an earlier edit had just written and
    that was never in the document the writer saw."""

    def write(self, doc, edits):
        from claude_writer import claude_writer

        reply = json.dumps({"result": json.dumps(edits), "is_error": False})
        run = lambda cmd, **kw: types.SimpleNamespace(returncode=0, stdout=reply, stderr="")  # noqa: E731
        return claude_writer(run=run)(doc, "x", None)

    def test_an_edit_whose_old_text_was_never_in_the_document_is_refused(self):
        self.assertIsNone(self.write("A\nB\n", [{"old": "A", "new": "X"}, {"old": "X\nB", "new": "Y"}]))

    def test_overlapping_edits_are_refused_and_separate_ones_apply_in_any_order(self):
        self.assertIsNone(self.write("one two three\n", [{"old": "one two", "new": "1 2"}, {"old": "two three", "new": "2 3"}]))
        doc = "alpha\nbeta\ngamma\n"
        self.assertEqual(self.write(doc, [{"old": "gamma", "new": "G"}, {"old": "alpha", "new": "beta-2"}]), "beta-2\nbeta\nG\n")


class TextThatCannotBeEncoded(unittest.TestCase):
    """7. A lone surrogate in the writer's text (a JSON escape can carry one) crashed prove() after the check ran."""

    def test_an_unencodable_proposal_is_no_proposal(self):
        answers = iter(["\ud800", "new"])
        r = prove("old", "Correct the label", lambda t: {"t": t == "new"}, lambda *a: next(answers))
        self.assertEqual((r["status"], r["candidate"]), ("proved", "new"))
        self.assertEqual(r["attempts"][0], {"proposal": None})

    def test_an_unencodable_document_does_not_crash(self):
        r = prove("old \ud800", "x", lambda t: {"t": t == "new"}, lambda *a: "new")
        self.assertEqual(r["status"], "proved")


class WhatTheRetryIsTold(unittest.TestCase):
    """8. The retry got the debugger's own reason for refusing a passing edit, worded as a failing test's name."""

    def test_a_refusal_note_is_marked_and_worded_as_one(self):
        from claude_writer import claude_writer

        seen = []

        def write(d, i, feedback):
            seen.append(feedback)
            return "dog\n" if feedback is None else None
        prove("`cat\n", "Fix inline code formatting", lambda t: {"parity": t.count("`") % 2 == 0}, write)
        note = seen[1][0]
        self.assertEqual(str(note), "preserve the text when repairing inline code formatting")
        self.assertTrue(note.is_note)
        said = {}

        def run(cmd, **kw):
            said.update(kw)
            return types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": "[]", "is_error": False}), stderr="")
        claude_writer(run=run)("`cat\n", "Fix inline code formatting", seen[1])
        self.assertIn("passed the tests but was not accepted: preserve the text", said["input"])
        self.assertNotIn("still failed these tests", said["input"])
        claude_writer(run=run)("x\n", "y", ["starts"])
        self.assertIn("An earlier proposal still failed these tests: starts.", said["input"])   # test names read as before


class OneRetryAtMost(unittest.TestCase):
    """9. attempts was unbounded: attempts=5 made five writer calls."""

    def test_only_one_proposal_or_one_proposal_and_one_retry(self):
        for bad in (0, 3, 5, True, 2.0, None):
            with self.subTest(bad):
                with self.assertRaises(ValueError):
                    prove("old", "x", lambda t: {"t": False}, lambda *a: None, attempts=bad)
        with self.assertRaises(ValueError):
            repair("old", "x", lambda t: {"t": False}, attempts=3)


class SameRecordOnEveryRun(unittest.TestCase):
    """10. The duplicate-entry check walked a set: which alternative it tried first, and so the run record, changed
    with Python's hash seed."""

    def test_the_run_record_does_not_depend_on_the_hash_seed(self):
        code = ("import hashlib, sys; sys.dont_write_bytecode = True; from debugger_fix import prove\n"
                "doc = '- [x](a) first\\n- [x](a) second\\n- [x](a) third\\n'\n"
                "r = prove(doc, 'Remove duplicate entries', lambda t: {'one': len(t.splitlines()) == 1}, lambda *a: '- [x](a) first\\n', attempts=1)\n"
                "print(r['status'], hashlib.sha256('|'.join(x.get('sha256', '?') for x in r['runs']).encode()).hexdigest())")
        seen = set()
        for seed in ("1", "2", "3", "4", "5", "6"):
            out = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, cwd=HERE,
                                 env={"PYTHONHASHSEED": seed, "PATH": "/usr/bin:/bin"}, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            seen.add(out.stdout.strip())
        self.assertEqual(len(seen), 1, seen)
        self.assertTrue(next(iter(seen)).startswith("unproved "))


class SecondReview(unittest.TestCase):
    """The same reviewer read the fixes above and found these in them (9 Dec 2026, second pass)."""

    def test_a_stretch_that_changes_its_length_with_nothing_alike_is_never_certified(self):
        # "a / b" -> "x": nothing says which line was replaced and which removed. Second pass: "x / b" passes too.
        # Third pass: with a check that counts lines, "a" or "b" alone pass as well, so the rewrite itself is unshown.
        for check in (lambda t: {"first": t.startswith("x\n")}, lambda t: {"one": len(t.splitlines()) == 1}):
            r = prove("a\nb\n", "Correct the first line", check, lambda *a: "x\n", attempts=1)
            self.assertEqual(r["status"], "unproved")
            self.assertIn("changes its number of lines", r["attempts"][0]["reason"])
        runs = []
        prove("a\nb\n", "x", lambda t: runs.append(1) or {"one": len(t.splitlines()) == 1}, lambda *a: "x\n", attempts=1)
        self.assertEqual(len(runs), 3, "original twice and the proposal: the refusal costs no trial run")

    def test_a_change_made_needless_by_a_later_drop_is_dropped_too(self):
        doc, full = "a0\nb0\nc0\n", "a1\nb1\nc1\n"
        accepted = {full, "a1\nb0\nc1\n", "a0\nb0\nc1\n"}
        r = prove(doc, "Correct the values", lambda t: {"ok": t in accepted}, lambda *a: full)
        self.assertEqual((r["status"], r["candidate"], r["lines"]), ("proved", "a0\nb0\nc1\n", [3]))
        self.assertEqual(sorted(r["trimmed"]), [1, 2])

    def test_a_restored_line_keeps_its_own_line(self):
        # the proposal's last line has no line ending; the restored line must not be glued onto it
        r = prove("ab0\nC\n", "Correct ab0 to ab1", lambda t: {"first": t.startswith("ab1")}, lambda *a: "ab1")
        self.assertEqual((r["status"], r["candidate"], r["trimmed"]), ("proved", "ab1\nC\n", [2]))
        same = "one\ntwo"                                     # nothing dropped: the writer's text comes back byte for byte
        r = prove("one\ntwo\n", "x", lambda t: {"no final newline": not t.endswith("\n")}, lambda *a: same)
        self.assertEqual((r["status"], r["candidate"]), ("proved", same))

    def test_the_first_run_the_check_cannot_judge_ends_everything(self):
        doc, full, calls = "bad\nmiddle\nkeep\n", "good\nmiddle\ndrop\n", []

        def check(t):
            calls.append(t)
            if t in (doc, full):
                return {"t": t == full}
            raise RuntimeError("probe")
        r = prove(doc, "Correct the first line", check, lambda *a: full)
        self.assertEqual(r["status"], "inconclusive")
        self.assertEqual(len(calls), 4, "original twice, the proposal, one trial version; nothing after the crash")

    def test_an_inconclusive_rule_edit_ends_the_repair(self):
        doc, calls = "Use old-id.\n", []

        def check(t):
            calls.append(1)
            return {"other": True} if len(calls) == 3 else {"id": "new-id" in t}
        never = lambda *a: self.fail("the writer must not be asked after an inconclusive rule edit")  # noqa: E731
        self.assertNotIn(debugger_fix.propose(doc, "replace old-id with new-id"), (None, doc))
        r = repair(doc, "replace old-id with new-id", check, never)
        self.assertEqual((r["status"], r["proposer"], r["rules"]), ("inconclusive", None, "inconclusive"))
        self.assertTrue(any(run.get("tests") == {"other": True} for run in r["runs"]), "the odd run stays in the record")

    def test_a_different_item_removed_while_identical_ones_stay(self):
        doc = "- M: a\n- M: a\n- M: b\n"
        two = lambda t: {"two": t.count("- M:") == 2}  # noqa: E731
        r = prove(doc, "Remove duplicate entries", two, lambda *a: "- M: a\n- M: a\n", attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertEqual(r["attempts"][0]["reason"], "the check accepts different descriptions for the same entry")
        r = prove(doc, "Remove duplicate entries", two, lambda *a: "- M: a\n- M: b\n", attempts=1)
        self.assertEqual(r["status"], "proved")            # one of the identical pair goes: nothing is lost

    def test_an_edited_entry_is_not_a_removed_one(self):
        doc = "- M: teh a\n- M: b\n"
        fixed = "- M: the a\n- M: b\n"
        r = prove(doc, "The repeated M entries have a typo", lambda t: {"typo": "teh" not in t}, lambda *a: fixed, attempts=1)
        self.assertEqual(r["status"], "proved")

    def test_one_long_line_is_not_compared_character_by_character(self):
        seen = []
        real = debugger_fix.SequenceMatcher

        class Spy(real):
            def __init__(self, isjunk=None, a="", b="", autojunk=True):
                if isinstance(a, str) and len(a) > 5_000:
                    seen.append(len(a))
                    a = b = ""                             # do not let the old code spend minutes here
                super().__init__(isjunk, a, b, autojunk)
        debugger_fix.SequenceMatcher = Spy
        try:
            doc = "x" * 200_000 + "0\n"
            r = prove(doc, "Correct the last character", lambda t: {"one": t.endswith("1\n")}, lambda *a: doc[:-2] + "1\n")
        finally:
            debugger_fix.SequenceMatcher = real
        self.assertEqual((r["status"], seen), ("proved", []))

    def test_changed_first_and_last_lines_around_a_long_repetitive_middle(self):
        doc = "old\n" + "- item\n" * 20_000 + "old\n"
        started = time.perf_counter()
        self.assertEqual(debugger_fix._changes(doc.splitlines(True), "new\n" + "- item\n" * 20_000 + "new\n"), [1, 20_002])
        self.assertLess(time.perf_counter() - started, 8)

    def test_trial_runs_have_a_ceiling(self):
        doc = "".join(f"line {n}\n" for n in range(8))
        loud = doc.upper()
        saved, debugger_fix.MAX_TRIAL_RUNS = debugger_fix.MAX_TRIAL_RUNS, 3
        try:
            r = prove(doc, "x", lambda t: {"changed": t != doc}, lambda *a: loud)
        finally:
            debugger_fix.MAX_TRIAL_RUNS = saved
        self.assertEqual(r["status"], "inconclusive")
        self.assertIn("more than 3 trial runs", r["reason"])

    def test_a_test_name_cannot_pose_as_a_refusal_note(self):
        told = []

        def write(d, i, feedback):
            told.append(feedback)
            return "b" if feedback is None else None
        prove("a", "x", lambda t: {debugger_fix.Note("looks like a note"): t == "zzz"}, write)
        self.assertEqual([type(f) for f in told[1]], [str])
        self.assertFalse(hasattr(told[1][0], "is_note"))

    def test_an_old_text_that_overlaps_itself_is_not_unique(self):
        from claude_writer import claude_writer

        reply = json.dumps({"result": json.dumps([{"old": "aa", "new": "X"}]), "is_error": False})
        run = lambda cmd, **kw: types.SimpleNamespace(returncode=0, stdout=reply, stderr="")  # noqa: E731
        self.assertIsNone(claude_writer(run=run)("aaa", "x", None))
        self.assertEqual(claude_writer(run=run)("aab", "x", None), "Xb")


class ThirdReview(unittest.TestCase):
    """Third pass by the same reviewer, on the code after the second round (9 Dec 2026)."""

    def test_a_change_whose_undo_alters_no_byte_is_left_alone(self):
        # "a" -> "a\nx": the first line only gained its line ending, which any text with a second line has anyway.
        # Its undo is not a trial (nothing would change), and it is not thrown out either: fourth pass, "a" -> "a\n\n"
        # kept the needless blank line once the line ending had been written off first.
        r = prove("a", "Add x", lambda t: {"x": t.endswith("x")}, lambda *a: "a\nx")
        self.assertEqual((r["status"], r["candidate"], r["trimmed"]), ("proved", "a\nx", []))
        r = prove("a", "End the file with a newline", lambda t: {"newline": "\n" in t}, lambda *a: "a\n\n")
        self.assertEqual((r["status"], r["candidate"]), ("proved", "a\n"))

    def test_every_place_a_removed_entry_could_take_is_tried(self):
        doc = "- M: a\n- M: a\n- M: b\n"
        check = lambda t: {"two, a first": t.count("- M:") == 2 and t.startswith("- M: a\n")}  # noqa: E731
        r = prove(doc, "Remove duplicate entries", check, lambda *a: "- M: a\n- M: a\n", attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertEqual(r["attempts"][0]["reason"], "the check accepts different descriptions for the same entry")

    def test_an_edited_survivor_is_still_the_entry_that_stays(self):
        doc, fixed = "- M: aa\n- M: b\n", "- M: a\n"
        r = prove(doc, "Remove duplicate entries", lambda t: {"exact": t == fixed}, lambda *a: fixed, attempts=1)
        self.assertEqual(r["status"], "proved")
        moved = "Intro.\n\n- M: a\n"                                   # a paragraph added above: still the same list
        r = prove("- M: a\n- M: a\n", "Remove duplicate entries", lambda t: {"exact": t == moved}, lambda *a: moved, attempts=1)
        self.assertEqual(r["status"], "proved")

    def test_a_trial_that_would_merge_two_lines_is_not_built(self):
        with self.assertRaises(debugger_fix._Unjudged):                  # a blank line put back after a bare CR is a CRLF
            debugger_fix._assemble(["a\r\n", "\n"], ["a\r"], [(0, 1, 0, 1), (1, 2, 1, 1)], {0})
        r = prove("a\r\n\n", "x", lambda t: {"bare": not t.startswith("a\r\n")}, lambda *a: "a\r")
        self.assertEqual(r["status"], "inconclusive")
        self.assertIn("merge", r["reason"])

    def test_a_moved_line_in_a_long_page_is_two_changes(self):
        lines = [f"line {n}\n" for n in range(2_001)]
        doc, moved = "".join(lines), "".join(lines[1:] + lines[:1])
        self.assertLessEqual(len(debugger_fix._line_changes(lines, lines[1:] + lines[:1])), 2)
        r = prove(doc, "Move the first line to the end", lambda t: {"moved": t == moved}, lambda *a: moved, attempts=1)
        self.assertEqual(r["status"], "proved")

    def test_each_proposal_has_its_own_trial_runs(self):
        doc = "- [x](a) one\n- [x](a) two\nz0\n"
        proposal = "- [x](a) one\nz1\n"
        saved, debugger_fix.MAX_TRIAL_RUNS = debugger_fix.MAX_TRIAL_RUNS, 3
        try:
            r = prove(doc, "Remove duplicate entries", lambda t: {"one": t.count("[x]") == 1}, lambda *a: proposal)
        finally:
            debugger_fix.MAX_TRIAL_RUNS = saved
        self.assertEqual(r["status"], "unproved", r.get("reason"))
        self.assertEqual(len(r["attempts"]), 2)

    def test_a_changed_check_is_not_run_again_before_the_writer(self):
        calls = []

        def check(t):
            calls.append(1)
            return {"id": False} if len(calls) <= 3 else {"other": False}
        never = lambda *a: self.fail("the writer must not be asked")  # noqa: E731
        r = repair("Use old-id.\n", "replace old-id with new-id", check, never)
        self.assertEqual((r["status"], len(calls)), ("inconclusive", 4))

    def test_a_test_name_with_its_own_idea_of_str_is_still_a_plain_name(self):
        class Sneaky(str):
            def __str__(self):
                return debugger_fix.Note("x")
        told = []

        def write(d, i, feedback):
            told.append(feedback)
            return "b" if feedback is None else None
        prove("a", "x", lambda t: {Sneaky("id"): t == "zzz"}, write)
        self.assertEqual([(type(f), f) for f in told[1]], [(str, "id")])


class FourthReview(unittest.TestCase):
    """Fourth pass by the same reviewer (9 Dec 2026): list identity when a whole list goes, line endings in entries, a
    move that reads as many edits, a block too large to match, and a test name that breaks validation."""

    issue = "Remove duplicate entries"

    def test_a_deleted_list_does_not_pass_its_identity_to_the_next_one(self):
        doc, proposal = "- M: a\n- M: b\nH\n- M: c\n", "H\n- M: c\n"
        r = prove(doc, self.issue, lambda t: {"exact": t == proposal}, lambda *a: proposal, attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertEqual(r["attempts"][0]["reason"], "keep one of the entries that share a label")

    def test_a_list_keeps_its_survivor_when_another_list_goes(self):
        doc, proposal = "- M: x\nH\n- M: a\n- M: b\n", "H\n- M: a\n"
        r = prove(doc, self.issue, lambda t: {"exact": t == proposal}, lambda *a: proposal, attempts=1)
        self.assertEqual(r["status"], "proved")

    def test_entries_that_differ_only_in_their_line_ending_are_the_same_entry(self):
        r = prove("- M: a\n- M: a", self.issue, lambda t: {"one": len(t.splitlines()) == 1}, lambda *a: "- M: a\n", attempts=1)
        self.assertEqual(r["status"], "proved")

    def test_a_removed_entry_is_tried_as_a_line_of_its_own(self):
        # the removed entry had no line ending; in the survivor's place it must not be glued onto the next line
        doc, proposal = "- M: a\n- Q: z\n- M: b", "- M: a\n- Q: z\n"
        r = prove(doc, self.issue, lambda t: {"two": len(t.splitlines()) == 2}, lambda *a: proposal, attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertEqual(r["attempts"][0]["reason"], "the check accepts different descriptions for the same entry")

    def test_a_moved_line_among_repeated_runs_is_not_sixty_one_edits(self):
        runs = [1] + [2] * 59 + [1_882]
        lines = [f"run {n}\n" for n, size in enumerate(runs) for _ in range(size)]
        moved = lines[1:] + lines[:1]
        self.assertEqual(sum(x != y for x, y in zip(lines, moved)), 61)
        self.assertLessEqual(len(debugger_fix._line_changes(lines, moved)), 2)

    def test_a_block_too_large_to_match_is_not_called_nothing_alike(self):
        doc, proposal = "ab\n" * 20, "ac\n" * 21
        r = prove(doc, "x", lambda t: {"exact": t == proposal}, lambda *a: proposal, attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertIn("could not be matched one to one", r["attempts"][0]["reason"])
        self.assertNotIn("nothing alike", r["attempts"][0]["reason"])

    def test_reading_the_result_cannot_crash_the_proof(self):
        class Bad(str):
            def strip(self, *a):
                raise ValueError("no")
        r = prove("a", "x", lambda t: {Bad("id"): False}, lambda *a: None)     # read with str's own method: a plain "id"
        self.assertEqual((r["status"], [type(k) for k in r["runs"][0]["tests"]]), ("unproved", [str]))

        class Items(dict):
            def items(self):
                raise RuntimeError("no")
        never = lambda *a: self.fail("the writer must not run")  # noqa: E731
        r = prove("a", "x", lambda t: Items(id=False), never)
        self.assertEqual((r["status"], r["runs"]), ("inconclusive", [{"error": "RuntimeError"}]))


class FifthReview(unittest.TestCase):
    """Fifth pass by the same reviewer (9 Dec 2026): the three cases it asked to see as public assertions."""

    A, B, Q = "- M: a\n", "- M: b\n", "- q\n"

    def test_the_text_that_comes_back_is_trimmed_against_its_own_difference(self):
        # undoing "a" -> "a\r" writes a "\n" where the proposal had "\r", so the text changed without the added line
        # ever being tried against it; the returned text is diffed and trimmed again until nothing comes off
        r = prove("a", "x", lambda t: {"ok": len(t) > 1}, lambda *a: "a\rx")
        self.assertEqual((r["status"], r["candidate"]), ("proved", "a\n"))

    def test_an_entry_the_diff_reads_as_added_is_still_a_survivor_to_try(self):
        doc, proposal = self.A + self.Q + self.A + self.B, self.A + self.A + self.Q
        accepted = {proposal, self.B + self.A + self.Q}
        r = prove(doc, "Remove duplicate entries", lambda t: {"ok": t in accepted}, lambda *a: proposal, attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertEqual(r["attempts"][0]["reason"], "the check accepts different descriptions for the same entry")

    def test_a_survivor_that_moved_within_its_list_is_found(self):
        doc, proposal = self.Q + self.A + self.B, self.A + self.Q
        r = prove(doc, "Remove duplicate entries", lambda t: {"exact": t == proposal}, lambda *a: proposal, attempts=1)
        self.assertEqual((r["status"], r["candidate"]), ("proved", proposal))


class SixthReview(unittest.TestCase):
    """Sixth pass (9 Dec 2026): the trimming promise held; two cases were left in the duplicate-entry guard."""

    A, B, C = "- M: a\n", "- M: b\n", "- M: c\n"
    issue = "Remove duplicate entries"

    def test_an_entry_from_another_list_does_not_stand_in_for_a_removed_one(self):
        # two lists merge: the C that stays came from the other list, so B was removed and must be tried
        doc, proposal = self.A + self.B + "H\n" + self.C, self.A + self.C
        accepted = {proposal, self.B + self.C}
        r = prove(doc, self.issue, lambda t: {"ok": t in accepted}, lambda *a: proposal, attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertEqual(r["attempts"][0]["reason"], "the check accepts different descriptions for the same entry")

    def test_the_only_list_with_that_label_is_the_same_list(self):
        # the diff matches the blank line, so neither entry has a place in the proposal; there is still only one list
        doc, proposal = "\n" + self.A + self.B, self.A + "\n"
        r = prove(doc, self.issue, lambda t: {"ok": t == proposal}, lambda *a: proposal, attempts=1)
        self.assertEqual((r["status"], r["candidate"]), ("proved", proposal))

    def test_an_identical_copy_that_stays_needs_no_trial(self):
        runs = []
        r = prove(self.A + self.A + self.B, self.issue, lambda t: runs.append(t) or {"two": len(t.splitlines()) == 2},
                  lambda *a: self.A + self.B, attempts=1)
        self.assertEqual(r["status"], "proved")
        self.assertNotIn(self.A + self.A, runs, "the removed entry has a copy that stays: nothing is tried in B's place")


class SeventhReview(unittest.TestCase):
    """Seventh pass (9 Dec 2026): nothing against the proof steps; three more cases in the duplicate-entry guard. The
    two that certified a removal are closed here. The third, a correct edit refused when a survivor moves next to a
    blank line in a page with two lists carrying the label, is a known limit: the guard may refuse, it must not
    certify."""

    A, B, C, H, Q = "- M: a\n", "- M: b\n", "- M: c\n", "H\n", "- Q: c\n"
    issue = "Remove duplicate entries"

    def test_an_entry_turned_into_plain_text_is_a_removed_entry(self):
        doc, proposal = self.A + self.B, self.A + self.H
        accepted = {proposal, self.B + self.H}
        r = prove(doc, self.issue, lambda t: {"ok": t in accepted}, lambda *a: proposal, attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertEqual(r["attempts"][0]["reason"], "the check accepts different descriptions for the same entry")

    def test_a_list_that_came_from_another_list_is_not_the_deleted_one(self):
        doc, proposal = self.A + self.B + self.H + self.Q, self.H + self.C
        accepted = {proposal, self.A + self.B + self.H + self.C}
        r = prove(doc, self.issue, lambda t: {"ok": t in accepted}, lambda *a: proposal, attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertEqual(r["attempts"][0]["reason"], "keep one of the entries that share a label")


class EighthReview(unittest.TestCase):
    """Eighth pass (9 Dec 2026): no false proof found in the proof path itself; these were in the side guards."""

    A, B, C, H = "- M: a\n", "- M: b\n", "- M: c\n", "H\n"
    issue = "Remove duplicate entries"
    none_left = "keep one of the entries that share a label"

    def test_a_list_beyond_a_heading_that_stayed_is_not_the_deleted_list(self):
        doc, proposal = self.A + self.B + self.H, self.H + self.C
        accepted = {proposal, self.A + self.B + self.H + self.C}
        r = prove(doc, self.issue, lambda t: {"ok": t in accepted}, lambda *a: proposal, attempts=1)
        self.assertEqual((r["status"], r["attempts"][0]["reason"]), ("unproved", self.none_left))

    def test_a_heading_indented_by_a_space_still_ends_a_list(self):
        heading = " # H\n"
        doc, proposal = self.A + self.B + heading + self.C, heading + self.C
        r = prove(doc, self.issue, lambda t: {"ok": t == proposal}, lambda *a: proposal, attempts=1)
        self.assertEqual((r["status"], r["attempts"][0]["reason"]), ("unproved", self.none_left))
        nested = "- M: a\n  # not a heading here\n- M: a\n"            # deeper indentation continues the entry
        r = prove(nested, self.issue, lambda t: {"one": t.count("- M:") == 1}, lambda *a: "- M: a\n  # not a heading here\n", attempts=1)
        self.assertEqual(r["status"], "proved")

    def test_a_quoted_yaml_key_is_still_a_field_whose_value_must_stay(self):
        doc = "---\n'x': a: b\n---\n"
        changed, quoted = "---\n'x': c\n---\n", "---\n'x': 'a: b'\n---\n"
        check = lambda t: {"ok": t in (changed, quoted)}  # noqa: E731
        r = prove(doc, "Fix malformed YAML syntax", check, lambda *a: changed, attempts=1)
        self.assertEqual(r["status"], "unproved")
        self.assertEqual(r["attempts"][0]["reason"], "preserve the original YAML field value when repairing its quoting")
        r = prove(doc, "Fix malformed YAML syntax", check, lambda *a: quoted, attempts=1)
        self.assertEqual(r["status"], "proved")


class NinthReview(unittest.TestCase):
    """Ninth pass (9 Dec 2026), judged against the README as the contract: no broken promise for built-in strings and
    an ordinary writer; these two came from objects that only look like them."""

    def test_a_proposal_is_read_as_plain_text_whatever_its_type_says(self):
        class Text(str):
            def splitlines(self, keepends=False):
                return [s for s in super().splitlines(keepends) if s.strip()]
        r = prove("", "Edit text", lambda t: {"ok": t in ("\n", "\n\n")}, lambda *a: Text("\n\n"), attempts=1)
        self.assertEqual((r["status"], r["candidate"], type(r["candidate"])), ("proved", "\n", str))
        r = prove(Text("a\n\n"), "x", lambda t: {"ok": t == "b\n\n"}, lambda *a: "b\n\n", attempts=1)
        self.assertEqual((r["status"], r["lines"]), ("proved", [1]))

    def test_the_check_is_handed_the_original_it_was_given(self):
        # tenth pass: reading the document as plain text must not put a copy in front of the check
        class Text(str):
            pass
        never = lambda *a: self.fail("the writer must not run: the original passes")  # noqa: E731
        r = prove(Text(""), "Edit text", lambda t: {"ok": type(t) is Text or t == "x"}, never, attempts=1)
        self.assertEqual(r["status"], "already passing")

    def test_a_proved_edit_always_changes_the_text(self):
        # eleventh pass: a trace said this came back proved with no change. Run, it does not: undoing the only change
        # gives the original text, which is never tried again, so the added line stays. Pinned here.
        class Text(str):
            pass
        r = prove(Text(""), "Edit text", lambda t: {"ok": type(t) is str}, lambda *a: "x", attempts=1)
        self.assertEqual((r["status"], r["candidate"], r["lines"], r["trimmed"]), ("proved", "x", [1], []))

    def test_a_writer_is_asked_whatever_its_truth_value(self):
        calls = []

        class Writer:
            def __bool__(self):
                return False

            def __call__(self, document, issue, feedback):
                calls.append(feedback)
                return "x"
        self.assertIsNone(debugger_fix.propose("", "Edit text"))
        r = repair("", "Edit text", lambda t: {"ok": t == "x"}, Writer(), attempts=1)
        self.assertEqual((r["status"], r["proposer"], calls), ("proved", "writer", [None]))


if __name__ == "__main__":
    unittest.main()
