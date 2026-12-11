import copy
import tempfile
import unittest
from pathlib import Path
from quality_specification import (POLICY, REGISTRY, validate_policy, validate_plan,
    validate_results, fingerprint)
from conformance import load
from versioning import artifact

ROOT = Path(__file__).resolve().parents[2]

class QualitySpecificationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.policy = load(ROOT / POLICY)
        self.inventory = load(ROOT / REGISTRY)
        self.criteria = validate_policy(self.policy, self.inventory)
        self.plan = {'schema_version':'1.0','revision':'TEST','scope':'synthetic test only',
            'policy_sha256':fingerprint(self.policy),'decisions':[
                {'criterion_id':k,'criterion_version':v['version'],'applicability':'APPLICABLE',
                 'reason':'synthetic applicability','approval_ref':None}
                for k,v in self.criteria.items()]}
        self.context = {k:'0'*64 for k in ('target_sha256','inspector_sha256','environment_sha256','case_sha256','fixture_sha256')}
        self.context.update(policy_sha256=fingerprint(self.policy),plan_sha256=fingerprint(self.plan))
    def pin_plan(self):
        self.context['plan_sha256']=fingerprint(self.plan)
    def ref(self, kind, name=None):
        name = name or kind+'.json'
        (self.root/name).write_text('synthetic '+kind)
        return {'path':name,'kind':kind,'sha256':artifact(self.root,name)['sha256']}
    def record(self,k='QA-02-001',status='PASS'):
        return {'criterion_id':k,'criterion_version':self.criteria[k]['version'],
                'run_id':'synthetic-run','context':copy.deepcopy(self.context),'status':status,
                'reason':'synthetic expected result','evidence':[self.ref(kind) for kind in self.criteria[k]['evidence']]}
    def check(self,rows):
        return validate_results(rows,self.policy,self.inventory,self.plan,self.context,self.root)
    def test_actual_policy(self):
        self.assertEqual(len(self.criteria),22)
        self.assertEqual(len(self.policy['domains']),8)
        self.assertEqual(len(self.policy['gates']),5)
    def test_valid_result_does_not_approve_gate(self):
        report=self.check([self.record()])
        self.assertEqual(report['contract_status'],'VALID')
        self.assertEqual(report['gate_status'],'NOT_EVALUATED')
        self.assertEqual(len(report['missing_required_applicable']),21)
    def test_missing_results_not_silent_pass(self):
        self.assertEqual(len(self.check([])['missing_required_applicable']),22)
    def test_duplicate_criterion(self):
        self.policy['criteria'].append(copy.deepcopy(self.policy['criteria'][0]))
        with self.assertRaises(ValueError): validate_policy(self.policy,self.inventory)
    def test_missing_domain(self):
        self.policy['domains'].pop()
        with self.assertRaises(ValueError): validate_policy(self.policy,self.inventory)
    def test_missing_gate(self):
        self.policy['gates'].pop()
        with self.assertRaises(ValueError): validate_policy(self.policy,self.inventory)
    def test_historical_inspector_rejected(self):
        self.policy['criteria'][0]['inspector']='review.py'
        with self.assertRaises(ValueError): validate_policy(self.policy,self.inventory)
    def test_undeclared_inspector_rejected(self):
        self.policy['criteria'][0]['inspector']='not_here.py'
        with self.assertRaises(ValueError): validate_policy(self.policy,self.inventory)
    def test_plan_requires_all_criteria(self):
        self.plan['decisions'].pop()
        with self.assertRaises(ValueError): validate_plan(self.plan,self.policy,self.inventory)
    def test_stale_policy(self):
        self.plan['policy_sha256']='1'*64
        with self.assertRaises(ValueError): validate_plan(self.plan,self.policy,self.inventory)
    def test_stale_result(self):
        row=self.record()
        row['context']['target_sha256']='1'*64
        with self.assertRaises(ValueError): self.check([row])
    def test_stale_criterion(self):
        row=self.record()
        row['criterion_version']=2
        with self.assertRaises(ValueError): self.check([row])
    def test_missing_evidence(self):
        row=self.record(); row['evidence']=[]
        with self.assertRaises(ValueError): self.check([row])
    def test_forged_artifact(self):
        row=self.record(); (self.root/row['evidence'][0]['path']).write_text('tampered')
        with self.assertRaises(ValueError): self.check([row])
    def test_unsafe_artifact(self):
        row=self.record(); row['evidence'][0]['path']='../outside'
        with self.assertRaises(ValueError): self.check([row])
    def test_duplicate_record(self):
        row=self.record()
        with self.assertRaises(ValueError): self.check([row,row])
    def test_undefined_threshold(self):
        row=self.record('QA-06-001')
        self.criteria['QA-06-001']['readiness']='MANUAL'
        self.plan['policy_sha256']=fingerprint(self.policy)
        self.context['policy_sha256']=fingerprint(self.policy); self.pin_plan()
        row['context']=copy.deepcopy(self.context)
        with self.assertRaisesRegex(ValueError,'Undefined threshold'): self.check([row])
    def test_unimplemented_cannot_pass(self):
        with self.assertRaisesRegex(ValueError,'Unimplemented'): self.check([self.record('QA-07-001')])
    def test_unknown_is_not_pass(self):
        row=self.record(status='UNKNOWN'); row['evidence']=[]
        self.assertEqual(self.check([row])['gate_status'],'NOT_EVALUATED')
    def test_fail_without_evidence(self):
        row=self.record(status='FAIL'); row['evidence']=[]
        with self.assertRaises(ValueError): self.check([row])
    def test_na_requires_approval(self):
        self.plan['decisions'][0]['applicability']='NOT_APPLICABLE'
        with self.assertRaises(ValueError): validate_plan(self.plan,self.policy,self.inventory)
    def test_na_requires_artifact_and_matching_plan(self):
        k=self.plan['decisions'][0]['criterion_id']
        self.plan['decisions'][0].update(applicability='NOT_APPLICABLE',approval_ref='na.json')
        self.pin_plan()
        row=self.record(k,status='NOT_APPLICABLE')
        with self.assertRaises(ValueError): self.check([row])
        row['evidence']=[self.ref('applicability_review','na.json')]
        self.assertEqual(self.check([row])['contract_status'],'VALID')
    def test_na_cannot_replace_applicable(self):
        with self.assertRaises(ValueError): self.check([self.record(status='NOT_APPLICABLE')])
