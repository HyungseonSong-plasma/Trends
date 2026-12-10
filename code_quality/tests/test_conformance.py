import copy
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from conformance import inspect, load, ratio, symbols

HOME = Path(__file__).resolve().parents[1]


class FoundationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'target'
        self.spec = Path(self.tmp.name) / 'spec'
        self.root.mkdir()
        self.spec.mkdir()
        self.docs = {p.name: load(p) for p in (HOME/'specifications/layout').glob('*.json')}
        # Synthetic source inventory only. Never execute target source.
        for section in ('implementations', 'test_implementations'):
            for entry in self.docs['traceability.json'][section]:
                mod, sym = (entry['source'][key] for key in ('module', 'symbol'))
                p = self.root.joinpath(*mod.split('.')).with_suffix('.py')
                p.parent.mkdir(parents=True, exist_ok=True)
                if not p.exists():
                    p.write_text('raise RuntimeError("must not execute")\n')
                with p.open('a') as f:
                    if '.' not in sym:
                        f.write(f'def {sym}(): pass\n')
                    else:
                        cls, method = sym.split('.')
                        if f'class {cls}:' not in p.read_text():
                            f.write(f'class {cls}:\n')
                        f.write(f'    def {method}(self): pass\n')

    def report(self, evidence=None):
        for name, doc in self.docs.items():
            (self.spec/name).write_text(json.dumps(doc))
        return inspect(self.root, self.spec, evidence)

    def codes(self):
        return {g['code'] for g in self.report()['gaps']}

    def test_baseline_draft_not_conforming(self):
        r = self.report()
        self.assertEqual(r['design_status'], 'DRAFT')
        self.assertEqual(r['coverage']['implementation_trace']['numerator'], 9)
        self.assertEqual(r['coverage']['verification_trace']['numerator'], 7)
        self.assertEqual(r['counts']['realized_cases'], 8)
        self.assertEqual(r['conformance'], 'NOT_EVALUATED')
        self.assertTrue({'TG01', 'TG02', 'TG06', 'TG09'} <= {g['code'] for g in r['gaps']})

    def test_duplicate_requirement(self):
        self.docs['design.json']['requirements'].append(copy.deepcopy(self.docs['design.json']['requirements'][0]))
        with self.assertRaises(ValueError): self.report()

    def test_wrong_classification(self):
        self.docs['test_specifications.json']['tests'][0]['classification']['scope'] = 'regression'
        with self.assertRaises(ValueError): self.report()

    def test_invalid_revision_bool(self):
        self.docs['test_cases.json']['cases'][0]['revision'] = True
        with self.assertRaises(ValueError): self.report()

    def test_wrong_case_parent(self):
        self.docs['test_cases.json']['cases'][0]['test']['id'] = 'LY-T002'
        self.assertIn('TG05', self.codes())

    def test_wrong_criterion_owner(self):
        self.docs['test_specifications.json']['tests'][0]['requirement_refs'][0]['criteria'] = ['LY-R004-AC01']
        self.assertIn('TG05', self.codes())

    def test_wrong_requirement_version(self):
        self.docs['traceability.json']['implementations'][0]['requirements'][0]['revision'] = 2
        self.assertIn('TG05', self.codes())

    def test_duplicate_criterion_link(self):
        refs = self.docs['test_specifications.json']['tests'][0]['requirement_refs']
        refs.append(copy.deepcopy(refs[0]))
        with self.assertRaises(ValueError): self.report()

    def test_missing_symbol(self):
        self.docs['traceability.json']['implementations'][0]['source']['symbol'] = 'not_here'
        self.assertIn('TG05', self.codes())

    def test_untraced_product_and_test(self):
        with (self.root/'research_app/document/layout.py').open('a') as f: f.write('def undocumented(): pass\n')
        with (self.root/'tests/test_layout.py').open('a') as f: f.write('    def test_undocumented(self): pass\n')
        self.assertTrue({'TG03', 'TG04'} <= self.codes())

    def test_missing_case_implementation(self):
        self.docs['traceability.json']['test_implementations'].pop()
        self.assertIn('TG02', self.codes())
        self.assertEqual(self.report()['counts']['realized_cases'], 7)

    def test_zero_denominator(self):
        self.assertEqual(ratio(0, 0)['status'], 'NOT_APPLICABLE')
        self.assertIsNone(ratio(0, 0)['percent'])

    def test_json_duplicate_keys_and_nan(self):
        p = self.spec/'bad.json'
        for content in ('{"a":1,"a":2}', '{"a":NaN}'):
            p.write_text(content)
            with self.assertRaises(ValueError): load(p)

    def test_duplicate_implementation_link(self):
        refs = self.docs['traceability.json']['implementations'][0]['requirements']
        refs.append(copy.deepcopy(refs[0]))
        with self.assertRaises(ValueError): self.report()

    def test_not_applicable_requires_reason(self):
        req = self.docs['design.json']['requirements'][0]
        req['applicability'] = 'not_applicable'
        with self.assertRaises(ValueError): self.report()
        req['applicability_reason'] = 'Out of scope in this synthetic fixture.'
        self.assertEqual(self.report()['coverage']['implementation_trace']['denominator'], 9)

    def test_reverse_trace(self):
        r = self.report()['reverse_trace']
        self.assertIn('LY-R002', r['implementations']['research_app.document.layout.analyze_page'])
        self.assertIn('LY-R001-AC01', r['tests']['LY-T001'])
        self.assertEqual(r['test_implementations']['LY-T001-I001'], ['LY-T001-C001'])

    def test_bad_module_path(self):
        with self.assertRaises(ValueError): symbols(self.root, '../outside')

    def example_evidence(self):
        return {'schema_version':'1.0', 'runs':[{'run_id':str(uuid4()),
            'provenance':{k+'_sha256':'0'*64 for k in ('design','product','test_spec','test_code','fixture','environment')},
            'results':[{'test':{'id':'LY-T001','revision':1},'case':{'id':'LY-T001-C001','revision':1},
                'implementation':{'id':'LY-T001-I001','revision':1},'parameters':{},'attempt':1,'status':'PASS'}]}]}

    def test_pass_record_not_validated(self):
        r = self.report(self.example_evidence())
        self.assertEqual(r['counts']['registered_runs'], 1)
        self.assertEqual(r['rtm'][0]['evidence'], 'REGISTERED_UNASSESSED')
        self.assertEqual(r['coverage']['valid_evidence']['status'], 'NOT_EVALUATED')
        self.assertEqual(r['conformance'], 'NOT_EVALUATED')

    def test_duplicate_run_and_result(self):
        e = self.example_evidence(); e['runs'].append(copy.deepcopy(e['runs'][0]))
        with self.assertRaises(ValueError): self.report(e)
        e = self.example_evidence(); e['runs'][0]['results'].append(copy.deepcopy(e['runs'][0]['results'][0]))
        with self.assertRaises(ValueError): self.report(e)

    def test_parameter_instance_identity(self):
        e = self.example_evidence(); r = copy.deepcopy(e['runs'][0]['results'][0]); r['parameters']={'rotation':90}
        e['runs'][0]['results'].append(r)
        self.assertEqual(self.report(e)['counts']['registered_runs'], 1)

    def test_bad_evidence_revision(self):
        e = self.example_evidence(); e['runs'][0]['results'][0]['case']['revision'] = 2
        r = self.report(e)
        self.assertIn('TG05', {g['code'] for g in r['gaps']})
        self.assertEqual(r['rtm'][0]['evidence'], 'NOT_EVALUATED')

    def test_bad_uuid(self):
        e = self.example_evidence(); e['runs'][0]['run_id'] = 'not-a-uuid'
        with self.assertRaises(ValueError): self.report(e)


if __name__ == '__main__': unittest.main()
