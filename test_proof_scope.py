"""Regression checks for green syntax tests that also accept different content."""
import unittest

from debugger_fix import prove, repair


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


class PythonEditScope(unittest.TestCase):
    def test_generator_guard_survives_a_check_that_only_covers_positive_values(self):
        original = (
            "def labels(items):\n"
            "    return [\n"
            "        str(value)\n"
            "        for key, value in items\n"
            "        if key\n"
            "    ]\n"
            "limit = 40\n"
        )
        wanted = original.replace("str(value)", "key if value is True else str(value)").replace(
            "if key\n", "if key and value is not False\n"
        )
        proposed = wanted.replace("limit = 40", "limit = 50")
        check = lambda text: {"positive values": "key if value is True" in text}
        result = repair(original, "Show the name for enabled items", check, lambda *_: proposed)
        self.assertEqual(result["candidate"], wanted)
        self.assertEqual(result["trimmed"], [7])

    def test_parser_source_is_not_a_markdown_document(self):
        old = "def matches(opening, closing):\n    return closing >= opening\n"
        fixed = old.replace(">=", "==")
        result = prove(old, "Backticks of different lengths should not match", lambda s: {"spans": "==" in s}, lambda *_: fixed)
        self.assertEqual(result["candidate"], fixed)

    def test_unrelated_mapping_edit_is_still_trimmed(self):
        original = "options = {\n    'port': 80,\n    'retries': 2,\n}\n"
        fixed = original.replace("80", "443")
        candidate = fixed.replace("retries': 2", "retries': 3")
        check = lambda text: {"port": "443" in text}
        result = prove(original, "Correct the port", check, lambda *_: candidate)
        self.assertEqual(result["candidate"], fixed)
