import unittest
from types import SimpleNamespace as S
from unittest.mock import patch
from document.equations import Glyph
from document.evidence import Evidence
from document.equation_containment import prefer_containing_seeds,reconcile_containing_equations
from verification.equation_design_fixture import fixture,PLAN,load
from verification.equation_containment_probe import PLAN as QPLAN

def report(c,f):
    geo=f['glyph_geometry']
    def glyph(i):
        x=geo['x_start']+geo['x_step']*i;y=geo['y']
        return Glyph((0,i,0,0),f['glyph_text'][str(i)],(x,y,x+geo['width'],y+geo['height']),(x,y+geo['height']))
    def obj(ids,label,page,status,new=False):
        parts=[S(role='LABEL' if i in c['labelRefs'] and new else 'BODY',text=glyph(i).text,glyphs=(glyph(i),)) for i in ids]
        return S(raw_run_id='r',structure_run_id='s',page=page,raw_sha256='a',detail_sha256='b',record_sha256='c',label=label,
                 status=status,parts=parts,bbox=(10,20,55,30))
    old=obj(c['old'],c['oldLabel'],c['oldPage'],c['oldStatus'])
    new=obj(c['next'],c['newLabel'],c['newPage'],'REVIEW_ONLY',True)
    m=S(legacy=(),prototype=S(candidates=[old]),decisions=[S(legacy_conflicts=(),disposition='NO_TABLE_EVIDENCE',links=(1,) if c['table'] else ())])
    if c['other']:m.legacy=(obj([4],None,1,'PROVISIONAL'),)
    d=S(proposal=new,disposition='EXISTING_CONFLICT',competing_labels=((0,0),) if c['competing'] else (),
        legacy_conflicts=(0,) if c['conflicts']==2 else (),prototype_conflicts=(0,))
    return S(baseline=S(baseline=m),decisions=[d])
class EquationContainmentTests(unittest.TestCase):
    def test_frozen_matrix(self):
        f=load(QPLAN.parent/'fixtures.json')
        for c in f['cases']:
            with self.subTest(c=c['id']):
                r=report(c,f);q=prefer_containing_seeds(r)
                self.assertEqual(q.decisions[0].disposition,c['expected'])
                self.assertIs(q.baseline,r);self.assertEqual(len(q.original),len(q.preferred))
                self.assertEqual(q.original==q.preferred,c['expected']!='PREFERRED_REVIEW')
    def test_verify_once(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            r=reconcile_containing_equations(*args);self.assertEqual(m.call_count,1)
        self.assertEqual(r,reconcile_containing_equations(*args))
