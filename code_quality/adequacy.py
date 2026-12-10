"""Explicit mutation campaigns and conservative lifecycle review for trusted fixtures."""
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from execution import execute, assess, valid_counts, valid_case_ids
from versioning import artifact, canonical, digest, snapshot


def _pin(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _complete(record):
    c = record.get('counts')
    ids = record.get('case_ids')
    return (valid_case_ids(ids, c) and len(set(ids)) == len(ids) and c['tests'] > 0 and
            not any(c[k] for k in ('skipped', 'expected_failures', 'unexpected_successes', 'errors'))
            and record.get('input_mutation') is False)


def classify_mutant(baseline, mutant, validity):
    if (baseline.get('execution_status') != 'PASS' or not _complete(baseline)
            or baseline['counts']['failures'] != 0
            or validity != 'VALID' or not _complete(mutant)
            or baseline['case_ids'] != mutant['case_ids']):
        return 'INCONCLUSIVE'
    if mutant.get('execution_status') == 'FAIL' and mutant['counts']['failures'] > 0:
        return 'KILLED'
    if mutant.get('execution_status') == 'PASS' and mutant['counts']['failures'] == 0:
        return 'SURVIVED'
    return 'INCONCLUSIVE'


def campaign(target, spec, output, mode, names, mutations, *, trusted=False, timeout=120):
    """A declared exact-text mutation per copy; results include independent run pins."""
    if not trusted:
        raise ValueError('Explicit trust required')
    target, spec, output = (Path(p).resolve() for p in (target, spec, output))
    if any(a.is_relative_to(b) or b.is_relative_to(a)
           for a, b in ((target, spec), (target, output), (spec, output))):
        raise ValueError('Target, spec and output must be disjoint')
    original, specification = snapshot(target), snapshot(spec)
    prepared = []
    ids = set()
    for m in mutations:
        ident, path, criterion, pin, before, after = (m[k] for k in ('id', 'path', 'criterion', 'sha256', 'before', 'after'))
        if (not isinstance(ident, str) or not re.fullmatch(r'M[0-9]{3,}', ident) or ident in ids
                or not _text(criterion) or not _pin(pin) or not _text(before)
                or not isinstance(after, str) or before == after):
            raise ValueError('Invalid mutation declaration')
        ids.add(ident)
        a = artifact(target, path)
        p = Path(a['path'])
        if (p.suffix != '.py' or any(part in ('test', 'tests', 'verification', 'code_quality') for part in p.parts)
                or p.name.startswith('test_') or p.name.endswith('_test.py') or a['sha256'] != pin):
            raise ValueError('Mutation must match pinned non-test Python source')
        data = (target / p).read_bytes()
        old, new = before.encode('utf-8'), after.encode('utf-8')
        if data.count(old) != 1:
            raise ValueError('Mutation must match exactly one source site')
        prepared.append((m, p, data.replace(old, new, 1)))
    if not prepared:
        raise ValueError('Empty mutation campaign')
    output.mkdir(parents=True, exist_ok=False)
    plan = {'schema_version': '1.0', 'target_sha256': original['sha256'],
            'spec_sha256': specification['sha256'], 'mode': mode, 'names': list(names),
            'mutations': [m for m, _, _ in prepared]}
    plan_data = canonical(plan) + b'\n'
    (output / 'plan.json').write_bytes(plan_data)
    baseline, pin = execute(target, spec, output / 'baseline', mode, names, trusted=True, timeout=timeout)
    base_valid = assess(output / 'baseline', target, spec, pin)['validity']
    report = {'schema_version': '1.0', 'target_sha256': original['sha256'], 'spec_sha256': specification['sha256'],
              'plan_sha256': digest(plan_data), 'baseline': {'sha256': pin, 'status': baseline['execution_status'], 'validity': base_valid},
              'mutations': [], 'status': 'RECORDED'}
    if baseline['execution_status'] != 'PASS' or not _complete(baseline) or base_valid != 'VALID':
        report['status'] = 'BLOCKED'
    else:
        for m, path, data in prepared:
            with TemporaryDirectory() as tmp:
                copy = Path(tmp) / 'target'
                shutil.copytree(target, copy, ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo'))
                if snapshot(copy) != original:
                    raise ValueError('Source changed during campaign')
                (copy / path).write_bytes(data)
                mutated = snapshot(copy)
                run, pin = execute(copy, spec, output / m['id'], mode, names, trusted=True, timeout=timeout)
                validity = assess(output / m['id'], copy, spec, pin)['validity']
                report['mutations'].append({'id': m['id'], 'criterion': m['criterion'], 'path': m['path'],
                    'original_sha256': m['sha256'], 'mutated_sha256': digest(data),
                    'target_sha256': mutated['sha256'], 'run_sha256': pin, 'validity': validity,
                    'execution_status': run['execution_status'], 'counts': run['counts'],
                    'result': classify_mutant(baseline, run, validity)})
    if (snapshot(target) != original or snapshot(spec) != specification
            or (output / 'plan.json').read_bytes() != plan_data):
        report['status'] = 'INVALID'
    report['counts'] = {s: sum(m['result'] == s for m in report['mutations'])
                        for s in ('KILLED', 'SURVIVED', 'INCONCLUSIVE')}
    (output / 'campaign.json').write_bytes(canonical(report) + b'\n')
    return report


def retirement(test_id, active_criteria, replacement_ids, reason, review_sha256):
    """Review coverage links only: no automatic retirement or evidence authentication."""
    if (not _text(test_id) or not isinstance(active_criteria, dict) or test_id not in active_criteria
            or not _text(reason) or not _pin(review_sha256) or not replacement_ids
            or test_id in replacement_ids or len(set(replacement_ids)) != len(replacement_ids)
            or any(x not in active_criteria for x in replacement_ids)):
        raise ValueError('Retirement requires active replacements and pinned review')
    if any(not isinstance(c, (list, tuple)) or not c or any(not _text(x) for x in c)
           for c in active_criteria.values()):
        raise ValueError('Explicit criterion links required')
    missing = sorted(set(active_criteria[test_id]) - {c for x in replacement_ids for c in active_criteria[x]})
    return {'test_id': test_id, 'replacement_ids': list(replacement_ids), 'missing_criteria': missing,
            'reason': reason, 'review_sha256': review_sha256,
            'status': 'BLOCKED' if missing else 'REVIEW_REQUIRED'}


def discovery(criterion, issue, method, evidence_sha256):
    if not all(map(_text, (criterion, issue, method))) or not _pin(evidence_sha256):
        raise ValueError('Discovery requires criterion, issue, method and pinned evidence')
    return {'criterion': criterion, 'issue': issue, 'method': method,
            'evidence_sha256': evidence_sha256, 'status': 'RECORDED_UNVERIFIED'}
