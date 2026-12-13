import unittest
from verification.local_failure_audit import classify,line_inventory
from verification.algorithm_search.search import Line,SourcePage
from verification.algorithm_search.math_structure import Feature

class FailureTests(unittest.TestCase):
    def test_partition(self):
        self.assertEqual(classify(0,0),"GENERATION_GEOMETRY_MISS")
        self.assertEqual(classify(1,0),"SCREENING_LOSS")
        self.assertEqual(classify(2,1),"MATCHING_COMPETITION")
        with self.assertRaises(ValueError):
            classify(0,1)

    def test_native_fragment_inventory(self):
        a,b=(0,0,0,0),(0,0,0,1)
        gs=(Feature(a,(10,10,20,20),(10,20),"symbol"),Feature(b,(30,10,40,20),(30,20),"operator"))
        line=Line((0,0),(10,10,40,20),frozenset((a,b)),None,False,0,False,True,False,gs)
        page=SourcePage("fixture",1,100,100,None,(line,),(),())
        inv=line_inventory(page,{"bbox_1000":[100,100,200,200]})
        self.assertEqual(inv[0]["glyphs"],2)
        self.assertEqual(inv[0]["inside"],1)
        self.assertNotIn("text",inv[0])

if __name__=="__main__":
    unittest.main()
