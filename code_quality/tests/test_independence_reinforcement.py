from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from independence import local_dependency_flags


class DependencyTests(unittest.TestCase):
    def test_aliased_transitive_cycle(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'oracle.py').write_text('import helper as h\ndef ref(x): return h.calc(x)\n')
            (root/'helper.py').write_text('import oracle\nfrom target import f as calc\n')
            (root/'target.py').write_text('def f(x): return x\n')
            self.assertEqual(local_dependency_flags(root, 'oracle.py', 'target'), ['LOCAL_TARGET_DEPENDENCY_REVIEW'])

    def test_dynamic_and_relative_imports(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'oracle.py').write_text('from .helper import f\nimport importlib\nmod = importlib.import_module("target")\n')
            self.assertEqual(local_dependency_flags(root, 'oracle.py', 'target'), ['DYNAMIC_DEPENDENCY_REVIEW', 'RELATIVE_IMPORT_REVIEW'])

    def test_package_initializer(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'pkg').mkdir()
            (root/'oracle.py').write_text('import pkg.helper\n')
            (root/'pkg/__init__.py').write_text('import target\n')
            (root/'pkg/helper.py').write_text('pass\n')
            self.assertEqual(local_dependency_flags(root, 'oracle.py', 'target'), ['LOCAL_TARGET_DEPENDENCY_REVIEW'])
