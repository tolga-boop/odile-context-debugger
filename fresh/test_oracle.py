import json
import unittest

try:
    from .oracle import edit_variants, match_edit, parse_suite
except ImportError:
    from oracle import edit_variants, match_edit, parse_suite


class OracleTest(unittest.TestCase):
    def setUp(self):
        self.case = dict(old="a + b", choices=[dict(id="0", text=""),dict(id="1", text="a - b")],
                         source_path="module.py",reference="1")
        self.source = "return a + b\n"

    def test_equivalent_substring_and_unassessed(self):
        def match(path,old,new):
            return match_edit(self.case,self.source,json.dumps(dict(path=path,old=old,new=new)))
        self.assertEqual(match("module.py"," + "," - "),{"choice":"1","classification":"matched"})
        self.assertIsNone(match("module.py"," + "," * ")["choice"])
        self.assertEqual(match("module.py"," + "," * ")["classification"],"unassessed")
        self.assertEqual(match("../else.py","a","b")["classification"],"wrong_path")
        self.assertEqual(match("module.py","typo","b")["classification"],"old_text_not_unique_or_absent")
        self.assertEqual(match("module.py"," + "," + ")["classification"],"no_op")
        self.assertEqual(match_edit(self.case,self.source,"word")["classification"],"malformed")
        self.assertEqual(match_edit(self.case,self.source,"UNKNOWN")["classification"],"abstained")

    def test_duplicate_edit_rejected(self):
        self.case["choices"].append(dict(id="2",text="a - b"))
        with self.assertRaises(ValueError):
            edit_variants(self.case,self.source)

    def test_multiple_failing_subcases_count_once_by_test_id(self):
        log = ("test_target (m.T) ... \n"
               "FAIL: test_target (m.T) (value=1)\n"
               "FAIL: test_target (m.T) (value=2)\n"
               "Ran 1 test in 0.001s\nFAILED (failures=2)\n")
        result = parse_suite(log,1,"m.T.test_target")
        self.assertEqual(result["failed_tests"],["m.T.test_target"])
        self.assertFalse(result["target_passed"])

    def test_regression_is_distinct_from_target(self):
        log = ("test_bug (app.Tests) ... ok\ntest_other (app.Tests) ... FAIL\n"
               "FAIL: test_other (app.Tests)\nRan 2 tests in 0.001s\nFAILED (failures=1)\n")
        result = parse_suite(log,1,"app.Tests.test_bug")
        self.assertTrue(result["target_passed"])
        self.assertEqual(result["other_failed_tests"],["app.Tests.test_other"])
        for wrong in [log.replace("failures=1","failures=2"), log.replace("test_bug","unused"), "OK"]:
            with self.assertRaises(ValueError):
                parse_suite(wrong,1,"app.Tests.test_bug")


if __name__ == "__main__":
    unittest.main()
