import json
import unittest
from execution.triage_matrix import PLAN
from verification.local_candidate_triage import profiles,features,conflict_masks,retain,assess_profiles,select
from verification.algorithm_search.search import Line,SourcePage
from verification.algorithm_search.math_structure import Feature

class TriageTests(unittest.TestCase):
    def fixture(self):
        gs=tuple(Feature((0,0,0,i),(10+i,10,11+i,20),(10+i,20),"relation" if i==0 else "symbol") for i in range(6))
        l=Line((0,0),(10,10,16,20),frozenset(g.ref for g in gs),"1",False,0,True,True,False,gs)
        page=SourcePage("fixture",1,100,100,None,(l,),(),())
        def q(i,ids,box):
            return {"candidate_id":str(i),"glyph_refs":[gs[j].ref for j in ids],"line_refs":[l.ref],"bbox_1000":box}
        qs=[q(0,range(6),[100,100,160,200]),q(1,range(5),[100,100,150,200]),
            q(2,[5],[100,100,160,200])]
        return page,qs

    def test_no_inherited_label_or_disjoint_suppression(self):
        p,qs=self.fixture()
        fs=features(p,qs)
        self.assertTrue(fs[0].explicit)
        self.assertFalse(fs[2].gate)
        m=conflict_masks(qs,fs,[.65],[.5])[.65,.5]
        self.assertTrue(m[0]&(1<<1))
        self.assertFalse(m[1]&(1<<2))
        self.assertFalse(m[0]&(1<<2))

    def test_no_transitive_suppression(self):
        kept,links=retain([0,1,2],7,[2,5,2])
        self.assertEqual(kept,5)
        self.assertEqual(links,[[1,0]])

    def test_neutral_and_profile_selection(self):
        p,qs=self.fixture()
        plan=json.loads(PLAN.read_text())
        cs=profiles(plan)
        self.assertEqual(len(cs),38)
        refs=[{"region_id":"a","bbox_1000":[100,100,160,200]}]
        result=assess_profiles(p,qs,refs,plan)
        self.assertEqual(result["trials"][0]["retained"],3)
        self.assertEqual(result["trials"][0]["matched"],1)
        best,all_trials=select(cs,[result],1)
        self.assertEqual(best["matched"],1)
        self.assertEqual(best["retained"],1)
        self.assertEqual(best["lost"],[])

    def test_empty_pool(self):
        p,_=self.fixture()
        plan=json.loads(PLAN.read_text())
        r=assess_profiles(p,[],[],plan)
        self.assertEqual(r["trials"][0]["retained"],0)

if __name__=="__main__":
    unittest.main()
