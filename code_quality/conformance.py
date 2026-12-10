"""Read-only structural traceability for TL01–04. No target imports or execution."""
import argparse
import ast
import json
import re
from uuid import UUID
from pathlib import Path

ENUMS = {
    'purpose': 'conformance correctness completeness integrity fidelity compatibility robustness performance regression security maintainability test_adequacy',
    'scope': 'unit component integration system end_to_end',
    'target': 'specification architecture interface data_contract algorithm source_code data dependency environment test_code',
    'method': 'static_analysis example_based boundary_value negative_testing property_based metamorphic differential benchmark mutation fuzz_testing manual_inspection',
    'oracle': 'exact_value reference_data invariant relational differential regression constraint human_assessment',
    'input_origin': 'synthetic real_world reference regression_fixture generated adversarial',
    'execution_mode': 'automated semi_automated manual',
    'enforcement': 'required conditional advisory experimental',
}
REQ_TYPES = 'functional architectural interface data_contract algorithmic invariant performance constraint'.split()
REQ_ID = r'[A-Z][A-Z0-9]*-R[0-9]{3,}'
TEST_ID = r'[A-Z][A-Z0-9]*-T[0-9]{3,}'
MODULE = r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f'duplicate JSON key: {key}')
        result[key] = value
    return result


def load(path):
    def reject_constant(value):
        raise ValueError(f'invalid JSON constant: {value}')
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_object,
                      parse_constant=reject_constant)


def text(value, name):
    require(isinstance(value, str) and bool(value.strip()), f'{name}: nonempty text required')


def array(value, name):
    require(isinstance(value, list), f'{name}: array required')
    return value


def fields(obj, required, optional=()):
    require(isinstance(obj, dict), 'object required')
    missing = set(required) - obj.keys()
    extra = obj.keys() - set(required) - set(optional)
    require(not missing and not extra, f'fields: missing={sorted(missing)}, extra={sorted(extra)}')


def revision(value):
    require(type(value) is int and value > 0, 'revision must be positive integer')


def identifier(value, pattern):
    require(isinstance(value, str) and re.fullmatch(pattern, value), f'invalid ID: {value!r}')


def index(records, pattern):
    result = {}
    for record in array(records, 'records'):
        require(isinstance(record, dict), 'record must be object')
        identifier(record.get('id'), pattern)
        key = record['id']
        require(key not in result, f'duplicate ID: {key}')
        revision(record.get('revision'))
        result[key] = record
    return result


def reference(ref, objects):
    fields(ref, ('id', 'revision'))
    text(ref['id'], 'reference ID')
    revision(ref['revision'])
    return ref['id'] in objects and objects[ref['id']]['revision'] == ref['revision']


def strings(value, name):
    for item in array(value, name):
        text(item, name)
    require(len(set(value)) == len(value), f'{name}: duplicate values')


def validate_design(doc):
    fields(doc, ('schema_version', 'id', 'revision', 'status', 'objective', 'scope',
                 'architecture', 'interface', 'data_contract', 'algorithm', 'invariants',
                 'constraints', 'requirements'))
    revision(doc['revision'])
    require(doc['status'] in ('DRAFT', 'APPROVED'), 'design status')
    for key in ('id', 'objective', 'scope', 'architecture', 'interface', 'data_contract', 'algorithm'):
        text(doc[key], key)
    for key in ('invariants', 'constraints'):
        strings(doc[key], key)
    reqs = index(doc['requirements'], REQ_ID)
    criteria = {}
    for rid, req in reqs.items():
        fields(req, ('id', 'revision', 'title', 'type', 'statement', 'priority', 'applicability', 'acceptance_criteria'), ('applicability_reason',))
        for key in ('title', 'statement'):
            text(req[key], key)
        require(req['type'] in REQ_TYPES, f'{rid}: requirement type')
        require(req['priority'] in ('mandatory', 'recommended'), f'{rid}: priority')
        require(req['applicability'] in ('applicable', 'not_applicable'), f'{rid}: applicability')
        if req['applicability'] == 'not_applicable' or 'applicability_reason' in req:
            text(req.get('applicability_reason'), 'applicability reason')
        for ac in array(req['acceptance_criteria'], 'acceptance_criteria'):
            fields(ac, ('id', 'method', 'expected', 'status'))
            identifier(ac['id'], re.escape(rid) + r'-AC[0-9]{2,}')
            require(ac['id'] not in criteria, f'duplicate criterion {ac["id"]}')
            text(ac['method'], 'criterion method')
            text(ac['expected'], 'criterion expected')
            require(ac['status'] in ('DEFINED', 'UNDEFINED'), 'criterion status')
            criteria[ac['id']] = (rid, ac)
    return reqs, criteria


