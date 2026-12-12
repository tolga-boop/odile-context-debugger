"""Guarded Python repair. No generated code is executed in these tests."""
import unittest

from repair_guard import guarded_repair, malformed_comparison, whole_functions

OLD = "def price(x):\n    return x\n"
FIX = "def price(x):\n    return x + 1\n"
OTHER = FIX.replace("x + 1","1 + x")


def check(d):
    return {"reported": "+ 1" in d or "1 +" in d}


def suite(d):
    return {"existing": "pass", "optional": "skip"}


class GuardTests(unittest.TestCase):
    def test_complete_definitions(self):
        base = "class A:\n    @classmethod\n    def f(cls):\n        return 1\n"
        proposed = base.replace("1", "2").replace("@classmethod", "@other")
        self.assertFalse(whole_functions(base, proposed, base.replace("1", "2")))
        self.assertFalse(whole_functions(base, proposed, "class A: pass"))
        self.assertFalse(whole_functions(base, proposed, "class A("))
        self.assertTrue(whole_functions(base, proposed, base))
        self.assertTrue(whole_functions(base, proposed, proposed))

    def test_no_partial_function_but_remove_unrelated_change(self):
        before = OLD + "\ndef log():\n    return 3\n"
        proposal = before.replace("    return x", "    if x is None:\n        return 0\n    return x + 1").replace("return 3", "return 4")
        result = guarded_repair(before, "handle values", check, lambda *_:proposal, suite)
        self.assertEqual(result["status"], "proved")
        self.assertEqual(result["candidate"], proposal.replace("return 4","return 3"))

    def test_try_reverting_an_entire_unrelated_function(self):
        discount = "\ndef discount(n):\n    pct = 1\n    return n - pct\n"
        proposal = FIX + discount.replace("pct = 1", "pct = 100").replace("n - pct", "n * pct")
        r = guarded_repair(OLD + discount, "bug", check, lambda *_: proposal, suite)
        self.assertEqual(r["candidate"], FIX + discount)

    def test_retain_both_review_candidates_without_approving_either(self):
        def write(d, issue, feedback):
            return FIX if feedback is None else OTHER
        r = guarded_repair(OLD, "bug", check, write, lambda d: {"legacy": d != OTHER},
                           diagnose=lambda d: [{"missing":"mode"}] if d == FIX else [])
        self.assertEqual(r["status"], "review")
        self.assertEqual(r["review_candidates"], [FIX, OTHER])
        self.assertNotIn("candidate", r)

    def test_no_edits_on_control(self):
        def forbidden(*args):
            raise AssertionError("unnecessary invocation")
        result = guarded_repair(FIX, "bug", check, forbidden, forbidden)
        self.assertEqual(result["status"], "already passing")
        self.assertNotIn("candidate", result)

    def test_two_conflicts_stay_out_of_approved_path(self):
        result = guarded_repair(OLD, "bug", check, lambda *_: FIX, lambda d: {"prior": d == OLD})
        self.assertEqual(result["status"], "review")
        self.assertNotIn("candidate", result)
        self.assertEqual(result["review_candidate"], FIX)
        self.assertEqual(result["attempts"][0]["lost"], ["prior"])

    def test_retry(self):
        def write(d,i,feedback):
            if feedback is None:
                return FIX
            self.assertEqual(feedback["lost"], ["old"])
            return OTHER
        result = guarded_repair(OLD, "bug", check, write, lambda d: {"old": d != FIX})
        self.assertEqual(result["candidate"], OTHER)
        self.assertEqual(len(result["attempts"]), 2)

    def test_suite_must_be_reliable(self):
        for bad in ({}, {"a":"pass","b":"skip"}, {"a":True}, {"a":"skip"}, {"a":"invalid"}, {"a":1}):
            with self.subTest(bad=bad):
                r = guarded_repair(OLD, "bug", check, lambda *_: FIX, lambda d: {"a":"pass","b":"pass"} if d==OLD else bad)
                self.assertNotIn("candidate",r)
        def crash(d):
            raise TimeoutError()
        for func in (crash, lambda d: {"a":"skip"}, lambda d: {"a":"fail"}):
            self.assertEqual(guarded_repair(OLD,"bug",check,lambda *_: FIX,func)["status"], "inconclusive")

    def test_unchanged_candidate_cannot_reverse_its_own_failure(self):
        answers = iter([False, False, True, True])
        r = guarded_repair(OLD, "bug", check, lambda *_: FIX,
                           lambda d: {"prior": d == OLD or next(answers)})
        self.assertEqual(r["status"], "inconclusive")
        decisions = iter([[{"missing":1}], [{"missing":1}], [], []])
        r = guarded_repair(OLD, "bug", check, lambda *_: FIX, suite,
                           diagnose=lambda d: next(decisions))
        self.assertEqual(r["status"], "inconclusive")
        complaint = iter([False, True, True])
        r = guarded_repair(OLD, "bug", lambda d: {"reported": d != OLD and next(complaint)},
                           lambda *_: FIX, suite)
        self.assertEqual(r["status"], "inconclusive")

    def test_duplicate_parameters_are_not_valid_python(self):
        proposal = FIX.replace("price(x)", "price(x, x)")
        r = guarded_repair(OLD, "bug", check, lambda *_: proposal, suite)
        self.assertNotIn("candidate", r)

    def test_reduction_cannot_reintroduce_a_sibling_crash(self):
        before = OLD + "\ndef sibling():\n    return 0\n"
        proposal = FIX + "\ndef sibling():\n    return 1\n"
        def observe(text):
            # Only observe whether a real output was produced. No expected value supplied.
            return {"sibling": "" if "return 1" in text else None}
        result = guarded_repair(before, "bug", check, lambda *_: proposal, suite, observe=observe)
        self.assertEqual(result["candidate"], proposal)

    def test_unrelated_output_changes_do_not_block_reduction(self):
        before = OLD + "\ndef sibling():\n    return 0\n"
        proposal = FIX + "\ndef sibling():\n    return 1\n"
        result = guarded_repair(before, "bug", check, lambda *_: proposal, suite,
                                observe=lambda text: {"sibling": text[-2]})
        self.assertEqual(result["candidate"], before.replace("return x", "return x + 1"))

    def test_observation_failure_cannot_grant_approval(self):
        for invalid in ({}, {"neighbor":0}, {"other":"output"}):
            result = guarded_repair(OLD, "bug", check, lambda *_: FIX, suite,
                                    observe=lambda text: {"neighbor": None} if text == OLD else invalid)
            self.assertEqual(result["status"], "inconclusive")

    def test_unstable_candidate(self):
        answers = iter([True,False])
        r = guarded_repair(OLD,"bug",check,lambda *_:FIX,lambda d: {"a":d==OLD or next(answers)})
        self.assertEqual(r["status"],"inconclusive")

    def test_sibling_checks_and_feedback(self):
        def compare(d,src,op):
            self.assertEqual(src, "[[]]")
            if op=="eq": return "false"
            if d==OTHER: return "true" if op=="ne" else "raises TypeError"
            return "raises ValueError"
        extra = malformed_comparison("[[]]",compare)
        self.assertEqual(len(extra(FIX)),5)
        self.assertFalse(extra(OTHER))
        def write(d,i,feedback):
            if feedback is not None:
                self.assertEqual(feedback["conflicts"][0]["operation"],"ne")
                return OTHER
            return FIX
        r = guarded_repair(OLD,"bug",check,write,suite,diagnose=extra)
        self.assertEqual(r["candidate"],OTHER)

    def test_no_auto_approval_on_partial_fix(self):
        r = guarded_repair(OLD,"bug",check,lambda *_:FIX,suite,diagnose=lambda d:[{"missing":"other operator"}])
        self.assertEqual(r["status"],"review")
        self.assertNotIn("candidate",r)

    def test_stable_rerun_and_limits(self):
        with self.assertRaises(ValueError):
            guarded_repair(OLD,"bug",check,lambda *_: FIX,suite,attempts=3)
        r=guarded_repair(OLD,"bug",check,lambda *_:None,suite,attempts=1)
        self.assertEqual(r["status"],"unproved")
        self.assertEqual(len(r["attempts"]),1)
