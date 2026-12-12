import unittest
from types import SimpleNamespace as S
from unittest.mock import patch
from document.evidence import Evidence
from document.table_equation_context import _decision,reconcile_table_equations
from verification.equation_design_fixture import fixture,PLAN,load

def obj(refs,page=1,box=(0,0,10,10)):
    return S(raw_run_id='r',structure_run_id='s',page=page,raw_sha256='a',detail_sha256='b',record_sha256='c',
             bbox=box,parts=[S(glyphs=[S(ref=(0,0,0,i),text=t) for i,t in refs])])
def table(cells,page=1):
    return {'source':dict(raw_run_id='r',structure_run_id='s',page=page,raw_sha256='a',detail_sha256='b',record_sha256='c'),
            'rows':[{'row':0,'cells':[{'column':j,'pieces':[{'fragment':(0,0,j),'glyphs':[{'ref':(0,0,0,i),'char':'x'} for i in ids]}]} for j,ids in enumerate(cells)]}]}
class TableEquationContextTests(unittest.TestCase):
    def test_full_unique_cell(self):
        d=_decision(0,obj([(0,'x'),(1,'y')]),[],[('h',table([[0,1,2]]))])
        self.assertEqual(d.disposition,'TABLE_CELL_REVIEW');self.assertEqual(d.links[0].shared_nonblank,2)
    def test_partial(self):
        self.assertEqual(_decision(0,obj([(0,'x'),(1,'y')]),[],[('h',table([[0]]))]).disposition,'AMBIGUOUS_TABLE_OWNERSHIP')
    def test_multicell_and_competing_tables(self):
        o=obj([(0,'x'),(1,'y')])
        for ts in ([('h',table([[0],[1]]))],[('h',table([[0,1]])),('i',table([[0,1]]))]):
            self.assertEqual(_decision(0,o,[],ts).disposition,'AMBIGUOUS_TABLE_OWNERSHIP')
    def test_bbox_not_ownership_and_other_page(self):
        o=obj([(0,'x')])
        for t in (table([[2]]),table([[0]],page=2)):
            self.assertEqual(_decision(0,o,[],[('h',t)]).disposition,'NO_TABLE_EVIDENCE')
    def test_legacy_protection(self):
        o=obj([(0,'x')])
        for l in (obj([(1,'y')]),obj([(0,'x')],box=(20,20,30,30))):
            self.assertEqual(_decision(0,o,[l],[('h',table([[0]]))]).disposition,'LEGACY_PROTECTED')
    def test_whitespace(self):
        self.assertEqual(_decision(0,obj([(0,'x'),(1,' ')]),[],[('h',table([[0]]))]).disposition,'TABLE_CELL_REVIEW')
        self.assertEqual(_decision(0,obj([(1,' ')]),[],[('h',table([[1]]))]).disposition,'NO_TABLE_EVIDENCE')
    def test_verify_once(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            r=reconcile_table_equations(*args);self.assertEqual(m.call_count,1)
        self.assertEqual(len(r.decisions),len(r.prototype.candidates))
