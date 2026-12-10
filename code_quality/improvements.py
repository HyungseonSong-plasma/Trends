"""Validate roadmap scheduling and closure evidence references."""
from conformance import require, text, identifier
from versioning import artifact


def inspect_roadmap(doc, workspace):
    require(doc.get('schema_version') == '1.0', 'unsupported roadmap schema')
    revs, items = {}, {}
    for r in doc['revisions']:
        text(r['id'], 'revision id'); require(r['id'] not in revs, 'duplicate revision id')
        require(r['status'] in ('COMPLETED', 'NEXT', 'PLANNED', 'BLOCKED'), 'invalid revision status')
        revs[r['id']] = r
    for i in doc['improvements']:
        identifier(i['id'], r'RI[0-9]{2,}'); require(i['id'] not in items, 'duplicate improvement id')
        items[i['id']] = i
    issues, evidence = [], {}
    def issue(key, code):
        issues.append({'id': key, 'code': code})
    sources = set()
    for src in doc.get('sources', []):
        path = src['path']
        text(path, 'source path')
        identifier(src['sha256'], r'[0-9a-f]{64}')
        require(path not in sources, 'duplicate source path')
        sources.add(path)
        try:
            if artifact(workspace, path)['sha256'] != src['sha256']:
                issue(path, 'SOURCE_HASH_MISMATCH')
        except (ValueError, OSError):
            issue(path, 'MISSING_OR_UNSAFE_SOURCE')
    unbound = []
    for key, i in items.items():
        status, assigned = i['status'], i['revision']
        require(status in ('RESOLVED', 'SCHEDULED', 'UNPLANNED'), 'invalid improvement status')
        text(i['finding'], 'finding'); text(i['acceptance'], 'acceptance')
        if status == 'UNPLANNED':
            issue(key, 'UNPLANNED')
        if assigned not in revs or key not in revs[assigned]['improvements']:
            issue(key, 'MISSING_REVISION_LINK')
        elif status == 'SCHEDULED' and revs[assigned]['status'] == 'COMPLETED':
            issue(key, 'SCHEDULED_ON_COMPLETED_REVISION')
        refs = i['evidence_refs']; require(isinstance(refs, list) and len(refs) == len(set(refs)), 'invalid evidence refs')
        evidence[key] = []
        for ref in refs:
            try:
                evidence[key].append(artifact(workspace, ref))
            except (ValueError, OSError):
                issue(key, 'MISSING_OR_UNSAFE_EVIDENCE')
        bound = i.get('evidence_sha256')
        if bound is not None:
            require(isinstance(bound, dict) and set(bound) == set(refs), 'evidence hash mapping must match references')
            for sha in bound.values():
                identifier(sha, r'[0-9a-f]{64}')
            for entry in evidence[key]:
                if entry['sha256'] != bound[entry['path']]:
                    issue(key, 'EVIDENCE_HASH_MISMATCH')
        elif status == 'RESOLVED':
            unbound.append(key)
        if status == 'RESOLVED' and (not refs or not isinstance(i.get('closure_note'), str) or not i['closure_note'].strip()):
            issue(key, 'CLOSURE_WITHOUT_EVIDENCE_OR_NOTE')
    for key, r in revs.items():
        links = r['improvements']; require(isinstance(links, list) and len(links) == len(set(links)), 'duplicate revision links')
        for iid in links:
            if iid not in items or items[iid]['revision'] != key:
                issue(key, 'BROKEN_REVERSE_LINK')
    for finding in doc.get('original_findings', []):
        for iid in finding['follow_up']:
            if iid not in items:
                issue(finding['id'], 'BROKEN_FINDING_LINK')
    return {'status': 'NEEDS_REVIEW' if issues else 'PASS', 'issues': issues,
            'counts': {s: sum(i['status'] == s for i in items.values()) for s in ('RESOLVED','SCHEDULED','UNPLANNED')},
            'evidence_artifacts': evidence, 'unbound_historical_closures': unbound, 'closure_adequacy': 'NOT_EVALUATED'}
