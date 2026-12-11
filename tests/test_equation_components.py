import unittest
from dataclasses import replace
from types import SimpleNamespace as S
from unittest.mock import patch
from document.evidence import Evidence
from document.equations import Glyph
from document.equation_components import _decide,reconstruct_equation_components
from verification.equation_design_fixture import fixture,PLAN,load

def g(line,text,x,y):
    return Glyph((0,line,0,0),text,(x,y,x+5,y+5),(x,y+4))
def o(gs,label='1',status='PROVISIONAL',page=1):
    return S(raw_run_id='r',structure_run_id='s',page=page,raw_sha256='a',detail_sha256='b',record_sha256='c',
        label=label,status=status,parts=[S(glyphs=gs,mapping='MATCH_NONWHITESPACE')])
def sample():
    a=g(0,'x',10,10);b=g(1,'2',14,6);c=g(2,'(1)',100,10)
    return S(legacy=[o([a,b,c])],prototype=S(candidates=[o([a,c])]),decisions=[S(disposition='LEGACY_PROTECTED',legacy_conflicts=(0,))])
class EquationComponentTests(unittest.TestCase):
    def test_completion_preserves_source(self):
        r=sample();d=_decide(0,r);p=d.proposal
        self.assertEqual(d.disposition,'COMPONENT_REVIEW')
        self.assertEqual([c.role for c in p.components],['EXISTING_BODY','ADDED_UNRESOLVED','LABEL_LITERAL'])
        self.assertEqual(p.components[1].added_refs,((0,1,0,0),))
        self.assertEqual(p.bbox,(10,6,105,15))
        self.assertEqual(len(r.prototype.candidates[0].parts[0].glyphs),2)
    def test_label_and_identity_mismatch(self):
        for key,value,reason in [('label','2','LABEL_MISMATCH'),('page',2,'SOURCE_MISMATCH')]:
            r=sample();setattr(r.legacy[0],key,value);self.assertEqual(_decide(0,r).disposition,reason)
    def test_incomplete_or_ambiguous_anchor(self):
        r=sample();r.legacy[0].status='INCOMPLETE'
        self.assertEqual(_decide(0,r).disposition,'UNVERIFIED_ANCHOR_MEMBERSHIP')
        r=sample();r.decisions[0].legacy_conflicts=(0,1)
        self.assertEqual(_decide(0,r).disposition,'NO_UNIQUE_LEGACY_ANCHOR')
    def test_glyph_conflict(self):
        r=sample();r.legacy.append(o([r.legacy[0].parts[0].glyphs[1]]))
        self.assertEqual(_decide(0,r).disposition,'ADDED_GLYPH_CONFLICT')
    def test_strict_subset_and_duplicate(self):
        r=sample();r.prototype.candidates[0].parts[0].glyphs=r.legacy[0].parts[0].glyphs
        self.assertEqual(_decide(0,r).disposition,'NOT_STRICT_SOURCE_SUBSET')
        r=sample();r.prototype.candidates[0].parts[0].glyphs*=2
        self.assertEqual(_decide(0,r).disposition,'DUPLICATE_GLYPHS')
    def test_table_context_preserved(self):
        r=sample();r.decisions[0].disposition='TABLE_CELL_REVIEW'
        self.assertEqual(_decide(0,r).disposition,'TABLE_CONTEXT')
    def test_verify_once(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            r=reconstruct_equation_components(*args);self.assertEqual(m.call_count,1)
        self.assertEqual(len(r.decisions),len(r.baseline.prototype.candidates))
