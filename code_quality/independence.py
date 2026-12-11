"""Bounded static oracle/provenance screening, not proof of independence."""
import ast
from collections import defaultdict
from conformance import require, text, fields, identifier
from versioning import artifact


def function(path, name):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    matches = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    require(len(matches) == 1, f'expected one top-level function: {name}')
    return matches[0], tree


def body_signature(node):
    return ast.dump(ast.Module(body=node.body, type_ignores=[]), include_attributes=False)


def local_dependency_flags(workspace, source, namespace):
    """Bounded absolute local-import traversal, including package initializers."""
    workspace = workspace.resolve()
    pending = [workspace / source]
    seen, flags = set(), set()
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        if len(seen) > 256:
            flags.add('DEPENDENCY_SCAN_LIMIT')
            break
        artifact(workspace, path.relative_to(workspace).as_posix())
        tree = ast.parse(path.read_text(encoding='utf-8'))
        # Explicit imported aliases are conservatively flagged; no dataflow proof.
        dynamic_names = {'__import__', 'import_module', 'eval', 'exec'}
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and not n.level:
                for a in n.names:
                    if (n.module == 'importlib' and a.name == 'import_module' or
                            n.module == 'builtins' and a.name in ('__import__', 'eval', 'exec')):
                        dynamic_names.add(a.asname or a.name)
        for n in ast.walk(tree):
            modules = []
            if isinstance(n, ast.Import):
                modules = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                if n.level:
                    flags.add('RELATIVE_IMPORT_REVIEW')
                    continue
                if n.module:
                    modules = [n.module] + [n.module + '.' + a.name for a in n.names if a.name != '*']
            elif isinstance(n, ast.Call) and (
                isinstance(n.func, ast.Name) and n.func.id in dynamic_names
                or isinstance(n.func, ast.Attribute) and n.func.attr in ('import_module', '__import__', 'eval', 'exec')):
                flags.add('DYNAMIC_DEPENDENCY_REVIEW')
            for name in modules:
                if name == namespace or name.startswith(namespace + '.'):
                    flags.add('LOCAL_TARGET_DEPENDENCY_REVIEW')
                parts = name.split('.')
                for i in range(1, len(parts)+1):
                    module = workspace.joinpath(*parts[:i])
                    for candidate in (module.with_suffix('.py'), module / '__init__.py'):
                        if candidate.is_file() and candidate not in seen:
                            pending.append(candidate)
    return sorted(flags)


def assess(doc, workspace):
    fields(doc, ('schema_version', 'oracles', 'datasets'))
    require(doc['schema_version'] == '1.0', 'unsupported independence schema')
    require(isinstance(doc['oracles'], list) and isinstance(doc['datasets'], list), 'expected lists')
    results, ids = [], set()
    for item in doc['oracles']:
        fields(item, ('id', 'kind', 'source', 'target', 'derivation', 'limitations'))
        key = item['id']; text(key, 'oracle id'); require(key not in ids, 'duplicate oracle id'); ids.add(key)
        for k in ('derivation', 'limitations'): text(item[k], k)
        require(item['kind'] in ('reference_candidate', 'regression', 'differential', 'target_derived', 'unknown'), 'unknown oracle kind')
        flags = []
        refs = []
        for field in ('source', 'target'):
            ref = item[field]
            fields(ref, ('path', 'sha256', 'symbol'), ('module',) if field == 'target' else ())
            if field == 'target':
                identifier(ref.get('module'), r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*')
            identifier(ref['sha256'], r'[0-9a-f]{64}')
            identifier(ref['symbol'], r'[A-Za-z_]\w*')
            actual = artifact(workspace, ref['path'])
            if actual['sha256'] != ref['sha256']:
                flags.append(f'{field.upper()}_HASH_MISMATCH')
            refs.append(ref)
        source, target = refs
        if source['path'] == target['path']:
            flags.append('SHARED_SOURCE')
        node, tree = function(workspace / source['path'], source['symbol'])
        target_node, _ = function(workspace / target['path'], target['symbol'])
        if body_signature(node) == body_signature(target_node):
            flags.append('IDENTICAL_FUNCTION_BODY')
        # Module imports are conservative: a shared runner can be flagged even if unused by oracle.
        namespace = target['module'].split('.')[0]
        def target_import(name):
            return name == namespace or name.startswith(namespace + '.')
        for n in ast.walk(tree):
            if ((isinstance(n, ast.ImportFrom) and target_import(n.module or ''))
                    or (isinstance(n, ast.Import) and any(target_import(a.name) for a in n.names))):
                flags.append('TARGET_NAMESPACE_IMPORT_REVIEW')
                break
        for n in ast.walk(node):
            if isinstance(n, ast.Call) and ((isinstance(n.func, ast.Name) and n.func.id == target['symbol']) or (isinstance(n.func, ast.Attribute) and n.func.attr == target['symbol'])):
                flags.append('DIRECT_TARGET_CALL_REVIEW'); break
        flags.extend(local_dependency_flags(workspace, source['path'], namespace))
        status = 'NEEDS_REVIEW' if flags else ('REVIEW_REQUIRED' if item['kind'] in ('reference_candidate', 'unknown') else 'NOT_INDEPENDENT_REFERENCE')
        results.append({'id': key, 'kind': item['kind'], 'status': status, 'flags': flags})
    datasets = []
    exposed_hashes = set()
    groups = defaultdict(list)
    for item in doc['datasets']:
        fields(item, ('id', 'path', 'sha256', 'roles', 'development_exposed'))
        key = item['id']; text(key, 'dataset id'); require(key not in ids, 'duplicate dataset id'); ids.add(key)
        identifier(item['sha256'], r'[0-9a-f]{64}')
        roles = item['roles']; require(isinstance(roles, list) and bool(roles) and len(roles) == len(set(roles)) and set(roles) <= {'development', 'regression', 'reference', 'holdout'}, 'invalid dataset roles')
        require(type(item['development_exposed']) is bool, 'development exposure must be boolean')
        flags = []
        if artifact(workspace, item['path'])['sha256'] != item['sha256']:
            flags.append('DATASET_HASH_MISMATCH')
        if 'holdout' in roles and (item['development_exposed'] or 'development' in roles):
            flags.append('HOLDOUT_EXPOSED')
        entry = {'id': key, 'roles': roles, 'flags': flags, 'status': 'NEEDS_REVIEW' if flags else 'RECORDED_UNASSESSED'}
        datasets.append(entry)
        groups[item['sha256']].append(entry)
        if item['development_exposed'] or 'development' in roles or 'regression' in roles:
            exposed_hashes.add(item['sha256'])
    for sha in exposed_hashes:
        for entry in groups[sha]:
            if 'holdout' in entry['roles'] and 'HOLDOUT_EXPOSED' not in entry['flags']:
                entry['flags'].append('HOLDOUT_DUPLICATE_EXPOSED')
                entry['status'] = 'NEEDS_REVIEW'
    status = 'NEEDS_REVIEW' if any(x['flags'] for x in results + datasets) else 'REVIEW_REQUIRED'
    return {'status': status, 'oracles': results, 'datasets': datasets, 'independence': 'NOT_EVALUATED',
            'scope': 'artifact hash and bounded static screening; no semantic or transitive independence proof'}
