import json
import tempfile
import unittest
from pathlib import Path
from architecture_current import inspect, PUBLIC, CANDIDATES
from inspector_audit import audit, REGISTRY

ROOT = Path(__file__).resolve().parents[2]

class InspectorAuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for layer in PUBLIC:
            self.write(layer+'/__init__.py','')
            self.write(layer+'/contracts.py','')
        self.write('reader/geometry.py','')
        self.write('document/evidence.py','')
        self.write('document/validation.py','')
        self.write('cli.py','from document.contracts import X\n')
        self.write('pyproject.toml','[tool.setuptools]\npy-modules = ["cli"]\n[tool.setuptools.packages.find]\ninclude = ["collection", "core", "reader", "document", "storage"]\n')
        for n in CANDIDATES:
            self.write('verification/'+n+'.py','')
    def write(self,path,source):
        p = self.root/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(source)
    def errors(self):
        return '\n'.join(inspect(self.root)['errors'])
    def test_valid_root(self):
        self.write('storage/contracts.py','from document.evidence import X\n')
        self.assertEqual(inspect(self.root)['status'],'PASS')
    def test_missing_module_fails(self):
        (self.root/'cli.py').unlink()
        self.assertIn('missing module',self.errors())
    def test_legacy_import_fails(self):
        self.write('core/contracts.py','import research_app.core.contracts\n')
        self.assertIn('legacy product namespace',self.errors())
    def test_development_dependency_fails(self):
        self.write('document/contracts.py','from code_quality import review\n')
        self.assertIn('product imports development code',self.errors())
    def test_nonpublic_dependency_fails(self):
        self.write('document/contracts.py','from reader.geometry import X\n')
        self.assertIn('cross-package access outside public contract',self.errors())
    def test_candidate_dependency_fails(self):
        self.write('verification/reader_candidate.py','from document.contracts import X\n')
        self.assertIn('candidate imports product implementation',self.errors())
    def test_database_and_engine_boundary(self):
        self.write('core/contracts.py','import sqlite3\nimport pymupdf\n')
        e=self.errors()
        self.assertIn('database access outside storage',e)
        self.assertIn('engine outside reader',e)
    def test_cycle_fails(self):
        self.write('document/contracts.py','from . import evidence\n')
        self.write('document/evidence.py','from . import contracts\n')
        self.assertIn('import cycle',self.errors())
    def test_unknown_candidate_fails(self):
        self.write('verification/new_candidate.py','')
        self.assertIn('unregistered candidate',self.errors())
    def test_actual_checkout_inventory(self):
        r=audit(ROOT,json.loads((ROOT/REGISTRY).read_text()))
        self.assertEqual(r['inventory_status'],'PASS')
        self.assertTrue(r['architecture']['product_modules'])
        self.assertEqual(r['quality_gate'],'NOT_EVALUATED')
        self.assertEqual(r['architecture']['status'],'PASS',r['architecture']['errors'])
    def test_missing_and_unregistered_inspector(self):
        self.write('code_quality/new.py','')
        r=audit(self.root,{'schema_version':'1.0','inspectors':[{'path':'old.py','applicability':'GENERIC','capability':'x','limitation':'y'}],'self_tests':[]})
        self.assertEqual(r['inventory_status'],'FAIL')
        self.assertEqual(r['missing'],['old.py'])
        self.assertEqual(r['unknown'],['new.py'])
    def test_packaging_scope_drift(self):
        self.write('pyproject.toml','[tool.setuptools]\npy-modules = ["cli","extra"]\n[tool.setuptools.packages.find]\ninclude = ["collection","core","reader","document","storage"]\n')
        self.assertIn('Packaging scope differs',self.errors())
    def test_missing_packaging_declaration(self):
        (self.root/'pyproject.toml').unlink()
        self.assertIn('Missing or invalid packaging declaration',self.errors())
    def test_unsafe_test_inventory_path(self):
        with self.assertRaises(ValueError):
            audit(self.root,{'schema_version':'1.0','inspectors':[],'self_tests':['../cli.py']})
    def test_symlink_test_inventory_path(self):
        self.write('code_quality/test_real.py','')
        (self.root/'code_quality/test_alias.py').symlink_to(self.root/'code_quality/test_real.py')
        with self.assertRaises(ValueError):
            audit(self.root,{'schema_version':'1.0','inspectors':[],'self_tests':['test_alias.py']})
