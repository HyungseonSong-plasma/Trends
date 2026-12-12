"""Machine-readable quality specification and scoped evidence validation.

Validation is not a scientific or revision acceptance decision. A PASS record
is structurally admissible only; independent assessment is a later gate.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

from conformance import load
from versioning import artifact, canonical

DOMAINS = tuple(f'QA-0{i}' for i in range(1, 9))
GATES = tuple(f'G{i}' for i in range(1, 6))
MODES = {'CONFORMANCE', 'ADEQUACY', 'EXPLORATORY'}
STATUSES = {'PASS', 'FAIL', 'UNKNOWN', 'NOT_EVALUATED', 'NOT_APPLICABLE', 'ERROR'}
SEVERITIES = {'CRITICAL', 'HIGH', 'MEDIUM', 'LOW'}
READINESS = {'BOUND_CANDIDATE', 'MANUAL', 'NOT_IMPLEMENTED'}
POLICY = 'knowledgeGraph/quality/cq_rev05b/quality_policy.json'
REGISTRY = 'knowledgeGraph/quality/cq_rev05b/inspector_inventory.json'


def need(condition, message):
    if not condition:
        raise ValueError(message)


def string(value):
    return isinstance(value, str) and bool(value.strip())


def positive(value):
    return type(value) is int and value > 0


def sha(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def exact(obj, fields):
    need(isinstance(obj, dict) and set(obj) == set(fields.split()), 'Invalid record fields')


def unique_strings(seq):
    return isinstance(seq, list) and all(string(v) for v in seq) and len(seq) == len(set(seq))


def keyed(seq, field):
    need(isinstance(seq, list), 'Expected record array')
    out = {}
    for row in seq:
        need(isinstance(row, dict) and string(row.get(field)), 'Missing record identifier')
        key = row[field]
        need(key not in out, 'Duplicate identifier: ' + key)
        out[key] = row
    return out


def validate_policy(policy, inventory):
    exact(policy, 'schema_version id version domains gates modes statuses failure_patterns criteria principles scope')
    need(policy['schema_version'] == '1.0' and policy['id'] == 'TRENDS-QA' and positive(policy['version']), 'Unsupported policy')
    need(string(policy['scope']), 'Missing policy scope')
    domains, gates = keyed(policy['domains'], 'id'), keyed(policy['gates'], 'id')
    need(tuple(domains) == DOMAINS and tuple(gates) == GATES, 'Missing or reordered QA domain/gate')
    for row in (*domains.values(), *gates.values()):
        exact(row, 'id name')
        need(string(row['name']), 'Missing domain or gate name')
    need(unique_strings(policy['modes']) and set(policy['modes']) == MODES, 'Invalid verification modes')
    need(unique_strings(policy['statuses']) and set(policy['statuses']) == STATUSES, 'Invalid result statuses')
    need(isinstance(policy['principles'], dict) and all(type(v) is bool for v in policy['principles'].values()), 'Principles require Boolean values')
    need(policy['principles'] == {'no_silent_pass': True, 'independent_verification': True,
         'continuous_discovery': True, 'evidence_based_acceptance': True, 'aggregate_score': False}, 'Invalid quality principles')
    patterns = keyed(policy['failure_patterns'], 'id')
    for row in patterns.values():
        exact(row, 'id name')
        need(re.fullmatch(r'FP-[0-9]{3}', row['id']) and string(row['name']), 'Invalid failure pattern')
    inspectors = keyed(inventory['inspectors'], 'path')
    need(all(r.get('applicability') in ('GENERIC', 'CURRENT_STATIC', 'HISTORICAL') for r in inspectors.values()), 'Invalid inspector applicability')
    criteria = keyed(policy['criteria'], 'id')
    for k, row in criteria.items():
        exact(row, 'id version domain gate mode severity method inspector readiness required threshold acceptance evidence patterns')
        need(re.fullmatch(r'QA-0[1-8]-[0-9]{3}', k) and k.startswith(row['domain'] + '-'), 'Invalid criterion identity')
        need(positive(row['version']) and row['domain'] in domains and row['gate'] in gates, 'Invalid criterion version/domain/gate')
        need(row['mode'] in MODES and row['severity'] in SEVERITIES and row['readiness'] in READINESS, 'Invalid criterion classification')
        need(type(row['required']) is bool and row['threshold'] in ('DEFINED','UNDEFINED'), 'Invalid criterion requirement or threshold')
        need(string(row['method']) and string(row['acceptance']), 'Missing method or acceptance')
        need(unique_strings(row['evidence']) and bool(row['evidence']), 'Invalid evidence requirements')
        need(unique_strings(row['patterns']) and bool(row['patterns']) and set(row['patterns']) <= set(patterns), 'Unknown failure pattern')
        if row['readiness'] == 'BOUND_CANDIDATE':
            bound = inspectors.get(row['inspector'])
            need(bound is not None and bound['applicability'] != 'HISTORICAL', 'Unregistered or historical inspector')
        else:
            need(row['inspector'] is None, 'Manual/unimplemented binding must be explicit')
    need({r['domain'] for r in criteria.values()} == set(DOMAINS), 'Uncovered domain')
    need({r['gate'] for r in criteria.values()} == set(GATES), 'Uncovered gate')
    need({r['mode'] for r in criteria.values()} == MODES, 'Uncovered verification mode')
    return criteria


def validate_plan(plan, policy, inventory):
    criteria = validate_policy(policy, inventory)
    exact(plan, 'schema_version revision scope policy_sha256 decisions')
    need(plan['schema_version'] == '1.0' and string(plan['revision']) and string(plan['scope']), 'Invalid plan')
    need(plan['policy_sha256'] == fingerprint(policy), 'Stale policy in plan')
    decisions = keyed(plan['decisions'], 'criterion_id')
    need(set(decisions) == set(criteria), 'Every criterion requires an applicability decision')
    for k, row in decisions.items():
        exact(row, 'criterion_id criterion_version applicability reason approval_ref')
        need(row['criterion_version'] == criteria[k]['version'] and positive(row['criterion_version']), 'Stale criterion in plan')
        need(row['applicability'] in ('APPLICABLE','NOT_APPLICABLE') and string(row['reason']), 'Invalid applicability decision')
        if row['applicability'] == 'NOT_APPLICABLE':
            need(string(row['approval_ref']), 'N/A requires independent approval reference')
        else:
            need(row['approval_ref'] is None, 'Unexpected applicability approval')
    return decisions


def validate_context(context, policy, plan):
    exact(context, 'target_sha256 inspector_sha256 environment_sha256 case_sha256 fixture_sha256 policy_sha256 plan_sha256')
    need(all(sha(v) for v in context.values()), 'Missing or invalid snapshot pin')
    need(context['policy_sha256'] == fingerprint(policy) and context['plan_sha256'] == fingerprint(plan), 'Stale specification/plan')


SNAPSHOT_KEYS = {'target_sha256', 'inspector_sha256', 'environment_sha256', 'case_sha256', 'fixture_sha256'}


def verify_snapshot_bindings(context, bindings, root):
    """Check actual snapshot manifest bytes, not merely matching submitted pins.

    The contents of manifests still need independent assessment against reality.
    """
    need(isinstance(bindings, dict) and set(bindings) == SNAPSHOT_KEYS, 'Missing snapshot binding')
    need(all(string(p) for p in bindings.values()) and len(set(bindings.values())) == len(bindings), 'Invalid or duplicate snapshot paths')
    resolved = set()
    for key, path in bindings.items():
        actual = artifact(root, path)
        need(actual['path'] not in resolved, 'Duplicate snapshot path')
        resolved.add(actual['path'])
        need(actual['sha256'] == context[key], 'Snapshot artifact hash mismatch: ' + key)


def validate_results(records, policy, inventory, plan, expected_context, evidence_root, snapshot_bindings):
    criteria = validate_policy(policy, inventory)
    decisions = validate_plan(plan, policy, inventory)
    validate_context(expected_context, policy, plan)
    verify_snapshot_bindings(expected_context, snapshot_bindings, evidence_root)
    results = keyed(records, 'criterion_id')
    need(set(results) <= set(criteria), 'Unknown criterion result')
    for k, row in results.items():
        exact(row, 'criterion_id criterion_version run_id context status reason evidence')
        criterion = criteria[k]
        need(positive(row['criterion_version']) and row['criterion_version'] == criterion['version'], 'Stale result criterion')
        need(string(row['run_id']) and string(row['reason']) and row['status'] in STATUSES, 'Invalid result metadata')
        validate_context(row['context'], policy, plan)
        need(row['context'] == expected_context, 'Stale result context')
        decision = decisions[k]
        status = row['status']
        need((status == 'NOT_APPLICABLE') == (decision['applicability'] == 'NOT_APPLICABLE'), 'Result contradicts applicability')
        refs = keyed(row['evidence'], 'path')
        evidence_types = set()
        for ref in refs.values():
            exact(ref, 'path sha256 kind')
            need(sha(ref['sha256']) and string(ref['kind']), 'Invalid evidence reference')
            need(artifact(evidence_root, ref['path'])['sha256'] == ref['sha256'], 'Evidence hash mismatch')
            evidence_types.add(ref['kind'])
        if status == 'PASS':
            need(criterion['readiness'] != 'NOT_IMPLEMENTED', 'Unimplemented criterion cannot PASS')
            need(criterion['threshold'] == 'DEFINED', 'Undefined threshold cannot PASS')
            need(set(criterion['evidence']) <= evidence_types, 'Missing required PASS evidence')
        if status == 'FAIL':
            need(bool(refs), 'FAIL requires supporting evidence')
        if status == 'NOT_APPLICABLE':
            need(decision['approval_ref'] in refs and refs[decision['approval_ref']]['kind'] == 'applicability_review',
                 'N/A approval artifact required')
    missing = sorted(set(criteria) - set(results))
    return {'contract_status': 'VALID', 'recorded': len(results), 'missing': missing,
            'status_counts': {s: sum(r['status'] == s for r in results.values()) for s in sorted(STATUSES)},
            'snapshot_artifact_hashes': 'MATCH',
            'missing_required_applicable': [k for k in missing if criteria[k]['required'] and decisions[k]['applicability'] == 'APPLICABLE'],
            'evidence_authenticity': 'NOT_EVALUATED', 'criterion_truth': 'NOT_EVALUATED',
            'gate_status': 'NOT_EVALUATED'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    policy = load(args.root / POLICY)
    inventory = load(args.root / REGISTRY)
    criteria = validate_policy(policy, inventory)
    print(json.dumps({'specification_status': 'VALID', 'policy_sha256': fingerprint(policy),
        'domains': len(policy['domains']), 'gates': len(policy['gates']), 'criteria': len(criteria),
        'undefined_thresholds': sorted(k for k,r in criteria.items() if r['threshold'] == 'UNDEFINED'),
        'unimplemented': sorted(k for k,r in criteria.items() if r['readiness'] == 'NOT_IMPLEMENTED'),
        'gate_status': 'NOT_EVALUATED'}, sort_keys=True))


if __name__ == '__main__':
    main()
