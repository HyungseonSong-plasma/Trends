import json
from pathlib import Path
import tempfile
import unittest

from review import compare_layout, snapshot, test_count, static_layout, review, HOME
from architecture import check_architecture


class ReviewTests(unittest.TestCase):
    def test_timing_only_change(self):
        self.assertTrue(compare_layout({'pages':[{'elapsed_ms':1,'ids':[1,2]}]},
                                       {'pages':[{'elapsed_ms':5,'ids':[1,2]}]}))

    def test_order_change_not_ignored(self):
        self.assertFalse(compare_layout({'ids':[1,2]}, {'ids':[2,1]}))

    def test_missing_result_not_pass(self):
        self.assertFalse(compare_layout({}, {'readers':{'legacy':[]}}))
        self.assertEqual(test_count('OK'),0)
        self.assertEqual(test_count('Ran 47 tests in 0.8s'),47)

    def test_snapshot_detects_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); p=root/'a.py'; p.write_text('a=1')
            old=snapshot(root); p.write_text('a=2')
            self.assertNotEqual(old,snapshot(root))

    def test_stale_commands_and_literals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); p=root/'research_app/document/layout.py'; p.parent.mkdir(parents=True)
            p.write_text('def f():\n    return 0.3\n')
            (root/'README.md').write_text('python -m quality.check_quality')
            functions, stale=static_layout(root)
            self.assertEqual(functions[0]['fractional_literals'][0]['value'],.3)
            self.assertEqual(len(stale),1)

    def test_forbidden_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); p=root/'research_app/document/layout.py'; p.parent.mkdir(parents=True); p.touch()
            with self.assertRaises(ValueError): review(root,root/'reports',[])

    def test_architecture_missing_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(check_architecture(Path(tmp)))

    def test_frozen_reference(self):
        from review import digest
        manifest=json.loads((HOME/'baseline/manifest.json').read_text())
        self.assertEqual(len(manifest['protected_product']),20)
        self.assertEqual(digest(HOME/'baseline/layout_rev03_01.json'),manifest['layout_baseline_sha256'])


if __name__=='__main__': unittest.main()
