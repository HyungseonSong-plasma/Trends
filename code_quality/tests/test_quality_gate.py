import copy
import tempfile
import unittest
from pathlib import Path
from conformance import load
from quality_specification import POLICY, fingerprint
from quality_gate import evaluate, verify_bundle_pin, verify_evidence_manifest
from versioning import artifact

ROOT=Path(__file__).resolve().parents[2]

class QualityGateTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.policy=load(ROOT/POLICY)
        self.inv=load(ROOT/'knowledgeGraph/quality/cq_rev05d/inspector_inventory.json')
        self.plan={'schema_version':'1.0','revision':'SYNTHETIC','scope':'gate fixture only','policy_sha256':fingerprint(self.policy),
                   'decisions':[{'criterion_id':c['id'],'criterion_version':c['version'],'applicability':'APPLICABLE','reason':'synthetic','approval_ref':None} for c in self.policy['criteria']]}
        self.bindings={k:k+'.json' for k in ('target_sha256','inspector_sha256','environment_sha256','case_sha256','fixture_sha256')}
        self.ctx={}
        for k,p in self.bindings.items():
            (self.root/p).write_text(k);self.ctx[k]=artifact(self.root,p)['sha256']
        self.ctx.update(policy_sha256=fingerprint(self.policy),plan_sha256=fingerprint(self.plan))
        self.rows=[];self.reviews=[]
    def ref(self,name,kind):
        (self.root/name).write_text('synthetic '+kind)
        return {'path':name,'kind':kind,'sha256':artifact(self.root,name)['sha256']}
    def add(self,k,status='PASS',approved=True):
        c=next(c for c in self.policy['criteria'] if c['id']==k)
        refs=[self.ref(k+'-'+kind+'.json',kind) for kind in c['evidence']] if status=='PASS' else []
        if status=='NOT_APPLICABLE':
            refs=[self.ref(k+'-na.json','applicability_review')]
        row={'criterion_id':k,'criterion_version':c['version'],'run_id':'synthetic','context':dict(self.ctx),'status':status,'reason':'synthetic','evidence':refs}
        self.rows.append(row)
        if approved:
            self.reviews.append({'criterion_id':k,'result_sha256':fingerprint(row),'context_sha256':fingerprint(self.ctx),
                                 'reviewer':'reviewer','executor':'executor','decision':'APPROVED','reason':'synthetic'})
    def g1(self):
        for c in self.policy['criteria']:
            if c['gate']=='G1': self.add(c['id'])
    def check(self,gate='G1',pin=True):
        return evaluate(self.policy,self.inv,self.plan,self.ctx,self.rows,self.bindings,self.root,self.reviews,
                        fingerprint(self.reviews) if self.reviews and pin else None,gate)
    def test_positive_gate(self):
        self.g1();self.assertEqual(self.check()['status'],'PASS')
    def test_missing_result(self):
        self.assertEqual(self.check()['status'],'BLOCKED')
    def test_missing_review(self):
        self.g1();self.reviews.pop();self.assertEqual(self.check()['status'],'BLOCKED')
    def test_untrusted_review(self):
        self.g1()
        with self.assertRaises(ValueError): self.check(pin=False)
    def test_stale_review(self):
        self.g1();self.reviews[0]['result_sha256']='0'*64
        with self.assertRaises(ValueError): self.check()
    def test_self_review(self):
        self.g1();self.reviews[0]['reviewer']=' EXECUTOR '
        with self.assertRaises(ValueError): self.check()
    def test_rejected_review(self):
        self.g1();self.reviews[0]['decision']='REJECTED';self.assertEqual(self.check()['status'],'BLOCKED')
    def test_previous_gate_block(self):
        for c in self.policy['criteria']:
            if c['gate']=='G2': self.add(c['id'])
        r=self.check('G2');self.assertEqual(r['status'],'BLOCKED');self.assertTrue(r['stages'][1]['prior_gate_blocked'])
    def test_unimplemented_and_undefined(self):
        r=self.check('G5')
        all_rows=[x for s in r['stages'] for x in s['criteria']]
        self.assertTrue(any('UNDEFINED_THRESHOLD' in x['reasons'] for x in all_rows))
        self.assertTrue(any('NOT_IMPLEMENTED' in x['reasons'] for x in all_rows))
        self.assertEqual(r['status'],'BLOCKED')
    def test_na_needs_review(self):
        k=next(c['id'] for c in self.policy['criteria'] if c['gate']=='G1')
        d=next(d for d in self.plan['decisions'] if d['criterion_id']==k)
        d.update(applicability='NOT_APPLICABLE',approval_ref=k+'-na.json')
        self.ctx['plan_sha256']=fingerprint(self.plan)
        self.add(k,'NOT_APPLICABLE',approved=False)
        for c in self.policy['criteria']:
            if c['gate']=='G1' and c['id']!=k:self.add(c['id'])
        self.assertEqual(self.check()['status'],'BLOCKED')
    def test_bundle_pin_tamper(self):
        ref=self.ref('bundle.json','bundle')
        verify_bundle_pin(self.root,ref['sha256'])
        (self.root/'bundle.json').write_text('tampered')
        with self.assertRaisesRegex(ValueError,'Bundle pin mismatch'): verify_bundle_pin(self.root,ref['sha256'])
    def test_manifest_tamper(self):
        (self.root/'controller.json').write_text('{"status":"PASS"}')
        self.ref('log.txt','log')
        manifest=[artifact(self.root,n) for n in ('controller.json','log.txt')]
        verify_evidence_manifest(self.root,manifest)
        (self.root/'log.txt').write_text('tampered')
        with self.assertRaisesRegex(ValueError,'Execution artifact mismatch'): verify_evidence_manifest(self.root,manifest)
    def test_manifest_failed_controller(self):
        (self.root/'controller.json').write_text('{"status":"FAIL"}')
        with self.assertRaisesRegex(ValueError,'Controller did not pass'):
            verify_evidence_manifest(self.root,[artifact(self.root,'controller.json')])
    def test_review_pin_mismatch(self):
        self.g1()
        with self.assertRaisesRegex(ValueError,'Review pin mismatch'):
            evaluate(self.policy,self.inv,self.plan,self.ctx,self.rows,self.bindings,self.root,self.reviews,'0'*64,'G1')
