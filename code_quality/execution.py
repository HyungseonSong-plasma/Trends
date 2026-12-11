"""Trusted unittest execution and bounded evidence validity; no product import."""
import argparse
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import uuid

from versioning import artifact, canonical, delta, digest, snapshot

_CHILD = r'''
import json, sys, unittest
from pathlib import Path
mode, names = json.loads(sys.argv[1])
loader = unittest.TestLoader()
suite = loader.discover(names[0]) if mode == 'discover' else loader.loadTestsFromNames(names)
class TrackingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.case_ids = []
    def startTest(self, test):
        self.case_ids.append(test.id())
        super().startTest(test)
r = unittest.TextTestRunner(verbosity=2, resultclass=TrackingResult).run(suite)
counts = dict(tests=r.testsRun, failures=len(r.failures), errors=len(r.errors),
              skipped=len(r.skipped), expected_failures=len(r.expectedFailures),
              unexpected_successes=len(r.unexpectedSuccesses))
Path(sys.argv[2]).write_text(json.dumps({'counts': counts, 'case_ids': r.case_ids}), encoding='utf-8')
raise SystemExit(0 if r.wasSuccessful() else 1)
'''
_KEYS = {'tests', 'failures', 'errors', 'skipped', 'expected_failures', 'unexpected_successes'}


def environment():
    env = {'PATH': os.environ.get('PATH', ''), 'LANG': 'C.UTF-8',
           'PYTHONHASHSEED': '0', 'PYTHONDONTWRITEBYTECODE': '1'}
    python = Path(sys.executable).resolve()
    identity = {'python': str(python), 'python_sha256': digest(python.read_bytes()),
                'version': sys.version, 'platform': platform.platform(), 'env': env,
                'distributions': sorted([d.metadata['Name'], d.version] for d in importlib.metadata.distributions()),
                'runner': [artifact(Path(__file__).resolve().parent, p) for p in
                           ('execution.py', 'versioning.py', 'conformance.py')]}
    return identity


def valid_counts(counts):
    return isinstance(counts, dict) and set(counts) == _KEYS and all(type(v) is int and v >= 0 for v in counts.values())


def valid_case_ids(ids, counts):
    return (valid_counts(counts) and isinstance(ids, list) and len(ids) == counts['tests']
            and all(isinstance(i, str) and bool(i.strip()) for i in ids)
            and len(set(ids)) == len(ids))


def outcome(counts, code):
    if not valid_counts(counts) or type(code) is not int:
        return 'ERROR'
    if counts['errors'] or code not in (0, 1) or sum(counts[k] for k in _KEYS - {'tests'}) > counts['tests']:
        return 'ERROR'
    if counts['failures'] or counts['unexpected_successes']:
        return 'FAIL' if code == 1 else 'ERROR'
    if code != 0:
        return 'ERROR'
    if counts['tests'] <= counts['skipped'] + counts['expected_failures']:
        return 'BLOCKED'
    return 'PASS'


def now():
    return datetime.now(timezone.utc).isoformat()


def validate_selection(mode, names):
    if (mode not in ('discover', 'modules') or not isinstance(names, (tuple, list)) or not names
            or any(not isinstance(n, str) or not n.strip() for n in names)
            or (mode == 'discover' and len(names) != 1)):
        raise ValueError('Invalid unittest selection')
    if mode == 'discover' and (Path(names[0]).is_absolute() or '..' in Path(names[0]).parts):
        raise ValueError('Discovery path must be within target')


