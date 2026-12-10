import copy
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from unittest.mock import patch
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest

from versioning import artifact, canonical, digest, snapshot, delta, history, records
from independence import assess
from improvements import inspect_roadmap

HOME = Path(__file__).resolve().parents[1]


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.write('target.py', 'def f(x):\n    return x + 1\n')
        self.write('oracle.py', 'def ref(x):\n    return 1 + x\n')
        self.write('data', 'fixture')
        self.doc = {'schema_version': '1.0', 'oracles': [{'id': 'O1', 'kind': 'reference_candidate',
            'source': dict(path='oracle.py',sha256=artifact(self.root,'oracle.py')['sha256'],symbol='ref'),
            'target': dict(path='target.py',sha256=artifact(self.root,'target.py')['sha256'],symbol='f',module='target'),
            'derivation':'direct rule','limitations':'not semantic proof'}],
            'datasets':[{'id':'D1','path':'data','sha256':artifact(self.root,'data')['sha256'],'roles':['regression'],'development_exposed':True}]}
        self.road = {'schema_version':'1.0','revisions':[{'id':'REV1','status':'PLANNED','improvements':['RI01']}],
            'improvements':[{'id':'RI01','status':'SCHEDULED','revision':'REV1','finding':'x','acceptance':'y','evidence_refs':[]}]}

    def write(self, name, data):
        (self.root/name).write_text(data)

    def result(self):
        return assess(self.doc,self.root)

    def test_canonical(self):
        self.assertEqual(canonical({'b':1,'a':2}),canonical({'a':2,'b':1}))
        with self.assertRaises(ValueError): canonical(float('nan'))

    def test_snapshot_change(self):
        a=snapshot(self.root); self.write('data','changed'); self.write('new','x'); (self.root/'target.py').unlink()
        b=snapshot(self.root)
        self.assertEqual(delta(a,b),{'added':['new'],'removed':['target.py'],'changed':['data']})
        self.assertNotEqual(a['sha256'],b['sha256'])

    def test_snapshot_stability(self):
        self.assertEqual(snapshot(self.root),snapshot(self.root))
        (self.root/'__pycache__').mkdir(); self.write('__pycache__/x.pyc','cache')
        self.assertEqual(len(snapshot(self.root)['files']),3)

    def test_unsafe_path(self):
        for p in ('../data','/tmp/x','absent'):
            with self.assertRaises(ValueError): artifact(self.root,p)

    def test_symlink(self):
        (self.root/'alias').symlink_to(self.root/'data')
        with self.assertRaises(ValueError): artifact(self.root,'alias')
        with self.assertRaises(ValueError): snapshot(self.root)

    def test_history_actual_profiles(self):
        a,b=[records(HOME/'specifications'/p) for p in ('layout','layout_rev03_02b')]
        self.assertEqual(history([a,b])['status'],'PASS')

    def test_history_version_increment(self):
        key=('test','T'); self.assertEqual(history([{key:(1,'a')},{key:(2,'b')}])['events'],[])

    def test_history_changed(self):
        key=('test','T'); self.assertEqual(history([{key:(1,'a')},{key:(1,'b')}])['events'][0]['code'],'CONTENT_CHANGED_WITHOUT_REVISION')

    def test_history_rollback(self):
        key=('case','C'); self.assertEqual(history([{key:(2,'a')},{key:(1,'a')}])['events'][0]['code'],'REVISION_ROLLBACK')

    def test_history_reappears(self):
        key=('criterion','AC'); codes=[e['code'] for e in history([{key:(1,'a')},{},{key:(2,'a')}])['events']]
        self.assertEqual(codes,['ID_REMOVED_REVIEW','ID_REAPPEARED'])

    def test_history_single_snapshot(self):
        with self.assertRaises(ValueError): history([{}])

    def test_oracle_not_auto_approved(self):
        r=self.result(); self.assertEqual(r['oracles'][0]['status'],'REVIEW_REQUIRED'); self.assertEqual(r['independence'],'NOT_EVALUATED')

    def test_tampered_oracle(self):
        self.write('oracle.py','def ref(x):\n    return x\n')
        self.assertIn('SOURCE_HASH_MISMATCH',self.result()['oracles'][0]['flags'])

    def test_identical_body(self):
        self.write('oracle.py','def ref(x):\n    return x + 1\n')
        self.assertIn('IDENTICAL_FUNCTION_BODY',self.result()['oracles'][0]['flags'])

    def test_direct_target_call(self):
        self.write('oracle.py','from target import f\ndef ref(x):\n    return f(x)\n')
        flags=self.result()['oracles'][0]['flags']; self.assertIn('TARGET_NAMESPACE_IMPORT_REVIEW',flags); self.assertIn('DIRECT_TARGET_CALL_REVIEW',flags)

    def test_regression_not_reference(self):
        self.doc['oracles'][0]['kind']='regression'
        self.assertEqual(self.result()['oracles'][0]['status'],'NOT_INDEPENDENT_REFERENCE')

    def test_missing_provenance(self):
        del self.doc['oracles'][0]['derivation']
        with self.assertRaises(ValueError): self.result()

    def test_holdout(self):
        self.doc['datasets'][0]['roles']=['holdout']
        self.assertIn('HOLDOUT_EXPOSED',self.result()['datasets'][0]['flags'])

    def test_duplicate_holdout(self):
        second=copy.deepcopy(self.doc['datasets'][0]); second.update(id='D2',roles=['holdout'],development_exposed=False); self.doc['datasets'].append(second)
        self.assertIn('HOLDOUT_DUPLICATE_EXPOSED',self.result()['datasets'][1]['flags'])

    def test_dataset_hash(self):
        self.write('data','changed'); self.assertIn('DATASET_HASH_MISMATCH',self.result()['datasets'][0]['flags'])

    def test_roadmap_valid(self):
        self.assertEqual(inspect_roadmap(self.road,self.root)['status'],'PASS')

    def test_roadmap_bad_links(self):
        self.road['improvements'][0]['revision']='WRONG'; r=inspect_roadmap(self.road,self.root)
        self.assertEqual({i['code'] for i in r['issues']},{'MISSING_REVISION_LINK','BROKEN_REVERSE_LINK'})

    def test_roadmap_completed_open(self):
        self.road['revisions'][0]['status']='COMPLETED'
        self.assertEqual(inspect_roadmap(self.road,self.root)['issues'][0]['code'],'SCHEDULED_ON_COMPLETED_REVISION')

    def test_roadmap_no_closure(self):
        self.road['improvements'][0]['status']='RESOLVED'
        self.assertEqual(inspect_roadmap(self.road,self.root)['issues'][0]['code'],'CLOSURE_WITHOUT_EVIDENCE_OR_NOTE')

    def test_roadmap_closure_not_semantic(self):
        self.road['improvements'][0].update(status='RESOLVED',closure_note='scope only',evidence_refs=['data'])
        r=inspect_roadmap(self.road,self.root); self.assertEqual(r['status'],'PASS'); self.assertEqual(r['closure_adequacy'],'NOT_EVALUATED')

    def test_roadmap_missing_evidence(self):
        self.road['improvements'][0].update(evidence_refs=['missing'])
        self.assertEqual(inspect_roadmap(self.road,self.root)['issues'][0]['code'],'MISSING_OR_UNSAFE_EVIDENCE')

    def test_roadmap_unplanned(self):
        self.road['improvements'][0]['status']='UNPLANNED'
        self.assertEqual(inspect_roadmap(self.road,self.root)['issues'][0]['code'],'UNPLANNED')

    def test_roadmap_source_hash(self):
        self.road['sources']=[{'path':'data','sha256':'0'*64}]
        self.assertEqual(inspect_roadmap(self.road,self.root)['issues'][0]['code'],'SOURCE_HASH_MISMATCH')

    def test_roadmap_evidence_hash(self):
        self.road['improvements'][0].update(status='RESOLVED',closure_note='scope',evidence_refs=['data'],evidence_sha256={'data':'0'*64})
        self.assertEqual(inspect_roadmap(self.road,self.root)['issues'][0]['code'],'EVIDENCE_HASH_MISMATCH')

    def test_roadmap_unbound_closure(self):
        self.road['improvements'][0].update(status='RESOLVED',closure_note='scope',evidence_refs=['data'])
        self.assertEqual(inspect_roadmap(self.road,self.root)['unbound_historical_closures'],['RI01'])

    def test_cli_no_overwrite(self):
        with tempfile.TemporaryDirectory() as out:
            output=Path(out)/'snapshot.json'
            cmd=[sys.executable,'-B',str(HOME/'lifecycle.py'),'snapshot',str(self.root),'--output',str(output)]
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)
            before=output.read_bytes()
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)
            self.assertEqual(output.read_bytes(),before)

    def test_cli_output_inside_snapshot(self):
        cmd=[sys.executable,'-B',str(HOME/'lifecycle.py'),'snapshot',str(self.root),'--output',str(self.root/'output.json')]
        self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)
        self.assertFalse((self.root/'output.json').exists())

    def test_cli_in_process(self):
        from lifecycle import main
        with tempfile.TemporaryDirectory() as out:
            with patch.object(sys,'argv',['lifecycle.py','history',str(HOME/'specifications/layout'),str(HOME/'specifications/layout_rev03_02b'),'--output',str(Path(out)/'history.json')]), redirect_stdout(StringIO()):
                self.assertEqual(main(),0)
            with patch.object(sys,'argv',['lifecycle.py','snapshot',str(self.root),'--output',str(self.root/'bad.json')]), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as cm:
                main()
            self.assertEqual(cm.exception.code,2)

    def test_roadmap_source_missing(self):
        self.road['sources']=[{'path':'absent','sha256':'0'*64}]
        self.assertEqual(inspect_roadmap(self.road,self.root)['issues'][0]['code'],'MISSING_OR_UNSAFE_SOURCE')

    def test_shared_oracle(self):
        self.doc['oracles'][0]['source']={k:v for k,v in self.doc['oracles'][0]['target'].items() if k!='module'}
        self.assertIn('SHARED_SOURCE',self.result()['oracles'][0]['flags'])

    def test_cli_modes_and_review_exit(self):
        import json
        from lifecycle import main
        self.write('oracle.json',json.dumps(self.doc))
        self.write('road.json',json.dumps(self.road))
        with tempfile.TemporaryDirectory() as out:
            for mode, inputs, status in [('snapshot',[self.root],0),('delta',[self.root,self.root],0),('independence',[self.root/'oracle.json'],1),('roadmap',[self.root/'road.json'],0)]:
                args=['lifecycle.py',mode,*map(str,inputs),'--workspace',str(self.root),'--output',str(Path(out)/(mode+'.json'))]
                with patch.object(sys,'argv',args), redirect_stdout(StringIO()):
                    self.assertEqual(main(),status)

    def test_finding_reference(self):
        self.road['original_findings']=[{'id':'F1','follow_up':['RI01','RI99']}]
        self.assertEqual(inspect_roadmap(self.road,self.root)['issues'][0]['code'],'BROKEN_FINDING_LINK')

    def test_bound_closure(self):
        self.road['improvements'][0].update(status='RESOLVED',closure_note='scope',evidence_refs=['data'],evidence_sha256={'data':artifact(self.root,'data')['sha256']})
        self.road['sources']=[{'path':'data','sha256':artifact(self.root,'data')['sha256']}]
        r=inspect_roadmap(self.road,self.root)
        self.assertEqual(r['status'],'PASS'); self.assertEqual(r['unbound_historical_closures'],[])
