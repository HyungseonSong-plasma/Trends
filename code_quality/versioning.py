"""Content snapshots and bounded specification history checks (no execution)."""
import hashlib
import json
from pathlib import Path

from conformance import load, require, revision, text, index, validate_design, validate_tests, validate_cases, TEST_ID


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def artifact(root, name):
    """Only regular files within declared root; reject symlink components."""
    root = root.resolve()
    text(name, 'artifact path')
    relative = Path(name)
    require(not relative.is_absolute() and '..' not in relative.parts, 'unsafe artifact path')
    path = root / relative
    require(not any(p.is_symlink() for p in (path, *path.parents) if p != root and p.is_relative_to(root)),
            f'symlink artifact: {name}')
    require(path.resolve().is_relative_to(root) and path.is_file(), f'missing/unsafe artifact: {name}')
    data = path.read_bytes()
    return {'path': relative.as_posix(), 'sha256': digest(data), 'size': len(data)}


def snapshot(root):
    root = root.resolve()
    require(root.is_dir(), 'snapshot directory required')
    files = []
    for path in sorted(root.rglob('*')):
        rel = path.relative_to(root)
        if '__pycache__' in rel.parts or path.suffix in ('.pyc', '.pyo'):
            continue
        require(not path.is_symlink(), f'symlink: {rel}')
        if path.is_file():
            files.append(artifact(root, rel.as_posix()))
        else:
            require(path.is_dir(), f'unsupported file: {rel}')
    return {'scope': 'all regular files except Python bytecode/cache', 'files': files,
            'sha256': digest(canonical(files))}


def delta(before, after):
    a = {f['path']: f['sha256'] for f in before['files']}
    b = {f['path']: f['sha256'] for f in after['files']}
    return {'added': sorted(b.keys()-a.keys()), 'removed': sorted(a.keys()-b.keys()),
            'changed': sorted(k for k in a.keys() & b.keys() if a[k] != b[k])}


def records(spec):
    design, tests, cases, trace = (load(spec / name) for name in
        ('design.json', 'test_specifications.json', 'test_cases.json', 'traceability.json'))
    for doc in (design, tests, cases, trace):
        require(doc.get('schema_version') == '1.0', 'unsupported schema')
    reqs, criteria = validate_design(design)
    ts, cs = validate_tests(tests), validate_cases(cases)
    impls = index(trace['test_implementations'], TEST_ID + r'-I[0-9]{3,}')
    groups = {'design': {design['id']: design}, 'requirement': reqs, 'test': ts,
              'case': cs, 'test_implementation': impls}
    result = {}
    for kind, entries in groups.items():
        for key, obj in entries.items():
            result[(kind, key)] = (obj['revision'], digest(canonical(obj)))
    for key, (rid, obj) in criteria.items():
        result[('criterion', key)] = (reqs[rid]['revision'], digest(canonical(obj)))
    for tid, test in ts.items():
        for obj in test['acceptance_criteria']:
            result[('test_criterion', obj['id'])] = (test['revision'], digest(canonical(obj)))
    return result


def history(versions):
    """Ordered snapshots; all transitions retained, no approved retirement inference."""
    require(len(versions) >= 2, 'at least two ordered snapshots required')
    seen, previous, absent, events = {}, {}, set(), []
    for number, current in enumerate(versions):
        for key, (rev, sha) in sorted(current.items()):
            revision(rev)
            prior = seen.get(key)
            codes = []
            if key in absent:
                codes.append('ID_REAPPEARED')
            if prior:
                if rev < prior[0]:
                    codes.append('REVISION_ROLLBACK')
                elif rev == prior[0] and sha != prior[1]:
                    codes.append('CONTENT_CHANGED_WITHOUT_REVISION')
            for code in codes:
                events.append({'step': number, 'kind': key[0], 'id': key[1], 'code': code})
            if not prior or rev > prior[0]:
                seen[key] = (rev, sha)
        for key in sorted(previous.keys()-current.keys()):
            absent.add(key)
            events.append({'step': number, 'kind': key[0], 'id': key[1], 'code': 'ID_REMOVED_REVIEW'})
        previous = current
    manifests = [[{'kind': k[0], 'id': k[1], 'revision': v[0], 'sha256': v[1]}
                  for k, v in sorted(snapshot.items())] for snapshot in versions]
    return {'status': 'NEEDS_REVIEW' if events else 'PASS', 'events': events,
            'versions': [{'sha256': digest(canonical(m)), 'records': m} for m in manifests],
            'counts': [len(v) for v in versions], 'scope': 'observed ordered metadata snapshots only',
            'evidence_validity': 'NOT_EVALUATED'}
