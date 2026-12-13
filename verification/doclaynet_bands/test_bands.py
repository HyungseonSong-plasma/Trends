import unittest
from verification.algorithm_search.search import Line,SourcePage
from verification.algorithm_search.math_structure import Feature
from verification.doclaynet_reference.runner import canonical
from .runner import merge_bands,new_candidates,page_trials


def page(n=30):
    ls=[]
    for i in range(n):
        b=(10,10+i*.2,20,11+i*.2)
        ref=(0,i,0,0)
        ls.append(Line((0,i),b,frozenset({ref}),None,False,0,True,True,False,(Feature(ref,b,(10,b[3]),"relation"),)))
    return SourcePage("fixture",1,100,100,None,tuple(ls),(),())


class BandTests(unittest.TestCase):
    def test_interval_transitive(self):
        p=page()
        self.assertEqual(len(merge_bands(p,range(30),0)),1)

    def test_native_group_exceeds_24_lines(self):
        q=new_candidates(page(),{"gap_scale":0,"max_bands":1},set())
        self.assertEqual(len(q),1)
        self.assertEqual(len(q[0]["line_refs"]),30)

    def test_exact_deduplication(self):
        p=page()
        c={"gap_scale":0,"max_bands":1}
        q=new_candidates(p,c,set())[0]
        self.assertEqual(new_candidates(p,c,{canonical([q["bbox_1000"],q["glyph_refs"]])}),[])

    def test_recovery(self):
        p=page()
        c={"gap_scale":0,"max_bands":1}
        q=new_candidates(p,c,set())[0]
        refs=[{"region_id":"r","bbox_1000":q["bbox_1000"]}]
        b,rs=page_trials(p,refs,[],[c])
        self.assertEqual(b["matched"],0)
        self.assertEqual(rs[0]["recovered"],{"r"})
        self.assertTrue(rs[0]["recovery_evidence"][0]["new_candidate"])

    def test_no_raw_text(self):
        q=new_candidates(page(),{"gap_scale":0,"max_bands":1},set())[0]
        self.assertEqual(set(q),{"candidate_id","bbox_1000","glyph_refs","line_refs"})

    def test_gap_guard(self):
        with self.assertRaises(ValueError):
            merge_bands(page(),[0],-1)


if __name__=="__main__":
    unittest.main()
