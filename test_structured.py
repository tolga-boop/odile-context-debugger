"""Counterexamples for trimming patches to structured-input transforms."""
import json
import unittest

from debugger_fix import repair
from generated_checks import generate

# 13 Dec 2026: a generated check runs the document as code, so repair() keeps a proposal whole by default.
# The tests below that are about the reduction itself ask for it with trim=True.


class StructuredChecks(unittest.TestCase):
    def test_keep_the_nonempty_tail_without_keeping_an_unrelated_edit(self):
        before = "def scan(text):\n    rest = eat(text)\n    return rest\nlimit = 4\n"
        fixed = before.replace("rest = eat(text)", "rest = eat(text).strip()").replace("return rest", "return rest or None")
        def render(code, raw, options):
            text, stop = json.loads(raw)
            rest = text.split(":", stop)[-1]
            if ".strip()" not in code:
                return "legacy"
            return rest if "or None" in code and rest else "empty"

        check = generate(before, '["abc:",1]', 'empty', render)
        result = repair(before, "Suppress empty remainder", check, lambda *_: fixed.replace("limit = 4", "limit = 7"), trim=True)
        self.assertEqual(result.get('candidate'), fixed)
        self.assertTrue(any(json.loads(p.source)[0].startswith("abc:") and len(json.loads(p.source)[0])>4
                            for p in check.trim_probes))

    def test_full_patch_protects_the_paired_mode_even_when_it_fixed_an_old_error(self):
        old = 'start = 0\nend = 0\nflag = False\n'
        fixed = 'start = 1\nend = 2\nflag = False\n'
        def render(code, raw, options):
            mode = json.loads(raw)['direction']
            field = 'start' if mode == 'first' else 'end'
            return code.split(field+' = ')[1][0]
        check = generate(old, '{"direction":"first","values":[1,2,3]}', "1", render)
        r = repair(old, "Repair both directions", check, lambda *_: fixed.replace('False','True'), trim=True)
        self.assertEqual(r.get('candidate'), fixed)

    def test_no_duplicate_parsed_values_and_no_unstable_or_invalid_samples(self):
        counts = {}
        def render(code, raw, options):
            counts[raw] = counts.get(raw, 0) + 1
            values, n, descending = json.loads(raw)
            if n == 1:
                return None
            if n == 3:
                return str(counts[raw])
            return 'abc'
        source = '  [[4, 8], 2, false] '
        check=generate('v = 0',source,'fixed',render)
        samples=[json.loads(p.source) for p in (*check.probes,*check.trim_probes)]
        self.assertNotIn(json.loads(source), samples)
        self.assertEqual(len(samples),len({json.dumps(v) for v in samples}))
        self.assertLessEqual(len(samples),8)
        self.assertTrue(any(v[2] for v in samples))
        self.assertTrue(any(v[0]!=[4,8] for v in samples))
        self.assertTrue(all(v[1] not in (1, 3) for v in samples))

    def test_passing_source_does_not_generate_trials(self):
        calls=[]
        def render(code,raw,opts):
            calls.append(raw)
            return 'yes'
        self.assertFalse(generate('v=0','[1,2]','yes',render).trim_probes)
        self.assertEqual(calls,['[1,2]']*2)

    def test_unstable_proposal_does_not_certify_a_trim(self):
        seen = []
        def render(doc, raw, opts):
            if doc == 'answer = 0':
                return 'no'
            if raw == '[true]':
                return 'yes'
            seen.append(raw)
            return str(len(seen))
        check = generate('answer = 0', '[true]', 'yes', render)
        result = repair('answer = 0', 'fix', check, lambda *_: 'answer = 1', trim=True)
        self.assertEqual(result['status'], 'inconclusive')

    def test_public_preservation_examples_survive_and_do_not_get_generated_twice(self):
        def render(doc, raw, opts):
            return 'old' if doc == 'old' or json.loads(raw) != [True] else 'new'
        check = generate('old', '[true]', 'new', render, preserve=['[ false ]'])
        self.assertEqual(len(check.probes), 1)
        self.assertEqual(check.trim_probes, ())

    def test_fingerprint_change_in_one_valid_variant_forbids_the_trim(self):
        def render(doc, raw, opts):
            n = json.loads(raw)[0]
            if 'a = 1' not in doc:
                return 'old'
            if n == 5:
                return 'fixed'
            return 'also fixed' if 'b = 2' in doc else 'different bug'
        old = 'a = 0\nb = 0\n'
        fixed = 'a = 1\nb = 2\n'
        check = generate(old, '[5]', 'fixed', render)
        self.assertEqual(repair(old, 'fix', check, lambda *_: fixed).get('candidate'), fixed)