def execute(target, spec, output, mode, names, *, trusted=False, timeout=120, attempt=1):
    if not trusted:
        raise ValueError('Explicit trust required')
    validate_selection(mode, names)
    if type(attempt) is not int or attempt < 1 or not 0 < timeout <= 3600:
        raise ValueError('Invalid attempt or timeout')
    target, spec, output = (Path(p).resolve() for p in (target, spec, output))
    if any(a.is_relative_to(b) or b.is_relative_to(a) for a, b in ((target, spec), (target, output), (spec, output))):
        raise ValueError('Target, spec and output must be disjoint')
    inputs = {'target': snapshot(target), 'spec': snapshot(spec), 'environment': environment()}
    output.mkdir(parents=True, exist_ok=False)
    run = {'schema_version': '1.1', 'run_id': str(uuid.uuid4()), 'attempt': attempt,
           'started_at': now(), 'selection': {'mode': mode, 'names': list(names)},
           'timeout_seconds': timeout, 'inputs': inputs, 'scope': 'trusted unittest suite; tracked inputs only'}
    out = err = b''
    counts = code = case_ids = None
    status = 'ERROR'
    mutation = True
    try:
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'target'
            shutil.copytree(target, root, ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo'))
            if snapshot(root) != inputs['target']:
                raise ValueError('Copied input mismatch')
            result = Path(tmp) / 'counts.json'
            try:
                p = subprocess.run([sys.executable, '-B', '-c', _CHILD,
                                    json.dumps([mode, names]), str(result)], cwd=root,
                                   env=inputs['environment']['env'], capture_output=True, timeout=timeout)
                out, err, code = p.stdout, p.stderr, p.returncode
                payload = json.loads(result.read_text(encoding='utf-8')) if result.is_file() else None
                if isinstance(payload, dict):
                    counts, case_ids = payload.get('counts'), payload.get('case_ids')
                if not valid_case_ids(case_ids, counts):
                    counts = case_ids = None
                    run['error'] = 'NO_VALID_STRUCTURED_RESULT'
                status = outcome(counts, code)
            except subprocess.TimeoutExpired as exc:
                out, err = exc.stdout or b'', exc.stderr or b''
                run['error'] = 'TIMEOUT'
            mutation = snapshot(root) != inputs['target']
    except (OSError, ValueError, TypeError) as exc:
        run['error'] = type(exc).__name__ + ': ' + str(exc)
    try:
        mutation |= snapshot(target) != inputs['target'] or snapshot(spec) != inputs['spec'] or environment() != inputs['environment']
    except (OSError, ValueError, TypeError):
        mutation = True
    if mutation:
        status = 'ERROR'
    for name, data in (('stdout.log', out), ('stderr.log', err)):
        (output / name).write_bytes(data)
    run.update(finished_at=now(), execution_status=status, returncode=code, counts=counts, case_ids=case_ids,
               input_mutation=mutation, logs=[artifact(output, n) for n in ('stdout.log', 'stderr.log')])
    data = canonical(run) + b'\n'
    (output / 'run.json').write_bytes(data)
    return run, digest(data)


def assess(output, target, spec, expected_sha256=None):
    """Assess a historical run without executing it or rewriting its outcome."""
    result = {'validity': 'INVALID', 'impact': 'RERUN_ALL', 'changes': {}, 'execution_status': None}
    try:
        output = Path(output)
        identity = artifact(output, 'run.json')
        if expected_sha256 is not None and identity['sha256'] != expected_sha256:
            raise ValueError('Record hash mismatch')
        run = json.loads((output / 'run.json').read_bytes())
        result['execution_status'] = run['execution_status']
        validate_selection(run['selection']['mode'], run['selection']['names'])
        start, finish = (datetime.fromisoformat(run[k]) for k in ('started_at', 'finished_at'))
        if (start.utcoffset() is None or finish.utcoffset() is None or finish < start
                or type(run['attempt']) is not int or run['attempt'] < 1
                or not 0 < run['timeout_seconds'] <= 3600
                or (run['counts'] is None and not run.get('error'))
                or (run['counts'] is not None and not valid_counts(run['counts']))):
            raise ValueError('Malformed run metadata')
        if run['schema_version'] == '1.1' and not (
                valid_case_ids(run.get('case_ids'), run['counts'])
                or (run['counts'] is None and run.get('case_ids') is None)):
            raise ValueError('Malformed case identities')
        if (run['schema_version'] not in ('1.0', '1.1') or uuid.UUID(run['run_id']).version != 4
                or run['input_mutation'] is not False or run['execution_status'] != outcome(run['counts'], run['returncode'])):
            raise ValueError('Inconsistent or mutated run')
        if [log['path'] for log in run['logs']] != ['stdout.log', 'stderr.log'] or any(artifact(output, log['path']) != log for log in run['logs']):
            raise ValueError('Log identity mismatch')
        old = run['inputs']
        for key in ('target', 'spec'):
            if digest(canonical(old[key]['files'])) != old[key]['sha256']:
                raise ValueError('Snapshot identity mismatch')
        if set(old) != {'target', 'spec', 'environment'} or not isinstance(old['environment'], dict):
            raise ValueError('Malformed input identity')
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        result['reason'] = str(exc)
        return result
    try:
        current = {'target': snapshot(Path(target)), 'spec': snapshot(Path(spec)), 'environment': environment()}
        result['changes'] = {key: delta(old[key], current[key]) for key in ('target', 'spec')}
        result['changes']['environment'] = old['environment'] != current['environment']
    except (OSError, ValueError, TypeError, KeyError) as exc:
        result.update(validity='UNKNOWN', reason=str(exc))
        return result
    if old != current:
        result['validity'] = 'STALE'
    elif expected_sha256 is None:
        result.update(validity='UNKNOWN', reason='External record hash required')
    else:
        result.update(validity='VALID', impact='REUSE_SCOPED_RESULT' if run['execution_status'] == 'PASS' else 'REVIEW_OR_RERUN')
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('run', 'assess'))
    p.add_argument('--target', type=Path, required=True)
    p.add_argument('--spec', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--mode', choices=('discover', 'modules'), default='discover')
    p.add_argument('--names', nargs='+', default=['tests'])
    p.add_argument('--trusted-target', action='store_true')
    p.add_argument('--timeout', type=float, default=120)
    p.add_argument('--expected-sha256')
    a = p.parse_args()
    if a.action == 'run':
        r, sha = execute(a.target, a.spec, a.output, a.mode, a.names, trusted=a.trusted_target, timeout=a.timeout)
        print(json.dumps({'run_id': r['run_id'], 'execution_status': r['execution_status'], 'sha256': sha}))
        return 0 if r['execution_status'] == 'PASS' else 1
    r = assess(a.output, a.target, a.spec, a.expected_sha256)
    print(json.dumps(r, indent=2))
    return 0 if r['validity'] == 'VALID' else 1


if __name__ == '__main__':
    raise SystemExit(main())
