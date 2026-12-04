import json
from pathlib import Path
import tempfile
import unittest

from grade_free import edit


class FreeEditTest(unittest.TestCase):
    def test_only_unique_changes_under_source_are_applicable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "django").mkdir()
            path = "django/value.py"
            (root / path).write_text("value = 1\nvalue = 2\n")

            def proposal(path, old, new):
                return edit(root, json.dumps(dict(path=path, old=old, new=new)))

            self.assertEqual(proposal(path, "value = 1", "value = 3"),
                             ("applied", path, "value = 3\nvalue = 2\n"))
            self.assertEqual(proposal(path, "value", "v")[0], "old_text_not_unique_or_absent")
            self.assertEqual(proposal("django/../tests/t.py", "x", "y")[0], "outside_source_or_missing_path")
            self.assertEqual(proposal(path, "value = 1", "value = 1")[0], "no_change")
            self.assertEqual(edit(root, "UNKNOWN")[0], "abstained")