def validate_tests(doc):
    fields(doc, ('schema_version', 'tests'))
    tests = index(doc['tests'], TEST_ID)
    for tid, test in tests.items():
        fields(test, ('id', 'revision', 'title', 'objective', 'requirement_refs', 'classification',
                      'preconditions', 'input', 'oracle', 'acceptance_criteria', 'applicability', 'evidence'))
        for key in ('title', 'objective', 'input', 'oracle', 'applicability'):
            text(test[key], key)
        for key in ('preconditions', 'evidence'):
            strings(test[key], key)
        c = test['classification']
        fields(c, ENUMS)
        for key, allowed in ENUMS.items():
            vals = c[key] if key in ('purpose', 'target') else [c[key]]
            strings(vals, key)
            require(bool(vals) and all(v in allowed.split() for v in vals), f'{tid}: invalid {key}')
        seen = set()
        for ac in array(test['acceptance_criteria'], 'test acceptance criteria'):
            fields(ac, ('id', 'condition'))
            identifier(ac['id'], re.escape(tid) + r'-AC[0-9]{2,}')
            require(ac['id'] not in seen, f'duplicate test criterion {ac["id"]}')
            seen.add(ac['id'])
            text(ac['condition'], 'test criterion condition')
        require(bool(seen), f'{tid}: test criteria required')
        for ref in array(test['requirement_refs'], 'requirement_refs'):
            fields(ref, ('id', 'revision', 'criteria'))
            text(ref['id'], 'requirement reference')
            revision(ref['revision'])
            strings(ref['criteria'], 'criteria')
            require(bool(ref['criteria']), 'criterion reference required')
    return tests


def validate_cases(doc):
    fields(doc, ('schema_version', 'cases'))
    cases = index(doc['cases'], TEST_ID + r'-C[0-9]{3,}')
    for case in cases.values():
        fields(case, ('id', 'revision', 'test', 'input', 'expected'))
        for key in ('input', 'expected'):
            text(case[key], key)
    return cases


def symbol_ref(obj):
    fields(obj, ('module', 'symbol'))
    for key in ('module', 'symbol'):
        identifier(obj[key], MODULE)
    return obj['module'], obj['symbol']


def symbols(root, module):
    """Return qualified definitions, without importing target code."""
    identifier(module, MODULE)
    path = root.joinpath(*module.split('.')).with_suffix('.py').resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return set(), set(), set()
    tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
    found, public, tests = set(), set(), set()
    def visit(body, prefix=''):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + node.name
                found.add(name)
                if not prefix and not node.name.startswith('_'):
                    public.add(name)
                if isinstance(node, ast.ClassDef):
                    visit(node.body, name + '.')
                elif node.name.startswith('test_'):
                    tests.add(name)
    visit(tree.body)
    return found, public, tests


def ratio(n, d):
    return {'numerator': n, 'denominator': d, 'percent': round(100*n/d, 2) if d else None,
            'status': 'MEASURED' if d else 'NOT_APPLICABLE'}


def evidence_links(doc, tests, cases, impls, valid_cases, realized_pairs, gap):
    """Validate record identity and links, not authenticity, validity or outcomes."""
    fields(doc, ('schema_version', 'runs'))
    require(doc['schema_version'] == '1.0', 'unsupported evidence schema')
    run_ids, linked_tests = set(), set()
    for run in array(doc['runs'], 'runs'):
        fields(run, ('run_id', 'provenance', 'results'))
        uid = run['run_id']
        require(isinstance(uid, str), 'run UUID required')
        parsed = UUID(uid)
        require(parsed.version == 4 and str(parsed) == uid, 'canonical UUID4 required')
        require(uid not in run_ids, 'duplicate run ID')
        run_ids.add(uid)
        fields(run['provenance'], ('design_sha256', 'product_sha256', 'test_spec_sha256',
                                  'test_code_sha256', 'fixture_sha256', 'environment_sha256'))
        for value in run['provenance'].values():
            identifier(value, r'[0-9a-f]{64}')
        identities = set()
        for item in array(run['results'], 'results'):
            fields(item, ('test', 'case', 'implementation', 'parameters', 'attempt', 'status'))
            revision(item['attempt'])
            require(isinstance(item['parameters'], dict), 'parameters must be object')
            require(item['status'] in ('PASS', 'FAIL', 'ERROR', 'BLOCKED', 'NOT_EXECUTED', 'NOT_APPLICABLE'), 'invalid result status')
            test_ok = reference(item['test'], tests)
            case_ok = reference(item['case'], cases)
            impl_ok = reference(item['implementation'], impls)
            tid, cid, iid = (item[key]['id'] for key in ('test', 'case', 'implementation'))
            identity = (cid, json.dumps(item['parameters'], sort_keys=True, separators=(',', ':')), item['attempt'])
            require(identity not in identities, 'duplicate result identity in run')
            identities.add(identity)
            if not (test_ok and case_ok and impl_ok and valid_cases.get(cid) == tid and (iid, cid) in realized_pairs):
                gap('TG05', uid, f'unresolved evidence reference: {tid}/{cid}/{iid}')
            else:
                linked_tests.add(tid)
    return linked_tests, len(run_ids)


