import unittest
from verification.reference_localization import ROOT,load
from .cache import validate
from .runner import split_metrics
class ExtensionTests(unittest.TestCase):
    def test_frozen_scope(self):
        f=ROOT/'rev04e05z_d1';m=load(f/'manifest.json');p=load(f/'reference_draft.json')['pages'];validate(m,p)
        self.assertEqual(sum(len(x['objects']) for x in p),36)
        self.assertEqual(sum(not x['objects'] for x in p),5)
    def test_bad_scope(self):
        f=ROOT/'rev04e05z_d1';m=load(f/'manifest.json');p=load(f/'reference_draft.json')['pages']
        with self.assertRaises(ValueError):validate(m,p[:-1])
    def test_group_metrics(self):
        r={'rows':[{'paper':'a','counts':{'tp':1,'fp':0,'fn':1}},{'paper':'b','counts':{'tp':3,'fp':1,'fn':0}}]}
        self.assertEqual(split_metrics(r,{'a'})['recall'],.5)
        self.assertEqual(split_metrics(r,{'b'})['precision'],.75)
