import json
import os
from pathlib import Path
import unittest

from django_case import CONDITION, DjangoCase, SOURCE

AUDIT = Path(os.environ.get("ODILE_AUDIT_DIR", Path.home() / "Developer/odile-model/retrieval-audit-03dec"))


@unittest.skipUnless((AUDIT / "10880.json").is_file(), "local Django archive required")
class GraderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = DjangoCase(AUDIT)

    def test_baselines_and_real_model_regression(self):
        baseline = self.case.control("unedited")
        reference = self.case.control("reference")
        answer = json.loads(Path(__file__).with_name("fixture.json").read_text())["prior_answer"]
        candidate = self.case.grade(answer)
        for verdict in (baseline, reference, candidate):
            self.assertEqual(verdict["suite_total"], 66)
        self.assertEqual(baseline["failed_tests"], ["test_count_distinct_expression"])
        self.assertEqual(reference["status"], "clean")
        self.assertEqual(candidate["status"], "regression")
        self.assertTrue(candidate["target_passed"])
        self.assertEqual(candidate["failed_tests"], ["test_count_star"])

    def test_missing_edit_and_out_of_scope_are_distinct(self):
        self.assertEqual(self.case.grade("UNKNOWN")["status"], "no_edit")
        for path, old, new, expected in [
            ("../outside", CONDITION, "ignored", "error"),
            (SOURCE, "invented line", "ignored", "no_edit"),
            (SOURCE, CONDITION, "pass", "error"),
        ]:
            with self.subTest(path=path, old=old):
                result = self.case.grade(json.dumps(dict(path=path, old=old, new=new)))
                self.assertEqual(result["status"], expected)
                self.assertIsNone(result["target_passed"])
                self.assertIsNone(result["suite_total"])

    def test_candidate_equivalent_to_upstream(self):
        edit = dict(path=SOURCE, old=CONDITION, new=CONDITION.replace("DISTINCT'", "DISTINCT '"))
        self.assertEqual(self.case.grade(json.dumps(edit))["status"], "clean")


if __name__ == "__main__":
    unittest.main()
