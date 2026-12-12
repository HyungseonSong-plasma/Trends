import unittest
from dataclasses import replace
from verification.algorithm_search.test_search import line,page
from verification.algorithm_search.math_structure import Feature
from .generation import Pool,windows,bands
from .runner import coverage

def native(i,b,blocked=False):
    l=line(i,b,blocked=blocked)
    return replace(l,features=tuple(Feature(r,b,(b[0],b[3]),'relation') for r in l.glyphs))

class RecallTests(unittest.TestCase):
    def test_windows(self):
        self.assertEqual(list(windows([1,2,3],2)),[[1],[1,2],[2],[2,3],[3]])
    def test_provenance_and_overlap(self):
        p=page([native(0,(10,10,20,20),True),native(1,(25,10,35,20))])
        pool=Pool(p);pool.expand()
        key=next(k for k in pool.items if len(k[0])==2)
        self.assertEqual(key[1],(10,10,35,20))
        self.assertTrue(pool.evidence(key)['blocked_context'])
        self.assertEqual(set(pool.items[key]['stages']),{'line','band'})
        self.assertEqual(len(pool.items),3)
    def test_gutter(self):
        p=replace(page([native(0,(10,10,20,20)),native(1,(40,10,50,20))]),gutter=(25,35))
        pool=Pool(p);pool.expand()
        self.assertTrue(any(pool.evidence(k)['cross_gutter'] for k in pool.items))
    def test_coverage_not_matching(self):
        rs=[{'object_id':str(i),'bbox':[0,0,10,10]} for i in range(2)]
        c=[{'object_id':'p','bbox':[0,0,10,10]}]
        self.assertEqual((coverage(rs,c)['covered'],coverage(rs,c)['matched']),(2,1))
    def test_bad_membership(self):
        p=page([line(0,(10,10,20,20))])
        with self.assertRaises(ValueError):Pool(p)
