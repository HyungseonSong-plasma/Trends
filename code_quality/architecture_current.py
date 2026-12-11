"""Static architecture checks for the installed root-layout product, not legacy profiles."""
import ast
import sys
import tomllib
from pathlib import Path
from architecture import imports, module_name

PUBLIC = {
    'core': set(),
    'collection': {'core.contracts'},
    'reader': {'core.contracts'},
    'document': {'core.contracts'},
    'storage': {'core.contracts', 'document.contracts', 'document.validation', 'document.evidence'},
}
CANDIDATES = (
    'fine_geometry_candidate', 'graphics_candidate', 'metadata_candidate',
    'reader_candidate', 'render_candidate', 'text_candidate',
    'physical_coordinates', 'text_grouping',
)
CANDIDATE_PUBLIC = {'core.contracts', 'reader.geometry'}
ENGINES = {'pymupdf', 'fitz', 'pymupdfb', 'pypdf', 'pypdfium2', 'PIL'}
PRODUCT_ENGINE = {'pymupdf'}
DEVELOPMENT = {'verification', 'quality', 'code_quality', 'tests'}


def inspect(root: Path) -> dict:
    root = root.resolve()
    errors = []
    # The packaging declaration is an independent source of product scope.
    try:
        config = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))
        setuptools = config['tool']['setuptools']
        if set(setuptools['packages']['find']['include']) != set(PUBLIC) or setuptools['py-modules'] != ['cli']:
            errors.append('Packaging scope differs from registered product modules')
    except (OSError, KeyError, TypeError, ValueError):
        errors.append('Missing or invalid packaging declaration')
    product = [root / 'cli.py']
    for layer in PUBLIC:
        directory = root / layer
        if not (directory / '__init__.py').is_file():
            errors.append(f'{layer}: missing package initializer')
        modules = sorted(directory.rglob('*.py'))
        if not any(p.name != '__init__.py' for p in modules):
            errors.append(f'{layer}: no implementation modules')
        product.extend(modules)
    candidate = [root / 'verification' / (name + '.py') for name in CANDIDATES]
    # Report newly added candidate modules rather than silently ignoring them.
    for p in sorted((root / 'verification').glob('*_candidate.py')):
        if not p.name.startswith('test_') and p not in candidate:
            errors.append(f'{p.relative_to(root)}: unregistered candidate')
    files = {}
    for p in product + candidate:
        if not p.is_file():
            errors.append(f'{p.relative_to(root)}: missing module')
        elif p.is_symlink() or not p.resolve().is_relative_to(root):
            errors.append(f'{p.relative_to(root)}: unsafe module path')
        else:
            name = module_name(p, root)
            if name in files:
                errors.append(f'{name}: duplicate module identity')
            files[name] = p
    graph = {name: set() for name in files}
    for name, path in files.items():
        owner = name.split('.')[0]
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        except (SyntaxError, UnicodeError, OSError) as exc:
            errors.append(f'{path.relative_to(root)}: {exc}')
            continue
        for line, target in imports(tree, name, path.name == '__init__.py', set(files)):
            top = target.split('.')[0]
            reason = None
            if target == '<invalid relative import>':
                reason = 'invalid relative import'
            elif top == 'research_app':
                reason = 'legacy product namespace'
            elif owner in PUBLIC or owner == 'cli':
                if top in DEVELOPMENT:
                    reason = 'product imports development code'
                elif top in PUBLIC or top == 'cli':
                    if target not in files:
                        reason = 'unresolved internal module'
                    elif owner in PUBLIC and top != owner and target not in PUBLIC[owner]:
                        reason = 'cross-package access outside public contract'
                elif top in ENGINES and (owner != 'reader' or top not in PRODUCT_ENGINE):
                    reason = 'unapproved PDF engine or engine outside reader'
                elif top == 'sqlite3' and owner != 'storage':
                    reason = 'database access outside storage'
                elif top not in sys.stdlib_module_names and top not in PRODUCT_ENGINE:
                    reason = 'unapproved external product import'
            elif owner == 'verification':
                if top in {'pymupdf', 'fitz', 'pymupdfb', 'sqlite3'}:
                    reason = 'legacy engine or database access in candidate'
                elif top in PUBLIC or top == 'cli':
                    if target not in CANDIDATE_PUBLIC or target not in files:
                        reason = 'candidate imports product implementation'
                elif top in DEVELOPMENT and target not in files:
                    reason = 'candidate imports non-candidate development code'
            if reason:
                errors.append(f'{path.relative_to(root)}:{line}: {reason}: {target}')
            if target in graph and target != name:
                graph[name].add(target)
    active, visited = [], set()
    def visit(name):
        if name in active:
            errors.append('import cycle: ' + ' -> '.join(active[active.index(name):] + [name]))
            return
        if name in visited:
            return
        active.append(name)
        for target in sorted(graph[name]):
            visit(target)
        active.pop()
        visited.add(name)
    for name in sorted(graph):
        visit(name)
    return {'status': 'FAIL' if errors else 'PASS',
            'scope': 'static root-layout imports only',
            'product_modules': sorted(k for k in files if k.split('.')[0] != 'verification'),
            'candidate_modules': sorted(k for k in files if k.split('.')[0] == 'verification'),
            'errors': sorted(set(errors)),
            'dynamic_imports': 'NOT_EVALUATED',
            'algorithm_correctness': 'NOT_EVALUATED'}
