import unittest
from copy import deepcopy

from report import pair_effects, recorded_choice, verify_result


def trials(fail=False):
    return [
        {
            "repeat": i,
            "result": {
                "suite_total": 2,
                "target_passed": not fail,
                "failed_tests": ["t.bug"] if fail else [],
            },
        }
        for i in (1, 2)
    ]


class InteractionTest(unittest.TestCase):
    def setUp(self):
        self.group = {"": trials(), "A": trials(), "B": trials(), "AB": trials(True)}

    def test_two_passages_together(self):
        result = pair_effects(self.group)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["masks"], ["", "A", "B", "AB"])
        self.assertEqual(result[0]["failed"], ["t.bug"])
        self.assertEqual(result[0]["scores"], [2, 2, 2, 1])

    def test_same_background(self):
        self.group = {"C" + k: v for k, v in self.group.items()}
        self.assertEqual(
            pair_effects(self.group, "CAB")[0]["masks"], ["C", "CA", "CB", "CAB"]
        )

    def test_no_joint_claim_from_missing_or_unsupported_evidence(self):
        for replacement in (
            trials(True),
            trials()[:1],
            [trials()[0]] * 2,
            [{"repeat": 1, "result": None}, trials()[1]],
            [trials()[0], trials(True)[1]],
        ):
            self.assertEqual(pair_effects({**self.group, "B": replacement}), [])
        bad = deepcopy(self.group)
        bad["AB"][0]["result"]["suite_total"] = 3
        self.assertEqual(pair_effects(bad), [])

    def test_suite_identity_and_recorded_result_must_agree(self):
        log = "test_bug (t) ... ok\ntest_other (t) ... ok\nRan 2 tests in 0.01s\nOK\n"
        result = {
            "target_passed": True,
            "failed_tests": [],
            "suite_total": 2,
            "exit_code": 0,
        }
        names = verify_result(log, result, "t.test_bug")
        self.assertEqual(names, {"t.test_bug", "t.test_other"})
        for bad in (
            log.replace("test_other", "test_unrelated"),
            log.replace("ok\nRan", "skipped 'why'\nRan"),
            log.replace("2 tests", "3 tests"),
        ):
            with self.assertRaises(ValueError):
                verify_result(bad, result, "t.test_bug", names)
        with self.assertRaises(ValueError):
            verify_result(
                log, {**result, "failed_tests": ["t.test_other"]}, "t.test_bug"
            )

    def test_adjacent_method_after_a_failed_subtest(self):
        log = (
            "test_bug (t) ... test_other (t) ... ok\n"
            "FAIL: test_bug (t) (value=2)\nRan 2 tests in 0.03s\nFAILED (failures=1)\n"
        )
        result = {
            "target_passed": False,
            "failed_tests": ["t.test_bug"],
            "suite_total": 2,
            "exit_code": 1,
        }
        self.assertEqual(
            verify_result(log, result, "t.test_bug"), {"t.test_bug", "t.test_other"}
        )

    def test_mislabeled_raw_choice_cannot_create_an_interaction(self):
        choices = {"1": "fail", "2": "pass"}
        self.assertEqual(
            recorded_choice({"answer": "2\n", "choice": "2"}, choices), "pass"
        )
        with self.assertRaises(ValueError):
            recorded_choice({"answer": "1", "choice": "2"}, choices)
