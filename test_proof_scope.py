"""Regression checks for green syntax tests that also accept different content."""
import unittest

from debugger_fix import prove


def verdict(doc, issue, after, check):
    return prove(doc, issue, lambda text: {"reported symptom": check(text)}, lambda *_: after, attempts=1)["status"]


class ProofScope(unittest.TestCase):
    def test_format_repair_cannot_add_a_command_argument(self):
        doc = "Attach `tool logs"
        self.assertEqual(verdict(doc, "inline code formatting", doc + " OUT`", lambda s: s.count("`") == 2), "unproved")

    def test_ambiguous_alternatives_need_a_distinguishing_check(self):
        doc = "`run`<n>` (`-a`|<x>)"
        fixed = doc.replace("|<", "|`<")
        self.assertEqual(verdict(doc, "code formatting", fixed, lambda s: s.count("`") % 2 == 0), "unproved")
        self.assertEqual(verdict(doc, "code formatting", fixed, lambda s: "|`<x>" in s), "proved")

    def test_duplicate_link_descriptions_require_a_distinguishing_check(self):
        a, b = "- [Via](/via) Blue.\n", "- [Via](/via) Green.\n"
        count = lambda s: s.count("[Via]") == 1
        self.assertEqual(verdict(a+b, "listed twice", a, count), "unproved")
        self.assertEqual(verdict(a+a, "listed twice", a, count), "proved")
        self.assertEqual(verdict(a+b, "listed twice", a, lambda s: count(s) and "Blue." in s), "proved")
        self.assertEqual(verdict(a+b, "listed twice", "", lambda s: s.count("[Via]") <= 1), "unproved")

    def test_parse_fix_preserves_the_scalar(self):
        doc = "---\ndescription: Moods: here\n---\n"
        changed = doc.replace("Moods: here", "Moods here")
        quoted = doc.replace("Moods: here", "'Moods: here'")
        check = lambda text: text != doc
        self.assertEqual(verdict(doc, "YAML fails to parse", changed, check), "unproved")
        self.assertEqual(verdict(doc, "YAML fails to parse", quoted, check), "proved")
