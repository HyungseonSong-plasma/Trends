"""Inventory current inspectors without executing legacy tools or accepting the product."""
import argparse
import hashlib
import json
from pathlib import Path
from architecture_current import inspect

REGISTRY = 'knowledgeGraph/quality/cq_rev05b/inspector_inventory.json'

def audit(root, registry):
    root = root.resolve()
    quality = root / 'code_quality'
    if registry['schema_version'] != '1.0':
        raise ValueError('Unsupported registry')
    declared = [r['path'] for r in registry['inspectors']] + registry['self_tests']
    if len(declared) != len(set(declared)):
        raise ValueError('Duplicate inventory path')
    for name in declared:
        p = Path(name)
        if p.is_absolute() or '..' in p.parts or p.suffix != '.py':
            raise ValueError('Unsafe inventory path')
        if any(q.is_symlink() for q in ((quality / p), *(quality / p).parents) if q.is_relative_to(quality)):
            raise ValueError('Symlink inventory path')
    actual = {p.relative_to(quality).as_posix() for p in quality.rglob('*.py')}
    expected = set(declared)
    missing, unknown = sorted(expected-actual), sorted(actual-expected)
    rows = []
    for row in registry['inspectors']:
        p = quality / row['path']
        if row['applicability'] not in ('GENERIC','HISTORICAL','CURRENT_STATIC'):
            raise ValueError('Unknown applicability')
        if not row['capability'] or not row['limitation']:
            raise ValueError('Capability and limitation required')
        if p.is_symlink() or not p.resolve().is_relative_to(quality):
            raise ValueError('Unsafe inventory path')
        rows.append({**row, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()
                     if row['path'] in actual else None,
                     'acceptance': 'NOT_EVALUATED' if row['applicability'] != 'HISTORICAL' else 'NOT_APPLICABLE'})
    architecture = inspect(root)
    return {'inventory_status': 'PASS' if not missing and not unknown else 'FAIL',
            'missing': missing, 'unknown': unknown, 'inspectors': rows,
            'self_test_modules': sorted(registry['self_tests']),
            'architecture': architecture, 'quality_gate': 'NOT_EVALUATED'}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    report = audit(root, json.loads((root / REGISTRY).read_text()))
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write('\n')
    print(json.dumps(report, sort_keys=True))
    return int(report['inventory_status'] != 'PASS' or report['architecture']['status'] != 'PASS')

if __name__ == '__main__':
    raise SystemExit(main())
