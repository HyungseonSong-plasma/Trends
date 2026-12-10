import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from execution import outcome, valid_case_ids, assess
from versioning import canonical, digest


class ExecutionReinforcementTests(unittest.TestCase):
    def test_inconsistent_failure_counts(self):
        counts = dict(tests=1, failures=2, errors=0, skipped=0, expected_failures=0, unexpected_successes=0)
        self.assertEqual(outcome(counts, 1), 'ERROR')
        self.assertFalse(valid_case_ids([''], counts))
        self.assertFalse(valid_case_ids(['A', 'B'], counts))

    def test_cli_run_assess_and_invalid_case_identity(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            target, spec, output = (root / p for p in ('target', 'spec', 'run'))
            target.mkdir(); spec.mkdir()
            (target / 'test_one.py').write_text('import unittest\nclass A(unittest.TestCase):\n def test_a(self): pass\n def test_b(self): pass\n')
            script = str(Path(__file__).resolve().parents[1] / 'execution.py')
            common = ['--target', str(target), '--spec', str(spec), '--output', str(output)]
            result = subprocess.run([sys.executable, script, 'run', *common, '--names', '.', '--trusted-target'], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            pin = json.loads(result.stdout)['sha256']
            record = json.loads((output/'run.json').read_text())
            self.assertEqual(record['schema_version'], '1.1')
            self.assertEqual(record['case_ids'], ['test_one.A.test_a', 'test_one.A.test_b'])
            result = subprocess.run([sys.executable, script, 'assess', *common, '--expected-sha256', pin], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['validity'], 'VALID')
            result = subprocess.run([sys.executable, script, 'assess', *common], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(json.loads(result.stdout)['validity'], 'UNKNOWN')
            record['case_ids'] = ['test_one.A.test_a']
            b = canonical(record) + b'\n'; (output/'run.json').write_bytes(b)
            self.assertEqual(assess(output, target, spec, digest(b))['validity'], 'INVALID')
