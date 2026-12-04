import unittest
from context_report import analyze


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.chunks = [{"id": "A"}]
        self.rows = [
            dict(ids=ids, repeat=n, status=status, answer=status, seconds=1,
                 failed_tests=failures, target_passed=bool(ids), suite_total=2)
            for n in (1, 2)
            for ids, status, failures in [([], "no_edit", []), (["A"], "regression", ["old_test"])]
        ]

    def test_failed_edit_does_not_count_as_a_repair(self):
        result = analyze(self.chunks, self.rows)
        self.assertIn("regression: old_test", result)
        self.assertIn("no observed subset", result)
        self.assertIn("subset(s): A", result)

    def test_partial_or_duplicate_run_rejected(self):
        for rows in (self.rows[:-1], self.rows + self.rows[:1]):
            with self.assertRaises(ValueError):
                analyze(self.chunks, rows)

    def test_inconsistent_repeats_have_no_minimal_claim(self):
        self.rows[-1].update(status="clean", failed_tests=[])
        self.assertIn("full result is inconclusive", analyze(self.chunks, self.rows))
