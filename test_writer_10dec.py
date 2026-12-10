"""The writer proposes; the proof decides (10 Dec 2026).

Measured on 14 link bugs already used in two blind sets (odile-blind-fresh-8dec/dev/c40-guess-alone, development
numbers): told to answer [] "if the right fix needs information that is not in the document", headless Claude made no
edit on 8 of the 14 broken pages and the loop spent 8 retries to reach 11 fixes; invited to give its best guess it
proposed on all 14 and 13 passed the team's test with no retry. Turning a guess down is prove()'s job."""

import json
import types
import unittest

from claude_writer import claude_writer


def _reply(text="[]"):
    return types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": text, "is_error": False}), stderr="")


class TheWriterProposes(unittest.TestCase):
    def sent(self, feedback=None):
        seen = []

        def run(cmd, **kw):
            seen.append(kw["input"])
            return _reply()

        claude_writer(run=run)("a page\n", "The link is dead.", feedback)
        return seen[0]

    def test_the_first_question_invites_a_best_guess(self):
        prompt = self.sent()
        self.assertIn("give your best guess", prompt)
        self.assertNotIn("or if the right fix needs information that is not in the document", prompt)

    def test_no_change_is_still_an_answer(self):
        self.assertIn("Reply [] only if no change is warranted.", self.sent())
        self.assertIsNone(claude_writer(run=lambda cmd, **kw: _reply())("a page\n", "x", None))

    def test_the_retry_asks_the_same_way(self):
        prompt = self.sent(["the link leads to a page that exists"])
        self.assertIn("give your best guess", prompt)
        self.assertIn("An earlier proposal still failed these tests: the link leads to a page that exists.", prompt)

    def test_a_guess_is_applied_like_any_other_edit(self):
        run = lambda cmd, **kw: _reply(json.dumps([{"old": "(old.md)", "new": "(new.md)"}]))  # noqa: E731
        self.assertEqual(claude_writer(run=run)("see [it](old.md)\n", "The link is dead.", None), "see [it](new.md)\n")


if __name__ == "__main__":
    unittest.main()
