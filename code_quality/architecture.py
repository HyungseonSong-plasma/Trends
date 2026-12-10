"""Static import boundaries for the product and experimental reader code."""
from __future__ import annotations

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

# Cross-package access is restricted to these actual public contracts.
PUBLIC = {
    'core': set(),
    'collection': {'research_app.core.contracts'},
    'reader': {'research_app.core.contracts'},
    'document': {'research_app.core.contracts'},
    'storage': {'research_app.core.contracts', 'research_app.document.contracts',
                'research_app.document.validation'},
}
ENGINES = {'pymupdf', 'fitz', 'pymupdfb', 'pypdf', 'pypdfium2', 'PIL'}
CANDIDATE_PUBLIC = {'research_app.core.contracts', 'research_app.reader.geometry'}


def module_name(path: Path, root: Path) -> str:
    parts = path.relative_to(root).with_suffix('').parts
    return '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)


def imports(
    tree: ast.AST, module: str, package: bool, known: set[str]
) -> Iterator[tuple[int, str]]:
    """Resolve static imports, including relative and from-package imports."""
    parent = module.split('.') if package else module.split('.')[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if node.level > len(parent):
                    yield node.lineno, '<invalid relative import>'
                    continue
                prefix = parent[:len(parent) - node.level + 1]
                base = '.'.join(prefix + ([node.module] if node.module else []))
            else:
                base = node.module or ''
            targets = [f'{base}.{alias.name}' for alias in node.names]
            if not all(target in known for target in targets):
                yield node.lineno, base
            for target in targets:
                if target in known:
                    yield node.lineno, target


def layer(module: str) -> str:
    parts = module.split('.')
    return parts[1] if len(parts) > 1 else ''


def check_architecture(root: Path) -> list[str]:
    product = sorted((root / 'research_app').rglob('*.py'))
    candidates = sorted(p for p in (root / 'verification').glob('*_candidate.py')
                        if not p.name.startswith('test_'))
    candidates += [root / 'verification' / name for name in
                   ('physical_coordinates.py', 'text_grouping.py')]
    candidates = [p for p in candidates if p.is_file()]
    files = {module_name(p, root): p for p in product + candidates}
    if not product:
        return ['research_app: no product modules found']
    if not candidates:
        return ['verification: no candidate modules found']
    graph: dict[str, set[str]] = {m: set() for m in files}
    errors: list[str] = []
    for module, file in files.items():
        try:
            tree = ast.parse(file.read_text(encoding='utf-8'), filename=str(file))
        except (SyntaxError, UnicodeError) as exc:
            errors.append(f'{file.relative_to(root)}: {exc}')
            continue
        for line, target in imports(tree, module, file.name == '__init__.py', set(files)):
            top = target.split('.')[0]
            reason = None
            if target == '<invalid relative import>':
                reason = 'invalid relative import'
            elif module.startswith('research_app'):
                owner = layer(module)
                entrypoints = {'research_app', 'research_app.cli', 'research_app.__main__'}
                if owner not in PUBLIC and module not in entrypoints:
                    reason = 'unregistered product layer'
                elif top == 'verification' or top == 'quality' or top == 'tests':
                    reason = 'product imports development code'
                elif top == 'research_app':
                    if target not in files:
                        reason = 'unresolved internal module'
                    elif owner in PUBLIC and layer(target) != owner and target not in PUBLIC[owner]:
                        # Importing a package solely to reach an approved submodule
                        # is still disallowed; import the public module explicitly.
                        reason = 'cross-package access outside public contract'
                elif top in ENGINES and owner != 'reader':
                    reason = 'PDF engine outside reader'
                elif top == 'sqlite3' and owner != 'storage':
                    reason = 'database access outside storage'
                elif top not in sys.stdlib_module_names and top not in ENGINES:
                    reason = 'unapproved external product import'
            elif top in {'pymupdf', 'fitz', 'pymupdfb', 'sqlite3'}:
                reason = 'legacy engine or database access in candidate'
            elif top == 'research_app' and target not in CANDIDATE_PUBLIC:
                reason = 'candidate imports product implementation'
            elif top == 'verification' and target not in files:
                reason = 'candidate imports non-candidate verification code'
            if reason:
                errors.append(f'{file.relative_to(root)}:{line}: {reason}: {target}')
            if target in graph and target != module:
                graph[module].add(target)
    # Static import cycles, including imports inside functions / TYPE_CHECKING.
    visited: set[str] = set()
    active: list[str] = []

    def visit(module: str) -> None:
        if module in active:
            errors.append('import cycle: ' + ' -> '.join(active[active.index(module):] + [module]))
            return
        if module in visited:
            return
        active.append(module)
        for target in sorted(graph[module]):
            visit(target)
        active.pop()
        visited.add(module)

    for module in sorted(graph):
        visit(module)
    return sorted(set(errors))


if __name__ == '__main__':
    problems = check_architecture(Path(__file__).resolve().parents[1])
    print('\n'.join(problems) if problems else 'Static architecture checks passed.')
    sys.exit(bool(problems))
