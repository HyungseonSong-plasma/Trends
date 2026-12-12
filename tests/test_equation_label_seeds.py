import unittest
from unittest.mock import patch
from document.evidence import Evidence
from document.equation_detector import _Line
from document.equation_label_seeds import _neighborhood,detect_label_centered_seeds
from verification.equation_design_fixture import fixture,PLAN,load

def line(i,t,b):
    return _Line((i,0),(),t,b)
class EquationLabelSeedTests(unittest.TestCase):
    def test_multiblock(self):
        l=line(2,'(1)',(220,40,240,50))
        a=line(0,'a =',(70,40,105,50));b=line(1,'b+c',(120,40,170,50))
        s,near,g=_neighborhood(l,(l,),(a,b,l),set(),None)
        self.assertEqual(s,'PROPOSED');self.assertEqual([q.ref for q in g],[(0,0),(1,0),(2,0)])
    def test_gutter_blocks_other_column(self):
        l=line(1,'(1)',(510,40,530,50));a=line(0,'a = b',(220,40,240,50))
        self.assertEqual(_neighborhood(l,(l,),(a,l),set(),(270,330))[0],'NO_MATH_SEED')
    def test_arrow_only(self):
        l=line(1,'(1)',(220,40,240,50));a=line(0,'O → O',(160,40,200,50))
        self.assertEqual(_neighborhood(l,(l,),(a,l),set(),None)[0],'NO_MATH_SEED')
    def test_blocked_context(self):
        l=line(1,'(1)',(220,40,240,50));a=line(0,'a = b',(160,40,200,50))
        self.assertEqual(_neighborhood(l,(l,),(a,l),{a.ref},None)[0],'NO_MATH_SEED')
    def test_intervening_prose(self):
        l=line(2,'(1)',(220,40,240,50));a=line(0,'a = b',(90,40,150,50));b=line(1,'words within unrelated prose here now',(155,40,200,50))
        self.assertEqual(_neighborhood(l,(l,),(a,b,l),set(),None)[0],'INTERVENING_OR_EXCLUDED_LINE')
    def test_competing_label_band(self):
        l=line(1,'(1)',(220,40,240,50));b=line(2,'(2)',(222,40,242,50))
        self.assertEqual(_neighborhood(l,(l,b),(l,b),set(),None)[0],'COMPETING_LABEL_BAND')
    def test_verify_once_and_deterministic(self):
        p=load(PLAN);args=fixture(p['cases'][0],p['frame'])
        with patch.object(Evidence,'verify',autospec=True,side_effect=Evidence.verify) as m:
            r=detect_label_centered_seeds(*args);self.assertEqual(m.call_count,1)
        self.assertEqual(r,detect_label_centered_seeds(*args))
