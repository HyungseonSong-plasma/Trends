import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from execution import assess, execute, outcome
from versioning import canonical, digest, snapshot


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / 'target'
        self.spec = self.root / 'spec'
        self.output = self.root / 'run'
        self.target.mkdir()
        self.spec.mkdir()
        (self.spec / 'design.json').write_text('{}')
        self.write('    def test_ok(self): self.assertEqual(1, 1)')

    def write(self, body):
        (self.target / 'test_example.py').write_text('import unittest\nclass Example(unittest.TestCase):\n' + body + '\n')

    def run_suite(self, **kwargs):
        return execute(self.target, self.spec, self.output, 'discover', ['.'], trusted=True, **kwargs)

    def validity(self, sha=None):
        return assess(self.output, self.target, self.spec, sha)

    def test_pass_and_immutability(self):
        before = snapshot(self.target)
        record, sha = self.run_suite()
        self.assertEqual(record['execution_status'], 'PASS')
        self.assertEqual(record['counts']['tests'], 1)
        self.assertEqual(snapshot(self.target), before)
        self.assertEqual(self.validity(sha)['validity'], 'VALID')
        self.assertEqual(self.validity(sha)['impact'], 'REUSE_SCOPED_RESULT')
        self.assertEqual(self.validity()['validity'], 'UNKNOWN')
        with self.assertRaises(FileExistsError): self.run_suite()
        self.assertEqual(self.validity(sha)['validity'], 'VALID')

    def test_failure_not_erased(self):
        self.write('    def test_fail(self): self.assertEqual(1, 2)')
        record, sha = self.run_suite()
        self.assertEqual(record['execution_status'], 'FAIL')
        self.assertEqual(self.validity(sha)['impact'], 'REVIEW_OR_RERUN')
        self.write('    def test_fixed(self): pass')
        r = self.validity(sha)
        self.assertEqual((r['validity'], r['execution_status'], r['impact']), ('STALE', 'FAIL', 'RERUN_ALL'))

    def test_error(self):
        self.write('    def test_error(self): raise RuntimeError("broken")')
        record, sha = self.run_suite()
        self.assertEqual(record['execution_status'], 'ERROR')
        self.assertEqual(record['counts']['errors'], 1)
        self.assertEqual(self.validity(sha)['validity'], 'VALID')

    def test_all_skipped(self):
        self.write('    @unittest.skip("unavailable")\n    def test_skip(self): pass')
        record, _ = self.run_suite()
        self.assertEqual(record['execution_status'], 'BLOCKED')

    def test_empty_suite(self):
        self.write('    def helper(self): pass')
        record, _ = self.run_suite()
        self.assertEqual(record['execution_status'], 'BLOCKED')

    def test_timeout(self):
        self.write('    def test_sleep(self):\n        import time; time.sleep(4)')
        record, sha = self.run_suite(timeout=.2)
        self.assertEqual((record['execution_status'], record['error']), ('ERROR', 'TIMEOUT'))
        self.assertEqual(self.validity(sha)['execution_status'], 'ERROR')

    def test_stale_target(self):
        _, sha = self.run_suite()
        self.write('    def test_ok(self): self.assertEqual(2, 2)')
        (self.target / 'new').write_text('new')
        r = self.validity(sha)
        self.assertEqual(r['validity'], 'STALE')
        self.assertEqual(r['changes']['target'], {'added': ['new'], 'removed': [], 'changed': ['test_example.py']})

    def test_stale_spec(self):
        _, sha = self.run_suite()
        (self.spec / 'design.json').unlink()
        r = self.validity(sha)
        self.assertEqual(r['validity'], 'STALE')
        self.assertEqual(r['changes']['spec']['removed'], ['design.json'])

    def test_environment_change(self):
        _, sha = self.run_suite()
        with patch.dict('os.environ', {'PATH': '/different'}):
            r = self.validity(sha)
        self.assertEqual(r['validity'], 'STALE')
        self.assertTrue(r['changes']['environment'])

    def test_missing_inputs(self):
        _, sha = self.run_suite()
        self.spec.rename(self.root / 'missing')
        self.assertEqual(self.validity(sha)['validity'], 'UNKNOWN')

    def test_tampered_log(self):
        _, sha = self.run_suite()
        (self.output / 'stderr.log').write_text('tampered')
        self.assertEqual(self.validity(sha)['validity'], 'INVALID')

    def test_tampered_record(self):
        _, sha = self.run_suite()
        p = self.output / 'run.json'
        p.write_bytes(p.read_bytes() + b' ')
        self.assertEqual(self.validity(sha)['validity'], 'INVALID')

    def test_inconsistent_record_even_with_new_pin(self):
        record, _ = self.run_suite()
        record['execution_status'] = 'FAIL'
        data = canonical(record) + b'\n'
        (self.output / 'run.json').write_bytes(data)
        self.assertEqual(self.validity(digest(data))['validity'], 'INVALID')

    def test_copy_mutation(self):
        self.write('    def test_mutate(self):\n        from pathlib import Path; Path("extra").write_text("changed")')
        record, sha = self.run_suite()
        self.assertEqual(record['execution_status'], 'ERROR')
        self.assertTrue(record['input_mutation'])
        self.assertFalse((self.target / 'extra').exists())
        self.assertEqual(self.validity(sha)['validity'], 'INVALID')

    def test_guardrails(self):
        with self.assertRaises(ValueError): execute(self.target, self.spec, self.output, 'discover', ['.'])
        with self.assertRaises(ValueError): execute(self.target, self.spec, self.target / 'run', 'discover', ['.'], trusted=True)
        with self.assertRaises(ValueError): execute(self.target, self.spec, self.output, 'discover', ['../'], trusted=True)
        (self.target / 'alias').symlink_to(self.spec / 'design.json')
        with self.assertRaises(ValueError): self.run_suite()
        self.assertFalse(self.output.exists())

    def test_outcomes(self):
        counts = dict(tests=1, failures=0, errors=0, skipped=0, expected_failures=0, unexpected_successes=0)
        self.assertEqual(outcome(counts, 0), 'PASS')
        self.assertEqual(outcome(counts, 1), 'ERROR')
        self.assertEqual(outcome({**counts, 'unexpected_successes': 1}, 1), 'FAIL')
        self.assertEqual(outcome({**counts, 'expected_failures': 1}, 0), 'BLOCKED')
        self.assertEqual(outcome({**counts, 'tests': True}, 0), 'ERROR')
        self.assertEqual(outcome({**counts, 'skipped': 2}, 0), 'ERROR')

    def test_module_selection(self):
        r, sha = execute(self.target, self.spec, self.output, 'modules', ['test_example.Example'], trusted=True, attempt=2)
        self.assertEqual((r['execution_status'], r['attempt']), ('PASS', 2))
        self.assertEqual(self.validity(sha)['validity'], 'VALID')

    def test_missing_metadata_even_with_new_pin(self):
        record, _ = self.run_suite()
        del record['attempt']
        data = canonical(record) + b'\n'
        (self.output / 'run.json').write_bytes(data)
        self.assertEqual(self.validity(digest(data))['validity'], 'INVALID')

    def test_child_exit_without_result(self):
        self.write('    def test_exit(self):\n        import os; os._exit(0)')
        r, sha = self.run_suite()
        self.assertEqual((r['execution_status'], r['error']), ('ERROR', 'NO_VALID_STRUCTURED_RESULT'))
        self.assertEqual(self.validity(sha)['impact'], 'REVIEW_OR_RERUN')