def inspect(root, spec, evidence=None):
    root = root.resolve()
    require(root.is_dir(), 'target directory required')
    design, test_doc, case_doc, trace = (load(spec/name) for name in
        ('design.json', 'test_specifications.json', 'test_cases.json', 'traceability.json'))
    for doc in (design, test_doc, case_doc, trace):
        require(isinstance(doc, dict) and doc.get('schema_version') == '1.0', 'unsupported schema')
    reqs, criteria = validate_design(design)
    tests = validate_tests(test_doc)
    cases = validate_cases(case_doc)
    fields(trace, ('schema_version', 'implementation_scope', 'test_scope', 'implementations', 'test_implementations'))
    for name in ('implementation_scope', 'test_scope'):
        strings(trace[name], name)
        for mod in trace[name]:
            identifier(mod, MODULE)
    gaps = []
    def gap(code, subject, detail):
        gaps.append({'code': code, 'subject': subject, 'detail': detail})
    cache = {}
    def lookup(module):
        if module not in cache:
            cache[module] = symbols(root, module)
        return cache[module]
    linked_req = {rid: set() for rid in reqs}
    linked_ac = {aid: set() for aid in criteria}
    traced_prod, traced_test = set(), set()
    for entry in array(trace['implementations'], 'implementations'):
        fields(entry, ('source', 'requirements'))
        mod, sym = symbol_ref(entry['source'])
        require((mod, sym) not in traced_prod, f'duplicate implementation: {mod}.{sym}')
        traced_prod.add((mod, sym))
        resolved = sym in lookup(mod)[0] and mod in trace['implementation_scope']
        if not resolved:
            gap('TG05', f'{mod}.{sym}', 'implementation symbol not resolved')
        refs = array(entry['requirements'], 'requirements')
        seen_refs = set()
        for ref in refs:
            valid_ref = reference(ref, reqs)
            require(ref['id'] not in seen_refs, f'{mod}.{sym}: duplicate requirement link')
            seen_refs.add(ref['id'])
            if not valid_ref:
                gap('TG05', f'{mod}.{sym}', f'invalid requirement reference {ref}')
            elif resolved:
                linked_req[ref['id']].add(f'{mod}.{sym}')
        if not entry['requirements']:
            gap('TG03', f'{mod}.{sym}', 'no design link')
    for tid, test in tests.items():
        seen = set()
        for ref in test['requirement_refs']:
            rid = ref['id']
            for aid in ref['criteria']:
                require((rid, aid) not in seen, f'{tid}: duplicate criterion link {aid}')
                seen.add((rid, aid))
                if not reference({'id': rid, 'revision': ref['revision']}, reqs) or aid not in criteria or criteria[aid][0] != rid:
                    gap('TG05', tid, f'invalid criterion link {rid}/{aid}')
                else:
                    linked_ac[aid].add(tid)
        if not any(tid in ids for ids in linked_ac.values()):
            gap('TG04', tid, 'no resolved criterion link')
    valid_cases = {}
    for cid, case in cases.items():
        if reference(case['test'], tests) and cid.startswith(case['test']['id'] + '-C'):
            valid_cases[cid] = case['test']['id']
        else:
            gap('TG05', cid, 'invalid parent test or revision')
    impls = index(trace['test_implementations'], TEST_ID + r'-I[0-9]{3,}')
    realized = set()
    realized_pairs = set()
    for iid, item in impls.items():
        fields(item, ('id', 'revision', 'source', 'cases'))
        mod, sym = symbol_ref(item['source'])
        traced_test.add((mod, sym))
        resolved = sym in lookup(mod)[0] and mod in trace['test_scope']
        if not resolved:
            gap('TG05', iid, f'test symbol not resolved: {mod}.{sym}')
        if not item['cases']:
            gap('TG04', iid, 'test implementation has no case link')
        seen_refs = set()
        for ref in array(item['cases'], 'cases'):
            valid_ref = reference(ref, cases)
            require(ref['id'] not in seen_refs, f'{iid}: duplicate case link')
            seen_refs.add(ref['id'])
            if not valid_ref or ref['id'] not in valid_cases or not iid.startswith(valid_cases[ref['id']] + '-I'):
                gap('TG05', iid, f'invalid case reference {ref}')
            elif resolved:
                realized.add(ref['id'])
                realized_pairs.add((iid, ref['id']))
    for cid in valid_cases:
        if cid not in realized:
            gap('TG02', cid, 'case has no resolved test implementation')
    for tid in tests:
        if tid not in valid_cases.values():
            gap('TG02', tid, 'no resolved test case')
    for key, seen, pos, code in (('implementation_scope', traced_prod, 1, 'TG03'), ('test_scope', traced_test, 2, 'TG04')):
        for mod in trace[key]:
            inventory = lookup(mod)
            if not inventory[0]:
                gap('TG05', mod, 'scope module missing or contains no definitions')
            for sym in sorted(inventory[pos]):
                if (mod, sym) not in seen:
                    gap(code, f'{mod}.{sym}', 'in-scope symbol lacks trace link')
    applicable = {rid for rid, req in reqs.items() if req['applicability'] == 'applicable'}
    applicable_ac = {aid for aid, (rid, _) in criteria.items() if rid in applicable}
    for rid in sorted(applicable):
        if not linked_req[rid]:
            gap('TG01', rid, 'no resolved implementation link')
        if not reqs[rid]['acceptance_criteria']:
            gap('TG09', rid, 'no acceptance criteria')
    registered, run_count = evidence_links(evidence, tests, cases, impls, valid_cases, realized_pairs, gap) if evidence is not None else (set(), 0)
    rows = []
    for aid, (rid, ac) in sorted(criteria.items()):
        tids = linked_ac[aid]
        cids = sorted(cid for cid, tid in valid_cases.items() if tid in tids)
        if rid in applicable:
            if ac['status'] == 'UNDEFINED':
                gap('TG09', aid, 'criterion not defined')
            if not tids:
                gap('TG02', aid, 'no test specification link')
            if not tids & registered:
                gap('TG06', aid, 'no linked execution record registered')
        rows.append({'requirement': rid, 'criterion': aid, 'criterion_status': ac['status'],
                     'implementation': sorted(linked_req[rid]), 'tests': sorted(tids),
                     'cases': cids, 'resolved_cases': sorted(set(cids) & realized),
                     'evidence': 'REGISTERED_UNASSESSED' if tids & registered else 'NOT_EVALUATED', 'conformance': 'UNKNOWN'})
    return {'design_status': design['status'], 'design_revision': design['revision'],
            'structural_status': 'NEEDS_REVIEW' if any(g['code'] != 'TG06' for g in gaps) else 'PASS',
            'evidence_status': 'NOT_EVALUATED', 'conformance': 'NOT_EVALUATED',
            'coverage': {'implementation_trace': ratio(sum(bool(linked_req[r]) for r in applicable), len(applicable)),
                         'verification_trace': ratio(sum(bool(linked_ac[a]) for a in applicable_ac), len(applicable_ac)),
                         'valid_evidence': {'status': 'NOT_EVALUATED'}, 'verified_criterion': {'status': 'NOT_EVALUATED'}},
            'counts': {'requirements': len(reqs), 'criteria': len(criteria), 'tests': len(tests), 'cases': len(cases), 'realized_cases': len(realized), 'registered_runs': run_count},
            'gaps': gaps, 'rtm': rows,
            'reverse_trace': {
                'implementations': {f'{mod}.{sym}': sorted(rid for rid, links in linked_req.items() if f'{mod}.{sym}' in links)
                                    for mod, sym in sorted(traced_prod)},
                'tests': {tid: sorted(aid for aid, links in linked_ac.items() if tid in links) for tid in sorted(tests)},
                'test_implementations': {iid: sorted(cid for impl, cid in realized_pairs if impl == iid) for iid in sorted(impls)},
            }}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', type=Path, required=True)
    parser.add_argument('--spec', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--evidence', type=Path)
    args = parser.parse_args()
    try:
        root, spec, output = (p.resolve() for p in (args.target, args.spec, args.output))
        require(not output.is_relative_to(root) and not output.is_relative_to(spec), 'output must be outside target and spec')
        report = inspect(root, spec, load(args.evidence) if args.evidence else None)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open('x', encoding='utf-8') as handle:
            json.dump(report, handle, indent=2, ensure_ascii=False)
            handle.write('\n')
        print(report['structural_status'])
        return 1 if report['structural_status'] != 'PASS' else 0
    except (ValueError, TypeError, OSError, SyntaxError) as exc:
        parser.exit(2, f'conformance: {exc}\n')


if __name__ == '__main__':
    raise SystemExit(main())
