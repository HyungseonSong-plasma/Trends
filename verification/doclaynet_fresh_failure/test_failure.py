import unittest
from .runner import classify,overlap,attribute
from verification.algorithm_search.search import Line,SourcePage
from verification.algorithm_search.math_structure import Feature
from verification.doclaynet_fresh.runner import evaluate_page


class FailureTests(unittest.TestCase):
    def test_partition(self):
        self.assertEqual(classify(0,0,False),"GENERATION_GEOMETRY_MISS")
        self.assertEqual(classify(3,0,False),"SCREENING_LOSS")
        self.assertEqual(classify(3,1,False),"MATCHING_COMPETITION")
        self.assertEqual(classify(3,1,True),"RETAINED")

    def test_matched_requires_threshold(self):
        with self.assertRaises(ValueError):
            classify(0,0,True)

    def test_overlap_empty(self):
        self.assertEqual(overlap({"bbox_1000":[0,0,10,10]},[])["threshold_candidates"],0)

    def test_overlap_inclusive(self):
        r={"bbox_1000":[0,0,10,10]}
        q={"candidate_id":"q","bbox_1000":[0,0,5,10]}
        self.assertEqual(overlap(r,[q])["threshold_candidates"],1)

    def test_replay_attribution(self):
        b=(10,10,20,20)
        ref=(0,0,0,0)
        l=Line((0,0),b,frozenset({ref}),None,False,0,True,True,False,(Feature(ref,b,(10,20),"relation"),))
        p=SourcePage("fixture",1,100,100,None,(l,),(),())
        base={"id":869,"max_lines":24,"seed":"strict_or_label","mean_words":1,"blocked":"not_all_blocked","gutter":"all","labels":"at_most_one"}
        controls={"D4":base,"additive":{**base,"id":268,"max_lines":4,"seed":"all","mean_words":2,"blocked":"all"},
                  "band":{"id":0,"gap_scale":0,"max_bands":1}}
        refs=[{"region_id":"a","bbox_1000":[100,100,200,200]},{"region_id":"b","bbox_1000":[800,800,900,900]}]
        result=evaluate_page(p,refs,controls)
        self.assertEqual([r["diagnostic"] for r in attribute(p,refs,controls,result)],["RETAINED","GENERATION_GEOMETRY_MISS"])
        result["channel_counts"]={}
        with self.assertRaisesRegex(ValueError,"replay mismatch"):
            attribute(p,refs,controls,result)


if __name__=="__main__":
    unittest.main()
