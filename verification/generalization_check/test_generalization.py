import unittest
from verification.reference_localization import ROOT,load
from verification.recall_screening.screen import Features
from .cache import validate
from .runner import keep,assess,PLAN
class GeneralizationTests(unittest.TestCase):
    def test_scope(self):
        f=ROOT/'rev04e05z_g1';m=load(f/'manifest.json');p=load(f/'reference_draft.json')['pages']
        validate(m,p);self.assertEqual(sum(len(x['objects']) for x in p),172)
        self.assertEqual(sum(not x['objects'] for x in p),41)
    def test_missing_page(self):
        f=ROOT/'rev04e05z_g1';m=load(f/'manifest.json');p=load(f/'reference_draft.json')['pages']
        with self.assertRaises(ValueError):validate(m,p[:-1])
    def test_fixed_rule(self):
        c=load(PLAN)['controls']['D4'];self.assertEqual(c,load(ROOT/'rev04e05z_d4/result.json')['selected']['config'])
        self.assertTrue(keep(Features(24,True,True,1,24,23,False),c))
        self.assertFalse(keep(Features(24,True,True,1,24,24,False),c))
    def test_matching(self):
        refs=[{'object_id':'a','bbox':[0,0,10,10]},{'object_id':'b','bbox':[0,0,10,10]}]
        res=assess(refs,[{'object_id':'p','bbox':[0,0,10,10]}])
        self.assertEqual((res['covered'],res['matched']),(2,1))
