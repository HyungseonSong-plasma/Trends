import unittest,json
from types import SimpleNamespace as S
from pathlib import Path
from dataclasses import replace
from document.equations import Glyph
from document.equation_containment import QueueKey
from verification.equation_source_conflicts import membership,preference,serializable_trace
from verification.reference_localization import load

FIX=Path(__file__).resolve().parents[1]/'verification/rev04e05s3/fixtures.json'
def obj(ids,*,page=1,mutated=None,label='1',status='PROVISIONAL',label_only=False):
    def g(i):
        return Glyph((0,i,0,0),'changed' if i==mutated else '(1)' if i==2 and label_only else 'x',
            (i+10,20,i+11,30),(i+10,29))
    return S(raw_run_id='r',structure_run_id='s',page=page,raw_sha256='a',detail_sha256='b',record_sha256='c',
        bbox=(10,20,20,30),label=label,status=status,
        parts=[S(role='LABEL' if label_only and i==2 else 'BODY',text='(1)' if label_only and i==2 else 'x',glyphs=(g(i),)) for i in ids])
def owner(old,new,i=0,preferred=True,table=False):
    return {'key':QueueKey('prototype',i),'object':old,'preferred':preferred,'table':table,'membership':membership(old,new)}
class SourceConflictTests(unittest.TestCase):
    def test_frozen_membership(self):
        for c in load(FIX)['cases']:
            with self.subTest(id=c['id']):
                a=obj(c['old']);b=obj(c['new'],page=c.get('page',1),mutated=c.get('mutated'))
                self.assertEqual(membership(a,b)['relation'],c['expected'])
    def test_frozen_preference(self):
        for name,expected in load(FIX)['preference_cases']:
            with self.subTest(name=name):
                old=obj([0],label='2' if name=='label' else '1',status='INCOMPLETE' if name=='incomplete' else 'PROVISIONAL')
                new=obj([0,2] if name=='no_new_body' else [0,1,2],status='REVIEW_ONLY',label_only=True)
                owners=[owner(old,new,table=name=='table')]
                if name=='multiple_targets':owners.append(owner(obj([1]),new,1))
                if name=='inactive_partial':owners.append(owner(obj([1,3]),new,1,preferred=False))
                self.assertEqual(preference(new,owners,name=='competing'),expected)

    def test_serializable_trace(self):
        k=QueueKey('prototype',1)
        r={'targets':(k,),'owners':[{'key':k,'membership':{'relation':'STRICT_SUBSET'}}]}
        out=json.loads(json.dumps(serializable_trace(r)))
        self.assertEqual(out['targets'],[{'kind':'prototype','index':1}])
        self.assertEqual(out['owners'][0]['key'],out['targets'][0])
        self.assertEqual(r['targets'],(k,))
