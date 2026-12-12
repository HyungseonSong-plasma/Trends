import unittest
from verification.recall_screening.screen import Features
from verification.reference_localization import ROOT,load,match
from .runner import failed,minimal,geometry,stroke_intersects
from verification.recall_first.test_generation import native
from verification.algorithm_search.test_search import page
class AuditTests(unittest.TestCase):
    def test_gate_signatures(self):
        c=load(ROOT/'rev04e05z_g1/result.json')['config']
        self.assertEqual(failed(Features(1,True,False,0,2,0,True),c),('mean_words','seed'))
        self.assertEqual(failed(Features(2,False,True,1,2,1,False),c),())
    def test_minimal(self):
        self.assertEqual(minimal([('seed',),('seed','blocked'),('mean_words','labels')]),[['seed'],['labels','mean_words']])
        self.assertEqual(minimal([(),('seed',)]),[[]])
    def test_matching(self):
        rs=[{'object_id':str(i),'bbox':[0,0,10,10]} for i in range(2)]
        cs=[{'object_id':'a','bbox':[0,0,10,10]}]
        self.assertEqual(match(rs,cs)['tp'],1)
    def test_vector_line_intersection(self):
        self.assertTrue(stroke_intersects((0,0,10,10),(1,5,9,5)))
        self.assertTrue(stroke_intersects((0,0,10,10),(5,1,5,9)))
        self.assertFalse(stroke_intersects((0,0,10,10),(11,5,12,5)))
    def test_source_membership(self):
        p=page([native(0,(10,10,20,20))])
        self.assertEqual(len(p.lines),1)
        self.assertEqual({g.ref for g in p.lines[0].features},set(p.lines[0].glyphs))
    def test_frozen_scope(self):
        old=load(ROOT/'rev04e05z_g1/result.json')
        self.assertEqual(len(old['unmatched']['D4']),23)
        self.assertTrue(set(old['unmatched']['D3'])<=set(old['unmatched']['D4']))
